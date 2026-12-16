"""Local autofill for explicit user requests, outside the model's browser."""
import asyncio
import re

from ai import login_memory

_driver = None
_browser = None
_lock = asyncio.Lock()


def requested_site(message: str):
    match = re.fullmatch(
        r"\s*(?:max,?\s+)?(?:please\s+)?"
        r"(?:(?:log|sign)\s*(?:me\s+)?in(?:to|\s+(?:to|on))?|(?:auto)?fill(?:\s+in)?(?:\s+my)?\s+login(?:\s+for)?)"
        r"\s+(?:my\s+)?(git\s*hub|[a-z0-9]+(?:-[a-z0-9]+)*)(?:\s+account)?"
        r"(?:\s+please)?[.!?]*\s*",
        message, re.IGNORECASE,
    )
    if match:
        name = "".join(match[1].lower().split())
        return "instagram" if name == "instargram" else name
    return None


# Check the destination and fill synchronously in the same document. A redirect
# between a Python URL check and a locator.fill() could target a different page.
_FILL = """(function fillLogin({url, username, password}) {
    const expected = new URL(url);
    if (location.origin !== expected.origin || location.pathname !== expected.pathname)
        return false;
    const visible = selector => [...document.querySelectorAll(selector)]
        .filter(input => input.getClientRects().length && !input.disabled && !input.readOnly);
    const passwords = visible('input[type=password]:not([autocomplete=new-password])');
    if (passwords.length !== 1) return false;
    const secret = passwords[0];
    const form = secret.form;
    if (form && new URL(form.action).origin !== expected.origin) return false;
    const candidates = visible("input")
        .filter(input => input.form === form && ['email','text','tel'].includes(input.type));
    const named = candidates.filter(input => input.matches(
        '[name=username],[name=email],[name=login],[autocomplete=username],[type=email]'
    ));
    const users = named.length ? named : candidates;
    if (users.length !== 1) return false;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    for (const [input, value] of [[users[0], username], [secret, password]]) {
        setter.call(input, value);
        input.dispatchEvent(new Event('input', {bubbles: true}));
        input.dispatchEvent(new Event('change', {bubbles: true}));
    }
    return users[0].value === username && secret.value === password;
})"""


async def _new_page():
    global _driver, _browser
    from playwright.async_api import async_playwright

    async with _lock:
        if _driver is None:
            _driver = await async_playwright().start()
        if _browser is None or not _browser.is_connected():
            _browser = await _driver.chromium.launch(channel="chrome", headless=False)
        return await _browser.new_page()


async def autofill(site: str) -> str:
    try:
        credentials = await asyncio.to_thread(login_memory.load, site, with_url=True)
    except Exception:
        return "Could not unlock login memory. Check macOS Keychain."
    if credentials is None:
        hint = "Tell Max your site, username and password in one private login request."
        if site in login_memory.SITES:
            hint += f" Or run `uv run python -m cli.logins save {site}`."
        return hint
    try:
        url, username, password = credentials
        if not url:
            return "Saved login found. Include its HTTPS login URL when updating it to enable autofill."
        page = await _new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        await page.locator("input[type=password]:visible").first.wait_for(timeout=8000)
        filled = await page.evaluate(_FILL, dict(url=url, username=username, password=password))
    except Exception:
        # Browser errors may include field values. Never propagate them into chat.
        return "Could not complete autofill. Check Chrome and the login page."
    if not filled:
        return "Could not verify the login page or fields. Check Chrome."
    return f"Filled your {site} login. Select Log In in Chrome to continue."


async def shutdown():
    global _driver, _browser
    async with _lock:
        if _driver is not None:
            try:
                if _browser is not None:
                    await _browser.close()
            finally:
                driver = _driver
                _driver = _browser = None
                await driver.stop()
