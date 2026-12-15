import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Optional

from riffle.scanner import Track, read_track_metadata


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
            rel = os.path.relpath(track.abs_path, start=str(relative_to_dir))
            rel_posix = Path(rel).as_posix()
        else:
            rel_posix = track.rel_path
        return rel_posix.replace("/", sep)

    clean_prefix = prefix.rstrip("/\\")
    dedup_rel = _strip_prefix_from_posix(track.rel_path, clean_prefix)
    rel_part = dedup_rel.lstrip("/").replace("/", sep)
    if not clean_prefix and prefix in {"/", "\\"}:
        return f"{sep}{rel_part}"
    return f"{clean_prefix}{sep}{rel_part}"


def _format_extinf(track: Track) -> str:
    display = f"{track.artist} - {track.title}" if track.artist else track.title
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
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    has_extinf = any(line.strip().startswith("#EXTINF") for line in lines)
    return lines, line_ending, has_extinf


def detect_playlist_settings(
    playlist_path: Path, library_tracks: list[Track]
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
            detected_prefix = detect_common_path_prefix(entries)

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
    existing_entries = [
        _normalize_for_match(ln)
        for ln in lines
        if ln.strip() and not ln.strip().startswith("#")
    ]
    existing_set = set(existing_entries)
    existing_by_name: dict[str, list[str]] = defaultdict(list)
    for entry in existing_entries:
        existing_by_name[_basename_key(entry)].append(entry)

    new_tracks: list[Track] = []
    duplicates = 0

    for track in selected_tracks:
        candidate = _normalize_for_match(
            format_track_path(track, custom_prefix, separator_mode, relative_to_dir)
        )
        rel_norm = _normalize_for_match(track.rel_path)
        bname = _basename_key(rel_norm)

        is_dup = candidate in existing_set or any(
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


def load_playlist_tracks_standalone(
    playlist_path: Path,
    library_tracks: Optional[list[Track]] = None,
    library_root: Optional[Path] = None,
) -> tuple[list[Track], int, int]:
    """Loads tracks from any .m3u/.m3u8 independently of whether a library is scanned.

    Returns (tracks, resolved_from_disk_count, offline_placeholder_count).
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

    preferred_roots = [library_root, common_dir, playlist_dir]

    result: list[Track] = []
    disk_count = 0
    offline_count = 0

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

    # Pass 1: exact abs_path matches first (1-to-1)
    by_norm_idx: dict[str, list[int]] = defaultdict(list)
    by_bname_idx: dict[str, list[int]] = defaultdict(list)
    for idx, (entry_norm, _raw, _ext) in enumerate(existing_items):
        by_norm_idx[entry_norm].append(idx)
        by_bname_idx[_basename_key(entry_norm)].append(idx)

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
    return path_posix.startswith("/") or bool(re.match(r"^[A-Za-z]:/", path_posix))


def _collapse_posix_slashes(path_posix: str) -> str:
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
        has_leading_slash = norm.startswith("/")
        if has_leading_slash:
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
