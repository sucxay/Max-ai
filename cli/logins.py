"""Manage Max logins from an interactive terminal, outside chat and voice."""
import argparse
import getpass
import sys
import warnings

from ai import login_memory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["save", "forget"])
    parser.add_argument("site", type=str.lower, help="Account name used in Max")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("Open an interactive terminal to manage logins.")
    try:
        if args.action == "forget":
            login_memory.forget(args.site)
            print(f"Removed login for {args.site}.")
            return
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            username = getpass.getpass("Username or email (hidden): ").strip()
            password = getpass.getpass("Password (hidden): ")
            if not username or not password:
                parser.error("Both fields are required.")
            if password != getpass.getpass("Repeat password: "):
                parser.error("Passwords did not match.")
            login_memory.save(args.site, username, password)
        print(f"Saved login for {args.site}.")
    except (KeyboardInterrupt, EOFError):
        parser.exit(1, "Cancelled.\n")
    except Exception:
        parser.exit(1, "Could not update login memory. Check macOS Keychain and file access.\n")


if __name__ == "__main__":
    main()
