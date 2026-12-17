"""Launch Codex in a project and check Python source without running it."""

import os
from pathlib import Path
import re

from langchain.tools import tool

from ai.cancellation import check_cancelled
from ai.tools.computer import _SKIP, _local_path, _run
from ai.tools.system import permission_hint
from ai.tools.workspace import _resolve_project

_CODEX_REQUEST = re.compile(
    r"(?:max[,:]?\s+)?(?:please\s+)?open\s+(?P<project>.+?)"
    r"\s+and\s+(?:open|launch|start)\s+codex\s+in\s+(?:the\s+)?terminal"
    r"(?P<check>[,.]?\s+(?:and\s+)?(?:then\s+)?check\s+for\s+errors"
    r"(?:\s+in\s+(?:this|that|the)\s+folder)?)?[.!?]?",
    re.IGNORECASE,
)

_CODEX_SCRIPT = '''
on run argv
    set projectPath to item 1 of argv
    tell application id "com.apple.Terminal"
        do script ("cd " & quoted form of projectPath & " && command codex")
        activate
    end tell
    return "Codex launch sent to Terminal."
end run
'''


def codex_project_request(message: str) -> dict | None:
    match = _CODEX_REQUEST.fullmatch(message.strip())
    if match is None:
        return None
    project = re.sub(r"\s+folder$", "", match["project"].strip(), flags=re.I)
    if (project[:1], project[-1:]) in {('"', '"'), ("'", "'"), ("“", "”")}:
        project = project[1:-1]
    return {"project": project, "check_errors": bool(match["check"])}


def _check_python(folder: Path) -> str:
    diagnostics = []
    errors = checked = skipped = visited = 0

    def unreadable(exc):
        nonlocal skipped
        skipped += 1

    limited = False
    for base, dirs, files in os.walk(folder, followlinks=False, onerror=unreadable):
        check_cancelled()
        visited += 1
        dirs[:] = sorted(
            name for name in dirs
            if name not in _SKIP and not name.startswith(".") and not (Path(base) / name).is_symlink()
        )
        for name in sorted(files):
            if not name.endswith(".py") or name.startswith("."):
                continue
            check_cancelled()
            path = Path(base) / name
            if checked + skipped >= 500:
                limited = True
                break
            try:
                if path.is_symlink() or not path.is_file() or _local_path(str(path)) != path:
                    skipped += 1
                    continue
                with path.open("rb") as source:
                    data = source.read(1_000_001)
                if len(data) > 1_000_000:
                    skipped += 1
                    continue
                checked += 1
                compile(data, str(path), "exec", dont_inherit=True)
            except SyntaxError as exc:
                errors += 1
                if len(diagnostics) < 8:
                    diagnostics.append(f"{path.relative_to(folder)}:{exc.lineno} {exc.msg}")
            except (OSError, ValueError):
                skipped += 1
        if limited or visited >= 1000:
            limited = True
            break
    summary = f"Python syntax check found {errors} error(s) in {checked} file(s)."
    if not checked:
        summary = "No Python files could be checked for syntax errors."
    if skipped or limited:
        summary += f" Skipped {skipped} item(s)." if skipped else ""
        if limited:
            summary += " The scan reached its size limit."
    return "\n".join([summary, *diagnostics])


@tool
def check_project_errors(project: str) -> str:
    """Check Python syntax in a named or absolute project folder without running project code."""
    try:
        return _check_python(_resolve_project(project))
    except (OSError, ValueError) as exc:
        return str(exc)


@tool
def open_project_in_codex(project: str, check_errors: bool = False) -> str:
    """Open a new macOS Terminal window and start Codex in a named or absolute project folder.

    Set check_errors when asked to check the project for errors. The check covers
    Python syntax and does not send a prompt to Codex or run project code.
    """
    try:
        folder = _resolve_project(project)
    except (OSError, ValueError) as exc:
        return str(exc)
    check_cancelled()
    result = _run(["osascript", "-", str(folder)], script=_CODEX_SCRIPT)
    if result == "Codex launch sent to Terminal.":
        result = f"Sent the Codex launch for {folder} to Terminal. Check the window for Codex startup."
    elif "(-1743)" in result:
        result = f"{result} {permission_hint('Automation')}"
    if check_errors:
        result = f"{result}\n{_check_python(folder)}"
    return result
