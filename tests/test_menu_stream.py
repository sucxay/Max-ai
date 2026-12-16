import asyncio
import subprocess
import sys
import threading
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from ai.router import graph, router
from ai.cancellation import run_process, stop_signal
from cli.requests import is_stop_request, stream_reply


class MenuStreamTests(unittest.IsolatedAsyncioTestCase):
    def test_stop_matches_only_standalone_commands(self):
        for text in ("Stop", "Max, stop doing the task.", "cancel this request", "Please stop!"):
            self.assertTrue(is_stop_request(text))
        for text in ("Stop music", "How do I stop?", "Don't stop", "Cancel my meeting"):
            self.assertFalse(is_stop_request(text))

    async def test_stop_reaches_local_worker(self):
        cancel = threading.Event()
        token = stop_signal.set(cancel)
        try:
            with patch("ai.cancellation.subprocess.Popen") as launch:
                process = launch.return_value.__enter__.return_value

                def interrupt(*args, **kwargs):
                    cancel.set()
                    raise subprocess.TimeoutExpired("test", .1)

                process.communicate.side_effect = interrupt
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.to_thread(run_process, ["test"])
                process.kill.assert_called_once()
                process.wait.assert_called_once()
                with self.assertRaises(asyncio.CancelledError):
                    run_process(["later"])
                launch.assert_called_once()
        finally:
            stop_signal.reset(token)

    @unittest.skipUnless(sys.platform == "darwin", "AppKit menu")
    async def test_stop_and_immediate_replacement_ignore_late_events(self):
        from cli.menu import MaxMenu

        started, cancelled = asyncio.Event(), asyncio.Event()

        async def stream(graph, message, history, emit):
            if message == "first":
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            history.append({"user": message})
            emit("done", "Fresh reply")

        menu = MaxMenu.alloc().init()
        menu.loop = asyncio.get_running_loop()
        menu.history = []
        menu.voice = None
        menu.output = MagicMock()
        menu.busy = MagicMock()
        with (
            patch("cli.menu.stream_reply", stream),
            patch("cli.menu.callAfter", lambda fn, *args: fn(*args)),
        ):
            menu.submitMessage("first")
            await asyncio.wait_for(started.wait(), 2)
            old = menu.cancelEvent
            menu.voice = object()
            menu.voiceEvent(menu.voice, "text", "Max, stop.")
            self.assertTrue(old.is_set())
            self.assertIsNone(menu.pending)
            menu.submitMessage("second")
            second = menu.pending
            menu.update(old, "done", "Stale", [{"user": "first"}])
            self.assertIs(menu.pending, second)
            await asyncio.wait_for(cancelled.wait(), 2)
            await asyncio.wrap_future(second)
            self.assertEqual(menu.history, [{"user": "second"}])
            menu.output.setString_.assert_called_with("second\n\nFresh reply")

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
