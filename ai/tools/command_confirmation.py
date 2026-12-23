"""Keep one pending local action per Max conversation, outside model history."""

from contextvars import ContextVar
from dataclasses import dataclass
import json
from secrets import randbelow
from time import monotonic

from ai.cancellation import check_cancelled


@dataclass(frozen=True)
class PendingCommand:
    argv: tuple[str, ...]
    cwd: str
    code: str
    expires: float
    source_identity: tuple[int, int, int] | None = None
    terminal: bool = False

    @property
    def prompt(self) -> str:
        command = json.dumps(self.argv, ensure_ascii=False)
        folder = json.dumps(self.cwd, ensure_ascii=False)
        target = " in Terminal" if self.terminal else ""
        return (
            f"Approval required for {command} in {folder}{target}. "
            f"Reply with confirm command {self.code} within two minutes to run it once. "
            "Any other reply discards this request."
        )


class CommandSession:
    def __init__(self):
        self.pending: PendingCommand | None = None

    def propose(
        self, argv: list[str], cwd: str, source_identity: tuple[int, int, int] | None, *, terminal: bool = False,
    ) -> str:
        check_cancelled()
        if self.pending is None:
            self.pending = PendingCommand(
                tuple(argv), cwd, f"{randbelow(1_000_000):06d}", monotonic() + 120, source_identity, terminal,
            )
        return self.pending.prompt

    def take(self, reply: str) -> PendingCommand | None:
        pending, self.pending = self.pending, None
        if pending and monotonic() < pending.expires and reply == f"confirm command {pending.code}":
            return pending
        return None


command_session: ContextVar[CommandSession | None] = ContextVar("command_session", default=None)


def request_confirmation(
    argv: list[str], cwd: str, *, source_identity: tuple[int, int, int] | None = None, terminal: bool = False,
) -> str:
    session = command_session.get()
    if session is None:
        return "Approval required. Request this action from Max to confirm it. No command was executed."
    return session.propose(argv, cwd, source_identity, terminal=terminal)
