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
        # Keep automation in a clean, separate Chrome profile. Ordinary opens
        # and searches use the user's regular Chrome app without starting MCP.
        "args": [
            "-y", "--prefer-offline", "@playwright/mcp@0.0.87",
            "--browser", "chrome", "--isolated",
            "--timeout-settle", "150",
        ],
    }
})

