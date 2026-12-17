import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ai.tools import computer, workspace


class WorkspaceToolTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "Projects" / "SPEC2RTL"
        self.project.mkdir(parents=True)
        roots = patch.object(computer, "ROOTS", [self.root])
        workspaces = patch.object(workspace, "WORKSPACE_DIR", self.root / ".max")
        for override in (roots, workspaces):
            override.start()
            self.addCleanup(override.stop)

    @patch.object(workspace, "_run")
    def test_ambiguous_project_does_not_open_any_apps(self, run):
        duplicate = self.root / "Archive" / self.project.name
        duplicate.mkdir(parents=True)
        result = workspace.setup_workspace.invoke({"project": "spec2rtl"})
        self.assertIn(str(self.project), result)
        self.assertIn(str(duplicate), result)
        run.assert_not_called()

    @patch.object(workspace, "_apply_window_action")
    @patch.object(workspace, "_run")
    def test_default_workspace_targets_stable_editor_and_terminal_windows(self, run, window):
        (self.root / "SPEC2RTL old").mkdir()
        run.side_effect = ["Command completed successfully.", "Terminal session ready."] * 2
        window.side_effect = ["Window position: left", "Window position: right", "App window focused."] * 2
        for _ in range(2):
            result = workspace.setup_workspace.invoke({"project": "spec2rtl"})
            self.assertIn("Visual Studio Code tiled left", result)
            self.assertIn("Terminal tiled right", result)
        [descriptor] = workspace.WORKSPACE_DIR.glob("*.code-workspace")
        self.assertEqual(json.loads(descriptor.read_text())["folders"], [{"path": str(self.project)}])
        self.assertEqual(run.call_args_list[0].args, (["open", "-a", "Visual Studio Code", str(descriptor)],))
        self.assertEqual(run.call_args_list[1].args, (["osascript", "-", str(self.project), descriptor.stem],))
        self.assertEqual(run.call_args_list[:2], run.call_args_list[2:])
        for index, (app, action) in enumerate(
            [("Visual Studio Code", "left"), ("Terminal", "right"), ("Visual Studio Code", "focus")] * 2
        ):
            self.assertEqual(window.call_args_list[index].args, (app, action))
            self.assertEqual(window.call_args_list[index].kwargs, {"title_marker": descriptor.stem})

    @patch.object(workspace, "_apply_window_action")
    @patch.object(workspace, "_run")
    @patch.object(computer.subprocess, "run")
    def test_chrome_on_left_and_git_status_in_resolved_project(self, git, run, window):
        git.return_value = subprocess.CompletedProcess([], 0, " M main.py\n", "")
        run.side_effect = ["Command completed successfully.", "Chrome window ready."]
        window.side_effect = ["Window position: right", "Window position: left", "App window focused."]
        result = workspace.setup_workspace.invoke(
            {"project": str(self.project), "companion": "chrome", "editor_side": "right", "git_status": True},
        )
        self.assertIn("Google Chrome tiled left", result)
        self.assertIn("\n M main.py", result)
        self.assertEqual(window.call_args_list[1].args, ("Google Chrome", "left"))
        self.assertEqual(git.call_args.args[0], [
            "/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false", "status", "--short",
        ])
        self.assertEqual(git.call_args.kwargs["cwd"], str(self.project))

    @patch.object(workspace, "_apply_window_action")
    @patch.object(workspace, "_run")
    def test_unidentified_editor_stops_layout(self, run, window):
        run.return_value = "Command completed successfully."
        window.return_value = "Action failed: Could not identify the requested window."
        result = workspace.setup_workspace.invoke({"project": self.project.name})
        self.assertIn("could not be verified", result)
        self.assertIn("Could not identify the requested window", result)
        window.assert_called_once()
        run.assert_called_once()

    @patch.object(workspace, "_apply_window_action")
    @patch.object(workspace, "_run")
    def test_companion_failure_still_restores_editor_focus(self, run, window):
        run.side_effect = ["Command completed successfully.", "Action failed: Terminal access denied."]
        window.side_effect = ["Window position: left", "App window focused."]
        result = workspace.setup_workspace.invoke({"project": self.project.name})
        self.assertIn("Visual Studio Code tiled left", result)
        self.assertIn("Terminal setup failed", result)
        self.assertEqual(window.call_args.args, ("Visual Studio Code", "focus"))

    @patch.object(workspace, "_run")
    def test_invalid_path_and_missing_name_do_not_open_apps(self, run):
        self.assertIn("No project folder matched", workspace.setup_workspace.invoke({"project": "missing"}))
        self.assertIn("must be inside", workspace.setup_workspace.invoke({"project": str(self.root.parent)}))
        run.assert_not_called()
