import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QFile, QThread, pyqtSignal

from riffle.scanner import Track

COPY_CHUNK_SIZE = 1024 * 1024  # 1 MiB chunks for responsive cancel & smooth progress


def is_inside_folder(target: Path, root: Path) -> bool:
    """Returns True if target is equal to or inside root."""
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except ValueError:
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
    """Avoids overwriting existing files by appending (1), (2), etc."""
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    parent = dest.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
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
            shutil.copystat(src, dst)
            return written, (hasher.hexdigest() if hasher is not None else "")
        except BaseException:
            try:
                if dst.exists():
                    dst.unlink()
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
                if dst.exists() and dst.resolve() == src.resolve():
                    skipped += 1
                    dest_entries.append((track, dst))
                    work_done += file_work
                    self.progress.emit(idx, total, work_done, work_total, "Skipped", src.name)
                    continue

                dst.parent.mkdir(parents=True, exist_ok=True)

                if dst.exists():
                    if self.skip_existing:
                        if self.mode == "copy":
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

                        os.unlink(src)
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
                                dst.unlink()
                        except OSError:
                            pass
                        raise

                    # Phase 3: Permanently delete source ONLY after verified copy
                    os.unlink(src)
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
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        trashed = 0
        failed = 0
        errors: list[str] = []
        trashed_paths: list[str] = []
        total = len(self.tracks)

        for idx, track in enumerate(self.tracks, start=1):
            if self._cancelled:
                break

            src = Path(track.abs_path)
            self.progress.emit(idx, total, src.name)

            if not src.exists():
                failed += 1
                errors.append(f"{src.name}: File not found")
                continue

            ok, _trash_loc = QFile.moveToTrash(str(src))
            if ok:
                trashed += 1
                trashed_paths.append(track.abs_path)
            else:
                failed += 1
                errors.append(f"{src.name}: System Trash rejected file (check permissions/mount)")

        self.finished_trash.emit(trashed, failed, errors, trashed_paths)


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
        try:
            subprocess.Popen(
                ["explorer", f"/select,{os.path.normpath(str(resolved))}"],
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
