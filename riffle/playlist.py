import difflib
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from riffle.scanner import Track, read_track_metadata
from riffle.spotify import (
    _artist_tokens,
    _primary_artist,
    _quality_rank,
    normalize_core_title,
    normalize_match_text,
)


def resolve_separator(custom_prefix: str, separator_mode: str) -> str:
    if separator_mode == "/":
        return "/"
    if separator_mode == "\\":
        return "\\"
    # Auto-detect based on the prefix the user typed
    return "\\" if "\\" in custom_prefix else "/"


def _strip_prefix_from_posix(path_posix: str, prefix: str) -> str:
    """If path_posix starts with prefix (with or without leading slash), strips it cleanly."""
    p_clean = _collapse_posix_slashes(prefix.strip().replace("\\", "/")).rstrip("/")
    if not p_clean or p_clean == "/":
        return path_posix.lstrip("/")
    cand = _collapse_posix_slashes(path_posix.replace("\\", "/"))
    for variant in (p_clean, p_clean.lstrip("/")):
        if not variant:
            continue
        if cand.lower() == variant.lower():
            return Path(cand).name
        if cand.lower().startswith(variant.lower() + "/"):
            return cand[len(variant) + 1 :].lstrip("/")
    return path_posix.lstrip("/")


def format_track_path(
    track: Track,
    custom_prefix: str,
    separator_mode: str = "auto",
    relative_to_dir: Optional[Path] = None,
) -> str:
    prefix = custom_prefix.strip()
    sep = resolve_separator(prefix, separator_mode)

    if not prefix:
        if relative_to_dir is not None and os.path.isabs(track.abs_path):
            try:
                rel = os.path.relpath(track.abs_path, start=str(relative_to_dir))
                rel_posix = Path(rel).as_posix()
            except ValueError:
                rel_posix = Path(track.abs_path).as_posix()
        else:
            rel_posix = track.rel_path
        return rel_posix.replace("/", sep)

    clean_prefix = prefix.rstrip("/\\")
    dedup_rel = _strip_prefix_from_posix(track.rel_path, clean_prefix)
    rel_part = dedup_rel.lstrip("/").replace("/", sep)
    norm_prefix = clean_prefix.replace("/", sep).replace("\\", sep)
    if not norm_prefix and prefix in {"/", "\\"}:
        return f"{sep}{rel_part}"
    return f"{norm_prefix}{sep}{rel_part}"


def _format_extinf(track: Track) -> str:
    display = f"{track.artist} - {track.title}" if track.artist else track.title
    display = re.sub(r"[\r\n]+", " ", display).strip()
    return f"#EXTINF:{track.duration},{display}"


def _normalize_for_match(path_str: str) -> str:
    cleaned = path_str.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lower()


def _basename_key(norm_path: str) -> str:
    return norm_path.rsplit("/", 1)[-1]


def _read_existing_playlist_lines(playlist_path: Path) -> tuple[list[str], str, bool]:
    raw_bytes = playlist_path.read_bytes()
    line_ending = "\r\n" if b"\r\n" in raw_bytes else "\n"
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw_bytes.decode("cp1252")
        except UnicodeDecodeError:
            text = raw_bytes.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    has_extinf = any(line.strip().startswith("#EXTINF") for line in lines)
    return lines, line_ending, has_extinf


_GENERIC_MOUNT_SEGMENTS = frozenset(
    {
        "storage",
        "emulated",
        "0",
        "sdcard",
        "mnt",
        "media",
        "volumes",
        "users",
        "home",
        "music",
        "audio",
        "library",
        "songs",
        "files",
        "internal",
        "external",
    }
)


def _trim_fallback_device_prefix(
    prefix: str,
    library_tracks: list[Track],
    library_root: Optional[Path] = None,
) -> str:
    """Trims a fallback common-directory prefix back to the true device root when all entries moved."""
    raw = (prefix or "").strip()
    if not raw or not library_tracks:
        return raw

    sep = "\\" if ("\\" in raw and "/" not in raw) else "/"
    norm = _collapse_posix_slashes(raw.replace("\\", "/")).rstrip("/")
    if not norm or norm == "/":
        return raw

    is_unc = norm.startswith("//")
    is_abs_unix = norm.startswith("/") and not is_unc
    body = norm[2:] if is_unc else (norm[1:] if is_abs_unix else norm)
    segs = [s for s in body.split("/") if s]
    if len(segs) <= 1:
        return raw

    # Start scanning after drive letter / UNC host+share / single root segment
    start_idx = 2 if is_unc else 1

    def _rejoin(kept: list[str]) -> str:
        if not kept:
            return raw
        if is_unc:
            return (sep * 2) + sep.join(kept)
        if is_abs_unix:
            return sep + sep.join(kept)
        return sep.join(kept)

    top_dirs = {
        t.rel_path.replace("\\", "/").split("/", 1)[0].strip().lower()
        for t in library_tracks
        if "/" in t.rel_path.replace("\\", "/")
    } - _GENERIC_MOUNT_SEGMENTS

    if top_dirs:
        for i in range(start_idx, len(segs)):
            if segs[i].lower() in top_dirs:
                return _rejoin(segs[:i])

    if library_root is not None:
        root_name = library_root.name.strip().lower()
        if root_name:
            for i in range(len(segs) - 2, start_idx - 1, -1):
                if segs[i].lower() == root_name:
                    return _rejoin(segs[: i + 1])

    return raw


def detect_playlist_settings(
    playlist_path: Path,
    library_tracks: list[Track],
    library_root: Optional[Path] = None,
) -> dict:
    """Inspects an existing .m3u/.m3u8 file in O(N + M) time to auto-fill settings."""
    lines, line_ending, has_extinf = _read_existing_playlist_lines(playlist_path)
    entries = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]

    detected_prefix = ""
    detected_sep = "auto"
    detected_rel_to_file = False

    if entries:
        for entry in entries:
            if "\\" in entry:
                detected_sep = "\\"
                break
            if "/" in entry:
                detected_sep = "/"
                break

        by_name: dict[str, list[str]] = defaultdict(list)
        for t in library_tracks:
            norm_rel = _normalize_for_match(t.rel_path)
            by_name[_basename_key(norm_rel)].append(t.rel_path)

        matched = False
        for entry in entries[:50]:
            entry_posix = entry.replace("\\", "/")
            if entry_posix.startswith("../") or entry_posix.startswith("./"):
                detected_rel_to_file = True
                matched = True
                break

            entry_lower = _normalize_for_match(entry_posix)
            bname = _basename_key(entry_lower)
            for rel in by_name.get(bname, ()):
                rel_lower = rel.lower()
                if entry_lower == rel_lower:
                    detected_prefix = ""
                    matched = True
                    break
                if entry_lower.endswith("/" + rel_lower):
                    raw_prefix = entry[: len(entry) - len(rel)].rstrip("/\\")
                    detected_prefix = raw_prefix
                    matched = True
                    break
            if matched:
                break

        if not matched:
            detected_prefix = _trim_fallback_device_prefix(
                detect_common_path_prefix(entries),
                library_tracks,
                library_root=library_root,
            )

    return {
        "prefix": detected_prefix,
        "separator": detected_sep,
        "use_crlf": line_ending == "\r\n",
        "use_extinf": has_extinf,
        "relative_to_file": detected_rel_to_file,
        "existing_count": len(entries),
    }


def analyze_playlist_update(
    playlist_path: Path,
    selected_tracks: list[Track],
    custom_prefix: str,
    separator_mode: str = "auto",
    relative_to_dir: Optional[Path] = None,
) -> tuple[int, list[Track], int]:
    """Returns (existing_entry_count, new_tracks_to_add, duplicate_count) in O(N + M)."""
    lines, _, _ = _read_existing_playlist_lines(playlist_path)
    pl_dir = playlist_path.parent.resolve()
    existing_entries = [
        _normalize_for_match(ln)
        for ln in lines
        if ln.strip() and not ln.strip().startswith("#")
    ]
    existing_set = set(existing_entries)
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        if not _is_absolute_entry(s.replace("\\", "/")):
            try:
                resolved_abs = _normalize_for_match(str((pl_dir / s.replace("\\", "/")).resolve()))
                existing_set.add(resolved_abs)
            except OSError:
                pass
    existing_by_name: dict[str, list[str]] = defaultdict(list)
    for entry in existing_entries:
        existing_by_name[_basename_key(entry)].append(entry)

    new_tracks: list[Track] = []
    duplicates = 0

    for track in selected_tracks:
        candidate = _normalize_for_match(
            format_track_path(track, custom_prefix, separator_mode, relative_to_dir)
        )
        abs_norm = _normalize_for_match(track.abs_path)
        rel_norm = _normalize_for_match(track.rel_path)
        bname = _basename_key(rel_norm)

        is_dup = candidate in existing_set or abs_norm in existing_set or any(
            entry == rel_norm or entry.endswith("/" + rel_norm)
            for entry in existing_by_name.get(bname, ())
        )

        if is_dup:
            duplicates += 1
        else:
            new_tracks.append(track)

    return len(existing_entries), new_tracks, duplicates


def resolve_playlist_tracks(
    playlist_path: Path, library_tracks: list[Track]
) -> tuple[list[Track], list[str]]:
    """Matches entries in an existing .m3u/.m3u8 back to library Track objects."""
    lines, _, _ = _read_existing_playlist_lines(playlist_path)
    entries = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]

    by_abs: dict[str, Track] = {}
    by_rel: dict[str, Track] = {}
    by_name: dict[str, list[tuple[str, Track]]] = defaultdict(list)

    for track in library_tracks:
        abs_norm = _normalize_for_match(track.abs_path)
        rel_norm = _normalize_for_match(track.rel_path)
        by_abs[abs_norm] = track
        by_rel[rel_norm] = track
        by_name[_basename_key(rel_norm)].append((rel_norm, track))

    # Sort candidates per basename longest-rel_path first for most specific suffix match
    for bname in by_name:
        by_name[bname].sort(key=lambda pair: len(pair[0]), reverse=True)

    playlist_dir = playlist_path.parent.resolve()
    matched: list[Track] = []
    unmatched: list[str] = []

    for raw_entry in entries:
        entry_posix = raw_entry.replace("\\", "/")
        entry_norm = _normalize_for_match(entry_posix)

        found: Optional[Track] = by_abs.get(entry_norm) or by_rel.get(entry_norm)

        if found is None:
            # Try resolving relative to the playlist's directory
            try:
                resolved_cand = (playlist_dir / entry_posix).resolve()
                found = by_abs.get(_normalize_for_match(resolved_cand.as_posix()))
            except OSError:
                found = None

        if found is None:
            bname = _basename_key(entry_norm)
            candidates = by_name.get(bname, [])
            for rel_norm, cand_track in candidates:
                if entry_norm == rel_norm or entry_norm.endswith("/" + rel_norm):
                    found = cand_track
                    break
            # Fallback for flat playlists (only filename) when filename is unique in library
            if found is None and "/" not in entry_norm and len(candidates) == 1:
                found = candidates[0][1]

        if found is not None:
            matched.append(found)
        else:
            unmatched.append(raw_entry)

    return matched, unmatched


def _parse_extinf_line(extinf_line: str) -> tuple[int, str, str]:
    """Parses '#EXTINF:180,Artist - Title' into (duration_sec, artist, title)."""
    body = extinf_line.strip()[len("#EXTINF:") :].strip()
    dur_sec = 0
    display = ""
    if "," in body:
        dur_part, display = body.split(",", 1)
        try:
            dur_sec = max(0, int(float(dur_part.strip().split()[0])))
        except (ValueError, IndexError):
            dur_sec = 0
    else:
        display = body
    display = display.strip()
    if " - " in display:
        artist, title = display.split(" - ", 1)
        return dur_sec, artist.strip(), title.strip()
    return dur_sec, "", display


def _choose_base_root(filepath: Path, preferred_roots: list[Optional[Path]]) -> Path:
    resolved = filepath.resolve()
    for root in preferred_roots:
        if root is None:
            continue
        try:
            resolved.relative_to(root.resolve())
            return root.resolve()
        except (ValueError, OSError):
            continue
    return resolved.parent


def _resolve_foreign_path_under_base(
    entry_posix: str,
    common_prefix: str,
    base_dir: Path,
) -> Optional[Path]:
    """Resolves a foreign/external playlist path against a local base folder without scanning."""
    try:
        if not base_dir.is_dir():
            return None
        base_resolved = base_dir.resolve()
    except OSError:
        return None

    clean_posix = _collapse_posix_slashes(entry_posix.strip().replace("\\", "/"))
    parts = [p for p in clean_posix.split("/") if p and p != "."]
    if not parts:
        return None

    # Build candidate relative paths from most-specific to least-specific
    cand_rels: list[str] = []
    seen: set[str] = set()

    def _add_rel(rel: str):
        r = rel.lstrip("/")
        if not r or r in seen:
            return
        seen.add(r)
        cand_rels.append(r)

    # 1. Strip detected common prefix first (e.g. /storage/emulated/0/Music -> Artist/Album/Song.flac)
    if common_prefix:
        _add_rel(_strip_prefix_from_posix(clean_posix, common_prefix))

    # 2. Progressive suffix paths (handles single-artist playlists or deeper prefixes)
    start_i = 1 if (parts[0].endswith(":") or clean_posix.startswith("/")) else 0
    for i in range(start_i, len(parts)):
        _add_rel("/".join(parts[i:]))

    # Prefer longer (more specific) relative matches first
    cand_rels.sort(key=lambda s: (s.count("/"), len(s)), reverse=True)

    for rel in cand_rels:
        cand_p = base_resolved / rel
        try:
            if cand_p.is_file():
                return cand_p.resolve()
        except OSError:
            continue
    return None


def load_playlist_tracks_standalone(
    playlist_path: Path,
    library_tracks: Optional[list[Track]] = None,
    library_root: Optional[Path] = None,
    fallback_base_dir: Optional[Path] = None,
    resolution_info: Optional[dict] = None,
) -> tuple[list[Track], int, int]:
    """Loads tracks from any .m3u/.m3u8 independently of whether a library is scanned.

    Returns (tracks, resolved_from_disk_count, offline_placeholder_count).
    If `fallback_base_dir` is provided, foreign/external paths (e.g. /storage/emulated/0/Music/...)
    are resolved against it in O(1) per track without requiring a library scan, and `resolution_info`
    (when passed) is populated with remapping details.
    """
    lines, _, _ = _read_existing_playlist_lines(playlist_path)
    paired_entries: list[tuple[str, Optional[str]]] = []
    pending_extinf: Optional[str] = None
    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            continue
        if stripped.startswith("#EXTINF:"):
            pending_extinf = stripped
            continue
        if stripped.startswith("#"):
            continue
        paired_entries.append((stripped, pending_extinf))
        pending_extinf = None

    lib_list = library_tracks or []
    by_abs: dict[str, Track] = {}
    by_rel: dict[str, Track] = {}
    by_name: dict[str, list[tuple[str, Track]]] = defaultdict(list)
    for track in lib_list:
        abs_norm = _normalize_for_match(track.abs_path)
        rel_norm = _normalize_for_match(track.rel_path)
        by_abs[abs_norm] = track
        by_rel[rel_norm] = track
        by_name[_basename_key(rel_norm)].append((rel_norm, track))
    for bname in by_name:
        by_name[bname].sort(key=lambda pair: len(pair[0]), reverse=True)

    playlist_dir = playlist_path.parent.resolve()
    raw_only = [raw_e for raw_e, _ in paired_entries]
    common_prefix = detect_common_path_prefix(raw_only)
    common_dir: Optional[Path] = None
    if common_prefix and common_prefix != "/":
        cand_common = Path(common_prefix.replace("\\", "/"))
        try:
            if cand_common.is_dir():
                common_dir = cand_common.resolve()
        except OSError:
            common_dir = None

    valid_fallback_base: Optional[Path] = None
    if fallback_base_dir is not None:
        try:
            if fallback_base_dir.is_dir():
                valid_fallback_base = fallback_base_dir.resolve()
        except OSError:
            valid_fallback_base = None

    preferred_roots = [library_root, valid_fallback_base, common_dir, playlist_dir]

    result: list[Track] = []
    disk_count = 0
    offline_count = 0
    remapped_count = 0

    for raw_entry, extinf_line in paired_entries:
        entry_posix = raw_entry.replace("\\", "/")
        entry_norm = _normalize_for_match(entry_posix)

        # 1. Match against scanned library if available
        found: Optional[Track] = by_abs.get(entry_norm) or by_rel.get(entry_norm)
        if found is None and lib_list:
            try:
                resolved_cand = (playlist_dir / entry_posix).resolve()
                found = by_abs.get(_normalize_for_match(resolved_cand.as_posix()))
            except OSError:
                found = None
        if found is None and lib_list:
            bname = _basename_key(entry_norm)
            candidates = by_name.get(bname, [])
            for rel_norm, cand_track in candidates:
                if entry_norm == rel_norm or entry_norm.endswith("/" + rel_norm):
                    found = cand_track
                    break
            if found is None and "/" not in entry_norm and len(candidates) == 1:
                found = candidates[0][1]

        if found is not None:
            result.append(found)
            continue

        # 2. Try reading directly from disk (absolute paths directly, relative paths against playlist_dir first)
        disk_path: Optional[Path] = None
        cand_paths: list[Path] = []
        p_raw = Path(raw_entry)
        p_posix = Path(entry_posix)
        if p_raw.is_absolute():
            cand_paths.append(p_raw)
        if p_posix.is_absolute() and p_posix != p_raw:
            cand_paths.append(p_posix)
        if not p_posix.is_absolute():
            cand_paths.append(playlist_dir / entry_posix)
        for cand_p in cand_paths:
            try:
                if cand_p.is_file():
                    disk_path = cand_p.resolve()
                    break
            except OSError:
                continue

        if disk_path is not None:
            try:
                base_root = _choose_base_root(disk_path, preferred_roots)
                result.append(read_track_metadata(disk_path, base_root))
                disk_count += 1
                continue
            except Exception:
                pass

        # 2b. Zero-scan foreign prefix fallback against local music folder
        if valid_fallback_base is not None:
            remapped_path = _resolve_foreign_path_under_base(
                entry_posix, common_prefix, valid_fallback_base
            )
            if remapped_path is not None:
                try:
                    result.append(read_track_metadata(remapped_path, valid_fallback_base))
                    disk_count += 1
                    remapped_count += 1
                    continue
                except Exception:
                    pass

        # 3. Fallback: editable offline/external-device entry with common_prefix stripped from rel_path
        dur_sec, artist, title = (0, "", "")
        if extinf_line:
            dur_sec, artist, title = _parse_extinf_line(extinf_line)
        if not title:
            title = Path(entry_posix).stem or raw_entry
        ext_fmt = Path(entry_posix).suffix.lstrip(".").upper() or "LINK"
        clean_rel = (
            _strip_prefix_from_posix(entry_posix, common_prefix)
            if common_prefix
            else entry_posix.lstrip("/")
        )
        result.append(
            Track(
                abs_path=raw_entry,
                rel_path=clean_rel,
                title=title,
                artist=artist,
                album_artist="",
                album="",
                composer="",
                genre="",
                language="",
                comment="Offline playlist entry",
                year=0,
                raw_date="",
                track_num=0,
                disc_num=0,
                fmt=ext_fmt,
                is_lossless=False,
                is_hires=False,
                bitrate=0,
                sample_rate=0,
                bit_depth=0,
                duration=dur_sec,
                size=0,
                has_cover=False,
            )
        )
        offline_count += 1

    if resolution_info is not None:
        resolution_info["remapped_count"] = remapped_count
        resolution_info["base_dir"] = (
            str(valid_fallback_base) if (valid_fallback_base and remapped_count > 0) else ""
        )
        resolution_info["foreign_prefix"] = common_prefix

    return result, disk_count, offline_count


def _validate_playlist_target(output_path: Path):
    if output_path.suffix.lower() not in {".m3u", ".m3u8"}:
        raise ValueError("Playlist file must end with .m3u or .m3u8.")


def _atomic_write_playlist_lines(dest_path: Path, lines: list[str], eol: str):
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f".{dest_path.name}.tmp.{os.getpid()}")
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(eol.join(lines) + eol)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, dest_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def build_playlist_lines(
    tracks: list[Track],
    custom_prefix: str = "",
    separator_mode: str = "auto",
    use_extinf: bool = True,
    relative_to_dir: Optional[Path] = None,
) -> list[str]:
    out_lines: list[str] = []
    if use_extinf:
        out_lines.append("#EXTM3U")
    for track in tracks:
        if use_extinf:
            out_lines.append(_format_extinf(track))
        out_lines.append(
            format_track_path(track, custom_prefix, separator_mode, relative_to_dir)
        )
    return out_lines


def _match_existing_playlist_entry(
    track: Track,
    existing_by_norm: dict[str, tuple[str, Optional[str]]],
    existing_by_bname: dict[str, list[tuple[str, str, Optional[str]]]],
) -> Optional[tuple[str, Optional[str]]]:
    """Finds the original (raw_path, extinf_line) for a track already present in a playlist."""
    abs_norm = _normalize_for_match(track.abs_path)
    if abs_norm in existing_by_norm:
        return existing_by_norm[abs_norm]
    rel_norm = _normalize_for_match(track.rel_path)
    if rel_norm in existing_by_norm:
        return existing_by_norm[rel_norm]
    bname = _basename_key(rel_norm)
    for entry_norm, raw_path, extinf in existing_by_bname.get(bname, ()):
        if entry_norm == rel_norm or entry_norm.endswith("/" + rel_norm):
            return raw_path, extinf
    return None


def build_synced_playlist_lines(
    playlist_path: Path,
    tracks: list[Track],
    custom_prefix: str = "",
    separator_mode: str = "auto",
    use_extinf: bool = True,
    relative_to_dir: Optional[Path] = None,
    preserve_existing_paths: bool = True,
) -> list[str]:
    """Builds full synced lines, optionally preserving exact paths 1-to-1 for songs already in the file."""
    if not preserve_existing_paths or not playlist_path.is_file():
        return build_playlist_lines(
            tracks=tracks,
            custom_prefix=custom_prefix,
            separator_mode=separator_mode,
            use_extinf=use_extinf,
            relative_to_dir=relative_to_dir,
        )

    existing_lines, _, _ = _read_existing_playlist_lines(playlist_path)
    existing_items: list[tuple[str, str, Optional[str]]] = []  # (entry_norm, raw_path, extinf)
    pending_extinf: Optional[str] = None
    for ln in existing_lines:
        stripped = ln.strip()
        if not stripped:
            continue
        if stripped.startswith("#EXTINF:"):
            pending_extinf = stripped
            continue
        if stripped.startswith("#"):
            continue
        existing_items.append((_normalize_for_match(stripped), stripped, pending_extinf))
        pending_extinf = None

    used_existing: set[int] = set()
    matched_for_track: dict[int, tuple[str, Optional[str]]] = {}

    # Pass 1: exact abs_path matches first (1-to-1), including relative entries resolved against playlist dir
    pl_dir = playlist_path.parent.resolve()
    by_norm_idx: dict[str, list[int]] = defaultdict(list)
    by_bname_idx: dict[str, list[int]] = defaultdict(list)
    for idx, (entry_norm, raw_p, _ext) in enumerate(existing_items):
        by_norm_idx[entry_norm].append(idx)
        by_bname_idx[_basename_key(entry_norm)].append(idx)
        raw_posix = raw_p.replace("\\", "/")
        if not _is_absolute_entry(raw_posix):
            try:
                res_norm = _normalize_for_match(str((pl_dir / raw_posix).resolve()))
                if res_norm != entry_norm:
                    by_norm_idx[res_norm].append(idx)
            except OSError:
                pass

    for t_idx, track in enumerate(tracks):
        abs_norm = _normalize_for_match(track.abs_path)
        for e_idx in by_norm_idx.get(abs_norm, ()):
            if e_idx not in used_existing:
                used_existing.add(e_idx)
                _, raw_p, orig_ext = existing_items[e_idx]
                matched_for_track[t_idx] = (raw_p, orig_ext)
                break

    # Pass 2: rel_path suffix matches for remaining unmatched tracks (1-to-1)
    for t_idx, track in enumerate(tracks):
        if t_idx in matched_for_track:
            continue
        rel_norm = _normalize_for_match(track.rel_path)
        found_e_idx: Optional[int] = None
        for e_idx in by_norm_idx.get(rel_norm, ()):
            if e_idx not in used_existing:
                found_e_idx = e_idx
                break
        if found_e_idx is None:
            bname = _basename_key(rel_norm)
            for e_idx in by_bname_idx.get(bname, ()):
                if e_idx in used_existing:
                    continue
                entry_norm = existing_items[e_idx][0]
                if entry_norm == rel_norm or entry_norm.endswith("/" + rel_norm):
                    found_e_idx = e_idx
                    break
        if found_e_idx is not None:
            used_existing.add(found_e_idx)
            _, raw_p, orig_ext = existing_items[found_e_idx]
            matched_for_track[t_idx] = (raw_p, orig_ext)

    out_lines: list[str] = []
    if use_extinf:
        out_lines.append("#EXTM3U")
    for t_idx, track in enumerate(tracks):
        matched = matched_for_track.get(t_idx)
        if matched is not None:
            raw_path, orig_extinf = matched
            if use_extinf:
                out_lines.append(orig_extinf or _format_extinf(track))
            out_lines.append(raw_path)
        else:
            if use_extinf:
                out_lines.append(_format_extinf(track))
            out_lines.append(
                format_track_path(track, custom_prefix, separator_mode, relative_to_dir)
            )
    return out_lines


def analyze_playlist_sync(
    playlist_path: Path,
    tracks: list[Track],
    custom_prefix: str = "",
    separator_mode: str = "auto",
    use_extinf: bool = True,
    use_crlf: bool = False,
    relative_to_dir: Optional[Path] = None,
    preserve_existing_paths: bool = True,
) -> dict:
    """Compares full synced playlist output against an existing .m3u/.m3u8 file."""
    existing_lines, detected_eol, _ = _read_existing_playlist_lines(playlist_path)
    trimmed_existing = list(existing_lines)
    while trimmed_existing and not trimmed_existing[-1].strip():
        trimmed_existing.pop()

    existing_entries = [
        _normalize_for_match(ln)
        for ln in trimmed_existing
        if ln.strip() and not ln.strip().startswith("#")
    ]
    target_lines = build_synced_playlist_lines(
        playlist_path=playlist_path,
        tracks=tracks,
        custom_prefix=custom_prefix,
        separator_mode=separator_mode,
        use_extinf=use_extinf,
        relative_to_dir=relative_to_dir,
        preserve_existing_paths=preserve_existing_paths,
    )
    new_entries = [
        _normalize_for_match(ln)
        for ln in target_lines
        if ln.strip() and not ln.strip().startswith("#")
    ]

    old_counts = Counter(existing_entries)
    new_counts = Counter(new_entries)
    added_count = sum((new_counts - old_counts).values())
    removed_count = sum((old_counts - new_counts).values())
    reordered = (
        added_count == 0
        and removed_count == 0
        and existing_entries != new_entries
    )
    eol_changed = (detected_eol == "\r\n") != use_crlf
    has_any_change = (trimmed_existing != target_lines) or eol_changed
    format_changed = has_any_change and (existing_entries == new_entries)

    return {
        "existing_count": len(existing_entries),
        "new_total": len(new_entries),
        "added_count": added_count,
        "removed_count": removed_count,
        "reordered": reordered,
        "format_changed": format_changed,
        "has_any_change": has_any_change,
    }


def create_playlist(
    output_path: Path,
    tracks: list[Track],
    library_root: Optional[Path] = None,
    custom_prefix: str = "",
    separator_mode: str = "auto",
    use_extinf: bool = True,
    use_crlf: bool = False,
    relative_to_dir: Optional[Path] = None,
):
    _validate_playlist_target(output_path)
    eol = "\r\n" if use_crlf else "\n"
    out_lines = build_playlist_lines(
        tracks=tracks,
        custom_prefix=custom_prefix,
        separator_mode=separator_mode,
        use_extinf=use_extinf,
        relative_to_dir=relative_to_dir,
    )
    _atomic_write_playlist_lines(output_path, out_lines, eol)


def sync_playlist(
    playlist_path: Path,
    tracks: list[Track],
    library_root: Optional[Path] = None,
    custom_prefix: str = "",
    separator_mode: str = "auto",
    use_extinf: bool = True,
    use_crlf: bool = False,
    relative_to_dir: Optional[Path] = None,
    preserve_existing_paths: bool = True,
):
    """Rewrites playlist_path atomically with the exact current tracklist and format."""
    _validate_playlist_target(playlist_path)
    eol = "\r\n" if use_crlf else "\n"
    out_lines = build_synced_playlist_lines(
        playlist_path=playlist_path,
        tracks=tracks,
        custom_prefix=custom_prefix,
        separator_mode=separator_mode,
        use_extinf=use_extinf,
        relative_to_dir=relative_to_dir,
        preserve_existing_paths=preserve_existing_paths,
    )
    _atomic_write_playlist_lines(playlist_path, out_lines, eol)


def append_to_playlist(
    playlist_path: Path,
    new_tracks: list[Track],
    library_root: Optional[Path] = None,
    custom_prefix: str = "",
    separator_mode: str = "auto",
    use_extinf: bool = True,
    use_crlf: bool = False,
    relative_to_dir: Optional[Path] = None,
):
    _validate_playlist_target(playlist_path)
    if not new_tracks:
        return

    existing_lines, detected_eol, _ = _read_existing_playlist_lines(playlist_path)
    eol = "\r\n" if use_crlf else detected_eol

    # Strip trailing blank lines cleanly before appending
    while existing_lines and not existing_lines[-1].strip():
        existing_lines.pop()

    for track in new_tracks:
        if use_extinf:
            existing_lines.append(_format_extinf(track))
        existing_lines.append(
            format_track_path(track, custom_prefix, separator_mode, relative_to_dir)
        )

    _atomic_write_playlist_lines(playlist_path, existing_lines, eol)


def _is_absolute_entry(path_posix: str) -> bool:
    return (
        path_posix.startswith("/")
        or bool(re.match(r"^[A-Za-z]:/", path_posix))
        or bool(re.match(r"^[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}/", path_posix))
    )


def _collapse_posix_slashes(path_posix: str) -> str:
    if path_posix.startswith("//"):
        return "//" + re.sub(r"/+", "/", path_posix[2:])
    return re.sub(r"/+", "/", path_posix)


def detect_common_path_prefix(entries: list[str]) -> str:
    """Finds the longest common directory prefix across absolute playlist entries."""
    if not entries:
        return ""

    dominant_sep = "\\" if any("\\" in e for e in entries) and not any("/" in e for e in entries) else "/"
    split_dirs: list[list[str]] = []
    for raw in entries:
        norm = _collapse_posix_slashes(raw.strip().replace("\\", "/"))
        if "/" not in norm or not _is_absolute_entry(norm):
            return ""
        parent = norm.rsplit("/", 1)[0]
        parts = [p for p in parent.split("/") if p != ""]
        if norm.startswith("//"):
            parts = ["", ""] + parts
        elif norm.startswith("/"):
            parts = [""] + parts
        split_dirs.append(parts)

    common = split_dirs[0]
    for parts in split_dirs[1:]:
        limit = min(len(common), len(parts))
        idx = 0
        while idx < limit and common[idx] == parts[idx]:
            idx += 1
        common = common[:idx]
        if not common:
            return ""

    if common == [""]:
        return "/"
    if common == ["", ""]:
        return dominant_sep * 2
    joined = dominant_sep.join(common)
    return joined


def inspect_playlist_entries(playlist_path: Path) -> dict:
    """Reads an existing .m3u/.m3u8 file without requiring a scanned library."""
    lines, line_ending, has_extinf = _read_existing_playlist_lines(playlist_path)
    entries = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]

    detected_sep = "auto"
    for entry in entries:
        if "\\" in entry:
            detected_sep = "\\"
            break
        if "/" in entry:
            detected_sep = "/"
            break

    return {
        "entries": entries,
        "entry_count": len(entries),
        "common_prefix": detect_common_path_prefix(entries),
        "separator": detected_sep,
        "use_crlf": line_ending == "\r\n",
        "has_extinf": has_extinf,
    }


def _resolve_rewrite_separator(entry: str, new_prefix: str, separator_mode: str) -> str:
    if separator_mode in {"/", "\\"}:
        return separator_mode
    if "\\" in new_prefix:
        return "\\"
    if "/" in new_prefix:
        return "/"
    if "\\" in entry and "/" not in entry:
        return "\\"
    return "/"


def rewrite_playlist_entry(
    entry: str,
    old_prefix: str,
    new_prefix: str,
    separator_mode: str = "auto",
    case_insensitive: bool = False,
) -> tuple[str, bool]:
    """Rewrites a single playlist path entry. Returns (new_entry, matched_or_changed)."""
    raw = entry.strip()
    if not raw:
        return raw, False

    sep = _resolve_rewrite_separator(raw, new_prefix, separator_mode)
    old_raw = _collapse_posix_slashes(old_prefix.strip().replace("\\", "/"))
    old_is_root = old_raw == "/"
    old_clean = "/" if old_is_root else old_raw.rstrip("/")

    new_raw = new_prefix.strip()
    new_posix = _collapse_posix_slashes(new_raw.replace("\\", "/"))
    new_is_root = new_posix == "/"
    new_clean = "" if new_is_root else new_raw.rstrip("/\\")

    raw_posix = _collapse_posix_slashes(raw.replace("\\", "/"))

    if not old_clean:
        if new_is_root:
            rel_part = raw_posix.lstrip("/").replace("/", sep)
            rewritten = f"{sep}{rel_part}"
            return rewritten, rewritten != raw
        if new_clean:
            rel_part = raw_posix.lstrip("/").replace("/", sep)
            new_norm = new_clean.replace("/", sep).replace("\\", sep)
            rewritten = f"{new_norm}{sep}{rel_part}"
            return rewritten, rewritten != raw
        rewritten = raw_posix.replace("/", sep)
        return rewritten, rewritten != raw

    cmp_entry = raw_posix.lower() if case_insensitive else raw_posix
    cmp_old = old_clean.lower() if case_insensitive else old_clean

    if old_is_root:
        if not cmp_entry.startswith("/"):
            return raw, False
        remainder = raw_posix.lstrip("/")
    elif cmp_entry == cmp_old:
        remainder = ""
    elif cmp_entry.startswith(cmp_old + "/"):
        remainder = raw_posix[len(old_clean) + 1 :]
    else:
        return raw, False

    rel_part = remainder.lstrip("/").replace("/", sep)
    if new_is_root:
        rewritten = f"{sep}{rel_part}" if rel_part else sep
    elif new_clean:
        new_norm = new_clean.replace("/", sep).replace("\\", sep)
        rewritten = f"{new_norm}{sep}{rel_part}" if rel_part else new_norm
    else:
        rewritten = rel_part

    return rewritten, rewritten != raw


def rewrite_playlist_lines(
    lines: list[str],
    old_prefix: str,
    new_prefix: str,
    separator_mode: str = "auto",
    case_insensitive: bool = False,
) -> tuple[list[str], dict]:
    """Rewrites path entries in playlist lines while preserving comments/metadata."""
    out_lines: list[str] = []
    total = 0
    changed = 0
    unchanged = 0
    samples: list[tuple[str, str, bool]] = []

    for ln in lines:
        stripped = ln.strip()
        if not stripped or stripped.startswith("#"):
            out_lines.append(ln)
            continue

        total += 1
        new_entry, did_change = rewrite_playlist_entry(
            stripped,
            old_prefix=old_prefix,
            new_prefix=new_prefix,
            separator_mode=separator_mode,
            case_insensitive=case_insensitive,
        )
        if did_change and new_entry != stripped:
            changed += 1
        else:
            unchanged += 1
        if len(samples) < 6:
            samples.append((stripped, new_entry, did_change and new_entry != stripped))
        out_lines.append(new_entry)

    return out_lines, {
        "total": total,
        "changed": changed,
        "unchanged": unchanged,
        "samples": samples,
    }


def save_rewritten_playlist(
    source_path: Path,
    dest_path: Path,
    old_prefix: str,
    new_prefix: str,
    separator_mode: str = "auto",
    use_crlf: bool = False,
    case_insensitive: bool = False,
) -> dict:
    """Rewrites playlist paths and atomically writes the result to dest_path."""
    _validate_playlist_target(dest_path)
    lines, _, _ = _read_existing_playlist_lines(source_path)
    out_lines, stats = rewrite_playlist_lines(
        lines,
        old_prefix=old_prefix,
        new_prefix=new_prefix,
        separator_mode=separator_mode,
        case_insensitive=case_insensitive,
    )
    eol = "\r\n" if use_crlf else "\n"
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f".{dest_path.name}.tmp.{os.getpid()}")
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(eol.join(out_lines) + eol)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, dest_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return stats


# ---------------------------------------------------------------------------
# Playlist Path Refresh & Repair Engine (4-Tier Matcher + Atomic Writer)
# ---------------------------------------------------------------------------

_LEADING_TRACK_NUM_RE = re.compile(
    r"^\s*(?:(?:disc|cd)\s*\d+\s*[-_.\s]+)?(?:\d{1,2}\s*[-_]\s*)?\d{1,3}\s*(?:[-._)]|\s+)\s*",
    re.IGNORECASE,
)


@dataclass
class PlaylistRepairEntry:
    index: int  # 1-based track entry index in the playlist
    raw_path: str
    extinf_line: Optional[str]
    status: str  # "ok", "moved_exact", "matched_high", "matched_fuzzy", "missing"
    matched_track: Optional[Track]
    score: float
    candidates: list[tuple[Track, float]] = field(default_factory=list)
    reason: str = ""
    extinf_outdated: bool = False


@dataclass
class PlaylistRepairAnalysis:
    playlist_path: Path
    entries: list[PlaylistRepairEntry]
    path_style: str  # "absolute", "custom_prefix", "relative_to_file", "relative_to_library"
    prefix: str
    separator: str
    use_crlf: bool
    has_extinf: bool
    library_root: Optional[Path] = None

    def format_description(self) -> str:
        sep_disp = self.separator if self.separator in {"/", "\\"} else "/"
        eol_disp = "CRLF" if self.use_crlf else "LF"
        ext_disp = " · #EXTINF" if self.has_extinf else ""
        if self.path_style == "absolute":
            return f"Absolute paths ({sep_disp}) · {eol_disp}{ext_disp}"
        if self.path_style == "custom_prefix":
            return f"Prefix: {self.prefix} ({sep_disp}) · {eol_disp}{ext_disp}"
        if self.path_style == "relative_to_file":
            return f"Relative to playlist ({sep_disp}) · {eol_disp}{ext_disp}"
        return f"Relative to library ({sep_disp}) · {eol_disp}{ext_disp}"


def _extract_path_hints(raw_path: str) -> dict:
    """Extracts filename stem, extension, title/artist guesses, and parent folders from a raw entry."""
    norm_posix = _collapse_posix_slashes(raw_path.strip().replace("\\", "/"))
    parts = [p for p in norm_posix.split("/") if p and p != "."]
    filename = parts[-1] if parts else norm_posix
    p_name = Path(filename)
    stem = p_name.stem
    ext = p_name.suffix.lstrip(".").lower()

    parent_dir = parts[-2] if len(parts) >= 2 else ""
    grandparent_dir = parts[-3] if len(parts) >= 3 else ""
    # Skip generic root-like folder names
    if parent_dir.endswith(":") or parent_dir.lower() in {"music", "audio", "songs", "tracks", "downloads"}:
        parent_dir = ""
    if grandparent_dir.endswith(":") or grandparent_dir.lower() in {"music", "audio", "songs", "tracks", "downloads", "home", "users"}:
        grandparent_dir = ""

    cleaned_stem = _LEADING_TRACK_NUM_RE.sub("", stem).strip() or stem.strip()
    stem_parts = [seg.strip() for seg in cleaned_stem.split(" - ") if seg.strip()]

    title_guesses: list[str] = []
    artist_guesses: list[str] = []
    if len(stem_parts) >= 2:
        # Support both "Title - Artist" (Riffle Tag->File default) and "Artist - Title"
        title_guesses.append(stem_parts[0])
        title_guesses.append(stem_parts[-1])
        artist_guesses.append(stem_parts[-1])
        artist_guesses.append(stem_parts[0])
        if len(stem_parts) >= 3:
            title_guesses.append(stem_parts[1])
    elif cleaned_stem:
        title_guesses.append(cleaned_stem)

    if grandparent_dir:
        artist_guesses.append(grandparent_dir)

    return {
        "filename": filename.lower(),
        "stem": stem.lower(),
        "ext": ext,
        "parent_dir": parent_dir,
        "grandparent_dir": grandparent_dir,
        "title_guesses": title_guesses,
        "artist_guesses": artist_guesses,
    }


@dataclass(slots=True)
class _IndexedTrack:
    track: Track
    title_norm: str
    title_tokens: frozenset[str]
    artists: tuple[tuple[str, str, frozenset[str]], ...]  # (full_norm, prim_norm, tokens)
    album_norm: str
    ext: str
    quality: tuple[int, int, int]


def _build_indexed_tracks(
    library_tracks: list[Track],
) -> tuple[list[_IndexedTrack], dict[str, list[int]], dict[str, list[int]]]:
    """Precomputes normalized text & inverted token indices once per library scan."""
    indexed: list[_IndexedTrack] = []
    by_title_norm: dict[str, list[int]] = defaultdict(list)
    by_token: dict[str, list[int]] = defaultdict(list)

    for idx, trk in enumerate(library_tracks):
        t_norm = normalize_core_title(trk.title) or normalize_match_text(trk.title)
        t_toks = frozenset(tok for tok in t_norm.split() if len(tok) >= 2)

        art_entries: list[tuple[str, str, frozenset[str]]] = []
        all_art_toks: set[str] = set()
        for raw_a in (trk.artist, trk.album_artist):
            if not raw_a:
                continue
            a_full = normalize_match_text(raw_a)
            if not a_full:
                continue
            a_prim = _primary_artist(raw_a)
            a_toks = frozenset(_artist_tokens(raw_a))
            art_entries.append((a_full, a_prim, a_toks))
            all_art_toks.update(a_toks)

        alb_norm = normalize_match_text(trk.album) if trk.album else ""
        ext = Path(trk.abs_path).suffix.lstrip(".").lower()

        indexed.append(
            _IndexedTrack(
                track=trk,
                title_norm=t_norm,
                title_tokens=t_toks,
                artists=tuple(art_entries),
                album_norm=alb_norm,
                ext=ext,
                quality=_quality_rank(trk),
            )
        )
        if t_norm:
            by_title_norm[t_norm].append(idx)
        for tok in t_toks | all_art_toks:
            by_token[tok].append(idx)

    return indexed, by_title_norm, by_token


def _prepare_query_hints(
    hints: dict,
    ext_title: str,
    ext_artist: str,
) -> tuple[list[str], list[tuple[str, str, frozenset[str]]], str, set[str]]:
    """Precomputes normalized title/artist/album query hints once per broken entry."""
    title_queries: list[str] = []
    query_tokens: set[str] = set()
    if ext_title:
        t_norm = normalize_core_title(ext_title) or normalize_match_text(ext_title)
        if t_norm:
            title_queries.append(t_norm)
            query_tokens.update(tok for tok in t_norm.split() if len(tok) >= 2)
    for g in hints["title_guesses"]:
        g_norm = normalize_core_title(g) or normalize_match_text(g)
        if g_norm and g_norm not in title_queries:
            title_queries.append(g_norm)
            query_tokens.update(tok for tok in g_norm.split() if len(tok) >= 2)

    artist_queries: list[tuple[str, str, frozenset[str]]] = []
    seen_aq: set[str] = set()
    for aq in ([ext_artist] if ext_artist else []) + list(hints["artist_guesses"]):
        if not aq:
            continue
        aq_full = normalize_match_text(aq)
        if not aq_full or aq_full in seen_aq:
            continue
        seen_aq.add(aq_full)
        aq_prim = _primary_artist(aq)
        aq_toks = frozenset(_artist_tokens(aq))
        artist_queries.append((aq_full, aq_prim, aq_toks))
        query_tokens.update(aq_toks)

    parent_norm = normalize_match_text(hints["parent_dir"]) if hints["parent_dir"] else ""
    return title_queries, artist_queries, parent_norm, query_tokens


_PLACEHOLDER_ARTISTS = frozenset(
    {
        "unknown",
        "unknown artist",
        "various",
        "various artists",
        "va",
        "v a",
        "artist",
        "none",
    }
)

_ARTIST_CONFLICT_STOP_WORDS = frozenset({"the", "and", "feat", "ft", "featuring"})

_GENERIC_HINT_FOLDERS = frozenset(
    {
        "music",
        "audio",
        "songs",
        "tracks",
        "downloads",
        "download",
        "unsorted",
        "misc",
        "new folder",
        "library",
        "flac",
        "mp3",
        "lossless",
        "albums",
        "singles",
        "home",
        "users",
        "sdcard",
        "storage",
        "emulated",
        "internal",
        "external",
    }
)


def _artist_strings_compatible(a_norm: str, b_norm: str) -> bool:
    """Returns True if two normalized artist strings represent the same artist (allowing feats/typos)."""
    if not a_norm or not b_norm:
        return True
    if a_norm == b_norm or a_norm.replace(" ", "") == b_norm.replace(" ", ""):
        return True
    ta = {tok for tok in a_norm.split() if tok not in _ARTIST_CONFLICT_STOP_WORDS} or set(a_norm.split())
    tb = {tok for tok in b_norm.split() if tok not in _ARTIST_CONFLICT_STOP_WORDS} or set(b_norm.split())
    if not ta or not tb:
        return True
    if ta == tb or ta.issubset(tb) or tb.issubset(ta):
        return True
    diff_a = " ".join(sorted(ta - tb))
    diff_b = " ".join(sorted(tb - ta))
    return difflib.SequenceMatcher(None, diff_a, diff_b).ratio() >= 0.72


def _has_artist_conflict(
    ext_artist: str,
    cand_artists: tuple[tuple[str, str, frozenset[str]], ...],
) -> bool:
    """Returns True when ext_artist and candidate tags have real, incompatible artist names."""
    aq_full = normalize_match_text(ext_artist)
    if not aq_full or aq_full in _PLACEHOLDER_ARTISTS:
        return False
    # Ignore 1-2 digit track-number prefixes misparsed as artist (e.g. "#EXTINF:200,01 - Song Title")
    if aq_full.isdigit() and len(aq_full) <= 2:
        return False
    aq_prim = _primary_artist(ext_artist)
    real_cands = [
        (la_full, la_prim)
        for la_full, la_prim, _la_toks in cand_artists
        if la_full and la_full not in _PLACEHOLDER_ARTISTS
    ]
    if not real_cands:
        return False
    for la_full, la_prim in real_cands:
        if _artist_strings_compatible(aq_full, la_full):
            return False
        if aq_prim and la_prim and _artist_strings_compatible(aq_prim, la_prim):
            return False
    return True


def _detect_candidate_conflict(
    ext_artist: str,
    ext_title: str,
    ext_dur: int,
    hints: dict,
    cand: _IndexedTrack,
) -> Optional[str]:
    """Cross-checks a filename/stem candidate against #EXTINF metadata and folder hints.

    Returns a conflict tag ('artist', 'title', 'duration', 'folder') or None if compatible.
    """
    if ext_artist and _has_artist_conflict(ext_artist, cand.artists):
        return "artist"

    if ext_title and cand.title_norm:
        q_title = normalize_core_title(ext_title) or normalize_match_text(ext_title)
        if q_title and q_title != cand.title_norm:
            if q_title not in cand.title_norm and cand.title_norm not in q_title:
                if difflib.SequenceMatcher(None, q_title, cand.title_norm).ratio() < 0.45:
                    return "title"

    if ext_dur > 0 and cand.track.duration > 0 and abs(ext_dur - cand.track.duration) > 30:
        cand_rel_norm = normalize_match_text(cand.track.rel_path)
        ext_a_norm = normalize_match_text(ext_artist) if ext_artist else ""
        artist_confirmed = bool(
            ext_a_norm
            and (
                (cand.artists and not _has_artist_conflict(ext_artist, cand.artists))
                or ext_a_norm in cand_rel_norm
            )
        )
        q_title_words = (normalize_core_title(ext_title) or normalize_match_text(ext_title)).split() if ext_title else []
        if not artist_confirmed and len(q_title_words) <= 2:
            return "duration"

    if not ext_artist and not ext_title:
        parent_norm = normalize_match_text(hints["parent_dir"]) if hints["parent_dir"] else ""
        grand_norm = normalize_match_text(hints["grandparent_dir"]) if hints["grandparent_dir"] else ""
        if (
            parent_norm
            and grand_norm
            and parent_norm not in _GENERIC_HINT_FOLDERS
            and grand_norm not in _GENERIC_HINT_FOLDERS
        ):
            cand_rel_parts = [
                p for p in _collapse_posix_slashes(cand.track.rel_path.replace("\\", "/")).split("/") if p
            ]
            cand_parent = normalize_match_text(cand_rel_parts[-2]) if len(cand_rel_parts) >= 2 else ""
            cand_grand = normalize_match_text(cand_rel_parts[-3]) if len(cand_rel_parts) >= 3 else ""

            artist_ok = (
                (not cand.artists and not cand_grand)
                or (bool(cand.artists) and not _has_artist_conflict(hints["grandparent_dir"], cand.artists))
                or (bool(cand_grand) and _artist_strings_compatible(grand_norm, cand_grand))
            )
            album_ok = (
                (not cand.album_norm and not cand_parent)
                or (bool(cand.album_norm) and _artist_strings_compatible(parent_norm, cand.album_norm))
                or (bool(cand_parent) and _artist_strings_compatible(parent_norm, cand_parent))
            )
            if not artist_ok and not album_ok:
                return "folder"

    return None


def _score_indexed_candidate(
    title_queries: list[str],
    artist_queries: list[tuple[str, str, frozenset[str]]],
    parent_norm: str,
    old_ext: str,
    ext_dur: int,
    cand: _IndexedTrack,
    ext_artist: str = "",
) -> float:
    """Scores how well a pre-indexed library Track matches pre-normalized query hints (0.0 - 1.0)."""
    loc_title = cand.title_norm
    if not loc_title or not title_queries:
        return 0.0

    title_sim = 0.0
    for q in title_queries:
        if q == loc_title:
            title_sim = 1.0
            break
        sm = difflib.SequenceMatcher(None, q, loc_title)
        if sm.quick_ratio() <= title_sim:
            continue
        sim = sm.ratio()
        if sim > title_sim:
            title_sim = sim

    real_artist_queries = [
        item for item in artist_queries if item[0] and item[0] not in _PLACEHOLDER_ARTISTS
    ]
    real_cand_artists = [
        item for item in cand.artists if item[0] and item[0] not in _PLACEHOLDER_ARTISTS
    ]
    if not real_artist_queries or not real_cand_artists:
        artist_sim = 0.45
    else:
        artist_sim = 0.0
        for aq_full, aq_prim, aq_toks in real_artist_queries:
            for la_full, la_prim, la_toks in real_cand_artists:
                if aq_full == la_full or (aq_prim and aq_prim == la_prim):
                    artist_sim = 1.0
                    break
                if not _artist_strings_compatible(aq_full, la_full) and not (
                    aq_prim and la_prim and _artist_strings_compatible(aq_prim, la_prim)
                ):
                    continue
                tok_ov = (
                    len(aq_toks & la_toks) / max(1, min(len(aq_toks), len(la_toks)))
                    if aq_toks and la_toks
                    else 0.0
                )
                cand_a_sim = tok_ov * 0.92
                if cand_a_sim < 0.95:
                    sm_full = difflib.SequenceMatcher(None, aq_full, la_full)
                    if sm_full.quick_ratio() > cand_a_sim:
                        cand_a_sim = max(cand_a_sim, sm_full.ratio())
                    if aq_prim and la_prim:
                        sm_prim = difflib.SequenceMatcher(None, aq_prim, la_prim)
                        if sm_prim.quick_ratio() > cand_a_sim:
                            cand_a_sim = max(cand_a_sim, sm_prim.ratio())
                if cand_a_sim > artist_sim:
                    artist_sim = cand_a_sim
            if artist_sim >= 1.0:
                break

    if parent_norm and cand.album_norm:
        if (
            parent_norm == cand.album_norm
            or parent_norm in cand.album_norm
            or cand.album_norm in parent_norm
        ):
            album_sim = 1.0
        elif _artist_strings_compatible(parent_norm, cand.album_norm):
            album_sim = difflib.SequenceMatcher(None, parent_norm, cand.album_norm).ratio()
        else:
            album_sim = 0.0
    else:
        album_sim = 0.35

    dur_adj = 0.0
    cand_dur = cand.track.duration
    if ext_dur > 0 and cand_dur > 0:
        diff = abs(ext_dur - cand_dur)
        if diff <= 3:
            dur_adj = 0.12
        elif diff <= 8:
            dur_adj = 0.07
        elif diff <= 20:
            dur_adj = 0.0
        elif diff > 30:
            dur_adj = -0.12
    else:
        dur_adj = 0.03

    ext_bonus = 0.03 if (old_ext and cand.ext and old_ext == cand.ext) else 0.0
    score = 0.50 * title_sim + 0.28 * artist_sim + 0.10 * album_sim + dur_adj + ext_bonus
    if ext_artist and _has_artist_conflict(ext_artist, cand.artists):
        score = min(score * 0.45, 0.44)
    return max(0.0, min(1.0, score))


def _detect_repair_path_style(
    playlist_path: Path,
    raw_entries: list[str],
    library_tracks: list[Track],
    library_root: Optional[Path],
) -> tuple[str, str, str, bool, bool]:
    """Detects (path_style, prefix, separator, use_crlf, has_extinf) for a playlist."""
    settings = detect_playlist_settings(playlist_path, library_tracks, library_root=library_root)
    prefix = str(settings.get("prefix") or "").strip()
    sep = str(settings.get("separator") or "auto")
    use_crlf = bool(settings.get("use_crlf", False))
    has_extinf = bool(settings.get("use_extinf", False))
    rel_to_file = bool(settings.get("relative_to_file", False))

    if rel_to_file:
        return "relative_to_file", "", sep, use_crlf, has_extinf

    lib_root_resolved = library_root.resolve() if library_root and library_root.exists() else None
    lib_root_norm = _normalize_for_match(lib_root_resolved.as_posix()).rstrip("/") if lib_root_resolved else ""

    any_abs = any(
        _is_absolute_entry(_collapse_posix_slashes(e.strip().replace("\\", "/")))
        for e in raw_entries
    )

    if prefix:
        pref_norm = _normalize_for_match(prefix).rstrip("/")
        if lib_root_norm and pref_norm == lib_root_norm:
            return "absolute", str(lib_root_resolved), sep, use_crlf, has_extinf
        if lib_root_norm and pref_norm.startswith(lib_root_norm + "/"):
            # Common prefix was a subfolder inside library_root (e.g. single-artist playlist)
            return "absolute", str(lib_root_resolved), sep, use_crlf, has_extinf
        return "custom_prefix", prefix, sep, use_crlf, has_extinf

    if any_abs:
        if lib_root_resolved is not None:
            return "absolute", str(lib_root_resolved), sep, use_crlf, has_extinf
        return "absolute", "", sep, use_crlf, has_extinf

    return "relative_to_library", "", sep, use_crlf, has_extinf


def format_repaired_track_path(track: Track, analysis: PlaylistRepairAnalysis) -> str:
    """Formats a matched library Track using the playlist's detected path style."""
    if analysis.path_style == "relative_to_file":
        return format_track_path(
            track,
            custom_prefix="",
            separator_mode=analysis.separator,
            relative_to_dir=analysis.playlist_path.parent.resolve(),
        )
    if analysis.path_style == "absolute":
        if analysis.prefix:
            return format_track_path(
                track,
                custom_prefix=analysis.prefix,
                separator_mode=analysis.separator,
            )
        sep = resolve_separator(track.abs_path, analysis.separator)
        return track.abs_path.replace("/", sep).replace("\\", sep)
    if analysis.path_style == "custom_prefix":
        return format_track_path(
            track,
            custom_prefix=analysis.prefix,
            separator_mode=analysis.separator,
        )
    return format_track_path(
        track,
        custom_prefix="",
        separator_mode=analysis.separator,
    )


def analyze_playlist_repair(
    playlist_path: Path,
    library_tracks: list[Track],
    move_map: Optional[dict[str, str]] = None,
    library_root: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> PlaylistRepairAnalysis:
    """Analyzes every entry in an existing .m3u/.m3u8 using a 4-tier relinking strategy."""
    lines, _, _ = _read_existing_playlist_lines(playlist_path)
    paired_entries: list[tuple[str, Optional[str]]] = []
    pending_extinf: Optional[str] = None
    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            continue
        if stripped.startswith("#EXTINF:"):
            pending_extinf = stripped
            continue
        if stripped.startswith("#"):
            continue
        paired_entries.append((stripped, pending_extinf))
        pending_extinf = None

    raw_only = [raw_e for raw_e, _ in paired_entries]
    path_style, prefix, sep, use_crlf, has_extinf = _detect_repair_path_style(
        playlist_path, raw_only, library_tracks, library_root
    )

    # Index scanned library tracks in O(N)
    by_abs: dict[str, Track] = {}
    by_rel: dict[str, Track] = {}
    by_name: dict[str, list[tuple[str, Track]]] = defaultdict(list)
    by_stem: dict[str, list[Track]] = defaultdict(list)
    track_idx_by_abs: dict[str, int] = {}
    for t_i, trk in enumerate(library_tracks):
        abs_norm = _normalize_for_match(trk.abs_path)
        rel_norm = _normalize_for_match(trk.rel_path)
        bname = _basename_key(rel_norm)
        by_abs[abs_norm] = trk
        by_rel[rel_norm] = trk
        track_idx_by_abs[abs_norm] = t_i
        by_name[bname].append((rel_norm, trk))
        by_stem[Path(bname).stem.lower()].append(trk)
    for bname in by_name:
        by_name[bname].sort(key=lambda pair: len(pair[0]), reverse=True)

    # Lazily build normalized fuzzy index only if any entry actually needs Tier 3/4 scoring
    indexed_tracks: Optional[list[_IndexedTrack]] = None
    by_title_norm: dict[str, list[int]] = {}
    by_token: dict[str, list[int]] = {}

    def _ensure_fuzzy_index():
        nonlocal indexed_tracks, by_title_norm, by_token
        if indexed_tracks is None:
            indexed_tracks, by_title_norm, by_token = _build_indexed_tracks(library_tracks)

    # Index session move_map (both normalized abs_path and relative path if library_root known)
    move_by_abs: dict[str, str] = {}
    move_by_rel: dict[str, str] = {}
    lib_root_res = library_root.resolve() if library_root and library_root.exists() else None
    lib_root_norm = _normalize_for_match(lib_root_res.as_posix()).rstrip("/") if lib_root_res else ""
    if move_map:
        for old_p, new_p in move_map.items():
            old_norm = _normalize_for_match(old_p)
            new_norm = _normalize_for_match(new_p)
            move_by_abs[old_norm] = new_norm
            if lib_root_norm and old_norm.startswith(lib_root_norm + "/"):
                move_by_rel[old_norm[len(lib_root_norm) + 1 :]] = new_norm

    def _follow_move(start_key: str, table: dict[str, str]) -> Optional[str]:
        cur = table.get(start_key)
        if not cur:
            return None
        seen = {start_key}
        while cur in move_by_abs and cur not in seen:
            seen.add(cur)
            cur = move_by_abs[cur]
        return cur

    playlist_dir = playlist_path.parent.resolve()
    results: list[PlaylistRepairEntry] = []
    total_entries = len(paired_entries)
    if progress_cb is not None:
        progress_cb(0, max(1, total_entries))

    for idx, (raw_entry, extinf_line) in enumerate(paired_entries, start=1):
        if progress_cb is not None and (idx == 1 or idx % 5 == 0 or idx == total_entries):
            progress_cb(idx, max(1, total_entries))
        entry_posix = raw_entry.replace("\\", "/")
        entry_norm = _normalize_for_match(entry_posix)

        # --- Tier 1: Still Valid (ok) ---
        valid_track: Optional[Track] = by_abs.get(entry_norm) or by_rel.get(entry_norm)
        if valid_track is None:
            try:
                resolved_cand = (playlist_dir / entry_posix).resolve()
                valid_track = by_abs.get(_normalize_for_match(resolved_cand.as_posix()))
            except OSError:
                valid_track = None
        if valid_track is None and path_style == "custom_prefix":
            bname = _basename_key(entry_norm)
            for rel_norm, cand_trk in by_name.get(bname, ()):
                if entry_norm == rel_norm or entry_norm.endswith("/" + rel_norm):
                    valid_track = cand_trk
                    break

        if valid_track is not None:
            ext_outdated = False
            if has_extinf:
                expected_ext = _format_extinf(valid_track)
                ext_outdated = extinf_line is None or extinf_line.strip() != expected_ext
            results.append(
                PlaylistRepairEntry(
                    index=idx,
                    raw_path=raw_entry,
                    extinf_line=extinf_line,
                    status="ok",
                    matched_track=valid_track,
                    score=1.0,
                    candidates=[(valid_track, 1.0)],
                    reason="#EXTINF outdated" if ext_outdated else "Valid in library",
                    extinf_outdated=ext_outdated,
                )
            )
            continue

        # Also check if raw_entry still exists directly on disk (outside scanned library)
        disk_exists = False
        cand_paths: list[Path] = []
        p_raw = Path(raw_entry)
        p_posix = Path(entry_posix)
        if p_raw.is_absolute():
            cand_paths.append(p_raw)
        if p_posix.is_absolute() and p_posix != p_raw:
            cand_paths.append(p_posix)
        if not p_posix.is_absolute():
            cand_paths.append(playlist_dir / entry_posix)
        for cand_p in cand_paths:
            try:
                if cand_p.is_file():
                    disk_exists = True
                    break
            except OSError:
                continue
        if disk_exists:
            results.append(
                PlaylistRepairEntry(
                    index=idx,
                    raw_path=raw_entry,
                    extinf_line=extinf_line,
                    status="ok",
                    matched_track=None,
                    score=1.0,
                    candidates=[],
                    reason="Valid on disk",
                )
            )
            continue

        # --- Tier 2: Exact Move History (moved_exact, 100%) ---
        moved_target_norm: Optional[str] = None
        if move_by_abs:
            moved_target_norm = _follow_move(entry_norm, move_by_abs)
            if moved_target_norm is None:
                try:
                    rel_res = _normalize_for_match((playlist_dir / entry_posix).resolve().as_posix())
                    moved_target_norm = _follow_move(rel_res, move_by_abs)
                except OSError:
                    moved_target_norm = None
            if moved_target_norm is None and move_by_rel:
                stripped_rel = (
                    _normalize_for_match(_strip_prefix_from_posix(entry_posix, prefix))
                    if prefix
                    else entry_norm.lstrip("/")
                )
                moved_target_norm = _follow_move(stripped_rel, move_by_rel)

        if moved_target_norm and moved_target_norm in by_abs:
            moved_trk = by_abs[moved_target_norm]
            results.append(
                PlaylistRepairEntry(
                    index=idx,
                    raw_path=raw_entry,
                    extinf_line=extinf_line,
                    status="moved_exact",
                    matched_track=moved_trk,
                    score=1.0,
                    candidates=[(moved_trk, 1.0)],
                    reason="Moved in session",
                )
            )
            continue

        # Parse #EXTINF + path hints for Tiers 3 & 4
        ext_dur, ext_artist, ext_title = (0, "", "")
        if extinf_line:
            ext_dur, ext_artist, ext_title = _parse_extinf_line(extinf_line)
        hints = _extract_path_hints(raw_entry)

        # --- Tier 3: Exact Filename / Stem Match ---
        tier3_conflict_cands: list[tuple[Track, float, str]] = []
        bname = hints["filename"]
        name_cands = [trk for _rel, trk in by_name.get(bname, ())]
        if name_cands:
            _ensure_fuzzy_index()
            t_qs, a_qs, p_norm, _q_toks = _prepare_query_hints(hints, ext_title, ext_artist)
            clean_name: list[tuple[Track, float]] = []
            for cand in name_cands:
                c_i = track_idx_by_abs.get(_normalize_for_match(cand.abs_path))
                ic = indexed_tracks[c_i] if (c_i is not None and indexed_tracks is not None) else None
                conflict = (
                    _detect_candidate_conflict(ext_artist, ext_title, ext_dur, hints, ic)
                    if ic is not None
                    else None
                )
                if conflict is not None:
                    penalized = 0.55 if conflict == "folder" else 0.35
                    tier3_conflict_cands.append((cand, penalized, conflict))
                    continue
                if len(name_cands) == 1:
                    clean_name.append((cand, 0.98))
                else:
                    meta_s = (
                        _score_indexed_candidate(
                            t_qs, a_qs, p_norm, hints["ext"], ext_dur, ic, ext_artist=ext_artist
                        )
                        if ic is not None
                        else 0.0
                    )
                    combined = min(0.97, 0.88 + 0.09 * meta_s)
                    clean_name.append((cand, combined))
            if clean_name:
                clean_name.sort(key=lambda pair: (pair[1], _quality_rank(pair[0])), reverse=True)
                top_cands = clean_name[:5]
                best_t, best_s = top_cands[0]
                results.append(
                    PlaylistRepairEntry(
                        index=idx,
                        raw_path=raw_entry,
                        extinf_line=extinf_line,
                        status="matched_high",
                        matched_track=best_t,
                        score=best_s,
                        candidates=top_cands,
                        reason="Exact filename",
                    )
                )
                continue

        name_cand_abs = {_normalize_for_match(t.abs_path) for t in name_cands}
        stem_cands = [
            t for t in by_stem.get(hints["stem"], [])
            if _normalize_for_match(t.abs_path) not in name_cand_abs
        ]
        if stem_cands:
            _ensure_fuzzy_index()
            t_qs, a_qs, p_norm, _q_toks = _prepare_query_hints(hints, ext_title, ext_artist)
            clean_stem: list[tuple[Track, float]] = []
            for cand in stem_cands:
                c_i = track_idx_by_abs.get(_normalize_for_match(cand.abs_path))
                ic = indexed_tracks[c_i] if (c_i is not None and indexed_tracks is not None) else None
                conflict = (
                    _detect_candidate_conflict(ext_artist, ext_title, ext_dur, hints, ic)
                    if ic is not None
                    else None
                )
                if conflict is not None:
                    penalized = 0.52 if conflict == "folder" else 0.32
                    tier3_conflict_cands.append((cand, penalized, conflict))
                    continue
                meta_s = (
                    _score_indexed_candidate(
                        t_qs, a_qs, p_norm, hints["ext"], ext_dur, ic, ext_artist=ext_artist
                    )
                    if ic is not None
                    else 0.0
                )
                combined = min(0.95, 0.84 + 0.11 * meta_s)
                clean_stem.append((cand, combined))
            if clean_stem:
                clean_stem.sort(key=lambda pair: (pair[1], _quality_rank(pair[0])), reverse=True)
                top_cands = clean_stem[:5]
                best_t, best_s = top_cands[0]
                results.append(
                    PlaylistRepairEntry(
                        index=idx,
                        raw_path=raw_entry,
                        extinf_line=extinf_line,
                        status="matched_high" if best_s >= 0.88 else "matched_fuzzy",
                        matched_track=best_t,
                        score=best_s,
                        candidates=top_cands,
                        reason="Same filename (new format)",
                    )
                )
                continue

        # --- Tier 4: Smart #EXTINF + Path Fuzzy Match (Token-Indexed) ---
        _ensure_fuzzy_index()
        assert indexed_tracks is not None
        t_qs, a_qs, p_norm, q_toks = _prepare_query_hints(hints, ext_title, ext_artist)

        shortlist_counts: Counter[int] = Counter()
        for tq in t_qs:
            for c_i in by_title_norm.get(tq, ()):
                shortlist_counts[c_i] += 10
        for tok in q_toks:
            posting = by_token.get(tok)
            if posting and len(posting) <= 1500:
                for c_i in posting:
                    shortlist_counts[c_i] += 1

        if shortlist_counts:
            cand_indices = [c_i for c_i, _cnt in shortlist_counts.most_common(120)]
        elif len(indexed_tracks) <= 400:
            cand_indices = list(range(len(indexed_tracks)))
        else:
            # Fast fallback for zero-token-overlap typos: quick_ratio pre-screen on titles
            cand_indices = []
            if t_qs:
                primary_q = t_qs[0]
                for c_i, ic in enumerate(indexed_tracks):
                    if not ic.title_norm:
                        continue
                    if difflib.SequenceMatcher(None, primary_q, ic.title_norm).real_quick_ratio() >= 0.65:
                        cand_indices.append(c_i)
                        if len(cand_indices) >= 120:
                            break

        scored_fuzzy: list[tuple[Track, float, tuple[int, int, int]]] = []
        for c_i in cand_indices:
            ic = indexed_tracks[c_i]
            sc = _score_indexed_candidate(
                t_qs, a_qs, p_norm, hints["ext"], ext_dur, ic, ext_artist=ext_artist
            )
            if sc >= 0.45:
                scored_fuzzy.append((ic.track, sc, ic.quality))
        scored_fuzzy.sort(key=lambda tup: (tup[1], tup[2]), reverse=True)
        top_fuzzy = [(trk, sc) for trk, sc, _q in scored_fuzzy[:5]]

        if top_fuzzy and top_fuzzy[0][1] >= 0.65:
            best_t, best_s = top_fuzzy[0]
            st = "matched_high" if best_s >= 0.90 else "matched_fuzzy"
            reason = "Metadata match" if (ext_title or ext_artist) else "Path/title match"
            results.append(
                PlaylistRepairEntry(
                    index=idx,
                    raw_path=raw_entry,
                    extinf_line=extinf_line,
                    status=st,
                    matched_track=best_t,
                    score=best_s,
                    candidates=top_fuzzy,
                    reason=reason,
                )
            )
        elif tier3_conflict_cands:
            tier3_conflict_cands.sort(
                key=lambda tup: (tup[1], _quality_rank(tup[0])), reverse=True
            )
            best_t, best_s, conflict_kind = tier3_conflict_cands[0]
            merged_cands: list[tuple[Track, float]] = list(top_fuzzy)
            seen_abs = {_normalize_for_match(t.abs_path) for t, _ in merged_cands}
            for trk, sc, _ck in tier3_conflict_cands:
                k = _normalize_for_match(trk.abs_path)
                if k not in seen_abs:
                    seen_abs.add(k)
                    merged_cands.append((trk, sc))
            merged_cands.sort(key=lambda pair: (pair[1], _quality_rank(pair[0])), reverse=True)
            merged_cands = merged_cands[:5]

            if conflict_kind == "folder":
                top_trk, top_sc = merged_cands[0]
                results.append(
                    PlaylistRepairEntry(
                        index=idx,
                        raw_path=raw_entry,
                        extinf_line=extinf_line,
                        status="matched_fuzzy",
                        matched_track=top_trk,
                        score=top_sc,
                        candidates=merged_cands,
                        reason="Exact filename (different folder)",
                    )
                )
            else:
                results.append(
                    PlaylistRepairEntry(
                        index=idx,
                        raw_path=raw_entry,
                        extinf_line=extinf_line,
                        status="missing",
                        matched_track=None,
                        score=best_s,
                        candidates=merged_cands,
                        reason="Filename matched, but #EXTINF disagrees",
                    )
                )
        else:
            results.append(
                PlaylistRepairEntry(
                    index=idx,
                    raw_path=raw_entry,
                    extinf_line=extinf_line,
                    status="missing",
                    matched_track=None,
                    score=top_fuzzy[0][1] if top_fuzzy else 0.0,
                    candidates=top_fuzzy,
                    reason="Not found in library",
                )
            )

    return PlaylistRepairAnalysis(
        playlist_path=playlist_path,
        entries=results,
        path_style=path_style,
        prefix=prefix,
        separator=sep,
        use_crlf=use_crlf,
        has_extinf=has_extinf,
        library_root=library_root,
    )


def build_repaired_playlist_lines(
    source_lines: list[str],
    analysis: PlaylistRepairAnalysis,
    decisions: dict[int, tuple[str, Optional[Track]]],
    refresh_extinf: bool = False,
) -> tuple[list[str], dict]:
    """Builds repaired playlist lines while preserving comments, directives, and formatting.

    decisions maps 1-based entry index -> ("apply", Track) | ("keep", None) | ("remove", None).
    """
    entry_by_idx = {e.index: e for e in analysis.entries}
    out_lines: list[str] = []
    pending_extinf: Optional[str] = None
    pending_between: list[str] = []
    track_idx = 0
    repaired_count = 0
    removed_count = 0
    refreshed_extinf_count = 0
    kept_count = 0

    for ln in source_lines:
        stripped = ln.strip()
        if not stripped:
            if pending_extinf is not None:
                pending_between.append(ln)
            else:
                out_lines.append(ln)
            continue
        if stripped.startswith("#EXTINF:"):
            if pending_extinf is not None:
                out_lines.append(pending_extinf)
                out_lines.extend(pending_between)
                pending_between.clear()
            pending_extinf = ln
            continue
        if stripped.startswith("#"):
            if pending_extinf is not None:
                pending_between.append(ln)
            else:
                out_lines.append(ln)
            continue

        track_idx += 1
        entry = entry_by_idx.get(track_idx)
        action, chosen_track = decisions.get(track_idx, ("keep", None))

        if action == "remove":
            pending_extinf = None
            out_lines.extend(pending_between)
            pending_between.clear()
            removed_count += 1
            continue

        if action == "apply" and chosen_track is not None:
            new_path = format_repaired_track_path(chosen_track, analysis)
            if pending_extinf is not None or analysis.has_extinf:
                out_lines.append(_format_extinf(chosen_track))
            out_lines.extend(pending_between)
            pending_between.clear()
            pending_extinf = None
            out_lines.append(new_path)
            repaired_count += 1
            continue

        # Default: keep original path (valid or kept-as-is broken entry)
        if (
            refresh_extinf
            and entry is not None
            and entry.status == "ok"
            and entry.matched_track is not None
            and (pending_extinf is not None or analysis.has_extinf)
        ):
            new_ext = _format_extinf(entry.matched_track)
            if pending_extinf is None or pending_extinf.strip() != new_ext:
                refreshed_extinf_count += 1
            out_lines.append(new_ext)
            out_lines.extend(pending_between)
            pending_between.clear()
            pending_extinf = None
        else:
            if pending_extinf is not None:
                out_lines.append(pending_extinf)
                out_lines.extend(pending_between)
                pending_between.clear()
                pending_extinf = None
        out_lines.append(ln)
        kept_count += 1

    if pending_extinf is not None:
        out_lines.append(pending_extinf)
        out_lines.extend(pending_between)

    return out_lines, {
        "total": track_idx,
        "repaired": repaired_count,
        "removed": removed_count,
        "refreshed_extinf": refreshed_extinf_count,
        "kept": kept_count,
    }


def save_repaired_playlist(
    source_path: Path,
    dest_path: Path,
    analysis: PlaylistRepairAnalysis,
    decisions: dict[int, tuple[str, Optional[Track]]],
    refresh_extinf: bool = False,
) -> dict:
    """Applies repair decisions and atomically writes the playlist to dest_path."""
    _validate_playlist_target(dest_path)
    source_lines, _, _ = _read_existing_playlist_lines(source_path)
    out_lines, stats = build_repaired_playlist_lines(
        source_lines=source_lines,
        analysis=analysis,
        decisions=decisions,
        refresh_extinf=refresh_extinf,
    )
    eol = "\r\n" if analysis.use_crlf else "\n"
    _atomic_write_playlist_lines(dest_path, out_lines, eol)
    return stats
