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
    local_creation: NotRequired[LocalCreation]
