"""Bounded local computer controls for the system specialist."""

import json
import os
from pathlib import Path
import subprocess
import stat
from typing import Literal

from ai.cancellation import run_process, check_cancelled
from langchain.tools import tool

from ai.tools.command_confirmation import PendingCommand, request_confirmation
from ai.tools.system import APP_ALIASES, permission_hint

ROOTS = [Path.home() / name for name in ("Desktop", "Documents", "Downloads")]
COMMAND_APPROVALS = Path.home() / ".config" / "max" / "approved_commands.json"
_SKIP = {"node_modules", ".git", ".venv", "venv", "build", "dist", "Library", "__pycache__"}


def _local_path(path: str) -> Path:
    resolved = Path(path).expanduser().resolve()
    if not any(resolved.is_relative_to(root.resolve()) for root in ROOTS):
        raise ValueError("Path must be inside Desktop, Documents, or Downloads.")
    return resolved


def _run(argv: list[str], *, cwd=None, script=None, timeout=20) -> str:
    try:
        result = run_process(
            argv, cwd=cwd, input=script, capture_output=True, text=True,
            check=True, timeout=timeout,
        )
        return result.stdout.rstrip()[:8000] or "Command completed successfully."
    except subprocess.CalledProcessError as exc:
        return f"Action failed: {(exc.stderr or exc.stdout or str(exc)).strip()[:2000]}"
    except subprocess.TimeoutExpired:
        return "Action timed out. Check its state before retrying."
    except OSError as exc:
        return f"Action failed: {exc}"


def _search_local_items(name: str, kind: str, *, exact: bool = False) -> tuple[list[Path], str]:
    query = name.casefold()
    matches = []
    visited = 0
    for root in ROOTS:
        if not root.is_dir():
            continue
        for base, dirs, files in os.walk(root, followlinks=False):
            check_cancelled()
            visited += 1
            if visited > 10000:
                return matches, "Search limit reached; narrow the folder/name."
            base = Path(base)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in _SKIP
                             and not (base / d).is_symlink())
            candidates = (dirs if kind == "directory" else files if kind == "file" else dirs + files)
            for item in sorted(candidates):
                item_name = item.casefold()
                if not item.startswith(".") and (item_name == query if exact else query in item_name):
                    candidate = base / item
                    if candidate.is_symlink():
                        continue
                    matches.append(candidate)
                    if len(matches) == 20:
                        return matches, "Showing first 20 matches."
            if len(base.relative_to(root).parts) >= 5:
                dirs.clear()
    return matches, ""


@tool
def find_local_items(name: str, kind: Literal["any", "file", "directory"] = "any") -> str:
    """Find up to 20 files or project folders by name under Desktop/Documents/Downloads.

    Searches at most six folder levels and 10,000 folders; excludes hidden paths,
    symlink directories, dependencies and build output. Returns paths, not file contents.
    """
    if not name.strip():
        return "Provide a file or project name to find."
    matches, note = _search_local_items(name, kind)
    return "\n".join(filter(None, [*(str(path) for path in matches), note])) or (
        "No matching items found in Desktop, Documents, or Downloads."
    )


def _move_file(source: str, destination: str) -> str:
    try:
        src, dst = _local_path(source), _local_path(destination)
        if Path(source).expanduser().is_symlink() or not src.is_file():
            return "Source must be a regular file, not a directory or symlink."
        if any(part.startswith(".") for path in (src, dst) for part in path.parts):
            return "Hidden files and folders cannot be organized with this tool."
        if dst.exists() or dst.is_symlink():
            return "Destination already exists; nothing was moved."
        dst.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents overwriting if another process creates dst
        # between the existence check and the move. Works across local volumes.
        import shutil
        with src.open("rb") as incoming, dst.open("xb") as outgoing:
            shutil.copyfileobj(incoming, outgoing)
        shutil.copystat(src, dst)
        src.unlink()
        return f"Moved {src} to {dst}."
    except (OSError, ValueError) as exc:
        return f"Could not move file: {exc}. Check both paths before retrying."


@tool
def open_project(path: str, app_name: str = "vscode") -> str:
    """Open an existing project directory in VS Code or another named app.

    Use find_local_items to resolve names like SPEC2RTL first. Do not guess between
    multiple matches. Opening the folder does not start builds, servers or scripts.
    """
    try:
        project = _local_path(path)
        if not project.is_dir():
            return "Project path must be an existing directory."
        app = APP_ALIASES.get(app_name.strip().lower(), app_name.strip())
        if not app:
            return "An application name is required."
        result = _run(["open", "-a", app, str(project)])
        return f"Opened {project} in {app}." if result == "Command completed successfully." else result
    except ValueError as exc:
        return str(exc)


_READ_ONLY_COMMANDS = (["pwd"], ["git", "status", "--short"], ["git", "diff", "--stat"])
_FILE_COMMANDS = {"rm": 1, "rmdir": 1, "mv": 2}


def _file_path(cwd: Path, path: str) -> Path:
    candidate = cwd / Path(path).expanduser()
    target = _local_path(str(candidate))
    if candidate.is_symlink() or target != Path(os.path.abspath(candidate)):
        raise ValueError("File changes through symlinks are unavailable.")
    if any(part.startswith(".") for part in target.parts):
        raise ValueError("Hidden files and folders cannot be changed by this tool.")
    if any(target == root.resolve() for root in ROOTS):
        raise ValueError("An allowed root folder cannot be moved or deleted.")
    return target


def _create_item(path: Path, kind: Literal["file", "directory"], parents=False, contents="") -> str:
    target = _file_path(path.parent, path.name)
    check_cancelled()
    try:
        if kind == "directory":
            target.mkdir(parents=parents)
        else:
            data = contents.encode("utf-8")
            with target.open("xb") as new_file:
                new_file.write(data)
    except FileExistsError:
        return f"{target} already exists."
    return f"Created {'folder' if kind == 'directory' else 'file'} {target}."


@tool
def create_local_item(
    path: str, kind: Literal["file", "directory"], parents: bool = False, contents: str = "",
) -> str:
    """Create a new file or folder by absolute path under Desktop, Documents, or Downloads.

    This needs no confirmation and never overwrites an existing item. Files are
    empty by default. Supply UTF-8 contents only when the user requests them.
    Set parents only when creating a folder and the user asks for parent folders.
    """
    try:
        target = Path(path).expanduser()
        if not target.is_absolute():
            return "Provide an absolute path."
        return _create_item(target, kind, parents, contents)
    except (OSError, ValueError) as exc:
        return f"Could not create item: {exc}"


def _create_command(command: str, operands: list[str], cwd: Path) -> str:
    parents = command == "mkdir" and operands[:1] == ["-p"]
    if parents:
        operands = operands[1:]
    if operands[:1] == ["--"]:
        operands = operands[1:]
    if len(operands) != 1 or not operands[0] or operands[0].startswith("-"):
        raise ValueError("Use touch FILE or mkdir [-p] DIRECTORY with one exact path.")
    return _create_item(
        cwd / Path(operands[0]).expanduser(), "directory" if command == "mkdir" else "file", parents,
    )


def _file_command(argv: list[str], cwd: Path, *, confirmed: PendingCommand | None) -> str:
    command, *operands = argv
    if operands[:1] == ["--"]:
        operands = operands[1:]
    if len(operands) != _FILE_COMMANDS[command] or any(
        not path or path.startswith("-") for path in operands
    ):
        raise ValueError("Use rm FILE, rmdir EMPTY_FOLDER, or mv SOURCE DESTINATION with exact paths.")
    targets = [_file_path(cwd, path) for path in operands]
    source = targets[0]
    info = source.lstat()
    mode = info.st_mode
    if command == "rmdir":
        if not stat.S_ISDIR(mode) or any(source.iterdir()):
            raise ValueError("rmdir requires an empty folder.")
    elif not stat.S_ISREG(mode):
        raise ValueError("This action requires a regular file.")
    if command == "mv" and (targets[1].exists() or targets[1].is_symlink()):
        return "Destination already exists; nothing was moved."
    identity = (info.st_dev, info.st_ino, info.st_ctime_ns)
    if not confirmed:
        return request_confirmation(
            [command, "--", *map(str, targets)], str(cwd), source_identity=identity,
        )
    if identity != confirmed.source_identity:
        return "The source changed after approval was requested. Request the command again."
    check_cancelled()
    if command == "mv":
        return _move_file(str(source), str(targets[1]))
    if command == "rmdir":
        source.rmdir()
    else:
        source.unlink()
    return f"Deleted {source}."


_TERMINAL_COMMAND = """
on run argv
    set cmd to "cd " & quoted form of (item 1 of argv) & " && /usr/bin/env"
    repeat with arg in rest of argv
        set cmd to cmd & " " & quoted form of (contents of arg)
    end repeat
    tell application id "com.apple.Terminal"
        do script cmd
        activate
    end tell
    return "Command sent to Terminal. Check the window for output."
end run
"""


def _send_to_terminal(argv: list[str], cwd: Path) -> str:
    # env forces external command execution. Never accept env options or assignments.
    if argv[0].startswith("-") or "=" in argv[0] or any(
        not value.isprintable() for value in [str(cwd), *argv]
    ):
        return "Cannot send this command to Terminal."
    result = _run(["osascript", "-", str(cwd), *argv], script=_TERMINAL_COMMAND)
    if "(-1743)" in result:
        return f"{result} {permission_hint('Automation')}"
    return result


def _execute_command(
    argv: list[str], working_directory: str, *, terminal: bool = False, confirmed: PendingCommand | None = None,
) -> str:
    try:
        cwd = _local_path(working_directory)
        if not cwd.is_dir():
            return "Working directory must exist."
        if not argv or not argv[0] or any(not isinstance(arg, str) or "\0" in arg for arg in argv):
            return "Provide a nonempty argv list with valid strings."
        command = Path(argv[0]).name
        if argv[0] in {"touch", "mkdir", "/usr/bin/touch", "/bin/mkdir"}:
            return _create_command(command, argv[1:], cwd)
        if command in _FILE_COMMANDS:
            return _file_command([command, *argv[1:]], cwd, confirmed=confirmed)
        if argv not in _READ_ONLY_COMMANDS:
            entries = json.loads(COMMAND_APPROVALS.read_text()) if COMMAND_APPROVALS.exists() else []
            if not isinstance(entries, list):
                raise ValueError("Approved commands config must be a JSON list.")
            if not any(
                isinstance(entry, dict) and entry.get("argv") == argv
                and Path(entry.get("cwd", "")).expanduser().resolve() == cwd
                for entry in entries
            ):
                return (
                    "Command not approved. Add its exact argv and project cwd to "
                    "~/.config/max/approved_commands.json, then retry. No command was executed."
                )
            if not confirmed:
                return request_confirmation(argv, str(cwd), terminal=terminal)
        if argv in _READ_ONLY_COMMANDS and argv[0] == "git":
            # A project can configure an executable filesystem monitor or diff driver.
            argv = ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false", *argv[1:]]
            if argv[-1] == "--stat":
                argv.extend(["--no-ext-diff", "--no-textconv"])
        if argv == ["pwd"]:
            argv = ["/bin/pwd"]
        check_cancelled()
        if terminal:
            return _send_to_terminal(argv, cwd)
        return _run(argv, cwd=str(cwd), timeout=60)
    except (OSError, ValueError, TypeError) as exc:
        return f"Could not run command: {exc}"


def execute_confirmed_command(command: PendingCommand) -> str:
    """Called only after the router consumes a matching user reply."""
    return _execute_command(list(command.argv), command.cwd, terminal=command.terminal, confirmed=command)


@tool
def run_approved_command(argv: list[str], working_directory: str, terminal: bool = False) -> str:
    """Run exact argv in Desktop, Documents, or Downloads.

    Set terminal=True only for an explicit request to run in a visible Terminal
    window. File operations always use bounded local handlers.

    pwd, git status --short, and git diff --stat are preapproved.
    mkdir [-p] DIRECTORY and touch FILE create one new item without confirmation.
    Existing files are left intact, including their timestamps.
    rm FILE, rmdir EMPTY_FOLDER, and mv SOURCE DESTINATION always ask for user
    confirmation. No recursive deletion, overwrites, or shell expansion.
    Other commands require exact argv and cwd in ~/.config/max/approved_commands.json
    plus one-time confirmation. Never retry a blocked command through a different tool.
    """
    return _execute_command(argv, working_directory, terminal=terminal)


@tool
def organize_local_file(source: str, destination: str) -> str:
    """Request a move or rename of a regular file after explicit user confirmation.

    Use full paths within Desktop, Documents, or Downloads. Destination is the
    full new filename. Existing destinations cannot be overwritten.
    """
    if not all(Path(path).expanduser().is_absolute() for path in (source, destination)):
        return "Provide absolute source and destination paths."
    return _execute_command(["mv", "--", source, destination], str(Path(source).expanduser().parent))


_WINDOW_SCRIPT = '''
use framework "AppKit"
use scripting additions

on primaryWorkArea()
    set primaryDisplay to current application's NSScreen's screens()'s firstObject()
    if primaryDisplay is missing value then error "No primary display is available."
    set {{frameX, frameY}, {frameWidth, frameHeight}} to primaryDisplay's frame()
    set {{visibleX, visibleY}, {visibleWidth, visibleHeight}} to primaryDisplay's visibleFrame()
    -- AppKit measures from the bottom; Accessibility measures from the top.
    return {visibleX as integer, (frameY + frameHeight - visibleY - visibleHeight) as integer, ¬
        visibleWidth as integer, visibleHeight as integer}
end primaryWorkArea

on selectWindow(appProcess, exactTitle, titleMarker)
    tell application "System Events"
        if exactTitle is "" and titleMarker is "" then
            if (count of windows of appProcess) is 0 then error "This app has no windows."
            return front window of appProcess
        end if
        repeat 50 times
            if exactTitle is not "" then
                set matches to every window of appProcess whose name is exactTitle
            else
                set matches to every window of appProcess whose name contains titleMarker
            end if
            if (count of matches) > 1 then error "More than one window matches the requested title."
            if (count of matches) is 1 then
                set candidate to item 1 of matches
                try
                    set candidateTitle to name of candidate
                    set candidateSize to size of candidate
                    delay 0.2
                    if name of candidate is candidateTitle and size of candidate is candidateSize then
                        if exactTitle is not "" then return candidate
                        -- Resolve this marker on each AX call since the app can change its title.
                        return a reference to (first window of appProcess whose name contains titleMarker)
                    end if
                end try
            end if
            delay 0.1
        end repeat
    end tell
    error "Could not identify the requested window."
end selectWindow

on run argv
    set appName to item 1 of argv
    set actionName to item 2 of argv
    set exactTitle to item 7 of argv
    set titleMarker to item 8 of argv
    if appName is not "" then
        tell application appName
            activate
            set appID to id
        end tell
    end if
    tell application "System Events"
        if appName is "" then
            set p to first application process whose frontmost is true
        else
            set p to first application process whose bundle identifier is appID
            repeat 40 times
                if frontmost of p then exit repeat
                delay 0.1
            end repeat
            if not (frontmost of p) then error "Could not focus the app."
        end if
        tell p
            if actionName is "list" then return name of every window
            set w to my selectWindow(p, exactTitle, titleMarker)
            if actionName is "minimize" then
                set value of attribute "AXMinimized" of w to true
                return "Window minimized."
            end if
            try
                if value of attribute "AXMinimized" of w is true then
                    set value of attribute "AXMinimized" of w to false
                end if
            end try
            if actionName is "focus" then
                perform action "AXRaise" of w
                delay 0.15
                if frontmost of p and value of attribute "AXMain" of w is true then
                    return "App window focused."
                end if
                error "Could not focus the requested window."
            end if
            if exists attribute "AXFullScreen" of w then
                if value of attribute "AXFullScreen" of w is true then
                    set fullscreenTitle to name of w
                    set value of attribute "AXFullScreen" of w to false
                    -- System Events may temporarily remove the window during the Spaces animation.
                    delay 0.8
                    if titleMarker is "" then set exactTitle to fullscreenTitle
                    set w to my selectWindow(p, exactTitle, titleMarker)
                    if value of attribute "AXFullScreen" of w is true then error "The window is still in full screen."
                end if
            end if

            if actionName is "resize" then
                set {targetX, targetY} to position of w
                set {targetWidth, targetHeight} to size of w
                if item 3 of argv is not "" then set targetX to (item 3 of argv) as integer
                if item 4 of argv is not "" then set targetY to (item 4 of argv) as integer
                if item 5 of argv is not "" then set targetWidth to (item 5 of argv) as integer
                if item 6 of argv is not "" then set targetHeight to (item 6 of argv) as integer
            else
                set {targetX, targetY, targetWidth, targetHeight} to my primaryWorkArea()
                set leftWidth to targetWidth div 2
                if actionName is "left" then
                    set targetWidth to leftWidth
                else if actionName is "right" then
                    set targetX to targetX + leftWidth
                    set targetWidth to targetWidth - leftWidth
                end if
            end if

            set requestedSize to {targetWidth, targetHeight}
            set requestedPosition to {targetX, targetY}
            repeat with attempt from 1 to 3
                try
                    if actionName is not "resize" and position of w is not requestedPosition then
                        set position of w to requestedPosition
                    end if
                    if size of w is not requestedSize then set size of w to requestedSize
                    if position of w is not requestedPosition then set position of w to requestedPosition
                    delay 0.15
                    set {actualX, actualY} to position of w
                    set {actualWidth, actualHeight} to size of w
                    exit repeat
                on error messageText number errorCode
                    -- Reacquire only an identified window if the app replaced its AX element.
                    if attempt is 3 or (exactTitle is "" and titleMarker is "") or ¬
                        errorCode is not in {-1719, -1728, -10000} then error messageText number errorCode
                    set w to my selectWindow(p, exactTitle, titleMarker)
                end try
            end repeat
            set geometry to "Window position: (" & actualX & ", " & actualY & ¬
                "). Size: " & actualWidth & " × " & actualHeight & " points."
            if {actualX, actualY} is requestedPosition then
                if {actualWidth, actualHeight} is requestedSize then return geometry
                -- Terminal and similar apps can resize only in whole rows and columns.
                if actionName is in {"left", "right", "maximize"} then
                    set widthDifference to actualWidth - targetWidth
                    set heightDifference to actualHeight - targetHeight
                    if widthDifference ≥ -16 and widthDifference ≤ 16 and ¬
                        heightDifference ≥ -16 and heightDifference ≤ 16 then
                        return geometry & " The app adjusted the size slightly."
                    end if
                end if
            end if
            return "The app did not apply the requested geometry. " & geometry
        end tell
    end tell
end run
'''


def _apply_window_action(
    app_name: str, action: str, *, x: int | None = None, y: int | None = None,
    width: int | None = None, height: int | None = None, window_title: str = "",
    title_marker: str = "",
) -> str:
    app = APP_ALIASES.get(app_name.strip().lower(), app_name.strip())
    geometry = ["" if value is None else str(value) for value in (x, y, width, height)]
    result = _run(["osascript", "-", app, action, *geometry, window_title, title_marker],
                  script=_WINDOW_SCRIPT)
    if "(-25211)" in result or "assistive access" in result.lower():
        return f"{result} {permission_hint('Accessibility')}"
    if "(-1743)" in result:
        return f"{result} {permission_hint('Automation')}"
    return result


@tool
def manage_app_window(
    action: Literal["list", "focus", "minimize", "maximize", "left", "right", "resize"],
    app_name: str = "",
    x: int | None = None, y: int | None = None,
    width: int | None = None, height: int | None = None, window_title: str = "",
) -> str:
    """Manage the active macOS window or the front window of a named app.

    Omit app_name for the active app. Use left or right to tile to that half
    of the primary display, or maximize to fill its usable area.
    For resize, specify width and/or height in points. Omitted dimensions
    and coordinates keep their current values. Only supply x/y when requested.
    Other actions are list, focus, and minimize. Supply an exact window_title
    from list to act on a specific window.
    Requires macOS Accessibility and Automation permissions. Does not close windows.
    """
    if action == "resize":
        if width is None and height is None:
            return "Provide a width or height to resize the window."
        if any(dimension is not None and dimension < 100 for dimension in (width, height)):
            return "Window dimensions must be at least 100 points."
    return _apply_window_action(app_name, action, x=x, y=y, width=width, height=height,
                                window_title=window_title)


@tool
def open_system_settings(section: Literal[
    "general", "sound", "display", "keyboard", "mouse", "trackpad", "wifi",
    "bluetooth", "accessibility", "privacy",
]) -> str:
    """Open a specific macOS System Settings pane for the user to adjust.

    This opens the pane; it does not change permissions, Wi-Fi or Bluetooth itself.
    Use system_volume/system_brightness to change volume/brightness directly.
    """
    panes = {
        "general": "com.apple.systempreferences.GeneralSettings",
        "sound": "com.apple.Sound-Settings.extension",
        "display": "com.apple.Displays-Settings.extension",
        "keyboard": "com.apple.Keyboard-Settings.extension",
        "mouse": "com.apple.Mouse-Settings.extension",
        "trackpad": "com.apple.Trackpad-Settings.extension",
        "wifi": "com.apple.wifi-settings-extension",
        "bluetooth": "com.apple.BluetoothSettings",
        "accessibility": "com.apple.Accessibility-Settings.extension",
        "privacy": "com.apple.settings.PrivacySecurity.extension",
    }
    return _run(["open", f"x-apple.systempreferences:{panes[section]}"])
