import base64
import dataclasses
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import mutagen
from mutagen._vorbis import VCommentDict
from mutagen.apev2 import APEBinaryValue, APEv2
from mutagen.asf import ASF
from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    TALB,
    TCOM,
    TCON,
    TDRC,
    TIT2,
    TLAN,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TXXX,
)
from mutagen.mp4 import AtomDataType, MP4, MP4Cover, MP4FreeForm, MP4Tags
from PyQt6.QtCore import QBuffer, QIODevice, QThread, pyqtSignal
from PyQt6.QtGui import QImage

from riffle.file_ops import check_disk_space, is_inside_folder
from riffle.scanner import ITUNES_INTERNAL_COMMENTS, Track, read_track_metadata

EDITABLE_TAG_FIELDS = {
    "title",
    "artist",
    "album_artist",
    "album",
    "composer",
    "genre",
    "language",
    "comment",
    "date",
    "track_num",
    "disc_num",
}


@dataclass(frozen=True)
class ArtworkPayload:
    data: bytes
    mime: str  # "image/jpeg" or "image/png"
    width: int
    height: int
    depth: int = 24

    @property
    def format_label(self) -> str:
        if "png" in self.mime.lower():
            return "PNG"
        if "jpeg" in self.mime.lower() or "jpg" in self.mime.lower():
            return "JPEG"
        if "webp" in self.mime.lower():
            return "WEBP"
        return self.mime.split("/")[-1].upper() or "IMAGE"


def _detect_mime_from_bytes(raw: bytes, fallback: str = "image/jpeg") -> str:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith(b"BM"):
        return "image/bmp"
    return fallback or "image/jpeg"


def prepare_artwork_payload_from_bytes(
    raw: bytes, source_name: str = "clipboard"
) -> ArtworkPayload:
    """Validates image bytes and normalizes to JPEG or PNG bytes for embedding."""
    img = QImage.fromData(raw)
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        raise ValueError(f"Unsupported or unreadable image: {source_name}")

    mime = _detect_mime_from_bytes(raw, fallback="")
    depth = 32 if img.hasAlphaChannel() else 24

    if mime in {"image/jpeg", "image/png"}:
        out_bytes = raw
        out_mime = mime
    else:
        # Convert WebP / BMP / TIFF cleanly to PNG for universal FLAC/ID3/MP4 support
        qbuf = QBuffer()
        qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not img.save(qbuf, "PNG"):
            raise ValueError(f"Could not encode image as PNG: {source_name}")
        out_bytes = bytes(qbuf.data())
        out_mime = "image/png"

    return ArtworkPayload(
        data=out_bytes,
        mime=out_mime,
        width=img.width(),
        height=img.height(),
        depth=depth,
    )


def prepare_artwork_payload_from_image(img: QImage) -> ArtworkPayload:
    """Encodes an in-memory QImage (e.g. from clipboard) to PNG or JPEG bytes."""
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        raise ValueError("Clipboard does not contain a valid image.")

    has_alpha = img.hasAlphaChannel()
    depth = 32 if has_alpha else 24

    qbuf = QBuffer()
    qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(qbuf, "PNG"):
        raise ValueError("Could not encode clipboard image as PNG.")
    out_bytes = bytes(qbuf.data())
    out_mime = "image/png"

    # For large opaque images (e.g. high-res screenshots), fall back to high-quality JPEG
    if not has_alpha and len(out_bytes) > 1500 * 1024:
        jbuf = QBuffer()
        jbuf.open(QIODevice.OpenModeFlag.WriteOnly)
        if img.save(jbuf, "JPEG", 92):
            out_bytes = bytes(jbuf.data())
            out_mime = "image/jpeg"

    return ArtworkPayload(
        data=out_bytes,
        mime=out_mime,
        width=img.width(),
        height=img.height(),
        depth=depth,
    )


def prepare_artwork_payload(image_path: str | Path) -> ArtworkPayload:
    """Loads an image file and normalizes to lossless JPEG or PNG bytes for embedding."""
    p = Path(image_path).expanduser()
    raw = p.read_bytes()
    return prepare_artwork_payload_from_bytes(raw, source_name=p.name)


def extract_track_artwork(filepath: str | Path) -> Optional[ArtworkPayload]:
    """Reads embedded front-cover artwork on demand without modifying the file."""
    try:
        audio = mutagen.File(str(filepath), easy=False)
    except Exception:
        return None
    if audio is None:
        return None

    raw_data: Optional[bytes] = None
    raw_mime = "image/jpeg"

    # 1. Native FLAC Picture blocks
    pics = getattr(audio, "pictures", None)
    if pics:
        front = [p for p in pics if getattr(p, "type", 0) == 3 and getattr(p, "data", None)]
        chosen = front[0] if front else pics[0]
        if getattr(chosen, "data", None):
            raw_data = bytes(chosen.data)
            raw_mime = getattr(chosen, "mime", "") or "image/jpeg"

    tags = getattr(audio, "tags", None)

    # 2. ID3 APIC frames (MP3, DSF, DFF, WAV, AIFF)
    if raw_data is None and tags is not None:
        if isinstance(tags, ID3) or hasattr(tags, "getall"):
            try:
                apics = [f for f in tags.getall("APIC") if getattr(f, "data", None)]
                if apics:
                    front = [f for f in apics if getattr(f, "type", 0) == 3]
                    chosen = front[0] if front else apics[0]
                    raw_data = bytes(chosen.data)
                    raw_mime = getattr(chosen, "mime", "") or "image/jpeg"
            except Exception:
                pass

    # 3. MP4 'covr' atom (M4A, ALAC, M4B)
    if raw_data is None and tags is not None and "covr" in tags:
        try:
            covrs = tags["covr"]
            if covrs:
                raw_data = bytes(covrs[0])
        except Exception:
            pass

    # 4. Vorbis METADATA_BLOCK_PICTURE & APEv2 Cover Art (Front)
    if raw_data is None and tags is not None:
        try:
            for k in list(tags.keys()):
                kl = str(k).lower()
                if kl == "metadata_block_picture":
                    val = tags[k]
                    b64_str = val[0] if isinstance(val, (list, tuple)) and val else val
                    if b64_str:
                        pic = Picture(base64.b64decode(str(b64_str)))
                        if pic.data:
                            raw_data = bytes(pic.data)
                            raw_mime = pic.mime or "image/jpeg"
                            break
                elif kl.startswith("cover art"):
                    val = tags[k]
                    raw_val = getattr(val, "value", val)
                    if isinstance(raw_val, bytes) and raw_val:
                        nul = raw_val.find(b"\x00")
                        raw_data = raw_val[nul + 1 :] if nul != -1 else raw_val
                        break
        except Exception:
            pass

    if not raw_data:
        return None

    img = QImage.fromData(raw_data)
    if img.isNull() or img.width() <= 0:
        return None

    mime = _detect_mime_from_bytes(raw_data, fallback=raw_mime)
    depth = 32 if img.hasAlphaChannel() else 24
    return ArtworkPayload(
        data=raw_data,
        mime=mime,
        width=img.width(),
        height=img.height(),
        depth=depth,
    )


def _split_multi(text: str) -> list[str]:
    return [part.strip() for part in text.split(";") if part.strip()]


def _parse_num_and_total(raw: str, existing_total: int = 0) -> tuple[Optional[int], int]:
    cleaned = raw.strip()
    if not cleaned:
        return None, 0
    if "/" in cleaned:
        left, right = cleaned.split("/", 1)
        m1 = re.search(r"(\d+)", left)
        m2 = re.search(r"(\d+)", right)
        num = int(m1.group(1)) if m1 else None
        tot = int(m2.group(1)) if m2 else 0
        if num is None or num <= 0:
            return None, 0
        return num, max(0, tot)
    m = re.search(r"(\d+)", cleaned)
    if not m:
        raise ValueError(f"Expected a positive number (e.g. 3 or 3/12), got '{raw}'")
    num = int(m.group(1))
    if num <= 0:
        return None, 0
    tot = existing_total if existing_total >= num else 0
    return num, tot


def _existing_slash_total(raw_str: str) -> int:
    if "/" in raw_str:
        right = raw_str.split("/", 1)[1]
        m = re.search(r"(\d+)", right)
        if m:
            return int(m.group(1))
    return 0


def _apply_id3_changes(tags: ID3, changes: dict[str, str]):
    def _set_text_frame(frame_id: str, frame_cls: Any, values: list[str]):
        tags.delall(frame_id)
        if values:
            tags.add(frame_cls(encoding=3, text=values))

    def _del_txxx_matching(names: set[str]) -> bool:
        had_any = False
        keep = []
        for f in tags.getall("TXXX"):
            if getattr(f, "desc", "").strip().lower() in names:
                had_any = True
            else:
                keep.append(f)
        if had_any:
            tags.delall("TXXX")
            for f in keep:
                tags.add(f)
        return had_any

    if "title" in changes:
        v = changes["title"].strip()
        _set_text_frame("TIT2", TIT2, [v] if v else [])

    if "artist" in changes:
        _set_text_frame("TPE1", TPE1, _split_multi(changes["artist"]))

    if "album_artist" in changes:
        v = changes["album_artist"].strip()
        _del_txxx_matching({"albumartist", "album artist"})
        _set_text_frame("TPE2", TPE2, [v] if v else [])

    if "album" in changes:
        v = changes["album"].strip()
        _set_text_frame("TALB", TALB, [v] if v else [])

    if "composer" in changes:
        _del_txxx_matching({"composer"})
        _set_text_frame("TCOM", TCOM, _split_multi(changes["composer"]))

    if "genre" in changes:
        _del_txxx_matching({"genre"})
        _set_text_frame("TCON", TCON, _split_multi(changes["genre"]))

    if "language" in changes:
        vals = _split_multi(changes["language"])
        had_txxx_lang = _del_txxx_matching({"language", "lang", "languages"})
        _set_text_frame("TLAN", TLAN, vals)
        if had_txxx_lang and vals:
            tags.add(TXXX(encoding=3, desc="LANGUAGE", text=vals))

    if "comment" in changes:
        val = changes["comment"].strip()
        preserved = [
            f
            for f in tags.getall("COMM")
            if getattr(f, "desc", "").strip().lower() in ITUNES_INTERNAL_COMMENTS
        ]
        tags.delall("COMM")
        for f in preserved:
            tags.add(f)
        if val:
            tags.add(COMM(encoding=3, lang="eng", desc="", text=[val]))

    if "date" in changes:
        val = changes["date"].strip()
        for fid in ("TDRC", "TYER", "TDOR", "TORY"):
            tags.delall(fid)
        _del_txxx_matching({"originaldate", "originalyear", "date", "year"})
        if val:
            tags.add(TDRC(encoding=3, text=[val]))

    if "track_num" in changes:
        prev_tot = 0
        old_trck = tags.getall("TRCK")
        if old_trck and getattr(old_trck[0], "text", None):
            prev_tot = _existing_slash_total(str(old_trck[0].text[0]))
        num, tot = _parse_num_and_total(changes["track_num"], prev_tot)
        tags.delall("TRCK")
        if num is not None:
            txt = f"{num}/{tot}" if tot > 0 else str(num)
            tags.add(TRCK(encoding=3, text=[txt]))

    if "disc_num" in changes:
        prev_tot = 0
        old_tpos = tags.getall("TPOS")
        if old_tpos and getattr(old_tpos[0], "text", None):
            prev_tot = _existing_slash_total(str(old_tpos[0].text[0]))
        num, tot = _parse_num_and_total(changes["disc_num"], prev_tot)
        tags.delall("TPOS")
        if num is not None:
            txt = f"{num}/{tot}" if tot > 0 else str(num)
            tags.add(TPOS(encoding=3, text=[txt]))


def _apply_vorbis_or_ape_changes(tags: Any, changes: dict[str, str], is_ape: bool = False):
    def _clear_keys(names_lower: set[str]) -> list[str]:
        removed_vals: list[str] = []
        for existing_k in list(tags.keys()):
            if str(existing_k).lower() in names_lower:
                try:
                    v = tags[existing_k]
                    if v:
                        removed_vals.append(str(v[0] if isinstance(v, (list, tuple)) else v))
                except Exception:
                    pass
                del tags[existing_k]
        return removed_vals

    def _set_field(canonical: str, aliases_lower: set[str], values: list[str]):
        _clear_keys(aliases_lower | {canonical.lower()})
        if values:
            tags[canonical] = values

    if "title" in changes:
        v = changes["title"].strip()
        _set_field("Title" if is_ape else "TITLE", {"title"}, [v] if v else [])

    if "artist" in changes:
        _set_field(
            "Artist" if is_ape else "ARTIST",
            {"artist"},
            _split_multi(changes["artist"]),
        )

    if "album_artist" in changes:
        v = changes["album_artist"].strip()
        _set_field(
            "Album Artist" if is_ape else "ALBUMARTIST",
            {"albumartist", "album artist"},
            [v] if v else [],
        )

    if "album" in changes:
        v = changes["album"].strip()
        _set_field("Album" if is_ape else "ALBUM", {"album"}, [v] if v else [])

    if "composer" in changes:
        _set_field(
            "Composer" if is_ape else "COMPOSER",
            {"composer", "writer"},
            _split_multi(changes["composer"]),
        )

    if "genre" in changes:
        _set_field(
            "Genre" if is_ape else "GENRE",
            {"genre"},
            _split_multi(changes["genre"]),
        )

    if "language" in changes:
        _set_field(
            "Language" if is_ape else "LANGUAGE",
            {"language", "lang", "languages"},
            _split_multi(changes["language"]),
        )

    if "comment" in changes:
        v = changes["comment"].strip()
        _set_field(
            "Comment" if is_ape else "COMMENT",
            {"comment", "comments", "description"},
            [v] if v else [],
        )

    if "date" in changes:
        v = changes["date"].strip()
        _set_field(
            "Year" if is_ape else "DATE",
            {"date", "year", "originaldate", "originalyear"},
            [v] if v else [],
        )

    if "track_num" in changes:
        old_vals = _clear_keys({"tracknumber", "track"})
        prev_tot = _existing_slash_total(old_vals[0]) if old_vals else 0
        num, tot = _parse_num_and_total(changes["track_num"], prev_tot)
        if num is not None:
            txt = f"{num}/{tot}" if tot > 0 else str(num)
            tags["Track" if is_ape else "TRACKNUMBER"] = [txt]

    if "disc_num" in changes:
        old_vals = _clear_keys({"discnumber", "disc"})
        prev_tot = _existing_slash_total(old_vals[0]) if old_vals else 0
        num, tot = _parse_num_and_total(changes["disc_num"], prev_tot)
        if num is not None:
            txt = f"{num}/{tot}" if tot > 0 else str(num)
            tags["Disc" if is_ape else "DISCNUMBER"] = [txt]


def _apply_mp4_changes(tags: MP4Tags, changes: dict[str, str]):
    def _set_atom(key: str, vals: list[str]):
        if vals:
            tags[key] = vals
        else:
            tags.pop(key, None)

    if "title" in changes:
        v = changes["title"].strip()
        _set_atom("\xa9nam", [v] if v else [])

    if "artist" in changes:
        _set_atom("\xa9ART", _split_multi(changes["artist"]))

    if "album_artist" in changes:
        v = changes["album_artist"].strip()
        _set_atom("aART", [v] if v else [])

    if "album" in changes:
        v = changes["album"].strip()
        _set_atom("\xa9alb", [v] if v else [])

    if "composer" in changes:
        _set_atom("\xa9wrt", _split_multi(changes["composer"]))

    if "genre" in changes:
        _set_atom("\xa9gen", _split_multi(changes["genre"]))

    if "language" in changes:
        for k in list(tags.keys()):
            kl = str(k).lower()
            if kl in {"elng", "\xa9lan"} or (
                kl.startswith("----:") and kl.rsplit(":", 1)[-1] in {"language", "lang", "languages"}
            ):
                del tags[k]
        vals = _split_multi(changes["language"])
        if vals:
            tags["----:com.apple.iTunes:LANGUAGE"] = [
                MP4FreeForm(v.encode("utf-8"), AtomDataType.UTF8) for v in vals
            ]

    if "comment" in changes:
        v = changes["comment"].strip()
        _set_atom("\xa9cmt", [v] if v else [])

    if "date" in changes:
        v = changes["date"].strip()
        for k in list(tags.keys()):
            kl = str(k).lower()
            if kl.startswith("----:") and kl.rsplit(":", 1)[-1] in {
                "originaldate",
                "originalyear",
                "date",
                "year",
            }:
                del tags[k]
        _set_atom("\xa9day", [v] if v else [])

    if "track_num" in changes:
        prev_tot = 0
        if "trkn" in tags and tags["trkn"]:
            prev_tot = int(tags["trkn"][0][1] or 0)
        num, tot = _parse_num_and_total(changes["track_num"], prev_tot)
        if num is not None:
            tags["trkn"] = [(num, tot)]
        else:
            tags.pop("trkn", None)

    if "disc_num" in changes:
        prev_tot = 0
        if "disk" in tags and tags["disk"]:
            prev_tot = int(tags["disk"][0][1] or 0)
        num, tot = _parse_num_and_total(changes["disc_num"], prev_tot)
        if num is not None:
            tags["disk"] = [(num, tot)]
        else:
            tags.pop("disk", None)


def _apply_asf_changes(tags: Any, changes: dict[str, str]):
    def _set_asf(key: str, vals: list[str]):
        tags.pop(key, None)
        if vals:
            tags[key] = vals

    if "title" in changes:
        v = changes["title"].strip()
        _set_asf("Title", [v] if v else [])
    if "artist" in changes:
        _set_asf("Author", _split_multi(changes["artist"]))
    if "album_artist" in changes:
        v = changes["album_artist"].strip()
        _set_asf("WM/AlbumArtist", [v] if v else [])
    if "album" in changes:
        v = changes["album"].strip()
        _set_asf("WM/AlbumTitle", [v] if v else [])
    if "composer" in changes:
        _set_asf("WM/Composer", _split_multi(changes["composer"]))
    if "genre" in changes:
        _set_asf("WM/Genre", _split_multi(changes["genre"]))
    if "language" in changes:
        tags.pop("Language", None)
        _set_asf("WM/Language", _split_multi(changes["language"]))
    if "comment" in changes:
        v = changes["comment"].strip()
        tags.pop("WM/Comments", None)
        _set_asf("Description", [v] if v else [])
    if "date" in changes:
        v = changes["date"].strip()
        tags.pop("WM/OriginalReleaseYear", None)
        _set_asf("WM/Year", [v] if v else [])
    if "track_num" in changes:
        num, _ = _parse_num_and_total(changes["track_num"], 0)
        _set_asf("WM/TrackNumber", [str(num)] if num is not None else [])
    if "disc_num" in changes:
        num, _ = _parse_num_and_total(changes["disc_num"], 0)
        _set_asf("WM/PartOfSet", [str(num)] if num is not None else [])


def _apply_tag_changes_to_audio(audio: Any, changes: dict[str, str]):
    if getattr(audio, "tags", None) is None:
        audio.add_tags()
    tags = audio.tags

    if isinstance(tags, ID3):
        _apply_id3_changes(tags, changes)
    elif isinstance(audio, MP4) or isinstance(tags, MP4Tags):
        _apply_mp4_changes(tags, changes)
    elif isinstance(tags, VCommentDict):
        _apply_vorbis_or_ape_changes(tags, changes, is_ape=False)
    elif isinstance(tags, APEv2):
        _apply_vorbis_or_ape_changes(tags, changes, is_ape=True)
    elif isinstance(audio, ASF):
        _apply_asf_changes(tags, changes)
    else:
        raise ValueError(f"Tag editing is not supported for container type: {type(audio).__name__}")


def _make_flac_picture(payload: ArtworkPayload) -> Picture:
    pic = Picture()
    pic.type = 3  # Front Cover
    pic.mime = payload.mime
    pic.desc = "Front Cover"
    pic.width = payload.width
    pic.height = payload.height
    pic.depth = payload.depth
    pic.data = payload.data
    return pic


def _apply_artwork_to_audio(audio: Any, payload: Optional[ArtworkPayload]):
    if getattr(audio, "tags", None) is None and not isinstance(audio, FLAC):
        if payload is None:
            return
        audio.add_tags()

    tags = getattr(audio, "tags", None)

    if isinstance(audio, FLAC):
        audio.clear_pictures()
        if tags is not None:
            for k in list(tags.keys()):
                if str(k).lower() == "metadata_block_picture":
                    del tags[k]
        if payload is not None:
            audio.add_picture(_make_flac_picture(payload))
        return

    if isinstance(tags, ID3):
        tags.delall("APIC")
        if payload is not None:
            tags.add(
                APIC(
                    encoding=3,
                    mime=payload.mime,
                    type=3,
                    desc="Cover",
                    data=payload.data,
                )
            )
        return

    if isinstance(audio, MP4) or isinstance(tags, MP4Tags):
        tags.pop("covr", None)
        if payload is not None:
            fmt = (
                MP4Cover.FORMAT_PNG
                if payload.mime == "image/png"
                else MP4Cover.FORMAT_JPEG
            )
            tags["covr"] = [MP4Cover(payload.data, imageformat=fmt)]
        return

    if isinstance(tags, VCommentDict):
        for k in list(tags.keys()):
            if str(k).lower() in {"metadata_block_picture", "coverart", "coverartmime"}:
                del tags[k]
        if payload is not None:
            pic = _make_flac_picture(payload)
            b64 = base64.b64encode(pic.write()).decode("ascii")
            tags["METADATA_BLOCK_PICTURE"] = [b64]
        return

    if isinstance(tags, APEv2):
        for k in list(tags.keys()):
            if str(k).lower().startswith("cover art"):
                del tags[k]
        if payload is not None:
            ext = "png" if payload.mime == "image/png" else "jpg"
            raw_val = f"Cover.{ext}\x00".encode("utf-8") + payload.data
            tags["Cover Art (Front)"] = APEBinaryValue(raw_val)
        return

    raise ValueError(f"Cover artwork editing is not supported for format: {type(audio).__name__}")


def _atomic_mutate_track(
    track: Track,
    mutator: Callable[[Any], None],
    library_root: Optional[Path] = None,
) -> Track:
    """Safely updates a track via sibling temp copy -> mutagen save -> fsync -> verify -> os.replace."""
    src = Path(track.abs_path)
    if not src.is_file():
        raise FileNotFoundError(f"Audio file not found: {src}")
    if not os.access(src, os.W_OK) or not os.access(src.parent, os.W_OK):
        raise PermissionError(f"No write permission for: {src}")

    orig_stat = src.stat()
    enough_space, free_bytes = check_disk_space(src.parent, orig_stat.st_size + 4 * 1024 * 1024)
    if not enough_space:
        raise OSError(
            f"Not enough free disk space on drive ({free_bytes // (1024 * 1024)} MB free) "
            "for safe atomic tag save."
        )

    orig_audio = mutagen.File(str(src), easy=False)
    if orig_audio is None:
        raise ValueError(f"Could not parse audio container: {src.name}")
    orig_len = float(getattr(getattr(orig_audio, "info", None), "length", 0.0) or 0.0)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{src.stem[:40]}.",
        suffix=f".riffle_tmp{src.suffix}",
        dir=str(src.parent),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        shutil.copy2(src, tmp_path)
        audio = mutagen.File(str(tmp_path), easy=False)
        if audio is None:
            raise ValueError(f"Could not reopen temporary audio copy: {src.name}")

        mutator(audio)
        audio.save()

        with open(tmp_path, "rb") as fh:
            os.fsync(fh.fileno())
        os.chmod(tmp_path, orig_stat.st_mode)

        # Post-write integrity verification before touching original path
        if not tmp_path.is_file() or tmp_path.stat().st_size <= 0:
            raise RuntimeError("Temporary file empty after tag write — aborted.")
        verify_audio = mutagen.File(str(tmp_path), easy=False)
        if verify_audio is None:
            raise RuntimeError("Post-write audio parse verification failed — aborted.")
        new_len = float(getattr(getattr(verify_audio, "info", None), "length", 0.0) or 0.0)
        if orig_len > 0 and abs(new_len - orig_len) > 1.5:
            raise RuntimeError("Post-write audio stream duration mismatch — aborted.")

        os.replace(str(tmp_path), str(src))
    except BaseException:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise

    if library_root is not None and library_root.exists() and is_inside_folder(src, library_root):
        return read_track_metadata(src.resolve(), library_root.resolve())
    refreshed = read_track_metadata(src.resolve(), src.resolve().parent)
    return dataclasses.replace(refreshed, abs_path=track.abs_path, rel_path=track.rel_path)


def atomic_update_track_tags(
    track: Track,
    changes: dict[str, str],
    library_root: Optional[Path] = None,
) -> Track:
    unknown = set(changes.keys()) - EDITABLE_TAG_FIELDS
    if unknown:
        raise ValueError(f"Unknown tag fields: {unknown}")
    return _atomic_mutate_track(
        track,
        lambda audio: _apply_tag_changes_to_audio(audio, changes),
        library_root=library_root,
    )


def atomic_set_track_artwork(
    track: Track,
    payload: Optional[ArtworkPayload],
    library_root: Optional[Path] = None,
) -> Track:
    return _atomic_mutate_track(
        track,
        lambda audio: _apply_artwork_to_audio(audio, payload),
        library_root=library_root,
    )


class MetadataWriteWorker(QThread):
    """Runs batch or large-file atomic tag/artwork updates off the GUI thread."""

    progress = pyqtSignal(int, int, str)  # current, total, filename
    # updated_tracks: list[tuple[str, Track]], errors: list[str]
    finished_write = pyqtSignal(list, list)

    def __init__(
        self,
        tracks: list[Track],
        library_root: Optional[Path],
        tag_changes: Optional[dict[str, str]] = None,
        artwork_mode: Optional[str] = None,  # "set" or "remove" or None
        artwork_payload: Optional[ArtworkPayload] = None,
    ):
        super().__init__()
        self.tracks = tracks
        self.library_root = library_root
        self.tag_changes = tag_changes
        self.artwork_mode = artwork_mode
        self.artwork_payload = artwork_payload
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        updated: list[tuple[str, Track]] = []
        errors: list[str] = []
        total = len(self.tracks)

        for idx, track in enumerate(self.tracks, start=1):
            if self._cancelled:
                break
            fname = Path(track.abs_path).name
            self.progress.emit(idx, total, fname)
            try:
                cur_track = track
                if self.tag_changes:
                    cur_track = atomic_update_track_tags(
                        cur_track, self.tag_changes, self.library_root
                    )
                if self.artwork_mode == "set":
                    cur_track = atomic_set_track_artwork(
                        cur_track, self.artwork_payload, self.library_root
                    )
                elif self.artwork_mode == "remove":
                    cur_track = atomic_set_track_artwork(
                        cur_track, None, self.library_root
                    )
                updated.append((track.abs_path, cur_track))
            except Exception as exc:
                errors.append(f"{fname}: {exc}")

        self.finished_write.emit(updated, errors)
