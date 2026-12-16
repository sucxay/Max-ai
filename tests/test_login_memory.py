import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from ai import login_memory
from ai.agents import login
from ai.router import graph, router
from cli import private_login


class LoginTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_login_commands(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(login_memory, "DIRECTORY", Path(folder)),
            patch.object(login_memory, "Keyring") as backend,
        ):
            backend.return_value.get_password.return_value = login_memory.Fernet.generate_key()
            message = "Max, my Instagram username is demo and my password is Dummy123."
            self.assertTrue(private_login.is_private(message))
            reply = await private_login.remember(message, spoken=True)
            self.assertNotIn("Dummy123", reply)
            self.assertEqual(login_memory.load("instagram"), ("demo", "Dummy123"))
            await private_login.remember(message.replace("Dummy123", "different"))
            self.assertEqual(login_memory.load("instagram"), ("demo", "Dummy123"))
            await private_login.remember("Update my Instagram password is New! and username is demo")
            self.assertEqual(login_memory.load("instagram"), ("demo", "New!"))
            await private_login.remember("Max, my work username is demo and password is test.")
            self.assertEqual(login_memory.load("work", with_url=True), ("", "demo", "test."))
            url = "https://accounts.example.org/login"
            await private_login.remember(f"Update my work at {url} username is a and password is b")
            self.assertEqual(login_memory.load("work", with_url=True), (url, "a", "b"))
            with self.assertRaises(ValueError):
                login_memory.save("work", "c", "d", "https://example.com/login")
            for unsafe in ("http://example.org/", "https://a@b.com/", url + "?token=test"):
                with self.assertRaises(ValueError):
                    login_memory.save("other", "c", "d", unsafe)

    async def test_incomplete_private_statements(self):
        with patch.object(login_memory, "save") as save:
            for text in ("My passward is dummy", "Max my user name is demo", "My password is dummy"):
                self.assertTrue(private_login.is_private(text))
                self.assertNotIn("dummy", await private_login.remember(text))
            save.assert_not_called()
        self.assertFalse(private_login.is_private("Log me into Instagram"))

    def test_encrypted_storage_and_site_binding(self):
        with tempfile.TemporaryDirectory() as folder, (
            patch.object(login_memory, "DIRECTORY", Path(folder))
        ), patch.object(login_memory, "Keyring") as backend:
            keychain = backend.return_value
            keychain.get_password.return_value = None
            login_memory.save("instagram", "private-user", "private-password")
            keychain.get_password.return_value = keychain.set_password.call_args.args[-1]
            self.assertEqual(login_memory.load("instagram"), ("private-user", "private-password"))
            self.assertNotIn(b"private-", (Path(folder) / "logins.sqlite3").read_bytes())
            login_memory.save("instagram", "new-user", "new-password")
            self.assertEqual(login_memory.load("instagram"), ("new-user", "new-password"))
            with login_memory.database() as db:
                db.execute("UPDATE logins SET site = 'github'")
            with self.assertRaises(ValueError):
                login_memory.load("github")
            login_memory.forget("github")
            self.assertIsNone(login_memory.load("github"))

    async def test_current_request_only(self):
        with (
            patch.object(router, "router_llm", AsyncMock()) as model,
            patch.object(graph, "get_agent", AsyncMock()) as browser,
            patch.object(login, "autofill", AsyncMock(return_value="Filled")) as fill,
        ):
            result = await graph.voice_graph.ainvoke({
                "current_request": "Log me into Instagram.", "user_input": "Sign into GitHub"
            })
            self.assertEqual(result["response"], "Filled")
            fill.assert_awaited_once_with("instagram")
            model.ainvoke.assert_not_awaited()
            browser.assert_not_awaited()
            await graph.browser_node({"current_request": "Open Chrome", "task": "Login to Instagram"})
            self.assertEqual(fill.await_count, 1)

    async def test_missing_login_and_browser_error(self):
        with patch.object(login_memory, "load", return_value=None) as load, (
            patch.object(login, "_new_page", new_callable=AsyncMock)
        ) as new_page:
            self.assertIn("cli.logins save instagram", await login.autofill("instagram"))
            new_page.assert_not_awaited()
            load.return_value = (login_memory.SITES["instagram"], "user", "fixture-password")
            new_page.return_value.locator = unittest.mock.MagicMock()
            new_page.return_value.locator.return_value.first.wait_for = AsyncMock()
            new_page.return_value.evaluate.side_effect = RuntimeError("fixture-password")
            self.assertNotIn("fixture-password", await login.autofill("instagram"))
            new_page.return_value.evaluate.assert_awaited_once()

    def test_only_standalone_commands(self):
        self.assertEqual(login.requested_site("Please login to Instagram!"), "instagram")
        self.assertEqual(login.requested_site("Sign in to Git Hub"), "github")
        for message in ("Login to Instagram.evil.com", "Don't login to Instagram", "Login",
                        "Tell me how to login to Instagram", "Login to Instagram and post"):
            self.assertIsNone(login.requested_site(message))
