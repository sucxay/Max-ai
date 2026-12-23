import asyncio

from langgraph.graph import StateGraph, START, END

from ai.router.state import VoiceState
from ai.router.router import router_node, route_task

from ai.agents.apple_agent import apple_agent
from ai.agents import login
from ai.agents.browser_agent import (
    get_agent, is_open_chrome_request, log_browser_debug,
    navigation_target, open_browser_url, open_chrome, open_web_search, search_target,
)
from ai.agents.system_agent import system_agent
from ai.agents.file_agent import file_agent
from ai.agents.convo_agent import convo_agent
from ai.tools.command_confirmation import command_session
from ai.tools.computer import create_local_item, execute_confirmed_command, open_project, run_approved_command
from ai.tools.workspace import _resolve_project
from ai.tools.project_terminal import open_project_in_codex
from ai.tools.system import open_app, send_app_prompt, type_in_app
from ai.tools.music import apple_music, music_search_query

_BROWSER_THREAD_ID = "nova-browser"



async def apple_node(state: VoiceState):
    query = music_search_query(state.get("current_request", state.get("user_input", "")))
    if query:
        return {"response": await apple_music.ainvoke({"action": "search_catalog", "query": query})}
    agent = await apple_agent()
    result = await agent.ainvoke({
        "messages": [{"role": "user", "content": state["task"]}]
    })
    return {"response": result["messages"][-1].content}


async def browser_node(state: VoiceState):
    site = login.requested_site(state.get("current_request", state.get("user_input", "")))
    if site:
        return {"response": await login.autofill(site)}
    # Launch Max's Chrome session only when a browser task is requested.
    agent = await get_agent()
    log_browser_debug("Browser task started")
    if is_open_chrome_request(state["task"]):
        return await open_chrome()
    url = navigation_target(state["task"])
    if url:
        return await open_browser_url(url)
    query = search_target(state["task"])
    if query:
        return await open_web_search(query)
    # Browser tasks can include logins and other user interaction. Keep the
    # shared session alive across requests and close it only at app shutdown.
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": state["task"]}]},
        config={
            "configurable": {"thread_id": _BROWSER_THREAD_ID},
            "recursion_limit": 16,
        },
    )
    log_browser_debug("Browser task returned")
    return {"response": result["messages"][-1].content}


async def file_node(state: VoiceState):
    agent = await file_agent()
    result = await agent.ainvoke({
        "messages": [{"role": "user", "content": state["task"]}]
    })
    return {"response": result["messages"][-1].content}


async def system_node(state: VoiceState):
    if confirmed := state.get("confirmed_command"):
        return {"response": await asyncio.to_thread(execute_confirmed_command, confirmed)}
    if "terminal_response" in state:
        return {"response": state["terminal_response"]}
    if "local_creation" in state:
        return {"response": await create_local_item.ainvoke(state["local_creation"])}
    if "codex_project" in state:
        return {"response": await open_project_in_codex.ainvoke(state["codex_project"])}
    if action := state.get("project_and_search"):
        try:
            path = await asyncio.to_thread(_resolve_project, action["project"], exact_only=True)
        except (OSError, ValueError) as exc:
            return {"response": str(exc)}
        opened = await open_project.ainvoke({"path": str(path)})
        await get_agent()
        searched = await open_web_search(action["query"])
        return {"response": f"{opened} {searched['response']}"}
    if app := state.get("launch_app"):
        return {"response": await open_app.ainvoke({"app_name": app})}
    command = state.get("project_command")
    if command or "editor_project" in state:
        project = command["project"] if command else state["editor_project"]
        try:
            path = await asyncio.to_thread(_resolve_project, project, exact_only=True)
        except (OSError, ValueError) as exc:
            return {"response": str(exc)}
        if command:
            return {"response": await run_approved_command.ainvoke({
                "argv": command["argv"], "working_directory": str(path), "terminal": command["terminal"],
            })}
        return {"response": await open_project.ainvoke({"path": str(path)})}
    desktop_input = state.get("desktop_input")
    if desktop_input is not None:
        if not desktop_input["text"].strip():
            return {"response": "What would you like me to ask? Include the question in the same request."}
        input_tool = send_app_prompt if desktop_input["submit"] else type_in_app
        return {"response": await input_tool.ainvoke({
            "app_name": desktop_input["app_name"],
            "text": desktop_input["text"],
        })}
    agent = system_agent()
    result = await agent.ainvoke({
        "messages": [{"role": "user", "content": state["task"]}]
    })
    session = command_session.get()
    if session and session.pending:
        return {"response": session.pending.prompt}
    return {"response": result["messages"][-1].content}


async def convo_node(state: VoiceState):
    agent = convo_agent()
    result = await agent.ainvoke({
        "messages": [{"role": "user", "content": state["task"]}]
    })
    return {"response": result["messages"][-1].content}


builder = StateGraph(VoiceState)

# Register nodes
builder.add_node("router", router_node)
builder.add_node("apple", apple_node)
builder.add_node("browser", browser_node)
builder.add_node("system", system_node)
builder.add_node("file", file_node)
builder.add_node("convo", convo_node)

# Start -> Router
builder.add_edge(START, "router")

# Router -> Selected agent
builder.add_conditional_edges(
    "router",
    route_task,
    {
        "apple": "apple",
        "browser": "browser",
        "system": "system",
        "file": "file",
        "convo": "convo",
    }
)

# Selected agent -> End
for node in ["apple", "browser", "system", "file", "convo"]:
    builder.add_edge(node, END)

voice_graph = builder.compile()
