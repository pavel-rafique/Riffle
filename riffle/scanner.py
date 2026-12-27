import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import mutagen
from PyQt6.QtCore import QThread, pyqtSignal

SUPPORTED_EXTENSIONS = {
    ".flac",
    ".mp3",
    ".opus",
    ".dsf",
    ".dff",
    ".wav",
    ".ogg",
    ".oga",
    ".m4a",
    ".m4b",
    ".aac",
    ".wv",
    ".ape",
    ".mpc",
    ".wma",
    ".aiff",
    ".aif",
}

LOSSLESS_EXTENSIONS = {
    ".flac",
    ".wav",
    ".aiff",
    ".aif",
    ".wv",
    ".ape",
    ".dsf",
    ".dff",
}

DSD_EXTENSIONS = {".dsf", ".dff"}

YEAR_REGEX = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")
ITUNES_INTERNAL_COMMENTS = {
    "itunnorm",
    "itunpgap",
    "itunsmpb",
    "itunmovi",
    "ituncddbid",
    "accuraterip",
}


@dataclass(frozen=True)
class Track:
    abs_path: str
    rel_path: str  # Always POSIX style relative to library root
    title: str
    artist: str
    album_artist: str
    album: str
    composer: str
    genre: str
    language: str
    comment: str
    year: Optional[int]
    raw_date: str
    track_num: Optional[int]
    disc_num: Optional[int]
    fmt: str
    is_lossless: bool
    is_hires: bool
    bitrate: int  # kbps (0 if unavailable)
    sample_rate: int  # Hz (0 if unavailable)
    bit_depth: int  # bits per sample (0 if unavailable, 1 for DSD)
    duration: int  # seconds
    size: int  # bytes
    has_cover: bool = False
    rg_track_gain: str = ""
    rg_track_peak: str = ""
    rg_album_gain: str = ""
    rg_album_peak: str = ""
    track_total: Optional[int] = None
    disc_total: Optional[int] = None
    date_added: float = 0.0  # OS creation/birthtime (fallback: ctime) epoch seconds
    date_modified: float = 0.0  # OS mtime epoch seconds


def _item_to_str(item: Any) -> str:
    if item is None:
        return ""
    if isinstance(item, bytes):
        return item.decode("utf-8", errors="ignore").strip("\x00").strip()
    if hasattr(item, "value") and not isinstance(item, (str, bytes)):
        inner = item.value
        if isinstance(inner, bytes):
            return inner.decode("utf-8", errors="ignore").strip("\x00").strip()
        return str(inner).strip()
    return str(item).strip("\x00").strip()


def _value_to_str(val: Any) -> str:
    if val is None:
        return ""
    if hasattr(val, "text") and val.text is not None:
        parts = [_item_to_str(x) for x in val.text]
    elif isinstance(val, (list, tuple)):
        parts = [_item_to_str(x) for x in val]
    else:
        parts = [_item_to_str(val)]

    cleaned: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if not part:
            continue
        # Handle null-separated multi-values occasionally found in raw tags
        for sub in part.split("\x00"):
            sub = sub.strip()
            if sub and sub.lower() not in seen:
                seen.add(sub.lower())
                cleaned.append(sub)
    return "; ".join(cleaned)


def _parse_year(raw_date: str) -> Optional[int]:
    if not raw_date:
        return None
    match = YEAR_REGEX.search(raw_date)
    if match:
        return int(match.group(1))
    for m in re.finditer(r"(\d{4})", raw_date):
        yr = int(m.group(1))
        if 1000 <= yr <= 2999:
            return yr
    return None


def _parse_index_pair(val: Any) -> tuple[Optional[int], Optional[int]]:
    if val is None:
        return None, None
    # MP4 'trkn' / 'disk' frames are lists of (num, total) tuples
    if isinstance(val, (list, tuple)) and val:
        first = val[0]
        if isinstance(first, (list, tuple)) and first:
            try:
                num = int(first[0])
                tot = int(first[1]) if len(first) > 1 else 0
                return (num if num > 0 else None), (tot if tot > 0 else None)
            except (TypeError, ValueError):
                return None, None
    text = _value_to_str(val)
    if not text:
        return None, None
    first_item = text.split(";")[0].strip()
    parts = first_item.split("/", 1)
    num: Optional[int] = None
    tot: Optional[int] = None
    m_num = re.search(r"(\d+)", parts[0])
    if m_num:
        n = int(m_num.group(1))
        if n > 0:
            num = n
    if len(parts) > 1:
        m_tot = re.search(r"(\d+)", parts[1])
        if m_tot:
            t = int(m_tot.group(1))
            if t > 0:
                tot = t
    return num, tot


def _parse_index_number(val: Any) -> Optional[int]:
    num, _ = _parse_index_pair(val)
    return num


class _TagReader:
    """Normalizes lookups across ID3, Vorbis/Opus, MP4, APEv2, ASF/WMA, and RIFF."""

    def __init__(self, audio: Any):
        self.audio = audio
        self.tags = getattr(audio, "tags", None)
        self.exact: dict[str, Any] = {}
        self.lower: dict[str, Any] = {}
        self.txxx: dict[str, Any] = {}
        self.mp4_freeform: dict[str, Any] = {}
        self.rva2: dict[str, Any] = {}
        self.comments: list[str] = []
        self.has_apic_or_pic = False

        if not self.tags:
            return

        try:
            keys = list(self.tags.keys())
        except Exception:
            keys = []

        for key in keys:
            key_str = str(key)
            key_low = key_str.lower()
            try:
                val = self.tags[key]
            except Exception:
                continue

            self.exact[key_str] = val
            if key_low not in self.lower:
                self.lower[key_low] = val

            if key_low.startswith("txxx:"):
                desc = key_low[5:].strip()
                if desc and desc not in self.txxx:
                    self.txxx[desc] = val
            elif key_low.startswith("----:"):
                # e.g. ----:com.apple.iTunes:LANGUAGE
                atom_desc = key_low.rsplit(":", 1)[-1].strip()
                if atom_desc and atom_desc not in self.mp4_freeform:
                    self.mp4_freeform[atom_desc] = val
            elif key_low.startswith("rva2:"):
                rva_desc = key_low[5:].strip()
                if rva_desc and rva_desc not in self.rva2:
                    self.rva2[rva_desc] = val
            elif key_low == "comm" or key_low.startswith("comm:"):
                # ID3 COMM frames have keys like 'COMM::eng' or 'COMM:desc:eng'
                parts = key_str.split(":", 2)
                desc = parts[1].strip().lower() if len(parts) > 1 else ""
                if desc not in ITUNES_INTERNAL_COMMENTS:
                    txt = _value_to_str(val)
                    if txt and txt not in self.comments:
                        self.comments.append(txt)
            elif key_low.startswith(("apic", "covr", "wm/picture", "metadata_block_picture")):
                if val:
                    self.has_apic_or_pic = True
            elif key_low.startswith("cover art"):
                if val:
                    self.has_apic_or_pic = True

    def get_str(
        self,
        exact_keys: tuple[str, ...] = (),
        lower_keys: tuple[str, ...] = (),
        custom_keys: tuple[str, ...] = (),
    ) -> str:
        for k in exact_keys:
            if k in self.exact:
                text = _value_to_str(self.exact[k])
                if text:
                    return text
        for k in lower_keys:
            if k in self.lower:
                text = _value_to_str(self.lower[k])
                if text:
                    return text
        for k in custom_keys:
            if k in self.txxx:
                text = _value_to_str(self.txxx[k])
                if text:
                    return text
            if k in self.mp4_freeform:
                text = _value_to_str(self.mp4_freeform[k])
                if text:
                    return text
        return ""

    def get_num_pair(
        self,
        exact_keys: tuple[str, ...] = (),
        lower_keys: tuple[str, ...] = (),
        custom_keys: tuple[str, ...] = (),
    ) -> tuple[Optional[int], Optional[int]]:
        for k in exact_keys:
            if k in self.exact:
                num, tot = _parse_index_pair(self.exact[k])
                if num is not None:
                    return num, tot
        for k in lower_keys:
            if k in self.lower:
                num, tot = _parse_index_pair(self.lower[k])
                if num is not None:
                    return num, tot
        for k in custom_keys:
            if k in self.txxx:
                num, tot = _parse_index_pair(self.txxx[k])
                if num is not None:
                    return num, tot
            if k in self.mp4_freeform:
                num, tot = _parse_index_pair(self.mp4_freeform[k])
                if num is not None:
                    return num, tot
        return None, None

    def get_num(
        self,
        exact_keys: tuple[str, ...] = (),
        lower_keys: tuple[str, ...] = (),
        custom_keys: tuple[str, ...] = (),
    ) -> Optional[int]:
        for k in exact_keys:
            if k in self.exact:
                num = _parse_index_number(self.exact[k])
                if num is not None:
                    return num
        for k in lower_keys:
            if k in self.lower:
                num = _parse_index_number(self.lower[k])
                if num is not None:
                    return num
        for k in custom_keys:
            if k in self.txxx:
                num = _parse_index_number(self.txxx[k])
                if num is not None:
                    return num
            if k in self.mp4_freeform:
                num = _parse_index_number(self.mp4_freeform[k])
                if num is not None:
                    return num
        return None

    def get_comment(self) -> str:
        if self.comments:
            return "; ".join(self.comments)
        return self.get_str(
            exact_keys=("\xa9cmt", "Description", "WM/Comments", "ICMT"),
            lower_keys=("comment", "comments", "description"),
            custom_keys=("comment",),
        )

    def has_cover(self) -> bool:
        if self.has_apic_or_pic:
            return True
        pics = getattr(self.audio, "pictures", None)
        return bool(pics)

    def get_replaygain(self, ext: str = "") -> tuple[str, str, str, str]:
        """Extract (track_gain, track_peak, album_gain, album_peak) across formats."""
        t_gain = self.get_str(
            lower_keys=("replaygain_track_gain",),
            custom_keys=("replaygain_track_gain",),
        )
        t_peak = self.get_str(
            lower_keys=("replaygain_track_peak",),
            custom_keys=("replaygain_track_peak",),
        )
        a_gain = self.get_str(
            lower_keys=("replaygain_album_gain",),
            custom_keys=("replaygain_album_gain",),
        )
        a_peak = self.get_str(
            lower_keys=("replaygain_album_peak",),
            custom_keys=("replaygain_album_peak",),
        )

        # ID3 RVA2 fallback (e.g. RVA2:track / RVA2:album)
        if self.rva2:
            if not t_gain or not t_peak:
                rva_t = self.rva2.get("track") or self.rva2.get("track gain")
                if rva_t is not None:
                    if not t_gain and getattr(rva_t, "gain", None) is not None:
                        try:
                            t_gain = f"{float(rva_t.gain):+.2f} dB"
                        except (TypeError, ValueError):
                            pass
                    if not t_peak and getattr(rva_t, "peak", None) is not None:
                        try:
                            peak_val = float(rva_t.peak)
                            if peak_val > 0:
                                t_peak = f"{peak_val:.6f}"
                        except (TypeError, ValueError):
                            pass
            if not a_gain or not a_peak:
                rva_a = self.rva2.get("album") or self.rva2.get("album gain")
                if rva_a is not None:
                    if not a_gain and getattr(rva_a, "gain", None) is not None:
                        try:
                            a_gain = f"{float(rva_a.gain):+.2f} dB"
                        except (TypeError, ValueError):
                            pass
                    if not a_peak and getattr(rva_a, "peak", None) is not None:
                        try:
                            peak_val = float(rva_a.peak)
                            if peak_val > 0:
                                a_peak = f"{peak_val:.6f}"
                        except (TypeError, ValueError):
                            pass

        # Opus RFC 7845 fallback: R128_TRACK_GAIN / R128_ALBUM_GAIN (Q7.8 integer at -23 LUFS -> +5 dB for -18 LUFS)
        if ext in {".opus", ".oga"}:
            if not t_gain:
                raw_r128_t = self.get_str(lower_keys=("r128_track_gain",))
                if raw_r128_t:
                    try:
                        t_gain = f"{(int(raw_r128_t) / 256.0) + 5.0:+.2f} dB"
                    except ValueError:
                        pass
            if not a_gain:
                raw_r128_a = self.get_str(lower_keys=("r128_album_gain",))
                if raw_r128_a:
                    try:
                        a_gain = f"{(int(raw_r128_a) / 256.0) + 5.0:+.2f} dB"
                    except ValueError:
                        pass

        return t_gain, t_peak, a_gain, a_peak


def _detect_format_and_quality(
    ext: str,
    info: Any,
    sample_rate: int,
    bit_depth: int,
) -> tuple[str, bool, bool]:
    fmt = ext.lstrip(".").upper()
    if fmt == "AIF":
        fmt = "AIFF"

    codec = str(getattr(info, "codec", "") or "").lower()
    info_type = type(info).__name__.lower() if info is not None else ""

    if ext in {".m4a", ".m4b"}:
        if codec.startswith("alac"):
            fmt = "ALAC"
            is_lossless = True
        else:
            is_lossless = False
    elif ext == ".oga":
        if "flac" in info_type or "flac" in codec:
            fmt = "FLAC"
            is_lossless = True
        elif "opus" in info_type or "opus" in codec:
            fmt = "OPUS"
            is_lossless = False
        else:
            fmt = "OGG"
            is_lossless = False
    elif ext == ".wma":
        codec_desc = str(getattr(info, "codec_description", "") or "").lower()
        is_lossless = "lossless" in codec_desc or "lossless" in codec
    else:
        is_lossless = ext in LOSSLESS_EXTENSIONS

    is_dsd = ext in DSD_EXTENSIONS
    is_hires = is_dsd or (is_lossless and (bit_depth > 16 or sample_rate > 48000))
    return fmt, is_lossless, is_hires


def read_track_metadata(filepath: Path, library_root: Path) -> Track:
    """Strictly read-only metadata extraction. Never modifies or saves files."""
    rel_path = filepath.relative_to(library_root).as_posix()
    ext = filepath.suffix.lower()
    try:
        st = filepath.stat()
        size = st.st_size
        date_modified = float(st.st_mtime or 0.0)
        birth = getattr(st, "st_birthtime", None)
        date_added = float(
            birth if (birth is not None and birth > 0) else (st.st_ctime or 0.0)
        )
    except OSError:
        size = 0
        date_added = 0.0
        date_modified = 0.0

    title = ""
    artist = ""
    album_artist = ""
    album = ""
    composer = ""
    genre = ""
    language = ""
    comment = ""
    raw_date = ""
    track_num: Optional[int] = None
    track_total: Optional[int] = None
    disc_num: Optional[int] = None
    disc_total: Optional[int] = None
    rg_track_gain = ""
    rg_track_peak = ""
    rg_album_gain = ""
    rg_album_peak = ""
    duration = 0
    bitrate = 0
    sample_rate = 0
    bit_depth = 1 if ext in DSD_EXTENSIONS else 0
    has_cover = False
    info = None

    try:
        # mutagen.File opens files strictly in read-only binary mode ('rb').
        audio = mutagen.File(str(filepath), easy=False)
        if audio is not None:
            info = getattr(audio, "info", None)
            if info is not None:
                length = getattr(info, "length", 0) or 0
                if length > 0:
                    duration = int(round(length))

                raw_br = getattr(info, "bitrate", 0) or 0
                if raw_br >= 1000:
                    bitrate = int(round(raw_br / 1000))
                elif raw_br > 0:
                    bitrate = int(raw_br)

                sr = getattr(info, "sample_rate", 0) or 0
                if sr > 0:
                    sample_rate = int(sr)

                bps = getattr(info, "bits_per_sample", 0) or 0
                if bps > 0:
                    bit_depth = int(bps)

                if bitrate == 0 and duration > 0 and size > 0:
                    channels = getattr(info, "channels", 0) or 0
                    if ext in {".wav", ".aiff", ".aif"} and sample_rate > 0 and bit_depth > 0 and channels > 0:
                        bitrate = (sample_rate * bit_depth * channels) // 1000
                    else:
                        bitrate = int(round((size * 8) / (duration * 1000)))

            reader = _TagReader(audio)
            title = reader.get_str(
                exact_keys=("TIT2", "\xa9nam", "Title", "INAM"),
                lower_keys=("title",),
            )
            artist = reader.get_str(
                exact_keys=("TPE1", "\xa9ART", "Author", "IART"),
                lower_keys=("artist", "performer"),
            )
            album_artist = reader.get_str(
                exact_keys=("TPE2", "aART", "WM/AlbumArtist"),
                lower_keys=("albumartist", "album artist"),
                custom_keys=("albumartist", "album artist"),
            )
            if not artist and album_artist:
                artist = album_artist

            album = reader.get_str(
                exact_keys=("TALB", "\xa9alb", "WM/AlbumTitle", "IPRD"),
                lower_keys=("album",),
            )
            composer = reader.get_str(
                exact_keys=("TCOM", "\xa9wrt", "WM/Composer", "IMUS"),
                lower_keys=("composer", "writer"),
                custom_keys=("composer",),
            )
            genre = reader.get_str(
                exact_keys=("TCON", "\xa9gen", "WM/Genre", "IGNR"),
                lower_keys=("genre",),
                custom_keys=("genre",),
            )
            language = reader.get_str(
                exact_keys=("TLAN", "elng", "\xa9lan", "WM/Language", "Language", "ILNG"),
                lower_keys=("language", "lang", "languages"),
                custom_keys=("language", "lang", "languages"),
            )
            comment = reader.get_comment()
            date_candidates = [
                reader.get_str(exact_keys=(k,))
                for k in (
                    "TDOR",
                    "TORY",
                    "TDRC",
                    "TYER",
                    "\xa9day",
                    "WM/OriginalReleaseYear",
                    "WM/Year",
                    "ICRD",
                )
            ] + [
                reader.get_str(lower_keys=(k,), custom_keys=(k,))
                for k in ("originaldate", "originalyear", "date", "year")
            ]
            for cand in date_candidates:
                if cand and _parse_year(cand) is not None:
                    raw_date = cand.strip()
                    break
            if raw_date and len(raw_date) <= 4:
                primary_year = _parse_year(raw_date)
                if primary_year is not None:
                    for cand in date_candidates:
                        c_clean = cand.strip() if cand else ""
                        if len(c_clean) > len(raw_date) and _parse_year(c_clean) == primary_year:
                            raw_date = c_clean
                            break
            if not raw_date:
                for cand in date_candidates:
                    if cand and cand.strip("0 -/."):
                        raw_date = cand.strip()
                        break
            track_num, track_total = reader.get_num_pair(
                exact_keys=("TRCK", "trkn", "WM/TrackNumber", "ITRK", "IPRT"),
                lower_keys=("tracknumber", "track"),
                custom_keys=("tracknumber", "track"),
            )
            if track_total is None:
                track_total = reader.get_num(
                    lower_keys=("tracktotal", "totaltracks"),
                    custom_keys=("tracktotal", "totaltracks"),
                )
            disc_num, disc_total = reader.get_num_pair(
                exact_keys=("TPOS", "disk", "WM/PartOfSet"),
                lower_keys=("discnumber", "disc"),
                custom_keys=("discnumber", "disc"),
            )
            if disc_total is None:
                disc_total = reader.get_num(
                    lower_keys=("disctotal", "totaldiscs"),
                    custom_keys=("disctotal", "totaldiscs"),
                )
            has_cover = reader.has_cover()
            rg_track_gain, rg_track_peak, rg_album_gain, rg_album_peak = (
                reader.get_replaygain(ext)
            )
    except Exception:
        # Unreadable or untagged file: keep filename fallback without interrupting scan
        pass

    fmt, is_lossless, is_hires = _detect_format_and_quality(
        ext, info, sample_rate, bit_depth
    )

    if not title:
        title = filepath.stem

    return Track(
        abs_path=str(filepath),
        rel_path=rel_path,
        title=title,
        artist=artist,
        album_artist=album_artist,
        album=album,
        composer=composer,
        genre=genre,
        language=language,
        comment=comment,
        year=_parse_year(raw_date),
        raw_date=raw_date,
        track_num=track_num,
        disc_num=disc_num,
        fmt=fmt,
        is_lossless=is_lossless,
        is_hires=is_hires,
        bitrate=bitrate,
        sample_rate=sample_rate,
        bit_depth=bit_depth,
        duration=duration,
        size=size,
        has_cover=has_cover,
        rg_track_gain=rg_track_gain,
        rg_track_peak=rg_track_peak,
        rg_album_gain=rg_album_gain,
        rg_album_peak=rg_album_peak,
        track_total=track_total,
        disc_total=disc_total,
        date_added=date_added,
        date_modified=date_modified,
    )


class ScanWorker(QThread):
    progress = pyqtSignal(int, int, str)  # current, total, filename
    finished_scan = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, library_root: str):
        super().__init__()
        self.library_root = Path(library_root).resolve()
        self._app_dir = Path(__file__).resolve().parent.parent
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def _collect_audio_files(self) -> list[Path]:
        audio_files: list[Path] = []
        for root, dirs, files in os.walk(self.library_root):
            if self._cancelled:
                break
            root_path = Path(root)
            # Skip hidden directories, unreadable/circular symlinks, and Riffle's own directory
            kept_dirs: list[str] = []
            for d in dirs:
                if d.startswith("."):
                    continue
                try:
                    if (root_path / d).resolve() == self._app_dir:
                        continue
                except OSError:
                    continue
                kept_dirs.append(d)
            dirs[:] = sorted(kept_dirs)
            for filename in sorted(files):
                if filename.startswith("."):
                    continue
                ext = os.path.splitext(filename)[1].lower()
                if ext in SUPPORTED_EXTENSIONS:
                    cand = root_path / filename
                    if cand.is_file():
                        audio_files.append(cand)
        return audio_files

    def run(self):
        tracks: list[Track] = []
        self.was_cancelled = False
        try:
            audio_files = self._collect_audio_files()
            total = len(audio_files)
            if self._cancelled:
                self.was_cancelled = True
                self.finished_scan.emit([])
                return

            step = max(1, min(25, total // 100)) if total else 1
            for idx, filepath in enumerate(audio_files, start=1):
                if self._cancelled:
                    self.was_cancelled = True
                    break
                tracks.append(read_track_metadata(filepath, self.library_root))
                if idx == 1 or idx == total or idx % step == 0:
                    self.progress.emit(idx, total, filepath.name)

            self.finished_scan.emit(tracks)
        except Exception as exc:
            self.error.emit(str(exc))


def collect_audio_files_from_paths(
    paths: list[Path],
    library_root: Optional[Path] = None,
    cancel_check=None,
) -> list[tuple[Path, Path]]:
    """Collects (filepath, base_root) pairs from dropped audio files and folders."""
    lib_resolved: Optional[Path] = None
    if library_root is not None:
        try:
            if library_root.is_dir():
                lib_resolved = library_root.resolve()
        except OSError:
            lib_resolved = None

    app_dir = Path(__file__).resolve().parent.parent
    seen: set[str] = set()
    collected: list[tuple[Path, Path]] = []

    def _pick_root(fp: Path, fallback_root: Path) -> Path:
        if lib_resolved is not None:
            try:
                fp.relative_to(lib_resolved)
                return lib_resolved
            except ValueError:
                pass
        try:
            fp.relative_to(fallback_root)
            return fallback_root
        except ValueError:
            return fp.parent

    for raw_p in paths:
        if cancel_check and cancel_check():
            break
        try:
            p = raw_p.expanduser().resolve()
        except OSError:
            continue

        if p.is_file():
            if p.suffix.lower() in SUPPORTED_EXTENSIONS:
                key = str(p)
                if key not in seen:
                    seen.add(key)
                    collected.append((p, _pick_root(p, p.parent)))
        elif p.is_dir():
            folder_base = p.parent if p.parent != p else p
            for root, dirs, files in os.walk(p):
                if cancel_check and cancel_check():
                    break
                root_path = Path(root)
                kept_dirs: list[str] = []
                for d in dirs:
                    if d.startswith("."):
                        continue
                    try:
                        if (root_path / d).resolve() == app_dir:
                            continue
                    except OSError:
                        continue
                    kept_dirs.append(d)
                dirs[:] = sorted(kept_dirs)
                for filename in sorted(files):
                    if filename.startswith("."):
                        continue
                    ext = os.path.splitext(filename)[1].lower()
                    if ext in SUPPORTED_EXTENSIONS:
                        try:
                            fp = (root_path / filename).resolve()
                        except OSError:
                            continue
                        if not fp.is_file():
                            continue
                        key = str(fp)
                        if key not in seen:
                            seen.add(key)
                            collected.append((fp, _pick_root(fp, folder_base)))

    return collected


class DropScanWorker(QThread):
    """Background worker that reads metadata for dropped audio files and folders."""

    progress = pyqtSignal(int, int, str)  # current, total, filename
    finished_scan = pyqtSignal(list)      # list[Track]
    error = pyqtSignal(str)

    def __init__(self, paths: list[Path], library_root: Optional[Path] = None):
        super().__init__()
        self.paths = list(paths)
        self.library_root = library_root
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        tracks: list[Track] = []
        self.was_cancelled = False
        try:
            items = collect_audio_files_from_paths(
                self.paths,
                library_root=self.library_root,
                cancel_check=lambda: self._cancelled,
            )
            total = len(items)
            if self._cancelled:
                self.was_cancelled = True
                self.finished_scan.emit([])
                return

            step = max(1, min(25, total // 100)) if total else 1
            for idx, (filepath, base_root) in enumerate(items, start=1):
                if self._cancelled:
                    self.was_cancelled = True
                    break
                tracks.append(read_track_metadata(filepath, base_root))
                if idx == 1 or idx == total or idx % step == 0:
                    self.progress.emit(idx, total, filepath.name)

            self.finished_scan.emit(tracks)
        except Exception as exc:
            self.error.emit(str(exc))
