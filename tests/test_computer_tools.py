import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from ai.router import graph, router
from ai.tools import computer
from ai.tools.command_confirmation import CommandSession, command_session
from ai.tools.system import send_app_prompt
from cli.requests import stream_reply


class ComputerToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.roots = patch.object(computer, "ROOTS", [self.root])
        self.roots.start()
        self.addCleanup(self.roots.stop)
        self.approvals = self.root / "approvals.json"
        self.session = CommandSession()
        token = command_session.set(self.session)
        self.addCleanup(command_session.reset, token)
        config = patch.object(computer, "COMMAND_APPROVALS", self.approvals)
        config.start()
        self.addCleanup(config.stop)

    def confirm(self):
        command = self.session.take(f"confirm command {self.session.pending.code}")
        return computer.execute_confirmed_command(command)

    def test_find_project_skips_dependencies_and_symlinks(self):
        project = self.root / "Projects" / "SPEC2RTL"
        project.mkdir(parents=True)
        (self.root / "node_modules" / "SPEC2RTL").mkdir(parents=True)
        (self.root / "linked-SPEC2RTL").symlink_to(project)
        result = computer.find_local_items.invoke({"name": "spec2rtl", "kind": "directory"})
        self.assertEqual(result, str(project))

    @patch("ai.tools.computer.subprocess.run")
    def test_open_project_uses_exact_path_and_editor(self, run):
        run.return_value.stdout = ""
        project = self.root / "SPEC2RTL space"
        project.mkdir()
        result = computer.open_project.invoke({"path": str(project)})
        self.assertIn("Opened", result)
        self.assertEqual(run.call_args.args[0], ["open", "-a", "Visual Studio Code", str(project)])

    def test_move_preserves_bytes_and_refuses_overwrite(self):
        source = self.root / "report.txt"
        source.write_bytes(b"report\x00data")
        destination = self.root / "organized" / "report.txt"
        result = computer.organize_local_file.invoke({"source": str(source), "destination": str(destination)})
        self.assertIn("Approval required", result)
        self.assertTrue(source.exists())
        self.assertFalse(destination.exists())
        self.assertIn("Moved", self.confirm())
        self.assertFalse(source.exists())
        self.assertEqual(destination.read_bytes(), b"report\x00data")
        source.write_text("another")
        result = computer.organize_local_file.invoke({"source": str(source), "destination": str(destination)})
        self.assertIn("already exists", result)
        self.assertEqual(source.read_text(), "another")

    @patch("ai.tools.computer.subprocess.run")
    def test_paths_outside_roots_and_symlink_escapes_are_refused(self, run):
        outside = self.root.parent
        (self.root / "escape").symlink_to(outside)
        for path in (str(outside), str(self.root / "escape")):
            self.assertIn("must be inside", computer.open_project.invoke({"path": path}))
        run.assert_not_called()

    @patch("ai.tools.computer.subprocess.run")
    def test_command_requires_exact_argv_and_cwd(self, run):
        run.return_value.stdout = "started"
        self.approvals.write_text(json.dumps([{"argv": ["npm", "run", "dev"], "cwd": str(self.root)}]))
        result = computer.run_approved_command.invoke({
            "argv": ["npm", "run", "dev"], "working_directory": str(self.root),
        })
        self.assertIn("Approval required", result)
        run.assert_not_called()
        self.assertEqual(self.confirm(), "started")
        self.assertEqual(run.call_args.kwargs["cwd"], str(self.root))
        self.assertNotIn("shell", run.call_args.kwargs)
        run.reset_mock()
        subfolder = self.root / "other"
        subfolder.mkdir()
        for args, cwd in ((["npm", "run", "dev", "--", "extra"], self.root),
                          (["npm", "run", "dev"], subfolder),
                          (["sh", "-c", "echo bad"], self.root)):
            result = computer.run_approved_command.invoke({"argv": args, "working_directory": str(cwd)})
            self.assertIn("not approved", result)
        run.assert_not_called()

    def test_builtin_command_runs_without_config(self):
        result = computer.run_approved_command.invoke({"argv": ["pwd"], "working_directory": str(self.root)})
        self.assertEqual(result, str(self.root))

    @patch("ai.tools.computer.subprocess.run")
    def test_command_failures_and_timeouts_return_status(self, run):
        for error, expected in ((subprocess.TimeoutExpired("pwd", 60), "timed out"),
                                (subprocess.CalledProcessError(1, "pwd", stderr="failure"), "failure")):
            run.side_effect = error
            result = computer.run_approved_command.invoke({"argv": ["pwd"], "working_directory": str(self.root)})
            self.assertIn(expected, result)

    @patch("ai.tools.computer.subprocess.run")
    def test_window_and_settings_use_structured_arguments(self, run):
        run.return_value.stdout = "Window minimized."
        computer.manage_app_window.invoke({"app_name": "vscode", "action": "minimize"})
        self.assertEqual(run.call_args.args[0][2:4], ["Visual Studio Code", "minimize"])
        self.assertIn("AXMinimized", run.call_args.kwargs["input"])
        computer.open_system_settings.invoke({"section": "privacy"})
        self.assertEqual(run.call_args.args[0], ["open", "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension"])

    @patch("ai.tools.computer.subprocess.run")
    def test_active_window_resize_passes_only_requested_geometry(self, run):
        run.return_value.stdout = "Window position: (80, 60). Size: 1000 × 700 points."
        result = computer.manage_app_window.invoke({"action": "resize", "width": 1000})
        self.assertEqual(run.call_args.args[0], ["osascript", "-", "", "resize", "", "", "1000", "", "", ""])
        self.assertEqual(result, run.return_value.stdout)
        run.reset_mock()
        for args in ({"action": "resize"}, {"action": "resize", "height": 99}):
            self.assertIn("width or height" if len(args) == 1 else "at least 100",
                          computer.manage_app_window.invoke(args))
        run.assert_not_called()

    @patch("ai.tools.computer.subprocess.run")
    def test_window_tiling_accepts_named_and_active_windows(self, run):
        run.return_value.stdout = "Window moved."
        for args, app in (({"action": "left", "app_name": "chrome"}, "Google Chrome"),
                          ({"action": "right"}, "")):
            self.assertEqual(computer.manage_app_window.invoke(args), "Window moved.")
            self.assertEqual(run.call_args.args[0], ["osascript", "-", app, args["action"], "", "", "", "", "", ""])

    @patch("ai.tools.computer.subprocess.run")
    def test_window_title_is_passed_as_an_exact_selector(self, run):
        run.return_value.stdout = "App window focused."
        title = 'Project "A"'
        computer.manage_app_window.invoke({"action": "focus", "app_name": "vscode", "window_title": title})
        self.assertEqual(run.call_args.args[0][-2:], [title, ""])
        self.assertNotIn(title, run.call_args.kwargs["input"])

    @patch("ai.agents.system_agent.create_agent")
    @patch("ai.agents.system_agent.get_llm")
    def test_system_agent_exposes_all_computer_tools(self, llm, create):
        from ai.agents.system_agent import system_agent
        system_agent()
        names = {tool.name for tool in create.call_args.kwargs["tools"]}
        self.assertTrue({"find_local_items", "organize_local_file", "open_project",
                         "run_approved_command", "manage_app_window", "open_system_settings",
                         "setup_workspace", "create_local_item"} <= names)


class TerminalWorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp).resolve()
        self.enterContext(patch.object(computer, "ROOTS", [self.root]))
        self.config = self.root / "approvals.json"
        self.enterContext(patch.object(computer, "COMMAND_APPROVALS", self.config))
        self.session = CommandSession()
        token = command_session.set(self.session)
        self.addCleanup(command_session.reset, token)
        self.history = []
        self.router = self.enterContext(patch.object(router, "router_llm"))
        self.router.ainvoke = AsyncMock(return_value=router.RouterDecision(
            agent="system", reason="Local action", task="Run the requested command",
        ))
        self.agent = self.enterContext(patch.object(graph, "system_agent"))
        self.agent.return_value.ainvoke = AsyncMock()

    async def reply(self, message):
        events = []
        await stream_reply(graph.voice_graph, message, self.history, lambda *event: events.append(event))
        self.assertEqual(events[-1][0], "done")
        return events[-1][1]

    def specialist_command(self, argv):
        async def run_tool(_):
            await computer.run_approved_command.ainvoke({"argv": argv, "working_directory": str(self.root)})
            return {"messages": [SimpleNamespace(content="Model reply")]}

        self.agent.return_value.ainvoke.side_effect = run_tool

    async def test_creation_skips_confirmation_and_models_without_overwriting(self):
        folder = self.root / "New Folder"
        result = await self.reply(f'Create a folder "{folder}"')
        self.assertIn("Created folder", result)
        self.assertIsNone(self.session.pending)
        file = folder / "notes.txt"
        result = await self.reply(f'Create a file called notes.txt in "{folder}".')
        self.assertIn("Created file", result)
        self.assertEqual(file.read_text(), "")
        file.write_text("keep this")
        result = await self.reply(f'Create a file "{file}"')
        self.assertIn("already exists", result)
        self.assertEqual(file.read_text(), "keep this")
        self.assertIsNone(self.session.pending)
        self.router.ainvoke.assert_not_called()
        self.agent.assert_not_called()

    def test_creation_commands_skip_allowlist_and_preserve_path_guards(self):
        def run(*argv):
            return computer.run_approved_command.invoke({
                "argv": list(argv), "working_directory": str(self.root),
            })

        with patch.object(computer, "_run") as subprocess_run:
            self.assertIn("Created folder", run("mkdir", "-p", "project/data"))
            self.assertIn("Created file", run("touch", "project/data/test.txt"))
            target = self.root / "project/data/test.txt"
            target.write_text("keep this")
            modified = target.stat().st_mtime_ns
            self.assertIn("already exists", run("touch", str(target)))
            self.assertEqual(target.stat().st_mtime_ns, modified)
            self.assertEqual(target.read_text(), "keep this")
            self.assertIn("must be inside", run("mkdir", "../outside"))
            (self.root / "linked").symlink_to(target.parent)
            self.assertIn("symlinks", run("touch", "linked/unsafe.txt"))
            self.assertFalse((target.parent / "unsafe.txt").exists())
            self.assertIn("one exact path", run("touch", "-t", "202512171200", str(target)))
            self.assertIsNone(self.session.pending)
            subprocess_run.assert_not_called()

    async def test_delete_is_bounded_cancellable_and_requires_fresh_confirmation(self):
        file = self.root / "keep.txt"
        file.write_text("keep")
        self.assertIn("exact paths", computer.run_approved_command.invoke({
            "argv": ["rm", "-rf", "."], "working_directory": str(self.root),
        }))
        outside = self.root.parent / "outside.txt"
        self.assertIn("must be inside", computer.run_approved_command.invoke({
            "argv": ["rm", str(outside)], "working_directory": str(self.root),
        }))
        self.specialist_command(["rm", file.name])
        self.assertIn("Approval required", await self.reply("Delete keep.txt"))
        self.assertTrue(file.exists())
        stale_reply = f"confirm command {self.session.pending.code}"
        self.assertIn("cancelled", await self.reply("cancel command"))
        self.assertIn("No pending", await self.reply(stale_reply))
        self.assertTrue(file.exists())
        await self.reply("Delete keep.txt")
        file.write_text("changed after preview")
        self.assertIn("source changed", await self.reply(f"confirm command {self.session.pending.code}"))
        self.assertTrue(file.exists())
        await self.reply("Delete keep.txt")
        confirmation = f"confirm command {self.session.pending.code}"
        self.assertIn("Deleted", await self.reply(confirmation))
        self.assertFalse(file.exists())
        self.assertIn("No pending", await self.reply(confirmation))
        self.assertEqual(self.router.ainvoke.await_count, 3)

    async def test_move_and_configured_command_wait_for_approval(self):
        source, dest = self.root / "source.txt", self.root / "dest.txt"
        source.write_text("contents")
        self.specialist_command(["mv", source.name, dest.name])
        self.assertIn("Approval required", await self.reply("Move source.txt to dest.txt"))
        self.assertTrue(source.exists())
        self.assertFalse(dest.exists())
        dest.write_text("existing")
        self.assertIn("already exists", await self.reply(f"confirm command {self.session.pending.code}"))
        self.assertEqual(dest.read_text(), "existing")
        dest.unlink()
        await self.reply("Move source.txt to dest.txt")
        self.assertIn("Moved", await self.reply(f"confirm command {self.session.pending.code}"))
        self.assertFalse(source.exists())
        self.assertEqual(dest.read_text(), "contents")

        argv = ["npm", "test"]
        self.config.write_text(json.dumps([{"argv": argv, "cwd": str(self.root)}]))
        self.specialist_command(argv)
        with patch.object(computer, "_run", return_value="Tests passed") as run:
            self.assertIn("Approval required", await self.reply("Run npm test"))
            run.assert_not_called()
            self.assertEqual(await self.reply(f"confirm command {self.session.pending.code}"), "Tests passed")
            run.assert_called_once_with(argv, cwd=str(self.root), timeout=60)

    async def test_direct_app_and_editor_skip_models(self):
        with patch("ai.tools.system.run_process") as launch:
            await self.reply("Please open VS Code.")
            launch.assert_called_once_with(["open", "-a", "Visual Studio Code"],
                                           check=True, capture_output=True, text=True)
        project = self.root / "voice-ai"
        project.mkdir()
        with patch.object(computer, "_run", return_value="Command completed successfully.") as run:
            await self.reply("Open my voice-ai folder in VS Code.")
            run.assert_called_once_with(["open", "-a", "Visual Studio Code", str(project)])
            (self.root / "nested" / "voice-ai").mkdir(parents=True)
            self.assertIn("Which project", await self.reply("Open voice-ai in vscode"))
            self.assertIn("No project", await self.reply("Open voice in vscode"))
            self.assertEqual(run.call_count, 1)
        self.router.ainvoke.assert_not_called()
        self.agent.assert_not_called()

    def test_direct_routes_leave_context_and_compound_tasks_to_agent(self):
        for request in ("Open this folder in VS Code", "Open Terminal and type hello",
                        "Run npm test in Terminal", "Run pwd && ls in demo",
                        "Open VS Code and open demo and run tests"):
            self.assertIsNone(router.direct_system_request(request), request)

    async def test_terminal_request_preserves_approval_and_target(self):
        project = self.root / "demo"
        project.mkdir()
        request = "Run npm test in demo in Terminal."
        with patch.object(computer, "_run", return_value="Command sent to Terminal.") as run:
            self.assertIn("not approved", await self.reply(request))
            self.config.write_text(json.dumps([{"argv": ["npm", "test"], "cwd": str(project)}]))
            self.assertIn("in Terminal", await self.reply(request))
            run.assert_not_called()
            await self.reply(f"confirm command {self.session.pending.code}")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["osascript", "-", str(project), "npm", "test"])
            self.assertIn("quoted form", run.call_args.kwargs["script"])
        self.router.ainvoke.assert_not_called()
        self.agent.assert_not_called()

    async def test_codex_launch_from_spoken_request_and_python_error_check(self):
        project = self.root / "Project 'with spaces'"
        project.mkdir()
        (project / "broken.py").write_text("def broken(:\n")
        (project / "valid.py").write_text("raise AssertionError('must not run')\n")
        with patch("ai.tools.project_terminal._run", return_value="Codex launch sent to Terminal.") as run:
            result = await self.reply(f'Open "{project}" folder and open Codex in the terminal, check for errors in this folder.')
        self.assertIn("Sent the Codex launch", result)
        self.assertIn("1 error(s) in 2 file(s)", result)
        self.assertIn("broken.py:1", result)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["osascript", "-", str(project)])
        self.assertIn("quoted form of projectPath", run.call_args.kwargs["script"])
        self.assertNotIn(str(project), run.call_args.kwargs["script"])
        self.router.ainvoke.assert_not_called()
        self.agent.assert_not_called()
        with patch("ai.tools.system.run_process") as bypass:
            self.assertIn("approved terminal command", send_app_prompt.invoke({
                "app_name": "/System/Applications/Utilities/Terminal.app", "text": "rm broken.py",
            }))
            bypass.assert_not_called()
