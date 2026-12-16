"""Local login memory. Only the encrypted payload contains account details."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import re
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from keyring.backends.macOS import Keyring
from ai.cancellation import check_cancelled

DIRECTORY = Path.home() / "Library" / "Application Support" / "Max"
KEY = ("Max Login Memory", "vault-v1")

# Original destinations for CLI accounts and legacy encrypted records.
SITES = {
    "instagram": "https://www.instagram.com/accounts/login/",
    "github": "https://github.com/login",
    "facebook": "https://www.facebook.com/login/",
}


@contextmanager
def database():
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = DIRECTORY / "logins.sqlite3"
    path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS logins (site TEXT PRIMARY KEY, payload BLOB NOT NULL)")
        yield db


def destination(url: str) -> str:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname
            or parsed.netloc != parsed.hostname or not parsed.path.startswith("/")
            or not re.fullmatch(r"[a-z0-9-]+(?:[.][a-z0-9-]+)+", parsed.hostname)
            or url != f"https://{parsed.hostname}{parsed.path}"
            or any(char.isspace() or ord(char) < 32 for char in url)
            or chr(92) in url):
        raise ValueError("Expected a clean HTTPS login page")
    return parsed.hostname


def _decode(cipher, site, payload):
    data = json.loads(cipher.decrypt(payload))
    if len(data) == 3 and data[0] == SITES.get(site):
        return tuple(data)
    if len(data) != 4 or data[3] != site:
        raise ValueError("Login destination mismatch")
    if data[0]:
        destination(data[0])
    return tuple(data[:3])


def _cipher():
    return Fernet(Keyring().get_password(*KEY))


def save(site: str, username: str, password: str, url=None, *, update=True):
    if (not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", site) or site == "instargram"
            or len(site) > 253 or not username.strip() or not password):
        raise ValueError("Missing or invalid login")
    url = url or SITES.get(site, "")
    host = destination(url) if url else None
    if site in SITES and host != destination(SITES[site]):
        raise ValueError("Reserved site name")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        keychain = Keyring()
        key = keychain.get_password(*KEY)
        if key is None:
            if db.execute("SELECT 1 FROM logins LIMIT 1").fetchone():
                raise RuntimeError("Missing vault key")
            key = Fernet.generate_key().decode()
            keychain.set_password(*KEY, key)
        cipher = Fernet(key)
        old = db.execute("SELECT payload FROM logins WHERE site = ?", (site,)).fetchone()
        if old:
            previous = _decode(cipher, site, old[0])[0]
            if not update:
                raise FileExistsError("Login already saved")
            if previous and url and destination(previous) != host:
                raise ValueError("Destination changed")
            url = url or previous
        data = json.dumps([url, username, password, site]).encode()
        check_cancelled()
        db.execute("INSERT OR REPLACE INTO logins VALUES (?, ?)", (site, cipher.encrypt(data)))


def load(site: str, *, with_url=False):
    with database() as db:
        row = db.execute("SELECT payload FROM logins WHERE site = ?", (site,)).fetchone()
    if row is None:
        return None
    record = _decode(_cipher(), site, row[0])
    return record if with_url else record[1:]


def forget(site: str):
    with database() as db:
        db.execute("DELETE FROM logins WHERE site = ?", (site,))
