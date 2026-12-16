import unittest
from unittest.mock import AsyncMock, patch

from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from ai.router import graph, router
from cli.requests import stream_reply


class MenuStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_nested_agent_streams_before_completion(self):
        agent = create_agent(model=FakeListChatModel(responses=["Hello"]))
        decision = router.RouterDecision(agent="convo", task="Hi", reason="Internal")
        events, history = [], []
        with (
            patch.object(graph, "convo_agent", return_value=agent),
            patch.object(router, "router_llm", AsyncMock(ainvoke=AsyncMock(return_value=decision))),
        ):
            await stream_reply(graph.voice_graph, "Hi", history, lambda *event: events.append(event))
        self.assertIn(("partial", "H"), events[:-1])
        self.assertEqual(events[-1], ("done", "Hello"))
        self.assertNotIn("Internal", str(events))
        self.assertEqual(history, [dict(user="Hi", response="Hello", agent="convo")])

    async def test_direct_tool_result_without_tokens(self):
        class DirectGraph:
            async def astream(self, state, **options):
                yield (), "updates", {"router": {"agent": "system"}}
                yield (), "updates", {"system": {"response": "Opened."}}

        events = []
        await stream_reply(DirectGraph(), "Open", [], lambda *event: events.append(event))
        self.assertEqual(events[-1], ("done", "Opened."))
