import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QThread, pyqtSignal

from riffle.file_ops import is_inside_folder, move_path_to_trash
from riffle.organizer import prune_empty_dirs
from riffle.scanner import SUPPORTED_EXTENSIONS

OS_JUNK_EXACT = {
    ".ds_store",
    "thumbs.db",
    "ehthumbs.db",
}
OS_JUNK_SUFFIXES = (".tmp", ".part", ".crdownload")


@dataclass
class CleanCandidate:
    path: Path
    category: str  # "empty_dir" | "os_junk" | "orphan_dir"
    details: str
    size: int
    default_checked: bool


def is_os_junk_file(filename: str) -> bool:
    low = filename.lower()
    if low in OS_JUNK_EXACT:
        return True
    if low.startswith("._") and len(low) > 2:
        return True
    if low.endswith(OS_JUNK_SUFFIXES):
        return True
    return False


def _build_protected_roots(root_dir: Path) -> list[Path]:
    home = Path.home()
    app_dir = Path(__file__).resolve().parent.parent
    raw = (
        root_dir,
        app_dir,
        home,
        home / "Music",
        home / "Downloads",
        home / "Desktop",
        home / "Documents",
        home / "Videos",
        home / "Pictures",
    )
    out: list[Path] = []
    for p in raw:
        try:
            out.append(p.expanduser().resolve())
        except OSError:
            pass
    return out


def _is_protected_dir(d: Path, protected: list[Path]) -> bool:
    if d.is_symlink():
        return True
    try:
        rd = d.resolve()
    except OSError:
        return True
    if rd.parent == rd or os.path.ismount(str(rd)):
        return True
    for p in protected:
        if rd == p or is_inside_folder(p, rd):
            return True
    return False


def scan_for_junk_and_empty(
    root_dir: Path,
    include_empty: bool = True,
    include_os_junk: bool = True,
    include_orphan: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cancel_check: Callable[[], bool] = lambda: False,
) -> list[CleanCandidate]:
    """Read-only scan of root_dir for empty folders, OS junk files, and audio-less orphan folders."""
    root = root_dir.expanduser().resolve()
    if not root.is_dir():
        return []

    protected = _build_protected_roots(root)
    app_dir = Path(__file__).resolve().parent.parent

    # Pass 1: collect directory tree bottom-up while skipping hidden/symlink/app dirs
    walk_entries: list[tuple[Path, list[str], list[str], bool]] = []
    # (dir_path, subdirs_walked, filenames, had_skipped_subdir)
    stack: list[tuple[Path, bool]] = [(root, False)]
    visited_order: list[tuple[Path, list[str], list[str], bool]] = []
    dirs_scanned = 0

    while stack:
        if cancel_check():
            return []
        cur, _ = stack.pop()
        if cur.is_symlink():
            continue
        try:
            entries = sorted(os.scandir(cur), key=lambda e: e.name)
        except OSError:
            continue

        subdirs: list[str] = []
        files: list[str] = []
        had_skipped = False
        child_paths: list[Path] = []

        for ent in entries:
            name = ent.name
            try:
                is_link = ent.is_symlink()
                is_dir = ent.is_dir(follow_symlinks=False)
            except OSError:
                had_skipped = True
                continue
            if is_link:
                had_skipped = True
                continue
            if is_dir:
                child_p = Path(ent.path)
                if name.startswith("."):
                    had_skipped = True
                    continue
                try:
                    if child_p.resolve() == app_dir:
                        had_skipped = True
                        continue
                except OSError:
                    had_skipped = True
                    continue
                subdirs.append(name)
                child_paths.append(child_p)
            else:
                files.append(name)

        dirs_scanned += 1
        if progress_cb and (dirs_scanned == 1 or dirs_scanned % 15 == 0):
            progress_cb(dirs_scanned, str(cur))
        visited_order.append((cur, subdirs, files, had_skipped))
        for cp in reversed(child_paths):
            stack.append((cp, False))

    # Reverse for bottom-up aggregation
    walk_entries = list(reversed(visited_order))

    # Per-directory subtree summaries
    # dir -> dict with has_audio, has_any_file, has_non_junk_file, has_skipped,
    #         total_bytes, sample_files, file_count, empty_sub_count
    stats: dict[Path, dict] = {}
    os_junk_candidates: list[CleanCandidate] = []

    for cur, subdirs, files, had_skipped in walk_entries:
        if cancel_check():
            return []
        has_audio = False
        has_any_file = False
        has_non_junk = False
        has_skipped_sub = had_skipped
        total_bytes = 0
        file_count = 0
        sample_files: list[str] = []

        for fn in files:
            fp = cur / fn
            has_any_file = True
            file_count += 1
            try:
                sz = fp.stat().st_size if not fp.is_symlink() else 0
            except OSError:
                sz = 0
            total_bytes += sz
            ext = os.path.splitext(fn)[1].lower()
            if is_os_junk_file(fn):
                if include_os_junk:
                    os_junk_candidates.append(
                        CleanCandidate(
                            path=fp,
                            category="os_junk",
                            details="OS / temporary junk file",
                            size=sz,
                            default_checked=True,
                        )
                    )
            elif ext in SUPPORTED_EXTENSIONS:
                has_audio = True
            else:
                has_non_junk = True
                if len(sample_files) < 4:
                    sample_files.append(fn)

        for sd in subdirs:
            st = stats.get(cur / sd)
            if st is None:
                has_skipped_sub = True
                continue
            has_audio = has_audio or st["has_audio"]
            has_any_file = has_any_file or st["has_any_file"]
            has_non_junk = has_non_junk or st["has_non_junk_file"]
            has_skipped_sub = has_skipped_sub or st["has_skipped"]
            total_bytes += st["total_bytes"]
            file_count += st["file_count"]
            for sf in st["sample_files"]:
                if len(sample_files) < 4:
                    sample_files.append(sf)

        stats[cur] = {
            "has_audio": has_audio,
            "has_any_file": has_any_file,
            "has_non_junk_file": has_non_junk,
            "has_skipped": has_skipped_sub,
            "total_bytes": total_bytes,
            "file_count": file_count,
            "sample_files": sample_files,
        }

    # Determine which directories are empty or orphan (top-down so nested empty/orphan collapse under parent)
    empty_candidates: list[CleanCandidate] = []
    orphan_candidates: list[CleanCandidate] = []
    covered_roots: set[Path] = set()

    def _is_under_covered(p: Path) -> bool:
        return p in covered_roots or any(parent in covered_roots for parent in p.parents)

    for cur, _subdirs, _files, _had_skipped in visited_order:
        if cancel_check():
            return []
        if _is_protected_dir(cur, protected):
            continue
        if _is_under_covered(cur):
            continue
        st = stats.get(cur)
        if not st or st["has_skipped"] or st["has_audio"]:
            continue

        if not st["has_any_file"]:
            if include_empty:
                empty_candidates.append(
                    CleanCandidate(
                        path=cur,
                        category="empty_dir",
                        details="Strictly empty folder (0 files)",
                        size=0,
                        default_checked=True,
                    )
                )
                covered_roots.add(cur)
        elif st["has_non_junk_file"]:
            if include_orphan:
                preview = ", ".join(st["sample_files"][:3])
                if st["file_count"] > 3:
                    preview += f", +{st['file_count'] - 3} more"
                orphan_candidates.append(
                    CleanCandidate(
                        path=cur,
                        category="orphan_dir",
                        details=f"No audio · {st['file_count']} file(s): {preview}",
                        size=st["total_bytes"],
                        default_checked=False,
                    )
                )
                covered_roots.add(cur)

    # Filter out OS junk files that already live inside a flagged orphan_dir
    if orphan_candidates and os_junk_candidates:
        orphan_paths = {c.path for c in orphan_candidates}
        os_junk_candidates = [
            c
            for c in os_junk_candidates
            if not any(parent in orphan_paths for parent in c.path.parents)
        ]

    empty_candidates.sort(key=lambda c: str(c.path).casefold())
    os_junk_candidates.sort(key=lambda c: str(c.path).casefold())
    orphan_candidates.sort(key=lambda c: (-c.size, str(c.path).casefold()))

    return empty_candidates + os_junk_candidates + orphan_candidates


class CleanScanWorker(QThread):
    """Background worker that scans a folder for empty dirs, OS junk, and orphan dirs."""

    progress = pyqtSignal(int, str)  # dirs_scanned, current_dir
    finished_scan = pyqtSignal(list) # list[CleanCandidate]
    error = pyqtSignal(str)

    def __init__(
        self,
        root_dir: Path,
        include_empty: bool = True,
        include_os_junk: bool = True,
        include_orphan: bool = True,
    ):
        super().__init__()
        self.root_dir = Path(root_dir)
        self.include_empty = include_empty
        self.include_os_junk = include_os_junk
        self.include_orphan = include_orphan
        self._cancelled = False
        self.was_cancelled = False

    def cancel(self):
        self._cancelled = True
        self.was_cancelled = True

    def run(self):
        try:
            items = scan_for_junk_and_empty(
                self.root_dir,
                include_empty=self.include_empty,
                include_os_junk=self.include_os_junk,
                include_orphan=self.include_orphan,
                progress_cb=lambda n, p: self.progress.emit(n, p),
                cancel_check=lambda: self._cancelled,
            )
            self.finished_scan.emit(items)
        except Exception as exc:
            self.error.emit(str(exc))


class CleanExecuteWorker(QThread):
    """Safely trashes checked junk/orphan items and rmdirs strictly empty folders."""

    progress = pyqtSignal(int, int, str)
    # trashed_pairs [(orig, trash_loc)], removed_empty_dirs [str], errors [str]
    finished_clean = pyqtSignal(list, list, list)

    def __init__(
        self,
        candidates: list[CleanCandidate],
        protected_roots: list[Path],
    ):
        super().__init__()
        self.candidates = list(candidates)
        self.protected_roots = list(protected_roots)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def _remove_empty_tree(self, top_dir: Path, removed: list[str], errors: list[str]):
        if not top_dir.exists() or top_dir.is_symlink():
            return
        # Remove deepest strictly empty subdirectories first
        for cur_root, _dirs, _files in os.walk(top_dir, topdown=False, followlinks=False):
            p = Path(cur_root)
            if p.is_symlink():
                continue
            try:
                if next(p.iterdir(), None) is None:
                    p.rmdir()
                    removed.append(str(p))
            except OSError as exc:
                errors.append(f"{p.name}: {exc}")

    def run(self):
        trashed_pairs: list[tuple[str, str]] = []
        removed_empty_dirs: list[str] = []
        errors: list[str] = []
        prune_parents: list[Path] = []

        total = len(self.candidates)
        for idx, cand in enumerate(self.candidates, start=1):
            if self._cancelled:
                break
            p = cand.path
            self.progress.emit(idx, total, p.name)
            if not p.exists():
                continue

            if cand.category == "empty_dir":
                # Re-verify directory is still strictly empty and not a symlink (TOCTOU guard)
                if p.is_symlink() or not p.is_dir():
                    continue
                still_empty = True

                def _on_walk_err(_exc):
                    nonlocal still_empty
                    still_empty = False

                try:
                    for _r, _ds, _fs in os.walk(p, followlinks=False, onerror=_on_walk_err):
                        if not still_empty or _fs:
                            still_empty = False
                            break
                        if any((Path(_r) / d).is_symlink() for d in _ds):
                            still_empty = False
                            break
                except OSError:
                    still_empty = False
                if not still_empty:
                    errors.append(f"{p.name}: Skipped (folder is no longer empty)")
                    continue
                ok, trash_loc = move_path_to_trash(p)
                if ok:
                    if trash_loc:
                        trashed_pairs.append((str(p), trash_loc))
                    else:
                        removed_empty_dirs.append(str(p))
                    prune_parents.append(p.parent)
                else:
                    self._remove_empty_tree(p, removed_empty_dirs, errors)
                    prune_parents.append(p.parent)
            elif cand.category == "orphan_dir":
                # Re-verify orphan_dir is not a symlink and still contains zero audio files/symlinks/hidden dirs
                if p.is_symlink() or not p.is_dir():
                    continue
                still_orphan = True

                def _on_orphan_err(_exc):
                    nonlocal still_orphan
                    still_orphan = False

                try:
                    for _r, _ds, _fs in os.walk(p, followlinks=False, onerror=_on_orphan_err):
                        if not still_orphan:
                            break
                        if any(d.startswith(".") or (Path(_r) / d).is_symlink() for d in _ds):
                            still_orphan = False
                            break
                        for _fn in _fs:
                            _fp = Path(_r) / _fn
                            if _fp.is_symlink() or _fp.suffix.lower() in SUPPORTED_EXTENSIONS:
                                still_orphan = False
                                break
                        if not still_orphan:
                            break
                except OSError:
                    still_orphan = False
                if not still_orphan:
                    errors.append(f"{p.name}: Skipped (folder now contains audio, hidden dirs, or symlinks)")
                    continue
                ok, trash_loc = move_path_to_trash(p)
                if ok:
                    trashed_pairs.append((str(p), trash_loc or ""))
                    prune_parents.append(p.parent)
                else:
                    errors.append(f"{p.name}: System Trash rejected item")
            else:
                # os_junk file -> always move to OS System Trash
                ok, trash_loc = move_path_to_trash(p)
                if ok:
                    trashed_pairs.append((str(p), trash_loc or ""))
                    prune_parents.append(p.parent)
                else:
                    errors.append(f"{p.name}: System Trash rejected item")

        # Prune any parent folders that became 100% empty after trashing junk/orphan items
        if prune_parents and not self._cancelled:
            extra_pruned = prune_empty_dirs(
                prune_parents, protected_roots=self.protected_roots
            )
            for ep in extra_pruned:
                s = str(ep)
                if s not in removed_empty_dirs:
                    removed_empty_dirs.append(s)

        self.finished_clean.emit(trashed_pairs, removed_empty_dirs, errors)
