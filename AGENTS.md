# Working on Max

- Run `uv sync`, then `uv run max` for the terminal UI or `uv run max-menu`
  for the macOS menu bar app. Keep `GROQ_API_KEY` and
  `GOOGLE_API_KEY` or `GEMINI_API_KEY` in local `.env`. Never log secrets.
- Follow requests from `cli/app.py` through `ai/router/graph.py` to
  `ai/agents/` and `ai/tools/`. Voice capture lives in `ai/voice/`.
- Keep blocking capture off the UI loop. Reuse stateless agents and keep
  request messages separate. Measure cold and warm calls separately.
  Distinguish end-of-speech delay from transcription, routing and tool time.
- For browser latency, compare MCP startup, model turns, and tool calls in
  `/tmp/max-browser-lifecycle.log`. Preserve Playwright target descriptions,
  current request tool pairs, and the shared browser session. A pinned MCP
  version or shorter settle time needs a real navigation and interaction check.
- Preserve command approvals, file access boundaries and explicit submission
  checks. Mock desktop, browser and model calls in unit tests.
- Run `uv run python -B -m unittest tests.test_voice_endpoint tests.test_menu_stream tests.test_system_app_tools tests.test_browser_lifecycle tests.test_computer_tools tests.test_workspace_tools tests.test_apple_agent`.
  Other test scripts may use live services or control the desktop.
- Edit source under `ai/` and `cli/`. Leave build output, bytecode and
  Playwright session logs out of changes.
