"""Server-side file browser dialog (launch story: spec ticket 03).

NiceGUI 4.2 has no native server-side file dialog (ui.upload is browser-side),
so this module builds a small one: the server lists real directories and files
on disk. This is a localhost single-user tool with no browser sandbox
constraints, so server-side browsing is safe and matches the spec ("real files
on disk, opened/saved through server-side dialogs").

The dialog is callback-based (not awaitable) so event handlers stay
synchronous and deterministic under nicegui.testing.User.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal

from nicegui import ui
from nicegui.events import ValueChangeEventArguments


class FileBrowserDialog:
    """A dialog for choosing a real server-side file path.

    mode='open': clicking a file entry selects it.
    mode='save': a file name input plus a confirm button; the suffix is
    appended when missing.

    on_select receives the chosen Path. The dialog deletes itself when closed
    (confirmed, cancelled, or dismissed), so no stale dialogs accumulate.
    """

    def __init__(
        self,
        *,
        title: str,
        mode: Literal["open", "save"],
        start_dir: Path,
        suffix: str = ".json",
        on_select: Callable[[Path], None],
    ) -> None:
        self._mode = mode
        self._suffix = suffix
        self._on_select = on_select
        self._dir = start_dir.expanduser().resolve()
        self._finishing = False
        self._dialog = ui.dialog(value=True)
        self._dialog.on_value_change(self._on_dialog_value_change)
        with self._dialog, ui.card().classes("min-w-96"):
            ui.label(title).classes("text-h6")
            with ui.row().classes("w-full items-center"):
                self._path_input = (
                    ui.input("Directory", value=str(self._dir))
                    .classes("grow")
                    .mark("file-dialog-path")
                )
                ui.button("Go", on_click=self._go).mark("file-dialog-go")
                ui.button("Up", on_click=self._up).mark("file-dialog-up")
            self._entries = ui.column().classes("w-full")
            if mode == "save":
                self._name_input = (
                    ui.input("File name", value=f"project{suffix}")
                    .classes("w-full")
                    .mark("file-dialog-name")
                )
            with ui.row():
                ui.button("Cancel", on_click=self._cancel).mark("file-dialog-cancel")
                if mode == "save":
                    ui.button("Save", on_click=self._confirm_save).mark("file-dialog-confirm")
        self._rebuild_entries()

    # -- navigation ---------------------------------------------------------

    def _go(self) -> None:
        target = Path(self._path_input.value or "").expanduser()
        if not target.is_dir():
            ui.notify(f"Not a directory: {target}", type="negative")
            return
        self._enter(target)

    def _up(self) -> None:
        self._enter(self._dir.parent)

    def _enter(self, directory: Path) -> None:
        self._dir = directory.resolve()
        self._path_input.value = str(self._dir)
        self._rebuild_entries()

    def _rebuild_entries(self) -> None:
        self._entries.clear()
        with self._entries:
            try:
                children = sorted(
                    self._dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())
                )
            except OSError as e:
                ui.label(f"Cannot list directory: {e}").classes("text-negative")
                return
            shown = 0
            for child in children:
                if child.is_dir():
                    shown += 1
                    ui.button(
                        f"{child.name}/",
                        on_click=lambda _, p=child: self._enter(p),
                    ).mark("file-dialog-entry")
                elif child.suffix == self._suffix:
                    shown += 1
                    ui.button(
                        child.name,
                        on_click=lambda _, p=child: self._pick(p),
                    ).mark("file-dialog-entry")
            if shown == 0:
                ui.label(f"(no directories or {self._suffix} files here)").classes("text-caption")

    # -- selection ------------------------------------------------------------

    def _pick(self, path: Path) -> None:
        self._finish(path)

    def _confirm_save(self) -> None:
        name = (self._name_input.value or "").strip()
        if not name:
            ui.notify("Enter a file name", type="warning")
            return
        if not name.endswith(self._suffix):
            name += self._suffix
        self._finish(self._dir / name)

    def _cancel(self) -> None:
        self._finish(None)

    def _finish(self, path: Path | None) -> None:
        # Run on_select while the dialog tree is still alive: event handlers
        # execute within the sender's parent slot, and ui.notify / element
        # creation need that context. Deleting first would break it.
        self._finishing = True
        try:
            if path is not None:
                self._on_select(path)
        finally:
            self._dialog.close()
            self._dialog.delete()
            self._finishing = False

    def _on_dialog_value_change(self, e: ValueChangeEventArguments) -> None:
        # dismissed via ESC/backdrop click: remove the dialog from the page
        if not e.value and not self._finishing:
            self._dialog.delete()
