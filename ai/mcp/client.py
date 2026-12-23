import os
import shutil

from langchain_mcp_adapters.client import MultiServerMCPClient

# Finder-launched apps often lack Homebrew's bin directory.
node_path = os.pathsep.join([os.environ.get("PATH", os.defpath), "/opt/homebrew/bin", "/usr/local/bin"])

client = MultiServerMCPClient({
    "playwright": {
        "transport": "stdio",
        "command": shutil.which("npx", path=node_path) or "npx",
        "env": {"PATH": node_path},
        # Attach to the user's regular Chrome profile through the Playwright
        # extension so browser actions use the same tabs and saved logins.
        "args": [
            "-y", "--prefer-offline", "@playwright/mcp@0.0.87",
            "--extension", "--profile-dir-name", "Default",
            "--timeout-settle", "150",
        ],
    }
})

