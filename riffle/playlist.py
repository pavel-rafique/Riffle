import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Optional

from riffle.scanner import Track


def resolve_separator(custom_prefix: str, separator_mode: str) -> str:
    if separator_mode == "/":
        return "/"
    if separator_mode == "\\":
        return "\\"
    # Auto-detect based on the prefix the user typed
    return "\\" if "\\" in custom_prefix else "/"


def format_track_path(
    track: Track,
    custom_prefix: str,
    separator_mode: str = "auto",
    relative_to_dir: Optional[Path] = None,
) -> str:
    prefix = custom_prefix.strip()
    sep = resolve_separator(prefix, separator_mode)

    if not prefix:
        if relative_to_dir is not None:
            rel = os.path.relpath(track.abs_path, start=str(relative_to_dir))
            rel_posix = Path(rel).as_posix()
        else:
            rel_posix = track.rel_path
        return rel_posix.replace("/", sep)

    clean_prefix = prefix.rstrip("/\\")
    rel_part = track.rel_path.lstrip("/").replace("/", sep)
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


def _validate_playlist_target(output_path: Path):
    if output_path.suffix.lower() not in {".m3u", ".m3u8"}:
        raise ValueError("Playlist file must end with .m3u or .m3u8.")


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

    out_lines: list[str] = []
    if use_extinf:
        out_lines.append("#EXTM3U")

    for track in tracks:
        if use_extinf:
            out_lines.append(_format_extinf(track))
        out_lines.append(
            format_track_path(track, custom_prefix, separator_mode, relative_to_dir)
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="") as fh:
        fh.write(eol.join(out_lines) + eol)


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

    with open(playlist_path, "w", encoding="utf-8", newline="") as fh:
        fh.write(eol.join(existing_lines) + eol)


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
