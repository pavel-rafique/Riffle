import datetime
import errno
import hashlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QFile, QThread, pyqtSignal

from riffle.scanner import Track

COPY_CHUNK_SIZE = 1024 * 1024  # 1 MiB chunks for responsive cancel & smooth progress


def _safe_unlink(path: Path) -> None:
    """Unlinks a file, clearing the Windows read-only attribute first if needed."""
    if sys.platform == "win32":
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
    os.unlink(path)


def is_inside_folder(target: Path, root: Path) -> bool:
    """Returns True if target is equal to or inside root."""
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def check_disk_space(dest_dir: Path, required_bytes: int) -> tuple[bool, int]:
    """Returns (has_enough_space, free_bytes) for dest_dir or its nearest existing parent."""
    probe = dest_dir
    try:
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        usage = shutil.disk_usage(probe)
        return usage.free >= required_bytes, usage.free
    except OSError:
        return True, 0


def _unique_path(dest: Path) -> Path:
    """Avoids overwriting existing files or symlinks by appending (1), (2), etc."""
    if not dest.exists() and not dest.is_symlink():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    parent = dest.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
        counter += 1


def sha256_file(
    filepath: Path,
    on_chunk: Callable[[int], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> str:
    """Computes SHA-256 digest of filepath from disk in 1 MiB chunks."""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as fh:
        while True:
            if is_cancelled and is_cancelled():
                raise InterruptedError("Verification cancelled")
            buf = fh.read(COPY_CHUNK_SIZE)
            if not buf:
                break
            hasher.update(buf)
            if on_chunk:
                on_chunk(len(buf))
    return hasher.hexdigest()


class TransferWorker(QThread):
    """Handles both 'copy' and verified 'move' (Copy -> fsync -> SHA-256 verify -> unlink)."""

    # current_idx, total_count, work_done, work_total, stage_label, filename
    progress = pyqtSignal(int, int, int, int, str, str)
    # succeeded, skipped, failed, errors, dest_entries, moved_pairs
    finished_transfer = pyqtSignal(int, int, int, list, list, list)

    def __init__(
        self,
        tracks: list[Track],
        dest_dir: str,
        mode: str = "copy",  # "copy" or "move"
        preserve_structure: bool = True,
        skip_existing: bool = True,
    ):
        super().__init__()
        if mode not in {"copy", "move"}:
            raise ValueError(f"Unsupported transfer mode: {mode}")
        self.tracks = tracks
        self.dest_dir = Path(dest_dir).expanduser().resolve()
        self.mode = mode
        self.preserve_structure = preserve_structure
        self.skip_existing = skip_existing
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def _copy_and_optionally_hash(
        self,
        src: Path,
        dst: Path,
        idx: int,
        total: int,
        work_before: int,
        work_total: int,
        compute_hash: bool,
    ) -> tuple[int, str]:
        written = 0
        hasher = hashlib.sha256() if compute_hash else None
        try:
            with open(src, "rb") as fsrc, open(dst, "wb") as fdst:
                while True:
                    if self._cancelled:
                        raise InterruptedError("Transfer cancelled")
                    buf = fsrc.read(COPY_CHUNK_SIZE)
                    if not buf:
                        break
                    fdst.write(buf)
                    if hasher is not None:
                        hasher.update(buf)
                    written += len(buf)
                    self.progress.emit(
                        idx,
                        total,
                        min(work_before + written, work_total),
                        work_total,
                        "Copying",
                        src.name,
                    )
                if compute_hash:
                    fdst.flush()
                    os.fsync(fdst.fileno())
            try:
                shutil.copystat(src, dst)
            except OSError:
                pass
            return written, (hasher.hexdigest() if hasher is not None else "")
        except BaseException:
            try:
                if dst.exists():
                    _safe_unlink(dst)
            except OSError:
                pass
            raise

    def run(self):
        succeeded = 0
        skipped = 0
        failed = 0
        errors: list[str] = []
        dest_entries: list[tuple[Track, Path]] = []
        moved_pairs: list[tuple[str, Path]] = []

        total = len(self.tracks)
        raw_bytes = sum(max(0, t.size) for t in self.tracks)
        # Move performs Copy (1x) + Read-back Verify (1x)
        multiplier = 2 if self.mode == "move" else 1
        work_total = max(1, raw_bytes * multiplier)
        work_done = 0

        for idx, track in enumerate(self.tracks, start=1):
            if self._cancelled:
                break

            src = Path(track.abs_path)
            if self.preserve_structure:
                dst = self.dest_dir / Path(track.rel_path)
                if not is_inside_folder(dst, self.dest_dir):
                    dst = self.dest_dir / src.name
            else:
                dst = self.dest_dir / src.name

            file_work = max(0, track.size) * multiplier
            self.progress.emit(
                idx,
                total,
                work_done,
                work_total,
                "Copying",
                src.name,
            )

            try:
                if not src.is_file():
                    failed += 1
                    errors.append(f"{src.name}: Source file not found")
                    work_done += file_work
                    continue

                # Prevent truncating a file onto itself in place
                same_file = False
                if dst.exists():
                    try:
                        same_file = os.path.samefile(src, dst)
                    except OSError:
                        same_file = dst.resolve() == src.resolve()
                if same_file:
                    skipped += 1
                    dest_entries.append((track, dst))
                    work_done += file_work
                    self.progress.emit(idx, total, work_done, work_total, "Skipped", src.name)
                    continue

                dst.parent.mkdir(parents=True, exist_ok=True)

                if dst.exists() or dst.is_symlink():
                    if self.skip_existing:
                        if self.mode == "copy":
                            if not dst.is_file():
                                failed += 1
                                errors.append(f"{src.name}: Destination exists and is not a regular file")
                                work_done += file_work
                                continue
                            skipped += 1
                            dest_entries.append((track, dst))
                            work_done += file_work
                            self.progress.emit(
                                idx, total, work_done, work_total, "Skipped", src.name
                            )
                            continue

                        # Move mode with existing destination: verify identical bytes before deleting src
                        src_stat = src.stat()
                        dst_stat = dst.stat()
                        if src_stat.st_size != dst_stat.st_size:
                            failed += 1
                            errors.append(
                                f"{src.name}: Destination exists with different file size (source kept safe)"
                            )
                            work_done += file_work
                            continue

                        verified_bytes = 0

                        def _on_verify_chunk(n: int):
                            nonlocal verified_bytes
                            verified_bytes += n
                            self.progress.emit(
                                idx,
                                total,
                                min(work_done + verified_bytes, work_total),
                                work_total,
                                "Verifying existing",
                                src.name,
                            )

                        src_digest = sha256_file(
                            src, on_chunk=_on_verify_chunk, is_cancelled=lambda: self._cancelled
                        )
                        dst_digest = sha256_file(
                            dst, on_chunk=_on_verify_chunk, is_cancelled=lambda: self._cancelled
                        )
                        if src_digest != dst_digest:
                            failed += 1
                            errors.append(
                                f"{src.name}: Destination exists with different SHA-256 content (source kept safe)"
                            )
                            work_done += file_work
                            continue

                        _safe_unlink(src)
                        succeeded += 1
                        dest_entries.append((track, dst))
                        moved_pairs.append((track.abs_path, dst))
                        work_done += file_work
                        continue

                    dst = _unique_path(dst)

                if self.mode == "copy":
                    written, _ = self._copy_and_optionally_hash(
                        src, dst, idx, total, work_done, work_total, compute_hash=False
                    )
                    work_done += max(written, track.size)
                    succeeded += 1
                    dest_entries.append((track, dst))
                else:
                    # Phase 1: Copy + fsync + compute source SHA-256
                    written, src_digest = self._copy_and_optionally_hash(
                        src, dst, idx, total, work_done, work_total, compute_hash=True
                    )
                    after_copy_work = work_done + max(written, track.size)

                    # Phase 2: Read back destination from disk & verify size + SHA-256
                    try:
                        if not dst.is_file() or dst.stat().st_size != written:
                            raise RuntimeError(
                                "Destination size mismatch after write — source kept safe"
                            )

                        read_back = 0

                        def _on_verify_dst(n: int):
                            nonlocal read_back
                            read_back += n
                            self.progress.emit(
                                idx,
                                total,
                                min(after_copy_work + read_back, work_total),
                                work_total,
                                "Verifying SHA-256",
                                src.name,
                            )

                        dst_digest = sha256_file(
                            dst,
                            on_chunk=_on_verify_dst,
                            is_cancelled=lambda: self._cancelled,
                        )
                        if dst_digest != src_digest:
                            raise RuntimeError(
                                "SHA-256 checksum mismatch — source kept safe"
                            )
                    except BaseException:
                        try:
                            if dst.exists():
                                _safe_unlink(dst)
                        except OSError:
                            pass
                        raise

                    # Phase 3: Permanently delete source ONLY after verified copy
                    _safe_unlink(src)
                    work_done = after_copy_work + max(written, track.size)
                    succeeded += 1
                    dest_entries.append((track, dst))
                    moved_pairs.append((track.abs_path, dst))

            except InterruptedError:
                break
            except Exception as exc:
                failed += 1
                work_done += file_work
                errors.append(f"{src.name}: {exc}")

        self.finished_transfer.emit(
            succeeded, skipped, failed, errors, dest_entries, moved_pairs
        )


CopyWorker = TransferWorker


class TrashWorker(QThread):
    """Moves tracks to the system Trash (FreeDesktop Trash spec) so they can be restored."""

    progress = pyqtSignal(int, int, str)  # current, total, filename
    finished_trash = pyqtSignal(int, int, list, list)  # trashed, failed, errors, trashed_paths

    def __init__(self, tracks: list[Track]):
        super().__init__()
        self.tracks = tracks
        self.trashed_pairs: list[tuple[str, str]] = []
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        trashed = 0
        failed = 0
        errors: list[str] = []
        trashed_paths: list[str] = []
        self.trashed_pairs = []
        total = len(self.tracks)

        for idx, track in enumerate(self.tracks, start=1):
            if self._cancelled:
                break

            src = Path(track.abs_path)
            self.progress.emit(idx, total, src.name)

            if not src.exists() and not src.is_symlink():
                failed += 1
                errors.append(f"{src.name}: File not found")
                continue

            ok, loc_str = move_path_to_trash(src)
            if ok:
                trashed += 1
                trashed_paths.append(track.abs_path)
                if loc_str:
                    self.trashed_pairs.append((track.abs_path, loc_str))
            else:
                failed += 1
                errors.append(f"{src.name}: System Trash rejected file (check permissions/mount)")

        self.finished_trash.emit(trashed, failed, errors, trashed_paths)


def _locate_trashed_file(orig_path: Path) -> str:
    """Fallback lookup in FreeDesktop Trash dirs if QFile.moveToTrash returns an empty path."""
    if not sys.platform.startswith("linux"):
        return ""
    candidates: list[tuple[Path, Path | None]] = []
    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    home_trash = (Path(xdg_data) if xdg_data else (Path.home() / ".local" / "share")) / "Trash"
    candidates.append((home_trash, None))

    # Also check mount-point .Trash-<uid> / .Trash/<uid>
    try:
        uid = os.getuid()
        probe = orig_path.parent.resolve()
        while probe != probe.parent:
            if os.path.ismount(str(probe)):
                candidates.append((probe / f".Trash-{uid}", probe))
                candidates.append((probe / ".Trash" / str(uid), probe))
                break
            probe = probe.parent
    except OSError:
        pass

    orig_str = str(orig_path)
    try:
        orig_resolved = str(orig_path.parent.resolve() / orig_path.name)
    except OSError:
        orig_resolved = orig_str

    for trash_root, mount_root in candidates:
        info_dir = trash_root / "info"
        files_dir = trash_root / "files"
        if not info_dir.is_dir() or not files_dir.is_dir():
            continue
        try:
            info_files = sorted(
                info_dir.glob("*.trashinfo"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            continue
        for inf in info_files[:200]:
            try:
                text = inf.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for line in text.splitlines():
                if not line.startswith("Path="):
                    continue
                raw_p = urllib.parse.unquote(line[5:].strip())
                matched = raw_p in (orig_str, orig_resolved)
                if not matched and mount_root is not None and not raw_p.startswith("/"):
                    cand_abs = str((mount_root / raw_p))
                    matched = cand_abs in (orig_str, orig_resolved)
                if matched:
                    trashed_file = files_dir / inf.name[: -len(".trashinfo")]
                    if trashed_file.exists() or trashed_file.is_symlink():
                        return str(trashed_file)
                break
    return ""


def _freedesktop_move_to_trash(target: Path) -> tuple[bool, str]:
    """Move a file or directory to FreeDesktop Trash (works for empty & non-empty folders too)."""
    target = Path(os.path.abspath(str(target)))
    if not sys.platform.startswith("linux") or (not target.exists() and not target.is_symlink()):
        return False, ""
    try:
        src_stat = os.lstat(target)
    except OSError:
        return False, ""

    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    home_base = Path(xdg_data) if xdg_data else (Path.home() / ".local" / "share")
    home_trash = home_base / "Trash"

    trash_root: Path | None = None
    mount_root: Path | None = None
    try:
        home_dev = os.stat(home_base if home_base.exists() else Path.home()).st_dev
    except OSError:
        home_dev = -1

    if src_stat.st_dev == home_dev:
        trash_root = home_trash
    else:
        try:
            uid = os.getuid()
            resolved_parent = target.parent.resolve()
            resolved_target = resolved_parent / target.name
            probe = resolved_parent
            while True:
                if os.path.ismount(str(probe)):
                    mount_root = probe
                    trash_root = probe / f".Trash-{uid}"
                    target = resolved_target
                    break
                if probe == probe.parent:
                    break
                probe = probe.parent
        except OSError:
            trash_root = None

    if trash_root is None:
        return False, ""

    files_dir = trash_root / "files"
    info_dir = trash_root / "info"
    try:
        files_dir.mkdir(parents=True, exist_ok=True)
        info_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False, ""

    if mount_root is not None:
        try:
            rel_str = os.path.relpath(str(target), str(mount_root))
            if rel_str.startswith(".."):
                rel_str = str(target)
        except (OSError, ValueError):
            rel_str = str(target)
        encoded_path = urllib.parse.quote(rel_str, safe="/")
    else:
        encoded_path = urllib.parse.quote(str(target), safe="/")

    deletion_date = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    info_body = f"[Trash Info]\nPath={encoded_path}\nDeletionDate={deletion_date}\n"

    base_name = target.name
    stem = target.stem if target.is_file() else base_name
    suffix = target.suffix if target.is_file() else ""

    for counter in range(0, 10000):
        cand_name = base_name if counter == 0 else f"{stem}.{counter}{suffix}"
        info_path = info_dir / f"{cand_name}.trashinfo"
        dest_path = files_dir / cand_name
        if dest_path.exists() or dest_path.is_symlink():
            continue
        try:
            fd = os.open(str(info_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        except OSError:
            return False, ""
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(info_body)
            os.replace(str(target), str(dest_path))
            return True, str(dest_path)
        except OSError:
            info_path.unlink(missing_ok=True)
            return False, ""
    return False, ""


def _windows_move_to_trash(target: Path) -> bool:
    """Move a file or directory to the Windows Recycle Bin via SHFileOperationW."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        abs_target = Path(os.path.abspath(str(target)))

        class SHFILEOPSTRUCTW(ctypes.Structure):
            if ctypes.sizeof(ctypes.c_void_p) == 4:
                _pack_ = 1
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_uint16),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        FO_DELETE = 3
        FOF_SILENT = 0x0004
        FOF_NOCONFIRMATION = 0x0010
        FOF_ALLOWUNDO = 0x0040
        FOF_NOERRORUI = 0x0400

        op = SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = FO_DELETE
        op.pFrom = str(abs_target) + "\0\0"
        op.pTo = None
        op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT
        op.fAnyOperationsAborted = False
        op.hNameMappings = None
        op.lpszProgressTitle = None

        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return res == 0 and not op.fAnyOperationsAborted and not abs_target.exists() and not abs_target.is_symlink()
    except Exception:
        return False


def move_path_to_trash(path: str | Path) -> tuple[bool, str]:
    """Move a file or directory (empty or non-empty) to OS System Trash and return (ok, trash_loc)."""
    target = Path(path)
    if not target.exists() and not target.is_symlink():
        return False, ""

    # Regular files: try Qt's native QFile.moveToTrash first
    if not target.is_dir():
        ok, trash_loc = QFile.moveToTrash(str(target))
        if ok:
            loc_str = str(trash_loc) if trash_loc else ""
            if not loc_str or (not Path(loc_str).exists() and not Path(loc_str).is_symlink()):
                loc_str = _locate_trashed_file(target) if sys.platform.startswith("linux") else ""
            return True, loc_str

    # Directories (and Linux fallback for files): FreeDesktop Trash spec directly
    if sys.platform.startswith("linux"):
        ok, loc_str = _freedesktop_move_to_trash(target)
        if ok:
            return True, loc_str
        gio = shutil.which("gio")
        if gio:
            try:
                res = subprocess.run(
                    [gio, "trash", str(target)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
                if res.returncode == 0 and not target.exists() and not target.is_symlink():
                    return True, _locate_trashed_file(target)
            except Exception:
                pass
        return False, ""

    # Windows fallback for directories (and files if QFile.moveToTrash failed)
    if sys.platform == "win32":
        if _windows_move_to_trash(target):
            return True, ""

    # Non-Linux fallback (macOS / other)
    ok, trash_loc = QFile.moveToTrash(str(target))
    return bool(ok), (str(trash_loc) if ok and trash_loc else "")


def restore_from_trash(orig_path: str | Path, trash_path: str | Path) -> None:
    """Restore a trashed file back to orig_path, recreating missing parent folders safely."""
    orig = Path(orig_path)
    raw_trash = str(trash_path or "").strip()
    if not raw_trash:
        raise FileNotFoundError(
            "OS Recycle Bin did not return a restorable path — "
            "please restore this item directly from your system Recycle Bin / Trash."
        )
    trashed = Path(raw_trash)
    if not trashed.exists() and not trashed.is_symlink():
        raise FileNotFoundError(f"Trashed file is no longer in Trash: {trashed}")
    if orig.exists() or orig.is_symlink():
        raise FileExistsError(f"A file already exists at the original path: {orig}")

    orig.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(str(trashed), str(orig))
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        if trashed.is_symlink():
            link_target = os.readlink(str(trashed))
            os.symlink(link_target, str(orig))
            _safe_unlink(trashed)
        elif trashed.is_dir():
            tmp_dir = Path(
                tempfile.mkdtemp(
                    prefix=f".{orig.name[:40]}.",
                    suffix=".riffle_restore_dir",
                    dir=str(orig.parent),
                )
            )
            try:
                tmp_target = tmp_dir / "payload"
                shutil.copytree(str(trashed), str(tmp_target), symlinks=True)
                os.replace(str(tmp_target), str(orig))
                shutil.rmtree(str(trashed))
            except Exception:
                raise
            finally:
                shutil.rmtree(str(tmp_dir), ignore_errors=True)
        else:
            # Cross-device fallback: SHA-256 verified copy + delete
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{orig.stem[:40]}.",
                suffix=".riffle_restore_tmp",
                dir=str(orig.parent),
            )
            os.close(fd)
            tmp = Path(tmp_name)
            try:
                src_hash = sha256_file(trashed)
                shutil.copyfile(str(trashed), str(tmp))
                with open(tmp, "rb+") as fh:
                    os.fsync(fh.fileno())
                if sha256_file(tmp) != src_hash:
                    raise IOError("SHA-256 mismatch while restoring from Trash")
                try:
                    shutil.copystat(str(trashed), str(tmp))
                except OSError:
                    pass
                os.replace(str(tmp), str(orig))
                _safe_unlink(trashed)
            except Exception:
                try:
                    _safe_unlink(tmp)
                except OSError:
                    pass
                raise

    # Clean up FreeDesktop .trashinfo metadata if present
    try:
        info_file = trashed.parent.parent / "info" / f"{trashed.name}.trashinfo"
        if info_file.is_file():
            info_file.unlink(missing_ok=True)
    except OSError:
        pass


def reveal_file_in_file_manager(file_path: str | Path) -> bool:
    """Opens the OS file manager with file_path highlighted/selected.

    Returns True if a file-selection reveal command succeeded, or False so the
    caller can fall back to opening the containing folder directly.
    """
    p = Path(file_path)
    if not p.exists():
        return False

    try:
        resolved = p.resolve()
    except OSError:
        resolved = p

    if sys.platform.startswith("linux"):
        uri = resolved.as_uri().replace("'", "%27")
        gdbus = shutil.which("gdbus")
        if gdbus:
            try:
                res = subprocess.run(
                    [
                        gdbus,
                        "call",
                        "--session",
                        "--dest",
                        "org.freedesktop.FileManager1",
                        "--object-path",
                        "/org/freedesktop/FileManager1",
                        "--method",
                        "org.freedesktop.FileManager1.ShowItems",
                        f"['{uri}']",
                        "",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3.0,
                    check=False,
                )
                if res.returncode == 0:
                    return True
            except (OSError, subprocess.SubprocessError):
                pass

        for fm_bin, flag in (("dolphin", "--select"), ("nautilus", "--select")):
            fm_path = shutil.which(fm_bin)
            if fm_path:
                try:
                    subprocess.Popen(
                        [fm_path, flag, str(resolved)],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    return True
                except OSError:
                    continue
        return False

    if sys.platform == "win32":
        norm_path = os.path.normpath(str(resolved))
        try:
            import ctypes
            from ctypes import wintypes

            ole32 = ctypes.WinDLL("ole32")
            shell32 = ctypes.WinDLL("shell32")

            ole32.CoInitialize.argtypes = [ctypes.c_void_p]
            ole32.CoInitialize.restype = ctypes.c_long
            ole32.CoUninitialize.argtypes = []
            ole32.CoUninitialize.restype = None

            shell32.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
            shell32.ILCreateFromPathW.restype = ctypes.c_void_p
            shell32.ILFree.argtypes = [ctypes.c_void_p]
            shell32.ILFree.restype = None
            shell32.SHOpenFolderAndSelectItems.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.c_void_p,
                ctypes.c_ulong,
            ]
            shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long

            co_hr = ole32.CoInitialize(None)
            need_uninit = co_hr in (0, 1)  # S_OK or S_FALSE
            pidl = None
            try:
                pidl = shell32.ILCreateFromPathW(norm_path)
                if pidl:
                    hr = shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
                    if hr == 0:
                        return True
            finally:
                if pidl:
                    shell32.ILFree(pidl)
                if need_uninit:
                    ole32.CoUninitialize()
        except Exception:
            pass

        try:
            subprocess.Popen(
                f'explorer.exe /select,"{norm_path}"',
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False

    if sys.platform == "darwin":
        try:
            subprocess.Popen(
                ["open", "-R", str(resolved)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False

    return False
