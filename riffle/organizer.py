"""Puddletag-compatible Tag -> File pattern engine, organizer plan builder, and safe move/copy worker."""

from __future__ import annotations

import difflib
import errno
import hashlib
import html as _html
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from PyQt6.QtCore import QThread, pyqtSignal

from riffle.file_ops import (
    COPY_CHUNK_SIZE,
    _safe_unlink,
    check_disk_space,
    is_inside_folder,
    move_path_to_trash,
    restore_from_trash,
    sha256_file,
)
from riffle.scanner import SUPPORTED_EXTENSIONS, Track

DEFAULT_PATTERNS: list[str] = [
    "%artist%/%album%/$num(%track%,2) - %title% - %artist%",
    "%albumartist%/%album%/$num(%track%,2) - %title%",
    "$if2(%albumartist%,%artist%)/%album%/$num(%track%,2) - %title%",
    "%artist%/%year% - %album%/$num(%track%,2) - %title%",
    "%artist%/%album%/$num(%track%,2). %title%",
    "$num(%track%,2) - %title% - %artist%",
]

TAG_CHIPS: list[tuple[str, str]] = [
    ("%artist%", "Artist"),
    ("%albumartist%", "Album Artist"),
    ("%album%", "Album"),
    ("%title%", "Title"),
    ("$num(%track%,2)", "Track (02)"),
    ("%disc%", "Disc"),
    ("%year%", "Year"),
    ("%genre%", "Genre"),
    ("$if2(%albumartist%,%artist%)", "Fallback"),
    ("$join(%artist%)", "Artists (&)"),
    ("[$num(%track%,2) - ]", "Optional"),
]

COMPANION_EXTENSIONS: set[str] = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".gif",
    ".lrc",
    ".cue",
    ".log",
    ".txt",
    ".nfo",
    ".m3u",
    ".m3u8",
    ".pdf",
}

_INVALID_SEGMENT_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_WHITESPACE_RUN = re.compile(r"\s+")
_LEADING_INT = re.compile(r"^\s*(\d+)")
_SEP_SENTINEL = "\x00SEP\x00"


_MAX_DIR_BYTES = 200
_MAX_FILE_BYTES = 240


def _truncate_utf8_bytes(text: str, max_bytes: int) -> str:
    """Truncates text to at most max_bytes UTF-8 bytes without splitting a character."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    cut = encoded[:max_bytes]
    while True:
        try:
            return cut.decode("utf-8").rstrip(". ")
        except UnicodeDecodeError:
            cut = cut[:-1]


_WIN_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


def sanitize_path_segment(
    value: str, replacement: str = "_", max_bytes: int = _MAX_DIR_BYTES
) -> str:
    """Sanitizes a tag value so it is safe as part of a file or folder name."""
    cleaned = _INVALID_SEGMENT_CHARS.sub(replacement, value)
    cleaned = _WHITESPACE_RUN.sub(" ", cleaned).strip()
    cleaned = cleaned.strip(". ")
    if not cleaned or cleaned in {".", ".."}:
        return ""
    stem, dot, rest = cleaned.partition(".")
    if stem.rstrip(" ").lower() in _WIN_RESERVED_NAMES:
        cleaned = f"{stem}{replacement}{dot}{rest}" if dot else f"{stem}{replacement}"
    return _truncate_utf8_bytes(cleaned, max_bytes)


def get_track_tag(track: Track, field_name: str) -> str:
    """Resolves a Puddletag/Mp3tag placeholder name against a Track."""
    key = field_name.strip().lower().replace(" ", "")
    if key == "artist":
        return track.artist or ""
    if key in {"albumartist", "album_artist"}:
        return track.album_artist or ""
    if key == "album":
        return track.album or ""
    if key == "title":
        return track.title or ""
    if key in {"track", "tracknumber", "track_num"}:
        return str(track.track_num) if track.track_num is not None else ""
    if key in {"disc", "discnumber", "disc_num"}:
        return str(track.disc_num) if track.disc_num is not None else ""
    if key == "year":
        return str(track.year) if track.year is not None else ""
    if key in {"date", "raw_date"}:
        return track.raw_date or (str(track.year) if track.year is not None else "")
    if key == "genre":
        return track.genre or ""
    if key == "composer":
        return track.composer or ""
    if key == "language":
        return track.language or ""
    if key == "comment":
        return track.comment or ""
    if key in {"format", "fmt"}:
        return track.fmt or ""
    if key == "_filename":
        return Path(track.abs_path).stem
    if key in {"_ext", "ext"}:
        return Path(track.abs_path).suffix.lstrip(".")
    if key in {"_directory", "_folder"}:
        return Path(track.abs_path).parent.name
    return ""


class _PatternEvaluator:
    """Recursive-descent evaluator for Puddletag / Mp3tag naming patterns."""

    def __init__(self, pattern: str, track: Track, replacement: str = "_"):
        self.pattern = pattern
        self.n = len(pattern)
        self.track = track
        self.replacement = replacement

    def evaluate(self) -> tuple[str, list[str]]:
        text, missing, _ = self._eval_seq(0, stop_chars=set())
        # Deduplicate missing tags preserving order
        seen: set[str] = set()
        uniq_missing: list[str] = []
        for m in missing:
            if m not in seen:
                seen.add(m)
                uniq_missing.append(m)
        return text, uniq_missing

    def _eval_seq(
        self, pos: int, stop_chars: set[str]
    ) -> tuple[str, list[str], int]:
        out: list[str] = []
        missing: list[str] = []
        p = self.pattern
        n = self.n

        while pos < n:
            ch = p[pos]
            if ch in stop_chars:
                break

            if ch == "'":
                end = p.find("'", pos + 1)
                if end != -1:
                    if end == pos + 1:
                        # Escaped literal ''
                        out.append("'")
                    else:
                        out.append(p[pos + 1 : end])
                    pos = end + 1
                    continue

            if ch == "%":
                end = p.find("%", pos + 1)
                if end == -1:
                    out.append(ch)
                    pos += 1
                    continue
                if end == pos + 1:
                    # Escaped literal %%
                    out.append("%")
                    pos = end + 1
                    continue
                tag_name = p[pos + 1 : end].strip()
                raw_val = get_track_tag(self.track, tag_name)
                val = sanitize_path_segment(raw_val, self.replacement)
                if not val:
                    missing.append(tag_name.lower())
                else:
                    out.append(val)
                pos = end + 1
                continue

            if ch == "[":
                inner_text, inner_missing, next_pos = self._eval_seq(pos + 1, stop_chars={"]"})
                if next_pos < n and p[next_pos] == "]":
                    pos = next_pos + 1
                    if not inner_missing:
                        out.append(inner_text)
                    # If any tag inside [...] was empty, drop the optional block silently
                    continue
                # Unclosed '[': treat as literal
                out.append("[")
                out.append(inner_text)
                missing.extend(inner_missing)
                pos = next_pos
                continue

            if ch == "$":
                m = re.match(r"\$([A-Za-z_][A-Za-z0-9_]*)\(", p[pos:])
                if m:
                    func_name = m.group(1).lower()
                    arg_pos = pos + m.end()
                    args: list[tuple[str, list[str]]] = []
                    closed = False
                    while arg_pos < n:
                        arg_text, arg_missing, arg_pos = self._eval_seq(
                            arg_pos, stop_chars={",", ")"}
                        )
                        args.append((arg_text, arg_missing))
                        if arg_pos < n and p[arg_pos] == ",":
                            arg_pos += 1
                            continue
                        if arg_pos < n and p[arg_pos] == ")":
                            arg_pos += 1
                            closed = True
                            break
                        break
                    if closed:
                        fn_val, fn_missing = self._apply_func(func_name, args)
                        out.append(fn_val)
                        missing.extend(fn_missing)
                        pos = arg_pos
                        continue
                out.append(ch)
                pos += 1
                continue

            if ch in ("/", "\\"):
                out.append(_SEP_SENTINEL)
                pos += 1
                continue

            out.append(ch)
            pos += 1

        return "".join(out), missing, pos

    def _apply_func(
        self, name: str, args: list[tuple[str, list[str]]]
    ) -> tuple[str, list[str]]:
        if name == "num":
            if not args:
                return "", []
            val_str, val_missing = args[0]
            width = 2
            if len(args) >= 2:
                try:
                    width = max(1, min(10, int(args[1][0].strip())))
                except ValueError:
                    width = 2
            m = _LEADING_INT.match(val_str)
            if not m:
                return "", val_missing
            return f"{int(m.group(1)):0{width}d}", []

        if name == "if":
            if len(args) < 2:
                return "", []
            cond_val, _ = args[0]
            if cond_val.strip():
                return args[1][0], args[1][1]
            if len(args) >= 3:
                return args[2][0], args[2][1]
            return "", []

        if name == "if2":
            if not args:
                return "", []
            for val, _m in args:
                if val.strip():
                    return val, []
            # All branches empty: report missing tags from all branches
            all_m: list[str] = []
            for _v, m in args:
                all_m.extend(m)
            return "", all_m

        if name == "lower":
            return (args[0][0].lower(), args[0][1]) if args else ("", [])

        if name == "upper":
            return (args[0][0].upper(), args[0][1]) if args else ("", [])

        if name == "title":
            return (args[0][0].title(), args[0][1]) if args else ("", [])

        if name == "trim":
            return (args[0][0].strip(), args[0][1]) if args else ("", [])

        if name == "left":
            if len(args) < 2:
                return (args[0][0], args[0][1]) if args else ("", [])
            try:
                count = max(0, int(args[1][0].strip()))
            except ValueError:
                count = 0
            return args[0][0][:count], args[0][1]

        if name == "right":
            if len(args) < 2:
                return (args[0][0], args[0][1]) if args else ("", [])
            try:
                count = max(0, int(args[1][0].strip()))
            except ValueError:
                count = 0
            return (args[0][0][-count:] if count > 0 else ""), args[0][1]

        if name == "replace":
            if len(args) < 3:
                return (args[0][0], args[0][1]) if args else ("", [])
            old_sub = args[1][0]
            new_sub = args[2][0]
            if not old_sub:
                return args[0][0], args[0][1]
            return args[0][0].replace(old_sub, new_sub), args[0][1]

        if name == "join":
            if not args:
                return "", []
            raw_val, missing = args[0]
            sep = args[1][0] if len(args) >= 2 else ", "
            last_sep = args[2][0] if len(args) >= 3 else " & "
            parts = [p.strip() for p in raw_val.split(";") if p.strip()]
            if not parts:
                return "", missing
            if len(parts) == 1:
                return parts[0], missing
            if len(parts) == 2:
                return f"{parts[0]}{last_sep}{parts[1]}", missing
            return f"{sep.join(parts[:-1])}{last_sep}{parts[-1]}", missing

        # Unknown function: return first arg if any
        return (args[0][0], args[0][1]) if args else ("", [])


def is_absolute_pattern(pattern: str) -> bool:
    """Returns True if pattern begins with an absolute path (/, ~/, ~\\, UNC \\\\server\\share, or drive letter)."""
    p = pattern.strip()
    if not p:
        return False
    if p.startswith("/") or p.startswith("~/") or p.startswith("~\\"):
        return True
    if p.startswith("\\\\") or p.startswith("//"):
        parts = [seg for seg in p.replace("\\", "/").split("/") if seg]
        if len(parts) >= 2:
            return True
    if len(p) >= 3 and p[0].isalpha() and p[1] == ":" and p[2] in ("/", "\\"):
        return True
    return False


@dataclass
class EvaluatedPath:
    dst: Optional[Path]
    missing_tags: list[str]
    is_absolute: bool
    error: str = ""


def evaluate_pattern(
    pattern: str,
    track: Track,
    base_dir: Optional[str | Path] = None,
    replacement: str = "_",
) -> EvaluatedPath:
    """Evaluates a Tag -> File pattern for a single track into a destination Path."""
    pat = pattern.strip()
    if not pat:
        return EvaluatedPath(None, [], False, error="Pattern is empty")

    src = Path(track.abs_path)
    ext = src.suffix

    evaluator = _PatternEvaluator(pat, track, replacement=replacement)
    raw_eval, missing = evaluator.evaluate()

    abs_pat = is_absolute_pattern(pat)
    raw_parts = raw_eval.split(_SEP_SENTINEL)

    if abs_pat:
        if pat.startswith("~/") or pat.startswith("~\\"):
            root = Path.home()
            rel_parts = raw_parts[1:]
        elif pat.startswith("\\\\") or pat.startswith("//"):
            unc_parts = [seg for seg in raw_parts if seg]
            if len(unc_parts) >= 2:
                sep = "\\" if pat.startswith("\\\\") else "//"
                root = Path(f"{sep}{unc_parts[0]}\\{unc_parts[1]}" if pat.startswith("\\\\") else f"//{unc_parts[0]}/{unc_parts[1]}")
                rel_parts = unc_parts[2:]
            else:
                root = Path("/")
                rel_parts = raw_parts[1:]
        elif pat.startswith("/"):
            root = Path("/")
            rel_parts = raw_parts[1:]
        else:
            # Windows drive prefix like C:/...
            root = Path(raw_parts[0] + "/")
            rel_parts = raw_parts[1:]
    else:
        if not base_dir or not str(base_dir).strip():
            return EvaluatedPath(None, missing, False, error="Destination folder is empty")
        root = Path(str(base_dir).strip()).expanduser()
        rel_parts = raw_parts

    cleaned_parts: list[str] = []
    for idx, seg in enumerate(rel_parts):
        # Preserve already-clean literal folder names while sanitizing illegal chars
        c = sanitize_path_segment(seg, replacement=replacement)
        if not c:
            if missing:
                cleaned_parts.append("<missing>")
            else:
                # Skip accidental duplicate slashes like a//b
                if idx == len(rel_parts) - 1:
                    return EvaluatedPath(
                        None, missing, abs_pat, error="Evaluated filename is empty"
                    )
                continue
        else:
            cleaned_parts.append(c)

    if not cleaned_parts:
        return EvaluatedPath(None, missing, abs_pat, error="Evaluated path is empty")

    filename = cleaned_parts[-1]
    if ext and not filename.lower().endswith(ext.lower()):
        ext_bytes = len(ext.encode("utf-8"))
        stem = _truncate_utf8_bytes(filename, max(16, _MAX_FILE_BYTES - ext_bytes))
        filename = f"{stem}{ext}"
    elif ext and filename.lower().endswith(ext.lower()) and len(filename.encode("utf-8")) > _MAX_FILE_BYTES:
        actual_ext = filename[-len(ext):]
        ext_bytes = len(actual_ext.encode("utf-8"))
        stem = _truncate_utf8_bytes(filename[:-len(ext)], max(16, _MAX_FILE_BYTES - ext_bytes))
        filename = f"{stem}{actual_ext}"
    else:
        filename = _truncate_utf8_bytes(filename, _MAX_FILE_BYTES)
    cleaned_parts[-1] = filename

    dst = root.joinpath(*cleaned_parts)
    return EvaluatedPath(dst=dst, missing_tags=missing, is_absolute=abs_pat)


@dataclass
class OrganizePlanItem:
    track: Track
    src: Path
    dst: Optional[Path]
    status: str  # "move", "rename", "copy", "unchanged", "missing_tag", "conflict", "error"
    detail: str = ""
    missing_tags: list[str] = field(default_factory=list)
    enabled: bool = True


@dataclass
class CompanionPlanItem:
    src: Path
    dst: Path
    source_dir: Path


@dataclass
class OrganizePlan:
    items: list[OrganizePlanItem]
    companions: list[CompanionPlanItem]
    uses_absolute_pattern: bool = False

    @property
    def has_warnings(self) -> bool:
        return any(
            it.status in {"missing_tag", "conflict", "error"} for it in self.items
        )

    @property
    def actionable_count(self) -> int:
        return sum(1 for it in self.items if it.enabled and it.status in {"move", "rename", "copy"})


def _paths_equal_exact(a: Path, b: Path) -> bool:
    """Checks exact path equality (preserving case differences on case-insensitive FS)."""
    try:
        a_norm = os.path.normpath(os.path.abspath(str(a)))
        b_norm = os.path.normpath(os.path.abspath(str(b)))
        if os.name == "nt":
            ad, at = os.path.splitdrive(a_norm)
            bd, bt = os.path.splitdrive(b_norm)
            a_norm = ad.upper() + at
            b_norm = bd.upper() + bt
        return a_norm == b_norm
    except OSError:
        return str(a) == str(b)


def _resolve_base_dir(base_dir: str) -> str:
    """Expands and resolves base_dir once so symlinked roots match scanned track.abs_path."""
    raw = (base_dir or "").strip()
    if not raw:
        return ""
    try:
        return str(Path(raw).expanduser().resolve())
    except OSError:
        return os.path.normpath(os.path.abspath(os.path.expanduser(raw)))


def _is_path_inside_base(track_path: str, base_dir: str) -> bool:
    """Pure in-memory check whether track_path is inside base_dir (no filesystem syscalls on POSIX)."""
    if not track_path or not base_dir or not base_dir.strip():
        return False
    try:
        if os.name == "nt":
            t_norm = os.path.normcase(os.path.normpath(os.path.realpath(track_path)))
            b_norm = os.path.normcase(
                os.path.normpath(os.path.realpath(os.path.expanduser(base_dir.strip())))
            )
        else:
            t_norm = os.path.normcase(os.path.normpath(os.path.abspath(track_path)))
            b_norm = os.path.normcase(
                os.path.normpath(os.path.abspath(os.path.expanduser(base_dir.strip())))
            )
        return os.path.commonpath([t_norm, b_norm]) == b_norm
    except ValueError:
        return False


def resolve_effective_organize_base(organize_base_dir: str, library_root: str) -> str:
    """Resolves the active Tag -> File base folder for path-sync & audit checks.

    Uses `organize_base_dir` when `library_root` is empty (drag-and-drop only) or is
    equal to / inside `organize_base_dir` (scanning a subfolder of the library).
    Otherwise uses `library_root` so a stale/unrelated `organize_base_dir` never hides
    mismatched paths in the currently scanned library.
    """
    org = _resolve_base_dir(organize_base_dir)
    root = _resolve_base_dir(library_root)
    if root and org:
        if _is_path_inside_base(root, org):
            return org
        return root
    return root or org


def format_display_path(path: Path | str, base_dir: str = "") -> str:
    """Returns path relative to base_dir when inside it, else the full path string."""
    p_str = str(path)
    if not base_dir or not base_dir.strip():
        return p_str
    resolved_base = _resolve_base_dir(base_dir)
    if not resolved_base or not _is_path_inside_base(p_str, resolved_base):
        return p_str
    try:
        p_abs = (
            os.path.normpath(os.path.realpath(p_str))
            if os.name == "nt"
            else os.path.normpath(os.path.abspath(p_str))
        )
        rel = os.path.relpath(p_abs, resolved_base)
        if rel and not rel.startswith(".."):
            return rel
    except ValueError:
        pass
    return p_str


_DIFF_TOKEN_RE = re.compile(r"\w+|\s+|[^\w\s]+")
_DIFF_DEL_STYLE = "background-color:rgba(220,38,38,0.20);color:#dc2626;font-weight:600;"
_DIFF_ADD_STYLE = "background-color:rgba(22,163,74,0.20);color:#16a34a;font-weight:600;"


def _diff_segment_tokens(before_seg: str, after_seg: str) -> tuple[str, str]:
    """Word-level diff for a single aligned folder or filename segment (with anti-confetti fallback)."""
    if before_seg == after_seg:
        return _html.escape(before_seg), _html.escape(after_seg)
    b_toks = _DIFF_TOKEN_RE.findall(before_seg)
    a_toks = _DIFF_TOKEN_RE.findall(after_seg)
    sm = difflib.SequenceMatcher(None, b_toks, a_toks, autojunk=False)
    if sm.ratio() < 0.35:
        b_out = (
            f'<span style="{_DIFF_DEL_STYLE}">{_html.escape(before_seg)}</span>'
            if before_seg
            else ""
        )
        a_out = (
            f'<span style="{_DIFF_ADD_STYLE}">{_html.escape(after_seg)}</span>'
            if after_seg
            else ""
        )
        return b_out, a_out

    b_parts: list[str] = []
    a_parts: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        b_chunk = "".join(b_toks[i1:i2])
        a_chunk = "".join(a_toks[j1:j2])
        if tag == "equal":
            b_parts.append(_html.escape(b_chunk))
            a_parts.append(_html.escape(a_chunk))
        elif tag == "delete":
            b_parts.append(f'<span style="{_DIFF_DEL_STYLE}">{_html.escape(b_chunk)}</span>')
        elif tag == "insert":
            a_parts.append(f'<span style="{_DIFF_ADD_STYLE}">{_html.escape(a_chunk)}</span>')
        elif tag == "replace":
            b_parts.append(f'<span style="{_DIFF_DEL_STYLE}">{_html.escape(b_chunk)}</span>')
            a_parts.append(f'<span style="{_DIFF_ADD_STYLE}">{_html.escape(a_chunk)}</span>')
    return "".join(b_parts), "".join(a_parts)


def build_path_diff_html(before: str, after: str) -> tuple[str, str]:
    """Builds 2-level path-aware HTML diff strings (folder/file segments + word-level inside)."""
    if not before or not after or after == "—" or before == after:
        return _html.escape(before), _html.escape(after)

    sep = "\\" if ("\\" in before and "/" not in before) else "/"
    b_segs = re.split(r"[\\/]", before)
    a_segs = re.split(r"[\\/]", after)
    b_dirs, b_file = b_segs[:-1], b_segs[-1]
    a_dirs, a_file = a_segs[:-1], a_segs[-1]

    b_out_segs: list[str] = []
    a_out_segs: list[str] = []

    if b_dirs or a_dirs:
        sm_dirs = difflib.SequenceMatcher(None, b_dirs, a_dirs, autojunk=False)
        for tag, i1, i2, j1, j2 in sm_dirs.get_opcodes():
            if tag == "equal":
                for s in b_dirs[i1:i2]:
                    esc = _html.escape(s)
                    b_out_segs.append(esc)
                    a_out_segs.append(esc)
            elif tag == "delete":
                for s in b_dirs[i1:i2]:
                    b_out_segs.append(
                        f'<span style="{_DIFF_DEL_STYLE}">{_html.escape(s)}</span>' if s else ""
                    )
            elif tag == "insert":
                for s in a_dirs[j1:j2]:
                    a_out_segs.append(
                        f'<span style="{_DIFF_ADD_STYLE}">{_html.escape(s)}</span>' if s else ""
                    )
            elif tag == "replace":
                b_slice = b_dirs[i1:i2]
                a_slice = a_dirs[j1:j2]
                if len(b_slice) == len(a_slice):
                    for bs, as_ in zip(b_slice, a_slice):
                        bh, ah = _diff_segment_tokens(bs, as_)
                        b_out_segs.append(bh)
                        a_out_segs.append(ah)
                else:
                    for s in b_slice:
                        b_out_segs.append(
                            f'<span style="{_DIFF_DEL_STYLE}">{_html.escape(s)}</span>' if s else ""
                        )
                    for s in a_slice:
                        a_out_segs.append(
                            f'<span style="{_DIFF_ADD_STYLE}">{_html.escape(s)}</span>' if s else ""
                        )

    b_stem, b_ext = os.path.splitext(b_file)
    a_stem, a_ext = os.path.splitext(a_file)
    if b_ext and b_ext == a_ext:
        bf_html, af_html = _diff_segment_tokens(b_stem, a_stem)
        ext_esc = _html.escape(b_ext)
        b_out_segs.append(bf_html + ext_esc)
        a_out_segs.append(af_html + ext_esc)
    else:
        bf_html, af_html = _diff_segment_tokens(b_file, a_file)
        b_out_segs.append(bf_html)
        a_out_segs.append(af_html)

    sep_esc = _html.escape(sep)
    return sep_esc.join(b_out_segs), sep_esc.join(a_out_segs)


def is_track_path_out_of_sync(
    track: Track,
    base_dir: str,
    pattern: str,
    *,
    require_inside_base: bool = True,
) -> bool:
    """Returns True if track's current path differs from its evaluated Tag -> File path."""
    pat = (pattern or "").strip()
    if not pat:
        return False
    abs_pat = is_absolute_pattern(pat)
    base = (base_dir or "").strip()
    if not abs_pat:
        if not base:
            return False
        if require_inside_base and not _is_path_inside_base(track.abs_path, base):
            return False
    ev = evaluate_pattern(pat, track, base_dir=base)
    if ev.error or ev.missing_tags or ev.dst is None:
        return False
    return not _paths_equal_exact(Path(track.abs_path), ev.dst)


def detect_matching_pattern(
    track: Track,
    base_dir: str,
    candidate_patterns: Iterable[str] = DEFAULT_PATTERNS,
) -> Optional[str]:
    """Returns the first candidate pattern whose evaluated path matches track.abs_path exactly."""
    base = (base_dir or "").strip()
    src = Path(track.abs_path)
    seen: set[str] = set()
    for raw_pat in candidate_patterns:
        pat = (raw_pat or "").strip()
        if not pat or pat in seen:
            continue
        seen.add(pat)
        abs_pat = is_absolute_pattern(pat)
        if not abs_pat and (not base or not _is_path_inside_base(track.abs_path, base)):
            continue
        ev = evaluate_pattern(pat, track, base_dir=base)
        if ev.error or ev.missing_tags or ev.dst is None:
            continue
        if _paths_equal_exact(src, ev.dst):
            return pat
    return None


def check_edited_track_path_sync(
    old_track: Optional[Track],
    new_track: Track,
    *,
    organize_pattern: str,
    organize_base_dir: str,
    library_root: str,
    candidate_patterns: Iterable[str] = DEFAULT_PATTERNS,
) -> tuple[bool, Optional[str]]:
    """Deterministically checks whether a tag edit left new_track out of sync with Tag -> File.

    Returns (is_out_of_sync, detected_pattern_or_none).
    - Tier 1 (organize_pattern saved): evaluates the saved pattern and requires that the
      edit actually changed the expected destination path (avoiding false alerts when
      editing unrelated tags on pre-existing non-standard folders).
    - Tier 2 (no organize_pattern saved yet): checks if old_track matched any candidate
      preset under library_root and new_track no longer matches it.
    """
    pat = (organize_pattern or "").strip()
    if pat:
        base = resolve_effective_organize_base(organize_base_dir, library_root)
        abs_pat = is_absolute_pattern(pat)
        if not abs_pat:
            if not base:
                return False, None
            if not _is_path_inside_base(new_track.abs_path, base):
                org_only = _resolve_base_dir(organize_base_dir)
                if org_only and _is_path_inside_base(new_track.abs_path, org_only):
                    base = org_only
                else:
                    return False, None
        new_ev = evaluate_pattern(pat, new_track, base_dir=base)
        if new_ev.error or new_ev.missing_tags or new_ev.dst is None:
            return False, None
        if _paths_equal_exact(Path(new_track.abs_path), new_ev.dst):
            return False, None
        if old_track is not None:
            old_ev = evaluate_pattern(pat, old_track, base_dir=base)
            if (
                not old_ev.error
                and not old_ev.missing_tags
                and old_ev.dst is not None
                and _paths_equal_exact(old_ev.dst, new_ev.dst)
            ):
                return False, None
        return True, None

    # Tier 2: zero-config exact preset match against old_track inside library_root
    root = _resolve_base_dir(library_root)
    if not root or old_track is None or not _is_path_inside_base(new_track.abs_path, root):
        return False, None
    detected = detect_matching_pattern(old_track, root, candidate_patterns)
    if not detected:
        return False, None
    new_ev = evaluate_pattern(detected, new_track, base_dir=root)
    if new_ev.error or new_ev.missing_tags or new_ev.dst is None:
        return False, None
    if _paths_equal_exact(Path(new_track.abs_path), new_ev.dst):
        return False, None
    return True, detected


def _is_same_file_case_diff(src: Path, dst: Path) -> bool:
    """Returns True if src and dst refer to the same file on a case-insensitive FS with different casing."""
    if _paths_equal_exact(src, dst):
        return False
    if src.is_symlink() or dst.is_symlink():
        return False
    src_norm = os.path.normpath(os.path.abspath(str(src)))
    dst_norm = os.path.normpath(os.path.abspath(str(dst)))
    if src_norm.casefold() != dst_norm.casefold():
        return False
    try:
        return src.exists() and dst.exists() and os.path.samefile(src, dst)
    except OSError:
        return False


def build_organize_plan(
    tracks: list[Track],
    base_dir: Optional[str | Path],
    pattern: str,
    mode: str = "move",
    collision_policy: str = "skip",  # "skip" or "rename"
    move_companions: bool = True,
) -> OrganizePlan:
    """Builds a previewable plan of file moves/renames/copies and companion-file migrations."""
    items: list[OrganizePlanItem] = []
    claimed_targets: dict[str, int] = {}  # casefolded normalized dst -> first item index
    uses_abs = is_absolute_pattern(pattern)

    for idx, track in enumerate(tracks):
        src = Path(track.abs_path)
        if not src.is_file():
            items.append(
                OrganizePlanItem(
                    track=track,
                    src=src,
                    dst=None,
                    status="error",
                    detail="Source file not found on disk",
                    enabled=False,
                )
            )
            continue

        ev = evaluate_pattern(pattern, track, base_dir=base_dir)
        if ev.error:
            items.append(
                OrganizePlanItem(
                    track=track,
                    src=src,
                    dst=ev.dst,
                    status="error",
                    detail=ev.error,
                    missing_tags=ev.missing_tags,
                    enabled=False,
                )
            )
            continue

        assert ev.dst is not None
        dst = ev.dst

        if ev.missing_tags:
            items.append(
                OrganizePlanItem(
                    track=track,
                    src=src,
                    dst=dst,
                    status="missing_tag",
                    detail=f"Missing: {', '.join(ev.missing_tags)}",
                    missing_tags=ev.missing_tags,
                    enabled=False,
                )
            )
            continue

        if _paths_equal_exact(src, dst):
            items.append(
                OrganizePlanItem(
                    track=track,
                    src=src,
                    dst=dst,
                    status="unchanged",
                    detail="Already matches pattern",
                    enabled=False,
                )
            )
            continue

        case_only = _is_same_file_case_diff(src, dst)

        # Collision detection (batch duplicate or existing different file/symlink on disk)
        norm_key = os.path.normpath(os.path.abspath(str(dst))).casefold()
        on_disk_conflict = (not case_only) and (dst.exists() or dst.is_symlink())
        batch_conflict = norm_key in claimed_targets

        if on_disk_conflict or batch_conflict:
            if collision_policy == "rename":
                candidate = dst
                stem = dst.stem
                suffix = dst.suffix
                parent = dst.parent
                counter = 1
                while True:
                    cand_key = os.path.normpath(os.path.abspath(str(candidate))).casefold()
                    is_self = _paths_equal_exact(src, candidate)
                    if cand_key not in claimed_targets and (
                        (not candidate.exists() and not candidate.is_symlink())
                        or (is_self and mode != "copy")
                    ):
                        break
                    candidate = parent / f"{stem} ({counter}){suffix}"
                    counter += 1
                dst = candidate
                norm_key = os.path.normpath(os.path.abspath(str(dst))).casefold()
                if mode != "copy" and _paths_equal_exact(src, dst):
                    claimed_targets[norm_key] = idx
                    items.append(
                        OrganizePlanItem(
                            track=track,
                            src=src,
                            dst=dst,
                            status="unchanged",
                            detail="Already at target path",
                            enabled=False,
                        )
                    )
                    continue
                detail = "Auto-numbered to avoid conflict"
            else:
                reason = (
                    "Duplicate target in selection"
                    if batch_conflict
                    else "Destination file already exists"
                )
                items.append(
                    OrganizePlanItem(
                        track=track,
                        src=src,
                        dst=dst,
                        status="conflict",
                        detail=reason,
                        enabled=False,
                    )
                )
                continue
        else:
            detail = ""

        claimed_targets[norm_key] = idx
        if mode == "copy":
            status = "copy"
        elif case_only or _paths_equal_exact(src.parent, dst.parent):
            status = "rename"
        else:
            status = "move"

        items.append(
            OrganizePlanItem(
                track=track,
                src=src,
                dst=dst,
                status=status,
                detail=detail,
                enabled=True,
            )
        )

    companions: list[CompanionPlanItem] = []
    if mode == "move" and move_companions:
        companions = _plan_companion_moves(items)

    return OrganizePlan(items=items, companions=companions, uses_absolute_pattern=uses_abs)


def _plan_companion_moves(items: list[OrganizePlanItem]) -> list[CompanionPlanItem]:
    """Plans companion file moves (cover.jpg, .lrc, .cue, etc.) when an entire folder empties to one destination."""
    by_src_dir: dict[Path, list[OrganizePlanItem]] = {}
    for it in items:
        if not it.enabled or it.dst is None or it.status not in {"move", "rename"}:
            continue
        try:
            src_dir = it.src.parent.resolve()
        except OSError:
            src_dir = it.src.parent
        by_src_dir.setdefault(src_dir, []).append(it)

    companions: list[CompanionPlanItem] = []
    planned_dsts: set[str] = set()

    for src_dir, dir_items in by_src_dir.items():
        if not src_dir.is_dir():
            continue

        # All moved tracks from this folder must share the exact same destination folder
        dst_dirs: set[Path] = set()
        moved_audio_names: set[str] = set()
        for it in dir_items:
            assert it.dst is not None
            try:
                dst_dir = it.dst.parent.resolve()
            except OSError:
                dst_dir = it.dst.parent
            dst_dirs.add(dst_dir)
            moved_audio_names.add(it.src.name)

        if len(dst_dirs) != 1:
            continue
        dst_dir = next(iter(dst_dirs))
        if _paths_equal_exact(src_dir, dst_dir):
            continue

        # Verify ZERO other audio files remain in src_dir
        try:
            entries = list(src_dir.iterdir())
        except OSError:
            continue

        remaining_audio = [
            e
            for e in entries
            if e.is_file()
            and e.suffix.lower() in SUPPORTED_EXTENSIONS
            and e.name not in moved_audio_names
        ]
        if remaining_audio:
            continue

        for e in sorted(entries, key=lambda p: p.name.lower()):
            if not e.is_file():
                continue
            if e.suffix.lower() not in COMPANION_EXTENSIONS:
                continue
            target = dst_dir / e.name
            target_key = os.path.normpath(os.path.abspath(str(target))).casefold()
            if target.exists() or target.is_symlink() or target_key in planned_dsts:
                continue
            planned_dsts.add(target_key)
            companions.append(CompanionPlanItem(src=e, dst=target, source_dir=src_dir))

    return companions


def _open_exclusive_write(dst: Path):
    """Atomically creates dst for writing, raising FileExistsError if it already exists."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(str(dst), flags, 0o666)
    return os.fdopen(fd, "wb")


def _copy_verified_and_unlink(
    src: Path,
    dst: Path,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> None:
    """Cross-device safe move: Copy -> fsync -> SHA-256 verify -> unlink."""
    hasher = hashlib.sha256()
    written = 0
    created_dst = False
    try:
        with open(src, "rb") as fsrc, _open_exclusive_write(dst) as fdst:
            created_dst = True
            while True:
                if is_cancelled and is_cancelled():
                    raise InterruptedError("Operation cancelled")
                buf = fsrc.read(COPY_CHUNK_SIZE)
                if not buf:
                    break
                fdst.write(buf)
                hasher.update(buf)
                written += len(buf)
            fdst.flush()
            os.fsync(fdst.fileno())
        try:
            shutil.copystat(src, dst)
        except OSError:
            pass

        if not dst.is_file() or dst.stat().st_size != written:
            raise RuntimeError("Destination size mismatch after copy — source kept safe")

        dst_digest = sha256_file(dst, is_cancelled=is_cancelled)
        if dst_digest != hasher.hexdigest():
            raise RuntimeError("SHA-256 checksum mismatch — source kept safe")
    except BaseException:
        if created_dst:
            try:
                if dst.exists():
                    _safe_unlink(dst)
            except OSError:
                pass
        raise

    _safe_unlink(src)


def safe_move_file(
    src: Path,
    dst: Path,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> None:
    """Moves src to dst: instant atomic os.rename on same device, SHA-256 verified move across devices."""
    if not src.is_file():
        raise FileNotFoundError(f"Source file not found: {src}")

    dst.parent.mkdir(parents=True, exist_ok=True)

    # Case-only rename on case-insensitive filesystems (two-step temp hop for dirs & filename)
    if _is_same_file_case_diff(src, dst):
        if not _paths_equal_exact(src.parent, dst.parent):
            src_parts = Path(os.path.normpath(os.path.abspath(str(src.parent)))).parts
            dst_parts = Path(os.path.normpath(os.path.abspath(str(dst.parent)))).parts
            if len(src_parts) == len(dst_parts):
                cur_dir = Path(dst_parts[0])
                for sp, dp in zip(src_parts[1:], dst_parts[1:]):
                    if sp != dp and sp.casefold() == dp.casefold():
                        old_d = cur_dir / sp
                        new_d = cur_dir / dp
                        tmp_d = cur_dir / f".{sp}.riffle_case_{uuid.uuid4().hex[:8]}"
                        os.rename(old_d, tmp_d)
                        try:
                            os.rename(tmp_d, new_d)
                        except BaseException:
                            try:
                                os.rename(tmp_d, old_d)
                            except OSError:
                                pass
                            raise
                    cur_dir = cur_dir / dp
        cur_src = dst.parent / src.name
        if src.name != dst.name:
            tmp = cur_src.with_name(f".{src.name}.riffle_case_{uuid.uuid4().hex[:8]}")
            os.rename(cur_src, tmp)
            try:
                os.rename(tmp, dst)
            except BaseException:
                try:
                    os.rename(tmp, cur_src)
                except OSError:
                    pass
                raise
        return

    if dst.exists() or dst.is_symlink():
        raise FileExistsError(f"Destination already exists: {dst}")

    same_device = False
    try:
        same_device = src.stat().st_dev == dst.parent.stat().st_dev
    except OSError:
        same_device = False

    if same_device:
        try:
            os.rename(src, dst)
            return
        except OSError as exc:
            # Fall back to verified copy-then-delete if EXDEV
            if getattr(exc, "errno", None) != errno.EXDEV:
                raise

    _copy_verified_and_unlink(src, dst, is_cancelled=is_cancelled)


def safe_copy_file(
    src: Path,
    dst: Path,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> None:
    """Copies src to dst atomically without ever overwriting existing files."""
    if not src.is_file():
        raise FileNotFoundError(f"Source file not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        raise FileExistsError(f"Destination already exists: {dst}")
    created_dst = False
    try:
        with open(src, "rb") as fsrc, _open_exclusive_write(dst) as fdst:
            created_dst = True
            while True:
                if is_cancelled and is_cancelled():
                    raise InterruptedError("Operation cancelled")
                buf = fsrc.read(COPY_CHUNK_SIZE)
                if not buf:
                    break
                fdst.write(buf)
            fdst.flush()
            os.fsync(fdst.fileno())
        try:
            shutil.copystat(src, dst)
        except OSError:
            pass
    except BaseException:
        if created_dst:
            try:
                if dst.exists():
                    _safe_unlink(dst)
            except OSError:
                pass
        raise


def check_organize_disk_space(plan: OrganizePlan, mode: str) -> tuple[bool, int, int]:
    """Returns (has_enough_space, required_bytes, free_bytes) for copy or cross-device moves."""
    needed_by_dev: dict[int, tuple[Path, int]] = {}
    for it in plan.items:
        if not it.enabled or it.dst is None or it.status not in {"move", "rename", "copy"}:
            continue
        size = max(0, it.track.size)
        if size == 0:
            continue
        probe = it.dst.parent
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            dst_dev = probe.stat().st_dev
        except OSError:
            continue
        if mode == "copy":
            prev_probe, prev_req = needed_by_dev.get(dst_dev, (probe, 0))
            needed_by_dev[dst_dev] = (prev_probe, prev_req + size)
        else:
            try:
                if it.src.stat().st_dev != dst_dev:
                    prev_probe, prev_req = needed_by_dev.get(dst_dev, (probe, 0))
                    needed_by_dev[dst_dev] = (prev_probe, prev_req + size)
            except OSError:
                pass

    for probe, req in needed_by_dev.values():
        ok, free = check_disk_space(probe, req)
        if not ok:
            return False, req, free
    return True, 0, 0


def prune_empty_dirs(
    candidate_dirs: Iterable[Path],
    protected_roots: Iterable[Path] = (),
) -> list[Path]:
    """Recursively removes strictly empty directories upward, never touching protected roots."""
    home = Path.home()
    default_protected = (
        home,
        home / "Music",
        home / "Downloads",
        home / "Desktop",
        home / "Documents",
        home / "Videos",
        home / "Pictures",
    )
    protected: list[Path] = []
    for root in (*default_protected, *protected_roots):
        if root is None:
            continue
        try:
            r = Path(root).expanduser().resolve()
            protected.append(r)
        except OSError:
            pass

    def _is_protected(d: Path) -> bool:
        try:
            resolved = d.resolve()
        except OSError:
            return True
        if resolved.parent == resolved or os.path.ismount(str(resolved)):
            # Filesystem root or mount point
            return True
        for p in protected:
            if resolved == p:
                return True
            # Never remove an ancestor of a protected root
            if is_inside_folder(p, resolved):
                return True
        return False

    # Sort deepest directories first
    uniq: list[Path] = []
    seen: set[Path] = set()
    for d in candidate_dirs:
        p = Path(d)
        if p.is_symlink():
            continue
        try:
            rd = p.resolve()
        except OSError:
            continue
        if rd not in seen:
            seen.add(rd)
            uniq.append(rd)
    uniq.sort(key=lambda p: len(p.parts), reverse=True)

    pruned: list[Path] = []
    for start_dir in uniq:
        cur = start_dir
        while cur.exists() and cur.is_dir():
            if cur.is_symlink() or _is_protected(cur):
                break
            try:
                # Strictly empty check: do not remove if ANY entry remains
                if next(cur.iterdir(), None) is not None:
                    break
                ok, _trash_loc = move_path_to_trash(cur)
                if not ok:
                    cur.rmdir()
                pruned.append(cur)
                cur = cur.parent
            except OSError:
                break

    return pruned


@dataclass
class OrganizeResult:
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    moved_pairs: list[tuple[str, Path]] = field(default_factory=list)
    copied_pairs: list[tuple[str, str]] = field(default_factory=list)
    companion_moves: list[tuple[str, str]] = field(default_factory=list)
    pruned_dirs: list[Path] = field(default_factory=list)
    cancelled: bool = False


class OrganizeWorker(QThread):
    """Executes an OrganizePlan (move or copy), moves companion files, and prunes strictly empty folders."""

    progress = pyqtSignal(int, int, str, str)  # current, total, stage, filename
    finished_organize = pyqtSignal(object)  # OrganizeResult

    def __init__(
        self,
        plan: OrganizePlan,
        mode: str = "move",
        prune_empty: bool = True,
        protected_roots: Iterable[Path] = (),
    ):
        super().__init__()
        self.plan = plan
        self.mode = mode
        self.prune_empty = prune_empty
        self.protected_roots = list(protected_roots)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        res = OrganizeResult()
        active_items = [
            it
            for it in self.plan.items
            if it.enabled and it.dst is not None and it.status in {"move", "rename", "copy"}
        ]
        res.skipped = len(self.plan.items) - len(active_items)
        total = max(1, len(active_items))
        candidate_prune_dirs: set[Path] = set()
        moved_src_dirs_ok: set[Path] = set()

        for idx, item in enumerate(active_items, start=1):
            if self._cancelled:
                res.cancelled = True
                break
            assert item.dst is not None
            stage = "Copying" if self.mode == "copy" else "Organizing"
            self.progress.emit(idx, total, stage, item.src.name)

            try:
                if self.mode == "copy":
                    existed_before = item.dst.exists()
                    safe_copy_file(item.src, item.dst, is_cancelled=lambda: self._cancelled)
                    res.succeeded += 1
                    if not existed_before:
                        res.copied_pairs.append((item.track.abs_path, str(item.dst.resolve())))
                else:
                    old_parent = item.src.parent
                    safe_move_file(item.src, item.dst, is_cancelled=lambda: self._cancelled)
                    res.succeeded += 1
                    res.moved_pairs.append((item.track.abs_path, item.dst))
                    candidate_prune_dirs.add(old_parent)
                    try:
                        moved_src_dirs_ok.add(old_parent.resolve())
                    except OSError:
                        moved_src_dirs_ok.add(old_parent)
            except InterruptedError:
                res.cancelled = True
                break
            except Exception as exc:
                res.failed += 1
                res.errors.append(f"{item.src.name}: {exc}")

        # Move companion files only for source directories where no audio files remain
        if self.mode == "move" and not res.cancelled and self.plan.companions:
            for comp in self.plan.companions:
                if self._cancelled:
                    res.cancelled = True
                    break
                if comp.source_dir not in moved_src_dirs_ok:
                    continue
                if not comp.src.is_file() or comp.dst.exists() or comp.dst.is_symlink():
                    continue
                # Double-check zero audio files remain in source_dir before moving companion
                try:
                    has_audio = any(
                        e.is_file() and e.suffix.lower() in SUPPORTED_EXTENSIONS
                        for e in comp.source_dir.iterdir()
                    )
                except OSError:
                    continue
                if has_audio:
                    continue
                try:
                    safe_move_file(comp.src, comp.dst, is_cancelled=lambda: self._cancelled)
                    res.companion_moves.append((str(comp.src), str(comp.dst)))
                    candidate_prune_dirs.add(comp.source_dir)
                except Exception as exc:
                    res.errors.append(f"{comp.src.name} (companion): {exc}")

        if self.mode == "move" and self.prune_empty and candidate_prune_dirs:
            res.pruned_dirs = prune_empty_dirs(
                candidate_prune_dirs, protected_roots=self.protected_roots
            )

        self.finished_organize.emit(res)


class UndoOrganizeWorker(QThread):
    """Reverses or replays a FileOrganizeAction safely in the background."""

    finished_undo = pyqtSignal(list, list, list, list)
    # moved_pairs [(old_abs, new_dst_path)], companion_ok, pruned_dirs, errors

    def __init__(
        self,
        track_moves: list[tuple[str, str]],
        companion_moves: list[tuple[str, str]],
        protected_roots: list[str],
        prune_empty: bool = True,
    ):
        super().__init__()
        self.track_moves = track_moves
        self.companion_moves = companion_moves
        self.protected_roots = [Path(p) for p in protected_roots if p]
        self.prune_empty = prune_empty
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        moved_pairs: list[tuple[str, Path]] = []
        companion_ok: list[tuple[str, str]] = []
        errors: list[str] = []
        candidate_prune_dirs: set[Path] = set()

        for src_str, dst_str in self.track_moves:
            if self._cancelled:
                break
            src = Path(src_str)
            dst = Path(dst_str)
            try:
                old_parent = src.parent
                safe_move_file(src, dst, is_cancelled=lambda: self._cancelled)
                moved_pairs.append((src_str, dst))
                candidate_prune_dirs.add(old_parent)
            except InterruptedError:
                break
            except Exception as exc:
                errors.append(f"{src.name}: {exc}")

        for src_str, dst_str in self.companion_moves:
            if self._cancelled:
                break
            src = Path(src_str)
            dst = Path(dst_str)
            if not src.is_file():
                continue
            try:
                old_parent = src.parent
                safe_move_file(src, dst, is_cancelled=lambda: self._cancelled)
                companion_ok.append((src_str, dst_str))
                candidate_prune_dirs.add(old_parent)
            except InterruptedError:
                break
            except Exception as exc:
                errors.append(f"{src.name} (companion): {exc}")

        pruned: list[Path] = []
        if self.prune_empty and candidate_prune_dirs and not self._cancelled:
            pruned = prune_empty_dirs(candidate_prune_dirs, protected_roots=self.protected_roots)

        self.finished_undo.emit(moved_pairs, companion_ok, pruned, errors)


class UndoCopyOrganizeWorker(QThread):
    """Safely undoes (moves copies to Trash) or redoes (restores/re-copies) a FileCopyOrganizeAction."""

    finished_undo_copy = pyqtSignal(dict, list, list)
    # trashed_locs_update {dst_abs: trash_loc}, pruned_dirs, errors

    def __init__(
        self,
        copied_pairs: list[tuple[str, str]],
        trashed_locs: dict[str, str],
        protected_roots: list[str],
        is_undo: bool = True,
    ):
        super().__init__()
        self.copied_pairs = list(copied_pairs)
        self.trashed_locs = dict(trashed_locs)
        self.protected_roots = [Path(p) for p in protected_roots if p]
        self.is_undo = is_undo
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        updated_locs: dict[str, str] = {}
        pruned: list[Path] = []
        errors: list[str] = []

        if self.is_undo:
            candidate_prune_dirs: set[Path] = set()
            for _src_str, dst_str in reversed(self.copied_pairs):
                if self._cancelled:
                    break
                dst = Path(dst_str)
                if dst.is_symlink() or not dst.is_file():
                    continue
                try:
                    ok, trash_loc = move_path_to_trash(dst)
                except Exception as exc:
                    errors.append(f"{dst.name}: {exc}")
                    continue
                if ok:
                    updated_locs[dst_str] = trash_loc
                    candidate_prune_dirs.add(dst.parent)
                else:
                    errors.append(f"{dst.name}: Could not move copy to Trash")
            if candidate_prune_dirs and not self._cancelled:
                pruned = prune_empty_dirs(
                    candidate_prune_dirs, protected_roots=self.protected_roots
                )
        else:
            for src_str, dst_str in self.copied_pairs:
                if self._cancelled:
                    break
                dst = Path(dst_str)
                if dst.exists() or dst.is_symlink():
                    continue
                trash_loc = self.trashed_locs.get(dst_str, "")
                if trash_loc and Path(trash_loc).exists():
                    try:
                        restore_from_trash(dst, trash_loc)
                        updated_locs[dst_str] = ""
                        continue
                    except Exception as exc:
                        errors.append(f"{dst.name}: {exc}")
                        continue
                src = Path(src_str)
                if src.is_file():
                    try:
                        safe_copy_file(src, dst, is_cancelled=lambda: self._cancelled)
                        updated_locs[dst_str] = ""
                    except InterruptedError:
                        break
                    except Exception as exc:
                        errors.append(f"{dst.name}: {exc}")
                else:
                    errors.append(
                        f"{dst.name}: Original file is missing and Trash copy is unavailable"
                    )

        self.finished_undo_copy.emit(updated_locs, pruned, errors)
