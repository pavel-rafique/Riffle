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
from mutagen.apev2 import APEBinaryValue, APETextValue, APEv2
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
    USLT,
    Frames as ID3Frames,
    TextFrame as ID3TextFrame,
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
    "rg_track_gain",
    "rg_track_peak",
    "rg_album_gain",
    "rg_album_peak",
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
                elif kl == "wm/picture":
                    val = tags[k]
                    items = val if isinstance(val, (list, tuple)) else [val]
                    for item in items:
                        blob = getattr(item, "value", item)
                        if not isinstance(blob, (bytes, bytearray)) or len(blob) < 9:
                            continue
                        pic_len = int.from_bytes(blob[1:5], "little")
                        pos = 5
                        # Skip two UTF-16LE null-terminated strings (MIME type & description)
                        for _ in range(2):
                            while pos + 1 < len(blob):
                                if blob[pos] == 0 and blob[pos + 1] == 0:
                                    pos += 2
                                    break
                                pos += 2
                        if pos < len(blob):
                            end = pos + pic_len if pic_len > 0 else len(blob)
                            raw_data = bytes(blob[pos:end])
                            break
                    if raw_data:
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
    return num, 0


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
        if val:
            # Validate ID3 TDRC timestamp before deleting existing date frames
            if not re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?(?:[ T]\d{2}:\d{2}(?::\d{2})?)?)?", val):
                m_iso = re.search(r"\b(\d{4}-\d{2}-\d{2}|\d{4}-\d{2})\b", val)
                m_yr = re.search(r"\b((?:1[89]|20)\d{2})\b", val)
                if m_iso:
                    val = m_iso.group(1)
                elif m_yr:
                    val = m_yr.group(1)
                else:
                    raise ValueError(
                        f"Invalid ID3 date '{val}'. Use YYYY, YYYY-MM, or YYYY-MM-DD."
                    )
            probe = TDRC(encoding=3, text=[val])
            if not probe.text or not str(probe.text[0]).strip():
                raise ValueError(
                    f"Invalid ID3 date '{val}'. Use YYYY, YYYY-MM, or YYYY-MM-DD."
                )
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

    rg_id3_map = {
        "rg_track_gain": ("REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK", "rg_track_peak", "peak", ("track", "track gain")),
        "rg_track_peak": ("REPLAYGAIN_TRACK_PEAK", "REPLAYGAIN_TRACK_GAIN", "rg_track_gain", "gain", ("track", "track gain")),
        "rg_album_gain": ("REPLAYGAIN_ALBUM_GAIN", "REPLAYGAIN_ALBUM_PEAK", "rg_album_peak", "peak", ("album", "album gain")),
        "rg_album_peak": ("REPLAYGAIN_ALBUM_PEAK", "REPLAYGAIN_ALBUM_GAIN", "rg_album_gain", "gain", ("album", "album gain")),
    }
    for field_key, (txxx_desc, sibling_desc, sibling_field, sibling_attr, rva_descs) in rg_id3_map.items():
        if field_key in changes:
            val = changes[field_key].strip()
            preserved_sibling: Optional[str] = None
            for k in list(tags.keys()):
                kl = str(k).lower()
                if kl == f"txxx:{txxx_desc.lower()}":
                    del tags[k]
                elif kl.startswith("rva2:") and kl[5:].strip() in rva_descs:
                    if sibling_desc and sibling_field not in changes and preserved_sibling is None:
                        rva_frame = tags[k]
                        sv = getattr(rva_frame, sibling_attr, None)
                        if isinstance(sv, (int, float)):
                            if sibling_attr == "peak" and sv > 0:
                                preserved_sibling = f"{float(sv):.6f}"
                            elif sibling_attr == "gain":
                                preserved_sibling = f"{float(sv):+.2f} dB"
                    del tags[k]
            if preserved_sibling is not None and sibling_desc:
                has_sibling_txxx = any(
                    str(k).lower() == f"txxx:{sibling_desc.lower()}" for k in tags.keys()
                )
                if not has_sibling_txxx:
                    tags.add(TXXX(encoding=3, desc=sibling_desc, text=[preserved_sibling]))
            if val:
                tags.add(TXXX(encoding=3, desc=txxx_desc, text=[val]))


def _apply_vorbis_or_ape_changes(
    tags: Any, changes: dict[str, str], is_ape: bool = False, is_opus: bool = False
):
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
        old_totals = _clear_keys({"tracktotal", "totaltracks"})
        prev_tot = _existing_slash_total(old_vals[0]) if old_vals else 0
        if prev_tot == 0 and old_totals:
            m_tot = re.search(r"(\d+)", old_totals[0])
            if m_tot:
                prev_tot = int(m_tot.group(1))
        num, tot = _parse_num_and_total(changes["track_num"], prev_tot)
        if num is not None:
            txt = f"{num}/{tot}" if tot > 0 else str(num)
            tags["Track" if is_ape else "TRACKNUMBER"] = [txt]

    if "disc_num" in changes:
        old_vals = _clear_keys({"discnumber", "disc"})
        old_totals = _clear_keys({"disctotal", "totaldiscs"})
        prev_tot = _existing_slash_total(old_vals[0]) if old_vals else 0
        if prev_tot == 0 and old_totals:
            m_tot = re.search(r"(\d+)", old_totals[0])
            if m_tot:
                prev_tot = int(m_tot.group(1))
        num, tot = _parse_num_and_total(changes["disc_num"], prev_tot)
        if num is not None:
            txt = f"{num}/{tot}" if tot > 0 else str(num)
            tags["Disc" if is_ape else "DISCNUMBER"] = [txt]

    rg_vorbis_map = {
        "rg_track_gain": ("REPLAYGAIN_TRACK_GAIN", {"replaygain_track_gain", "r128_track_gain"}),
        "rg_track_peak": ("REPLAYGAIN_TRACK_PEAK", {"replaygain_track_peak"}),
        "rg_album_gain": ("REPLAYGAIN_ALBUM_GAIN", {"replaygain_album_gain", "r128_album_gain"}),
        "rg_album_peak": ("REPLAYGAIN_ALBUM_PEAK", {"replaygain_album_peak"}),
    }
    for field_key, (canon, aliases) in rg_vorbis_map.items():
        if field_key in changes:
            val = changes[field_key].strip()
            if is_opus and field_key in {"rg_track_gain", "rg_album_gain"}:
                r128_key = "R128_TRACK_GAIN" if field_key == "rg_track_gain" else "R128_ALBUM_GAIN"
                if not val:
                    _set_field(r128_key, aliases, [])
                else:
                    m_db = re.search(r"([+-]?\d+(?:\.\d+)?)", val)
                    if m_db:
                        gain_db = float(m_db.group(1))
                        q78 = max(-32768, min(32767, int(round((gain_db - 5.0) * 256.0))))
                        _set_field(r128_key, aliases, [str(q78)])
                    else:
                        _set_field(canon, aliases, [val])
            else:
                _set_field(canon, aliases, [val] if val else [])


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

    rg_mp4_map = {
        "rg_track_gain": "replaygain_track_gain",
        "rg_track_peak": "replaygain_track_peak",
        "rg_album_gain": "replaygain_album_gain",
        "rg_album_peak": "replaygain_album_peak",
    }
    for field_key, atom_name in rg_mp4_map.items():
        if field_key in changes:
            val = changes[field_key].strip()
            for k in list(tags.keys()):
                kl = str(k).lower()
                if kl.startswith("----:") and kl.rsplit(":", 1)[-1] == atom_name:
                    del tags[k]
            if val:
                tags[f"----:com.apple.iTunes:{atom_name}"] = [
                    MP4FreeForm(val.encode("utf-8"), AtomDataType.UTF8)
                ]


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
        num, tot = _parse_num_and_total(changes["track_num"])
        _set_asf("WM/TrackNumber", [f"{num}/{tot}" if tot > 0 else str(num)] if num is not None else [])
    if "disc_num" in changes:
        num, tot = _parse_num_and_total(changes["disc_num"])
        _set_asf("WM/PartOfSet", [f"{num}/{tot}" if tot > 0 else str(num)] if num is not None else [])
    for field_key, asf_key in (
        ("rg_track_gain", "replaygain_track_gain"),
        ("rg_track_peak", "replaygain_track_peak"),
        ("rg_album_gain", "replaygain_album_gain"),
        ("rg_album_peak", "replaygain_album_peak"),
    ):
        if field_key in changes:
            val = changes[field_key].strip()
            for k in list(tags.keys()):
                if str(k).lower() == asf_key:
                    del tags[k]
            if val:
                tags[asf_key] = [val]


def _apply_tag_changes_to_audio(audio: Any, changes: dict[str, str]):
    if type(audio).__name__ == "AAC":
        raise ValueError(
            "Raw .aac files cannot store tags. Save or convert the file as .m4a to edit tags."
        )
    if getattr(audio, "tags", None) is None:
        audio.add_tags()
    tags = audio.tags

    if isinstance(tags, ID3):
        _apply_id3_changes(tags, changes)
    elif isinstance(audio, MP4) or isinstance(tags, MP4Tags):
        _apply_mp4_changes(tags, changes)
    elif isinstance(tags, VCommentDict):
        is_opus = type(audio).__name__ == "OggOpus"
        _apply_vorbis_or_ape_changes(tags, changes, is_ape=False, is_opus=is_opus)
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
    if type(audio).__name__ == "AAC":
        raise ValueError(
            "Raw .aac files cannot store cover artwork. Save or convert the file as .m4a to add artwork."
        )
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
    is_link = src.is_symlink()
    target = src.resolve() if is_link else src
    if not target.is_file():
        raise FileNotFoundError(f"Audio file not found: {src}")
    if not os.access(target, os.W_OK) or not os.access(target.parent, os.W_OK):
        raise PermissionError(f"No write permission for: {target}")

    orig_stat = target.stat()
    enough_space, free_bytes = check_disk_space(target.parent, orig_stat.st_size + 4 * 1024 * 1024)
    if not enough_space:
        raise OSError(
            f"Not enough free disk space on drive ({free_bytes // (1024 * 1024)} MB free) "
            "for safe atomic tag save."
        )

    orig_audio = mutagen.File(str(target), easy=False)
    if orig_audio is None:
        raise ValueError(f"Could not parse audio container: {target.name}")
    orig_len = float(getattr(getattr(orig_audio, "info", None), "length", 0.0) or 0.0)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.stem[:40]}.",
        suffix=f".riffle_tmp{target.suffix}",
        dir=str(target.parent),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        shutil.copyfile(target, tmp_path)
        try:
            shutil.copystat(target, tmp_path)
        except OSError:
            pass
        audio = mutagen.File(str(tmp_path), easy=False)
        if audio is None:
            raise ValueError(f"Could not reopen temporary audio copy: {target.name}")

        mutator(audio)
        audio.save()

        with open(tmp_path, "rb+") as fh:
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp_path, orig_stat.st_mode)
        except OSError:
            pass

        # Post-write integrity verification before touching original path
        if not tmp_path.is_file() or tmp_path.stat().st_size <= 0:
            raise RuntimeError("Temporary file empty after tag write — aborted.")
        verify_audio = mutagen.File(str(tmp_path), easy=False)
        if verify_audio is None:
            raise RuntimeError("Post-write audio parse verification failed — aborted.")
        new_len = float(getattr(getattr(verify_audio, "info", None), "length", 0.0) or 0.0)
        if orig_len > 0 and abs(new_len - orig_len) > 1.5:
            raise RuntimeError("Post-write audio stream duration mismatch — aborted.")

        os.replace(str(tmp_path), str(target))
    except BaseException:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise

    if not is_link and library_root is not None and library_root.exists() and is_inside_folder(src, library_root):
        return read_track_metadata(src.resolve(), library_root.resolve())
    refreshed = read_track_metadata(target, target.parent)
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


def atomic_update_track_tags_and_artwork(
    track: Track,
    changes: dict[str, str],
    payload: Optional[ArtworkPayload],
    library_root: Optional[Path] = None,
) -> Track:
    unknown = set(changes.keys()) - EDITABLE_TAG_FIELDS
    if unknown:
        raise ValueError(f"Unknown tag fields: {unknown}")

    def _combined(audio):
        _apply_tag_changes_to_audio(audio, changes)
        _apply_artwork_to_audio(audio, payload)

    return _atomic_mutate_track(track, _combined, library_root=library_root)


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
        per_file_tag_changes: Optional[dict[str, dict[str, str]]] = None,
        per_file_artwork: Optional[dict[str, Optional[ArtworkPayload]]] = None,
    ):
        super().__init__()
        self.tracks = tracks
        self.library_root = library_root
        self.tag_changes = tag_changes
        self.per_file_tag_changes = per_file_tag_changes
        self.artwork_mode = artwork_mode
        self.artwork_payload = artwork_payload
        self.per_file_artwork = per_file_artwork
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
                file_changes = (
                    self.per_file_tag_changes.get(track.abs_path)
                    if self.per_file_tag_changes is not None
                    else self.tag_changes
                )
                if self.per_file_artwork is not None and track.abs_path in self.per_file_artwork:
                    has_art = True
                    art_payload = self.per_file_artwork[track.abs_path]
                else:
                    has_art = self.artwork_mode in {"set", "remove"}
                    art_payload = self.artwork_payload if self.artwork_mode == "set" else None

                if file_changes and has_art:
                    def _combined_mutator(audio, _fc=file_changes, _ap=art_payload):
                        _apply_tag_changes_to_audio(audio, _fc)
                        _apply_artwork_to_audio(audio, _ap)

                    cur_track = _atomic_mutate_track(
                        cur_track, _combined_mutator, library_root=self.library_root
                    )
                elif file_changes:
                    cur_track = atomic_update_track_tags(
                        cur_track, file_changes, self.library_root
                    )
                elif has_art:
                    cur_track = atomic_set_track_artwork(
                        cur_track, art_payload, self.library_root
                    )
                updated.append((track.abs_path, cur_track))
            except Exception as exc:
                errors.append(f"{fname}: {exc}")

        self.finished_write.emit(updated, errors)


# ---------------------------------------------------------------------------
# All Tags Inspector & Atomic Extended-Tag Editor
# ---------------------------------------------------------------------------

COMMON_TAG_SUGGESTIONS: list[str] = [
    "TITLE",
    "ARTIST",
    "ALBUM",
    "ALBUMARTIST",
    "DATE",
    "ORIGINALDATE",
    "GENRE",
    "LANGUAGE",
    "COMPOSER",
    "LYRICIST",
    "PERFORMER",
    "CONDUCTOR",
    "TRACKNUMBER",
    "DISCNUMBER",
    "PUBLISHER",
    "LABEL",
    "ISRC",
    "BPM",
    "MOOD",
    "COPYRIGHT",
    "LYRICS",
    "COMMENT",
    "CATALOGNUMBER",
    "BARCODE",
    "ENCODER",
    "REPLAYGAIN_TRACK_GAIN",
    "REPLAYGAIN_ALBUM_GAIN",
]

_RESERVED_BINARY_KEYS: set[str] = {
    "apic",
    "covr",
    "metadata_block_picture",
    "priv",
    "geob",
    "ufid",
    "mcdi",
    "sylt",
    "popm",
    "wm/picture",
    "cover art (front)",
    "cover art (back)",
}

_ID3_FRAME_LABELS: dict[str, str] = {
    "TIT2": "Title",
    "TPE1": "Artist",
    "TPE2": "Album Artist",
    "TPE3": "Conductor",
    "TPE4": "Remixer",
    "TALB": "Album",
    "TCOM": "Composer",
    "TEXT": "Lyricist",
    "TCON": "Genre",
    "TLAN": "Language",
    "TDRC": "Date / Year",
    "TDOR": "Original Date",
    "TYER": "Year (v2.3)",
    "TRCK": "Track #",
    "TPOS": "Disc #",
    "TPUB": "Publisher",
    "TSRC": "ISRC",
    "TBPM": "BPM",
    "TMOO": "Mood",
    "TCOP": "Copyright",
    "TSSE": "Encoder",
    "TENC": "Encoded By",
    "TIT1": "Grouping",
    "TIT3": "Subtitle",
}

_ID3_FRIENDLY_TO_FRAME: dict[str, str] = {
    "TITLE": "TIT2",
    "ARTIST": "TPE1",
    "ALBUMARTIST": "TPE2",
    "ALBUM_ARTIST": "TPE2",
    "CONDUCTOR": "TPE3",
    "REMIXER": "TPE4",
    "ALBUM": "TALB",
    "COMPOSER": "TCOM",
    "LYRICIST": "TEXT",
    "GENRE": "TCON",
    "LANGUAGE": "TLAN",
    "DATE": "TDRC",
    "YEAR": "TDRC",
    "ORIGINALDATE": "TDOR",
    "TRACKNUMBER": "TRCK",
    "TRACK": "TRCK",
    "DISCNUMBER": "TPOS",
    "DISC": "TPOS",
    "PUBLISHER": "TPUB",
    "ISRC": "TSRC",
    "BPM": "TBPM",
    "MOOD": "TMOO",
    "COPYRIGHT": "TCOP",
    "ENCODER": "TSSE",
    "LYRICS": "USLT::eng",
    "COMMENT": "COMM::eng",
}

_MP4_ATOM_LABELS: dict[str, str] = {
    "\xa9nam": "Title",
    "\xa9ART": "Artist",
    "aART": "Album Artist",
    "\xa9alb": "Album",
    "\xa9day": "Date / Year",
    "\xa9gen": "Genre",
    "\xa9wrt": "Composer",
    "\xa9cmt": "Comment",
    "\xa9lyr": "Lyrics",
    "\xa9too": "Encoder",
    "\xa9grp": "Grouping",
    "cprt": "Copyright",
    "trkn": "Track #",
    "disk": "Disc #",
    "tmpo": "BPM",
}

_MP4_FRIENDLY_TO_ATOM: dict[str, str] = {
    "TITLE": "\xa9nam",
    "ARTIST": "\xa9ART",
    "ALBUMARTIST": "aART",
    "ALBUM_ARTIST": "aART",
    "ALBUM": "\xa9alb",
    "DATE": "\xa9day",
    "YEAR": "\xa9day",
    "GENRE": "\xa9gen",
    "COMPOSER": "\xa9wrt",
    "COMMENT": "\xa9cmt",
    "LYRICS": "\xa9lyr",
    "ENCODER": "\xa9too",
    "COPYRIGHT": "cprt",
    "TRACKNUMBER": "trkn",
    "TRACK": "trkn",
    "DISCNUMBER": "disk",
    "DISC": "disk",
    "BPM": "tmpo",
}

_ASF_FRIENDLY_TO_KEY: dict[str, str] = {
    "TITLE": "Title",
    "ARTIST": "Author",
    "ALBUMARTIST": "WM/AlbumArtist",
    "ALBUM_ARTIST": "WM/AlbumArtist",
    "ALBUM": "WM/AlbumTitle",
    "DATE": "WM/Year",
    "YEAR": "WM/Year",
    "GENRE": "WM/Genre",
    "COMPOSER": "WM/Composer",
    "LANGUAGE": "WM/Language",
    "PUBLISHER": "WM/Publisher",
    "ISRC": "WM/ISRC",
    "BPM": "WM/BeatsPerMinute",
    "MOOD": "WM/Mood",
    "LYRICS": "WM/Lyrics",
    "COMMENT": "Description",
    "COPYRIGHT": "Copyright",
    "TRACKNUMBER": "WM/TrackNumber",
    "DISCNUMBER": "WM/PartOfSet",
}

_VALID_KEY_CHARS_RE = re.compile(r"^[\x20-\x7e]+$")


@dataclass
class RawTagEntry:
    key: str
    label: str
    value: str
    editable: bool = True
    kind: str = "text"  # "text", "multiline", "binary"


def _fmt_bytes(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def _detect_container_kind(audio: Any) -> tuple[str, str]:
    tags = getattr(audio, "tags", None)
    cls_name = type(audio).__name__
    if isinstance(audio, FLAC):
        return "FLAC (Vorbis)", "vorbis"
    if isinstance(tags, VCommentDict):
        return f"{cls_name} (Vorbis)", "vorbis"
    if isinstance(audio, MP4) or isinstance(tags, MP4Tags):
        return "MP4 / M4A", "mp4"
    if isinstance(tags, ID3) or cls_name in {"MP3", "WAVE", "AIFF", "DSF", "DSDIFF"}:
        return f"{cls_name} (ID3)", "id3"
    if isinstance(tags, APEv2) or cls_name in {"WavPack", "Musepack", "MonkeysAudio"}:
        return f"{cls_name} (APEv2)", "ape"
    if isinstance(audio, ASF):
        return "ASF / WMA", "asf"
    return cls_name, "unknown"


def validate_new_tag_key(raw_key: str, container_kind: str) -> tuple[bool, str, str]:
    """Validates and normalizes a user-supplied tag name for the given audio container."""
    key = (raw_key or "").strip()
    if not key:
        return False, "", "Tag name cannot be empty."
    if not _VALID_KEY_CHARS_RE.match(key):
        return False, "", "Tag name must use printable ASCII characters only."
    if "=" in key:
        return False, "", "Tag name cannot contain '='."

    kl = key.lower()
    if kl in _RESERVED_BINARY_KEYS or kl.split(":", 1)[0] in _RESERVED_BINARY_KEYS:
        return False, "", f"'{key}' is a reserved binary/artwork tag and cannot be edited as text."

    if container_kind == "vorbis":
        if not re.fullmatch(r"[A-Za-z0-9_.\- ]+", key):
            return False, "", "Vorbis tag names may only use letters, digits, '_', '-', '.', or spaces."
        return True, key.upper(), ""

    if container_kind == "ape":
        if len(key) < 2 or len(key) > 255:
            return False, "", "APEv2 tag name must be between 2 and 255 characters."
        return True, key, ""

    if container_kind == "id3":
        up = key.upper()
        if up in _ID3_FRIENDLY_TO_FRAME:
            return True, _ID3_FRIENDLY_TO_FRAME[up], ""
        if up.startswith("TXXX:"):
            desc = key.split(":", 1)[1].strip()
            if not desc:
                return False, "", "TXXX frame requires a description after 'TXXX:'."
            return True, f"TXXX:{desc}", ""
        if up.startswith("COMM:") or up.startswith("USLT:"):
            prefix = "COMM:" if up.startswith("COMM:") else "USLT:"
            rest = key[5:]
            if ":" in rest:
                desc, raw_lang = rest.rsplit(":", 1)
            else:
                desc, raw_lang = rest, "eng"
            lang = raw_lang if len(raw_lang) == 3 else (raw_lang or "eng")[:3].ljust(3, "x")
            return True, f"{prefix}{desc}:{lang}", ""
        # Direct 4-char standard ID3 text frame (e.g., TPUB, TBPM, TSRC)
        if len(up) == 4 and up.startswith("T") and up != "TXXX":
            cls = ID3Frames.get(up)
            if cls is not None and issubclass(cls, ID3TextFrame):
                return True, up, ""
            return False, "", f"'{up}' is not a valid standard ID3 text frame."
        # Any other custom name becomes a safe UTF-8 TXXX frame
        return True, f"TXXX:{key}", ""

    if container_kind == "mp4":
        up = key.upper()
        if up in _MP4_FRIENDLY_TO_ATOM:
            return True, _MP4_FRIENDLY_TO_ATOM[up], ""
        if key in _MP4_ATOM_LABELS:
            return True, key, ""
        if key.startswith("----:"):
            return True, key, ""
        return True, f"----:com.apple.iTunes:{key}", ""

    if container_kind == "asf":
        up = key.upper()
        if up in _ASF_FRIENDLY_TO_KEY:
            return True, _ASF_FRIENDLY_TO_KEY[up], ""
        return True, key, ""

    if container_kind == "unknown":
        return False, "", "This audio format does not support embedded tags (read-only)."
    return False, "", f"Adding tags is not supported for container type '{container_kind}'."


def read_all_track_tags(file_path: str | Path) -> tuple[str, str, list[RawTagEntry]]:
    """Reads every tag in file_path, returning (container_label, container_kind, entries)."""
    src = Path(file_path)
    if not src.is_file():
        raise FileNotFoundError(f"Audio file not found: {src}")

    audio = mutagen.File(str(src), easy=False)
    if audio is None:
        raise ValueError(f"Could not parse audio file: {src.name}")

    container_label, container_kind = _detect_container_kind(audio)
    tags = getattr(audio, "tags", None)
    entries: list[RawTagEntry] = []

    if isinstance(audio, FLAC) and getattr(audio, "pictures", None):
        for i, pic in enumerate(audio.pictures, start=1):
            desc = f"[Binary: {pic.mime or 'image'}, {_fmt_bytes(len(pic.data))}]"
            entries.append(
                RawTagEntry(
                    key=f"FLAC_PICTURE_{i}",
                    label=f"Embedded Picture #{i}",
                    value=desc,
                    editable=False,
                    kind="binary",
                )
            )

    if tags is None:
        return container_label, container_kind, entries

    if container_kind == "vorbis":
        for k, vals in tags.items():
            kl = str(k).lower()
            if kl in _RESERVED_BINARY_KEYS:
                size_b = sum(len(str(v).encode("utf-8", errors="ignore")) for v in vals)
                entries.append(
                    RawTagEntry(
                        key=str(k),
                        label=str(k),
                        value=f"[Binary: {_fmt_bytes(size_b)}]",
                        editable=False,
                        kind="binary",
                    )
                )
                continue
            val_str = "; ".join(str(v) for v in vals) if isinstance(vals, (list, tuple)) else str(vals)
            is_multi = "\n" in val_str or kl in {"lyrics", "unsyncedlyrics", "comment", "description"}
            entries.append(
                RawTagEntry(
                    key=str(k),
                    label=str(k),
                    value=val_str,
                    editable=True,
                    kind="multiline" if is_multi else "text",
                )
            )
    elif container_kind == "ape":
        for k, val in tags.items():
            kl = str(k).lower()
            if isinstance(val, APEBinaryValue) or kl in _RESERVED_BINARY_KEYS:
                raw_b = bytes(val) if isinstance(val, APEBinaryValue) else b""
                entries.append(
                    RawTagEntry(
                        key=str(k),
                        label=str(k),
                        value=f"[Binary: {_fmt_bytes(len(raw_b))}]",
                        editable=False,
                        kind="binary",
                    )
                )
                continue
            val_str = (
                "; ".join(str(v) for v in val)
                if isinstance(val, (list, tuple, APETextValue))
                else str(val)
            )
            entries.append(
                RawTagEntry(
                    key=str(k),
                    label=str(k),
                    value=val_str,
                    editable=True,
                    kind="multiline" if "\n" in val_str else "text",
                )
            )
    elif container_kind == "id3":
        for fk, frame in tags.items():
            fid = str(getattr(frame, "FrameID", fk.split(":", 1)[0]))
            if isinstance(frame, APIC):
                entries.append(
                    RawTagEntry(
                        key=str(fk),
                        label=f"{fk} (Cover Art)",
                        value=f"[Binary: {frame.mime or 'image'}, {_fmt_bytes(len(frame.data))}]",
                        editable=False,
                        kind="binary",
                    )
                )
            elif isinstance(frame, TXXX):
                val_str = "; ".join(str(x) for x in frame.text)
                entries.append(
                    RawTagEntry(
                        key=str(fk),
                        label=f"TXXX:{frame.desc}" if frame.desc else "TXXX",
                        value=val_str,
                        editable=True,
                        kind="multiline" if "\n" in val_str else "text",
                    )
                )
            elif isinstance(frame, (COMM, USLT)):
                raw_txt = frame.text
                val_str = (
                    "\n".join(str(x) for x in raw_txt)
                    if isinstance(raw_txt, (list, tuple))
                    else str(raw_txt)
                )
                friendly = "Lyrics" if isinstance(frame, USLT) else "Comment"
                entries.append(
                    RawTagEntry(
                        key=str(fk),
                        label=f"{fk} ({friendly})",
                        value=val_str,
                        editable=True,
                        kind="multiline",
                    )
                )
            elif isinstance(frame, ID3TextFrame):
                val_str = "; ".join(str(x) for x in frame.text)
                friendly = _ID3_FRAME_LABELS.get(fid, "")
                lbl = f"{fid} ({friendly})" if friendly else str(fk)
                entries.append(
                    RawTagEntry(
                        key=str(fk),
                        label=lbl,
                        value=val_str,
                        editable=True,
                        kind="text",
                    )
                )
            else:
                data_b = getattr(frame, "data", None)
                size_info = _fmt_bytes(len(data_b)) if isinstance(data_b, (bytes, bytearray)) else "internal"
                entries.append(
                    RawTagEntry(
                        key=str(fk),
                        label=str(fk),
                        value=f"[Read-Only Frame: {size_info}]",
                        editable=False,
                        kind="binary",
                    )
                )
    elif container_kind == "mp4":
        for k, vals in tags.items():
            ks = str(k)
            if ks == "covr":
                total_b = sum(len(bytes(v)) for v in vals) if isinstance(vals, list) else 0
                entries.append(
                    RawTagEntry(
                        key=ks,
                        label="covr (Cover Art)",
                        value=f"[Binary: {len(vals) if isinstance(vals, list) else 1} image(s), {_fmt_bytes(total_b)}]",
                        editable=False,
                        kind="binary",
                    )
                )
                continue
            if ks in {"trkn", "disk"} and isinstance(vals, list) and vals:
                num, tot = vals[0]
                val_str = f"{num}/{tot}" if tot else str(num)
                lbl = f"{ks} ({_MP4_ATOM_LABELS.get(ks, ks)})"
                entries.append(RawTagEntry(key=ks, label=lbl, value=val_str, editable=True))
                continue
            if ks == "tmpo" and isinstance(vals, list) and vals:
                entries.append(
                    RawTagEntry(key=ks, label="tmpo (BPM)", value=str(vals[0]), editable=True)
                )
                continue
            if ks.startswith("----:"):
                decoded_vals: list[str] = []
                is_bin = False
                for v in (vals if isinstance(vals, list) else [vals]):
                    if isinstance(v, (bytes, bytearray, MP4FreeForm)):
                        try:
                            decoded_vals.append(bytes(v).decode("utf-8"))
                        except UnicodeDecodeError:
                            is_bin = True
                            break
                    else:
                        decoded_vals.append(str(v))
                short_name = ks.rsplit(":", 1)[-1]
                if is_bin:
                    entries.append(
                        RawTagEntry(
                            key=ks,
                            label=f"iTunes:{short_name}",
                            value="[Binary MP4 FreeForm]",
                            editable=False,
                            kind="binary",
                        )
                    )
                else:
                    val_str = "; ".join(decoded_vals)
                    entries.append(
                        RawTagEntry(
                            key=ks,
                            label=f"iTunes:{short_name}",
                            value=val_str,
                            editable=True,
                            kind="multiline" if "\n" in val_str else "text",
                        )
                    )
                continue
            if isinstance(vals, list) and all(isinstance(v, str) for v in vals):
                val_str = "; ".join(vals)
                friendly = _MP4_ATOM_LABELS.get(ks, "")
                lbl = f"{ks} ({friendly})" if friendly else ks
                entries.append(
                    RawTagEntry(
                        key=ks,
                        label=lbl,
                        value=val_str,
                        editable=True,
                        kind="multiline" if (ks == "\xa9lyr" or "\n" in val_str) else "text",
                    )
                )
            else:
                entries.append(
                    RawTagEntry(
                        key=ks,
                        label=ks,
                        value=f"[Read-Only Atom: {type(vals).__name__}]",
                        editable=False,
                        kind="binary",
                    )
                )
    elif container_kind == "asf":
        for k, vals in tags.items():
            ks = str(k)
            if ks.lower() in _RESERVED_BINARY_KEYS:
                entries.append(
                    RawTagEntry(
                        key=ks,
                        label=ks,
                        value="[Binary ASF Attribute]",
                        editable=False,
                        kind="binary",
                    )
                )
                continue
            str_vals: list[str] = []
            is_bin = False
            for v in (vals if isinstance(vals, list) else [vals]):
                raw_v = getattr(v, "value", v)
                if isinstance(raw_v, (bytes, bytearray)):
                    is_bin = True
                    break
                str_vals.append(str(raw_v))
            if is_bin:
                entries.append(
                    RawTagEntry(
                        key=ks,
                        label=ks,
                        value="[Binary ASF Attribute]",
                        editable=False,
                        kind="binary",
                    )
                )
            else:
                val_str = "; ".join(str_vals)
                entries.append(
                    RawTagEntry(
                        key=ks,
                        label=ks,
                        value=val_str,
                        editable=True,
                        kind="multiline" if "\n" in val_str else "text",
                    )
                )

    entries.sort(key=lambda e: (not e.editable, e.label.lower()))
    return container_label, container_kind, entries


def _apply_raw_tag_changes_to_audio(
    audio: Any,
    set_tags: dict[str, str],
    delete_keys: list[str],
):
    _, container_kind = _detect_container_kind(audio)
    if getattr(audio, "tags", None) is None:
        if not set_tags:
            return
        audio.add_tags()
    tags = audio.tags

    # Guard against touching reserved binary/artwork keys
    for k in list(delete_keys) + list(set_tags.keys()):
        kl = str(k).lower()
        if kl in _RESERVED_BINARY_KEYS or kl.split(":", 1)[0] in _RESERVED_BINARY_KEYS:
            raise ValueError(f"Refusing to modify binary/reserved tag: {k}")

    if container_kind in {"vorbis", "ape"}:
        for k in delete_keys:
            if k in tags:
                del tags[k]
        for k, v in set_tags.items():
            vals = _split_multi(v) if ("\n" not in v and ";" in v) else ([v] if v != "" else [])
            if vals:
                tags[k] = vals
            elif k in tags:
                del tags[k]
        return

    if container_kind == "id3":
        for k in delete_keys:
            if k in tags:
                del tags[k]
        for k, v in set_tags.items():
            if v == "":
                if k in tags:
                    del tags[k]
                continue
            if k.startswith("TXXX:"):
                desc = k.split(":", 1)[1]
                vals = _split_multi(v) if ("\n" not in v and ";" in v) else [v]
                if vals:
                    tags[k] = TXXX(encoding=3, desc=desc, text=vals)
                elif k in tags:
                    del tags[k]
            elif k.startswith("COMM:"):
                existing = tags.get(k)
                if existing is not None and hasattr(existing, "desc") and hasattr(existing, "lang"):
                    desc = str(existing.desc)
                    raw_lang = str(existing.lang)
                else:
                    rest = k[5:]
                    if ":" in rest:
                        desc, raw_lang = rest.rsplit(":", 1)
                    else:
                        desc, raw_lang = rest, "eng"
                lang = raw_lang if len(raw_lang) == 3 else (raw_lang or "eng")[:3].ljust(3, "x")
                new_key = f"COMM:{desc}:{lang}"
                if new_key != k and k in tags:
                    del tags[k]
                tags[new_key] = COMM(encoding=3, lang=lang, desc=desc, text=[v])
            elif k.startswith("USLT:"):
                existing = tags.get(k)
                if existing is not None and hasattr(existing, "desc") and hasattr(existing, "lang"):
                    desc = str(existing.desc)
                    raw_lang = str(existing.lang)
                else:
                    rest = k[5:]
                    if ":" in rest:
                        desc, raw_lang = rest.rsplit(":", 1)
                    else:
                        desc, raw_lang = rest, "eng"
                lang = raw_lang if len(raw_lang) == 3 else (raw_lang or "eng")[:3].ljust(3, "x")
                new_key = f"USLT:{desc}:{lang}"
                if new_key != k and k in tags:
                    del tags[k]
                tags[new_key] = USLT(encoding=3, lang=lang, desc=desc, text=v)
            else:
                fid = k.split(":", 1)[0].upper()
                cls = ID3Frames.get(fid)
                if cls is not None and issubclass(cls, ID3TextFrame):
                    vals = _split_multi(v) if ("\n" not in v and ";" in v and fid not in {"TDRC", "TDOR", "TRCK", "TPOS"}) else [v]
                    if vals:
                        frame_obj = cls(encoding=3, text=vals)
                        if fid in {"TDRC", "TDOR"}:
                            parsed = str(frame_obj.text[0]).strip() if frame_obj.text else ""
                            if not parsed:
                                raise ValueError(
                                    f"Invalid ID3 date for {fid}: '{v}' (expected YYYY or YYYY-MM-DD)"
                                )
                        tags[fid] = frame_obj
                    elif fid in tags:
                        del tags[fid]
                else:
                    tags[f"TXXX:{k}"] = TXXX(encoding=3, desc=k, text=[v])
        return

    if container_kind == "mp4":
        for k in delete_keys:
            tags.pop(k, None)
        for k, v in set_tags.items():
            if v == "":
                tags.pop(k, None)
                continue
            if k in {"trkn", "disk"}:
                num, tot = _parse_num_and_total(v, 0)
                if num is not None:
                    tags[k] = [(num, tot)]
                else:
                    tags.pop(k, None)
            elif k == "tmpo":
                m = re.match(r"^\s*(\d+)", v)
                if not m:
                    raise ValueError(f"BPM (tmpo) must be an integer, got: {v!r}")
                tags["tmpo"] = [int(m.group(1))]
            elif k.startswith("----:"):
                vals = _split_multi(v) if ("\n" not in v and ";" in v) else [v]
                if vals:
                    tags[k] = [MP4FreeForm(x.encode("utf-8"), AtomDataType.UTF8) for x in vals]
                else:
                    tags.pop(k, None)
            else:
                vals = _split_multi(v) if ("\n" not in v and ";" in v and k != "\xa9lyr") else [v]
                if vals:
                    tags[k] = vals
                else:
                    tags.pop(k, None)
        return

    if container_kind == "asf":
        for k in delete_keys:
            tags.pop(k, None)
        for k, v in set_tags.items():
            tags.pop(k, None)
            if v != "":
                vals = _split_multi(v) if ("\n" not in v and ";" in v) else [v]
                if vals:
                    tags[k] = vals
        return

    raise ValueError(f"Extended tag editing is not supported for container: {type(audio).__name__}")


def atomic_apply_raw_tag_changes(
    track: Track,
    set_tags: dict[str, str],
    delete_keys: list[str],
    library_root: Optional[Path] = None,
) -> Track:
    """Atomically applies arbitrary valid text tag edits/additions/deletions to track."""
    return _atomic_mutate_track(
        track,
        lambda audio: _apply_raw_tag_changes_to_audio(audio, set_tags, delete_keys),
        library_root=library_root,
    )
