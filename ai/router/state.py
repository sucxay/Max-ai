from ai.tools.command_confirmation import PendingCommand
from typing import Literal

from typing_extensions import NotRequired, TypedDict


class DesktopInput(TypedDict):
    app_name: str
    text: str
    submit: bool


class CodexProject(TypedDict):
    project: str
    check_errors: bool


class LocalCreation(TypedDict):
    path: str
    kind: Literal["file", "directory"]


class ProjectCommand(TypedDict):
    project: str
    argv: list[str]
    terminal: bool


class ProjectAndSearch(TypedDict):
    project: str
    query: str


class VoiceState(TypedDict):
    """State shared by the voice assistant graph nodes."""

    user_input: str
    current_request: NotRequired[str]
    agent: str
    task: str
    reason: str
    response: str
    desktop_input: NotRequired[DesktopInput | None]
    codex_project: NotRequired[CodexProject]
    confirmed_command: NotRequired[PendingCommand | None]
    terminal_response: NotRequired[str]
    launch_app: NotRequired[str]
    editor_project: NotRequired[str]
    project_command: NotRequired[ProjectCommand]
    project_and_search: NotRequired[ProjectAndSearch]
    local_creation: NotRequired[LocalCreation]
