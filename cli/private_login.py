"""Recognize login statements before UI echo, history or model routing."""
import asyncio
import re

from ai import login_memory

_USER = r"user\s*name|email"
_PASSWORD = r"pass\s*w[oa]rd|passcode|pwd"
_PRIVATE = re.compile(
    rf"\b(?:{_PASSWORD}|user\s*name|credentials)\b|"
    r"\b(?:save|remember|store|update)\b.*\blogin\b", re.I
)
_SITE = r"git hub|[a-z0-9]+(?:-[a-z0-9]+)*"
_PREFIX = re.compile(
    r"^(?:max[,:]?\s+)?(?:please\s+)?(?:(remember|save|store|update)\s+)?"
    r"(?:that\s+)?(?:my\s+)?(?:login\s+)?(?:for\s+)?"
    rf"({_SITE})(?:\s+login)?"
    r"(?:\s+at\s+(https://\S+?))?[,:]?\s+(?:my\s+)?", re.I
)
_TRAILING_SITE = re.compile(
    rf"^(?:max[,:]?\s+)?(?:(remember|save|store|update)\s+)?(?:my\s+)?"
    rf"((?:{_USER}|{_PASSWORD})\b.+?)\s+for\s+({_SITE})$", re.I
)
_FIELDS = re.compile(
    rf"({_USER}|{_PASSWORD})\s*(?:is\s+|[:=]\s*|\s+)(.+?)(?:,\s*|\s+)"
    rf"(?:and\s+)?(?:my\s+)?({_USER}|{_PASSWORD})\s*(?:is\s+|[:=]\s*|\s+)(.+)", re.I
)
_HINT = ("Nothing saved. Say “Max, my Instagram username is USER and my password is PASSWORD” "
         "in one request. Replace Instagram with your site name.")


def is_private(message: str) -> bool:
    return bool(_PRIVATE.search(message))


async def remember(message: str, *, spoken=False) -> str:
    text = message.strip()
    if spoken:
        text = text.removesuffix(".")
    trailing = _TRAILING_SITE.fullmatch(text)
    if trailing:
        action, details, name = trailing.groups()
        url = None
    elif prefix := _PREFIX.match(text):
        action, name, url = prefix.groups()
        details = text[prefix.end():]
    else:
        return _HINT
    fields = _FIELDS.fullmatch(details)
    if not fields:
        return _HINT
    first, value, second, other = fields.groups()
    first_user = bool(re.fullmatch(_USER, first, re.I))
    if first_user == bool(re.fullmatch(_USER, second, re.I)):
        return _HINT
    username, password = (value, other) if first_user else (other, value)
    site = name.lower().replace(" ", "")
    if site == "instargram":
        site = "instagram"
    if site in {"my", "username", "password", "login", "is", "and"}:
        return _HINT
    try:
        await asyncio.to_thread(login_memory.save, site, username, password, url,
                                update=(action or "").lower() == "update")
    except FileExistsError:
        return "Already saved. Say “Update my …” with the site and both fields to replace it."
    except Exception:
        return "Could not save the login. Check the site, login URL and Keychain access."
    if not url and site not in login_memory.SITES:
        return "Login saved locally. Include “at https://example.com/login” with your site's URL to set up autofill."
    return "Login saved locally."
