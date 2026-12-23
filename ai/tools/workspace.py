"""Set up a repeatable macOS project workspace."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Literal

from langchain.tools import tool

from ai.tools.computer import _apply_window_action, _local_path, _run, _search_local_items, run_approved_command

WORKSPACE_DIR = Path.home() / ".config" / "max" / "workspaces"
_WORKSPACE_LOCK = Lock()
_EDITOR = "Visual Studio Code"

_TERMINAL_SCRIPT = '''
on run argv
    set projectPath to item 1 of argv
    set titleMarker to item 2 of argv
    tell application id "com.apple.Terminal"
        set matchingTabs to {}
        repeat with terminalWindow in every window
            set matchingTabs to matchingTabs & (every tab of terminalWindow whose custom title is titleMarker)
        end repeat
        if (count of matchingTabs) > 1 then error "Multiple Terminal tabs belong to this workspace."
        if (count of matchingTabs) is 1 then
            set projectTab to item 1 of matchingTabs
            set selected of projectTab to true
        else
            set projectTab to do script ("cd " & quoted form of projectPath)
            set custom title of projectTab to titleMarker
        end if
        set title displays custom title of projectTab to true
        return "Terminal session ready."
    end tell
end run
'''

_CHROME_SCRIPT = '''
tell application id "com.google.Chrome"
    if (count of windows) is 0 then make new window
    return "Chrome window ready."
end tell
'''


def _resolve_project(project: str, *, exact_only: bool = False) -> Path:
    query = project.strip()
    if not query:
        raise ValueError("Provide a project name or folder path.")
    if query.startswith(("/", "~/")):
        path = _local_path(query)
        if not path.is_dir():
            raise ValueError("The project folder does not exist.")
        return path

    matches, note = _search_local_items(query, "directory", exact=True)
    if not matches and not note and not exact_only:
        matches, note = _search_local_items(query, "directory")
    if len(matches) > 1:
        choices = "\n".join(str(path) for path in matches)
        raise ValueError(f"Which project folder should I open?\n{choices}\n{note}".rstrip())
    if note or not matches:
        raise ValueError(f"{note or 'No project folder matched.'} Provide its full path.")
    path = _local_path(str(matches[0]))
    if not path.is_dir():
        raise ValueError("The project folder does not exist.")
    return path


def _editor_workspace(project: Path, marker: str) -> Path:
    WORKSPACE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = WORKSPACE_DIR / f"{marker}.code-workspace"
    descriptor = {
        "folders": [{"path": str(project)}],
        "settings": {"window.title": "${dirty}${activeEditorShort}${separator}" + marker},
    }

    if not path.exists():
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=WORKSPACE_DIR, delete=False) as pending:
            temporary_path = Path(pending.name)
            try:
                json.dump(descriptor, pending, indent=2)
                pending.flush()
                try:
                    os.link(temporary_path, path)
                except FileExistsError:
                    pass
            finally:
                temporary_path.unlink()
    if json.loads(path.read_text(encoding="utf-8")) != descriptor:
        raise ValueError(f"The workspace file differs from Max's configuration at {path}.")
    return path


def _tile_result(app: str, side: str, result: str) -> str:
    if result.startswith("Window position:"):
        return f"{app} tiled {side}. {result}"
    return f"{app} could not be verified on the {side}. {result}"


@tool
def setup_workspace(
    project: str,
    companion: Literal["terminal", "chrome"] = "terminal",
    editor_side: Literal["left", "right"] = "left",
    git_status: bool = False,
) -> str:
    """Set up VS Code and Terminal or Chrome on opposite halves of the primary display.

    Give a project name or an absolute folder path under Desktop, Documents, or Downloads.
    VS Code defaults to the left and Terminal to the right. Set git_status only when
    requested. If several project folders match, ask the user to choose the full path.
    """
    with _WORKSPACE_LOCK:
        try:
            folder = _resolve_project(project)
            marker = "Max Workspace " + hashlib.sha256(os.fsencode(folder)).hexdigest()[:16]
            workspace = _editor_workspace(folder, marker)
        except (OSError, ValueError) as exc:
            return str(exc)

        companion_side = "right" if editor_side == "left" else "left"
        results = [f"Workspace for {folder}."]
        opened = _run(["open", "-a", _EDITOR, str(workspace)])
        if opened == "Command completed successfully.":
            editor_result = _apply_window_action(_EDITOR, editor_side, title_marker=marker)
            results.append(_tile_result(_EDITOR, editor_side, editor_result))
            if editor_result.startswith("Window position:"):
                if companion == "terminal":
                    companion_app = "Terminal"
                    ready = _run(["osascript", "-", str(folder), marker], script=_TERMINAL_SCRIPT)
                    companion_marker = marker
                else:
                    companion_app = "Google Chrome"
                    ready = _run(["osascript", "-"], script=_CHROME_SCRIPT)
                    companion_marker = ""
                if ready in ("Terminal session ready.", "Chrome window ready."):
                    companion_result = _apply_window_action(
                        companion_app, companion_side, title_marker=companion_marker,
                    )
                    results.append(_tile_result(companion_app, companion_side, companion_result))
                else:
                    results.append(f"{companion_app} setup failed. {ready}")
                focus = _apply_window_action(_EDITOR, "focus", title_marker=marker)
                if focus != "App window focused.":
                    results.append(f"Could not return focus to VS Code. {focus}")
        else:
            results.append(f"Could not open the VS Code workspace. {opened}")

        if git_status:
            status = run_approved_command.invoke({"argv": ["git", "status", "--short"],
                                                  "working_directory": str(folder)})
            results.append("Git working tree is clean." if status == "Command completed successfully."
                           else f"Git status\n{status}")
        return "\n".join(results)
