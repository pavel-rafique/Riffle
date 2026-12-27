from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Union

from riffle.scanner import Track
from riffle.tag_editor import ArtworkPayload


@dataclass
class CrateSnapshotAction:
    label: str
    before: list[Track]
    after: list[Track]
    before_playlist_path: Optional[Path] = None
    after_playlist_path: Optional[Path] = None
    track_playlist_path: bool = False


@dataclass
class MainListSnapshotAction:
    label: str
    before: list[Track]
    after: list[Track]
    before_trashed: set[str] = field(default_factory=set)
    after_trashed: set[str] = field(default_factory=set)


@dataclass
class TagEditAction:
    label: str
    before_tags: dict[str, dict[str, str]]  # abs_path -> {field_name: old_value}
    after_tags: dict[str, dict[str, str]]   # abs_path -> {field_name: new_value}


@dataclass
class ArtworkEditAction:
    label: str
    before_art: dict[str, Optional[ArtworkPayload]]  # abs_path -> prev payload or None
    after_art: dict[str, Optional[ArtworkPayload]]   # abs_path -> new payload or None

    def byte_size(self) -> int:
        seen: set[int] = set()
        total = 0
        for p in list(self.before_art.values()) + list(self.after_art.values()):
            if p is not None and id(p) not in seen:
                seen.add(id(p))
                total += len(p.data)
        return total


@dataclass
class CompoundTagArtworkAction:
    label: str
    before_tags: dict[str, dict[str, str]]  # abs_path -> {field_name: old_value}
    after_tags: dict[str, dict[str, str]]   # abs_path -> {field_name: new_value}
    before_art: dict[str, Optional[ArtworkPayload]]  # abs_path -> prev payload or None
    after_art: dict[str, Optional[ArtworkPayload]]   # abs_path -> new payload or None

    def byte_size(self) -> int:
        seen: set[int] = set()
        total = 0
        for p in list(self.before_art.values()) + list(self.after_art.values()):
            if p is not None and id(p) not in seen:
                seen.add(id(p))
                total += len(p.data)
        return total


@dataclass
class PlaylistFileAction:
    label: str
    path: Path
    before_bytes: bytes
    after_bytes: bytes


@dataclass
class FileOrganizeAction:
    label: str
    track_moves: list[tuple[str, str]]  # [(old_abs, new_abs), ...]
    companion_moves: list[tuple[str, str]]  # [(old_abs, new_abs), ...]
    protected_roots: list[str]
    prune_empty: bool = True


@dataclass
class FileCopyOrganizeAction:
    label: str
    copied_pairs: list[tuple[str, str]]  # [(src_abs, dst_abs), ...] for newly created copies
    protected_roots: list[str] = field(default_factory=list)
    trashed_locs: dict[str, str] = field(default_factory=dict)  # dst_abs -> trash_loc


@dataclass
class RawTagEditAction:
    label: str
    abs_path: str
    before_set: dict[str, str]
    before_delete: list[str]
    after_set: dict[str, str]
    after_delete: list[str]
    before_core_tags: dict[str, str] = field(default_factory=dict)


@dataclass
class TrashFilesAction:
    label: str
    trashed_pairs: list[tuple[str, str]]  # [(orig_abs_path, trash_loc_path)]
    prune_empty: bool = False
    protected_roots: list[str] = field(default_factory=list)
    crate_before: Optional[list[Track]] = None


@dataclass
class FolderCleanAction:
    label: str
    trashed_pairs: list[tuple[str, str]]  # [(orig_path, trash_loc)] for OS junk & orphan dirs
    removed_empty_dirs: list[str]         # strictly empty dirs removed via rmdir
    protected_roots: list[str] = field(default_factory=list)


UndoAction = Union[
    CrateSnapshotAction,
    MainListSnapshotAction,
    TagEditAction,
    ArtworkEditAction,
    CompoundTagArtworkAction,
    PlaylistFileAction,
    FileOrganizeAction,
    FileCopyOrganizeAction,
    RawTagEditAction,
    TrashFilesAction,
    FolderCleanAction,
]


class UndoManager:
    """Multi-step Undo / Redo stack with step limit and artwork memory budget."""

    def __init__(self, max_steps: int = 50, max_artwork_bytes: int = 50 * 1024 * 1024):
        self.max_steps = max_steps
        self.max_artwork_bytes = max_artwork_bytes
        self._undo_stack: list[UndoAction] = []
        self._redo_stack: list[UndoAction] = []

    def push(self, action: UndoAction):
        self._undo_stack.append(action)
        self._redo_stack.clear()
        if len(self._undo_stack) > self.max_steps:
            self._undo_stack = self._undo_stack[-self.max_steps :]
        self._enforce_artwork_budget()

    def _enforce_artwork_budget(self):
        def _total_art_bytes(stack: list[UndoAction]) -> int:
            return sum(
                a.byte_size()
                for a in stack
                if isinstance(a, (ArtworkEditAction, CompoundTagArtworkAction))
            )

        while _total_art_bytes(self._undo_stack) > self.max_artwork_bytes:
            # Drop oldest artwork action (keep the newest one even if > budget)
            art_indices = [
                i
                for i, a in enumerate(self._undo_stack)
                if isinstance(a, (ArtworkEditAction, CompoundTagArtworkAction))
            ]
            if len(art_indices) <= 1:
                break
            del self._undo_stack[art_indices[0]]

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo_label(self) -> str:
        return self._undo_stack[-1].label if self._undo_stack else ""

    def redo_label(self) -> str:
        return self._redo_stack[-1].label if self._redo_stack else ""

    def undo_count(self) -> int:
        return len(self._undo_stack)

    def redo_count(self) -> int:
        return len(self._redo_stack)

    def undo_history(self, limit: int = 25) -> list[UndoAction]:
        """Return up to `limit` most-recent undoable actions (newest first) without mutating the stack."""
        if limit <= 0 or not self._undo_stack:
            return []
        return list(reversed(self._undo_stack[-limit:]))

    def redo_history(self, limit: int = 25) -> list[UndoAction]:
        """Return up to `limit` most-recent redoable actions (newest first) without mutating the stack."""
        if limit <= 0 or not self._redo_stack:
            return []
        return list(reversed(self._redo_stack[-limit:]))

    def pop_undo(self) -> Optional[UndoAction]:
        if not self._undo_stack:
            return None
        action = self._undo_stack.pop()
        self._redo_stack.append(action)
        return action

    def pop_redo(self) -> Optional[UndoAction]:
        if not self._redo_stack:
            return None
        action = self._redo_stack.pop()
        self._undo_stack.append(action)
        return action

    def rollback_undo(self) -> None:
        """Moves the most recently popped undo action back from redo to undo stack (e.g. on total failure)."""
        if self._redo_stack:
            self._undo_stack.append(self._redo_stack.pop())

    def rollback_redo(self) -> None:
        """Moves the most recently popped redo action back from undo to redo stack (e.g. on total failure)."""
        if self._undo_stack:
            self._redo_stack.append(self._undo_stack.pop())

    def clear(self):
        self._undo_stack.clear()
        self._redo_stack.clear()
