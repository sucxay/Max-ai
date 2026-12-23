"""Shared request context and menu bar response streaming."""
import re
from ai.redis_store import load_conversation, save_conversation


def is_stop_request(message: str) -> bool:
    return bool(re.fullmatch(
        r"\s*(?:max[,:]?\s+)?(?:please\s+)?(?:stop|cancel|abort)"
        r"(?:\s+(?:doing\s+)?(?:(?:the|this|my|your)\s+)?(?:current\s+)?"
        r"(?:task|request|it|that|this|working|generating|what you(?:'re|’re| are) doing))?"
        r"(?:[,\s]+(?:now|please|max))?[.!?]*\s*", message, re.I,
    ))

def _with_history(message: str, history: list[dict[str, str]]) -> str:
    if not history:
        return message
    previous = "\n\n".join(
        f"User: {turn['user']}\nMax: {turn['response']}" for turn in history
    )
    return (
        "Use conversation history only when it helps with the current request. The final "
        "section is the current request. Preserve relevant details in the task sent to "
        "the selected specialist.\n\n"
        f"Conversation history:\n{previous}\n\nCurrent user request:\n{message}"
    )


def _text(content):
    if isinstance(content, str):
        return content
    return "".join(
        block if isinstance(block, str) else block.get("text", "")
        for block in content or []
        if isinstance(block, str) or isinstance(block, dict) and block.get("type") == "text"
    )


async def stream_reply(graph, message, history, emit):
    """Forward assistant text only, replacing partial output with the final result."""
    if not history:
        history.extend(await load_conversation())
    state = dict(current_request=message, user_input=_with_history(message, history), agent="", task="", reason="", response="")
    agent = response = partial = ""
    message_id = None
    async for namespace, mode, data in graph.astream(
        state, stream_mode=["updates", "messages"], subgraphs=True
    ):
        if mode == "updates" and not namespace:
            if data.get("router"):
                agent = data["router"]["agent"]
                emit("status", "Thinking…" if agent == "convo" else f"Working · {agent.title()}")
            if agent and data.get(agent):
                response = _text(data[agent].get("response"))
        elif mode == "messages" and agent:
            chunk, meta = data
            if (meta.get("langgraph_node") != "model" or chunk.type != "AIMessageChunk"
                    or chunk.tool_call_chunks):
                continue
            token = _text(chunk.content)
            if token:
                if chunk.id != message_id:
                    partial, message_id = "", chunk.id
                partial += token
                emit("partial", partial)
    if not response:
        raise RuntimeError("No response")
    history.append(dict(user=message, response=response, agent=agent))
    await save_conversation(history)
    emit("done", response)
