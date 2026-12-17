import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ai.agents.browser_agent import is_open_chrome_request, navigation_target
from ai.agents.login import requested_site
from ai.tools.command_confirmation import command_session
from ai.tools.project_terminal import codex_project_request
from ai.tools.music import music_search_query
from ai.llm.llm import get_llm
from ai.prompts.router_prompt import ROUTER_PROMPT
from ai.router.state import DesktopInput, LocalCreation
llm = get_llm()


class RouterDecision(BaseModel):
    agent: Literal["apple", "browser", "system", "file", "convo"]
    task: str
    reason: str
    desktop_input: DesktopInput | None = Field(
        default=None,
        description="The named desktop app, exact text, and whether to submit it. Set only for an explicitly requested text-entry action.",
    )


router_llm = llm.with_structured_output(RouterDecision)

_ASK_CLAUDE = re.compile(
    r"(?:max[,:]?\s+)?(?:please\s+)?(?:open|launch)\s+claude(?:\s+desktop)?"
    r"\s*[,;.]?\s+(?:and\s+)?(?:then\s+)?ask\s+it\b"
    r"\s*(?:[:,—–]|-{1,3}(?=\s|$))?\s*(.*)",
    re.IGNORECASE | re.DOTALL,
)
_DRAFT_ONLY = re.compile(
    r"\b(?:(?:do\s+not|don['’]?t|never)\s+(?:send|submit)|"
    r"without\s+(?:sending|submitting)|(?:just|only)\s+draft|leave\s+(?:it\s+)?as\s+a\s+draft)\b",
    re.IGNORECASE,
)


def claude_prompt(task: str) -> DesktopInput | None:
    match = _ASK_CLAUDE.fullmatch(task.strip())
    if not match:
        return None
    text = match[1].strip()
    if not text.strip(".,:;!?-—– "):
        text = ""
    elif text.startswith(('"', '“')) and text.endswith(('"', '”')):
        text = text[1:-1].strip()
    return {"app_name": "Claude Desktop", "text": text, "submit": not _DRAFT_ONLY.search(text)}


# Standalone requests with explicit paths or common root folders can skip both models.
_PATH_TOKEN = r"""(?:"[^"\r\n]+"|'[^'\r\n]+'|“[^”\r\n]+”|[\w./~-]+)"""
_CREATE_LOCAL = re.compile(
    rf"(?:max[,:]?\s+)?(?:please\s+)?(?:create|make)\s+(?:an?\s+)?(?:new\s+)?"
    rf"(?P<kind>folder|directory|file)\s+(?:called\s+|named\s+)?(?P<item>{_PATH_TOKEN})"
    rf"(?:\s+(?:in|on|under)\s+(?P<parent>{_PATH_TOKEN}|(?:my|the)\s+\w+))?[!?]?",
    re.IGNORECASE,
)
_COMMON_FOLDERS = {name.casefold(): name for name in ("Desktop", "Documents", "Downloads")}


def _creation_path(token: str) -> Path:
    if token[0] in {'"', "'", "“"}:
        token = token[1:-1]
    return Path(token).expanduser() if token.startswith("~/") else Path(token)


def local_creation_request(message: str) -> LocalCreation | None:
    match = _CREATE_LOCAL.fullmatch(message.strip().removesuffix("."))
    if match is None:
        return None
    path = _creation_path(match["item"])
    if str(path) == ".":
        return None
    if parent := match["parent"]:
        if path.is_absolute() or path.name != str(path):
            return None
        common = _COMMON_FOLDERS.get(re.sub(r"^(my|the)\s+", "", parent, flags=re.I).casefold())
        folder = Path.home() / common if common else _creation_path(parent)
        path = folder / path
    if not path.is_absolute():
        return None
    return {"path": str(path), "kind": "file" if match["kind"].casefold() == "file" else "directory"}


async def router_node(state):
    task = state.get("current_request", state["user_input"])
    reply = task.strip().rstrip(".!?").casefold()
    session = command_session.get()
    pending = session.take(reply) if session else None
    if re.match(r"^(?:confirm|cancel) command\b", reply):
        response = (
            "Command cancelled." if reply == "cancel command"
            else "No pending command matched. Request the command again."
        )
        return {"agent": "system", "task": task, "reason": "Command approval",
                "terminal_response": response, "confirmed_command": pending}
    if creation := local_creation_request(task):
        return {"agent": "system", "task": task, "reason": "Direct file creation",
                "local_creation": creation}
    project = codex_project_request(task)
    if project is not None:
        return {"agent": "system", "task": task, "reason": "Direct Codex launch",
                "codex_project": project}
    prompt = claude_prompt(task)
    if prompt is not None:
        return {"agent": "system", "task": task, "reason": "Direct Claude prompt", "desktop_input": prompt}
    if music_search_query(task):
        return {"agent": "apple", "task": task, "reason": "Music search", "desktop_input": None}
    if requested_site(task):
        return {"agent": "browser", "task": task, "reason": "Local autofill", "desktop_input": None}
    if is_open_chrome_request(task) or navigation_target(task, explicit_only=True):
        return {"agent": "browser", "task": task, "reason": "Direct navigation", "desktop_input": None}
    decision = await router_llm.ainvoke([
        {
            "role":"system",
            "content":ROUTER_PROMPT
        },
        {
            "role":"user",
            "content":state['user_input']

        }
        
    ])
    return {
        "agent" : decision.agent,
        "task":decision.task,
        "reason":decision.reason,
        "desktop_input": decision.desktop_input,
    }


def route_task(state):
    return state["agent"]
