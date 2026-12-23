# Max assistant

Install Google Chrome to use Max's browser agent. On the first browser request,
Max launches a separate Chrome session with a fresh profile and uses its
initial tab. Later requests reuse that session. Closing Max ends the session
and discards its cookies and sign-ins.

## Architecture

```mermaid
flowchart TD
    U[User: text or voice] --> UI[Textual CLI or macOS menu bar]
    UI --> V[Voice capture and local transcription]
    V --> UI
    UI --> H[Request history and command approvals]
    H --> G[LangGraph request graph]
    G --> R[Router: direct rules and LLM]
    R --> A{Selected agent}

    A --> C[Conversation agent]
    A --> S[System agent and local tools]
    A --> F[File agent]
    A --> B[Browser agent and shared Chrome session]
    A --> AP[Apple agent]

    F --> FM[Filesystem MCP]
    B --> BM[Playwright MCP]
    AP --> AM[Apple MCP]

    R --> L[LLM with fallback]
    C --> L
    S --> L
    F --> L
    B --> L
    AP --> L
    L --> P[Groq, fallback to Google Gemini]

    H -. temporary history, 1h TTL .-> RD[(Redis)]
    F -. read-only result cache, 30s TTL .-> RD
    L -. call count and aggregate latency .-> RD

    A --> O[Response to UI]
    O --> U
```

Redis uses `REDIS_URL`, defaulting to `redis://localhost:6379/0`. Conversation
history expires after one hour. The MCP cache applies to read-only filesystem
tools; browser, Apple, and state-changing calls are not cached. LLM tracking
stores aggregate call counts and latency only, without prompts or responses.

The Apple agent loads every tool advertised by Apple MCP: Calendar, Reminders,
Notes, Contacts, Messages, Mail, and Maps. Native Music controls additionally
support playback, track skipping, library search, playlists, and Music volume.
“Search Apple Music for Daft Punk” opens catalog results in Music. Requests
to search your library use local library search. macOS may request permission for each
app on first use; approve the relevant Automation, Calendar, Reminders, or
Contacts access in System Settings when prompted.

Examples: “Play music”, “Pause Apple Music”, “Play my Focus playlist”, “What is
on my calendar tomorrow?”, “Remind me to call the dentist tomorrow at 2 PM”,
and “Find directions to the nearest coffee shop in Apple Maps”.

## Saved logins on macOS

Use the microphone in Max or `/voice` in the terminal. Give the site and both
fields in one request, for example “Max, my Instagram username is demo and
my password is example” or “Max, my username is demo and my password is
example for Instagram.” To replace an entry, start with “Update my Instagram
username is … and my password is …”.

Max processes recognized login statements locally before chat display,
history and model routing. Recognition relies on the transcript matching
credential keywords. Speech recognition can change case, punctuation and
spelling. Max removes a final period from spoken commands. For exact entry
use the hidden prompts in `uv run python -m cli.logins save instagram`.
Use `uv run python -m cli.logins forget instagram` to remove a login.

Say “Log me into Instagram” to fill a saved login in a separate Chrome
window. Review the fields and complete sign-in there. Max knows the login
pages for Instagram, GitHub and Facebook. Other accounts use a one-word
name. To enable autofill include the exact HTTPS page in the request, as
in “Remember my work at https://example.com/login username is demo and
password is example”. Omit the URL to store the account for later setup.
Autofill requires a matching host and path and both fields on one page.

SQLite stores the account name in clear text and encrypts the username,
password and login URL in `~/Library/Application Support/Max/logins.sqlite3`.
The key lives in macOS Keychain under Max Login Memory.

## Computer control

The system agent can find local files/projects, open a project in VS Code or a
named app, move/rename individual regular files without overwriting, focus or
minimize windows, resize/tile them on the primary display, and open settings
panes. It can also change system volume and brightness (brightness requires the
`brightness` utility). File and project access is limited to Desktop, Documents,
and Downloads. Search skips hidden folders, dependencies, and build output.

For example, “Open VS Code and launch my SPEC2RTL project” searches for that
folder and opens it in VS Code. If several folders match, Max asks which one.
Opening a project does not automatically execute its code. Window controls and
desktop typing require macOS Accessibility and Automation permissions.

Say “Move Chrome to the left,” “Put this window on the right,” or “Resize
this window to 1000 by 700.” Left and right use the primary display's usable
area. Resizing uses points and keeps the window's position by default.

### Project workspaces

Say “Set up my SPEC2RTL workspace” to put VS Code on the left and a Terminal
session for the project on the right. You can ask for Chrome instead of Terminal,
put the editor on the right, or add “and check Git status.” If a name matches
several folders, choose a full path.

Max saves a dedicated VS Code workspace file under `~/.config/max/workspaces`
so it can recognize and reuse that window on later runs. It can open a separate
window if the same folder is already open outside the Max workspace. macOS may
also prompt for Automation access to Terminal or Google Chrome.

In **System Settings → Privacy & Security → Accessibility**, enable
`build/Max.app` for the menu bar or your terminal app for `uv run max`.
If macOS denies access after a rebuild, remove the old Max entry and add
the current copy. On the first typing request,
allow that app to control **System Events** when macOS prompts, or enable it
under **Privacy & Security → Automation** if it is already listed. Max focuses
Claude's message composer automatically. In other apps, focus the desired
input before asking Max to type. Say “Open Claude Desktop and ask it why the
sky is blue” to submit a prompt, or “Type this in Claude” to leave a draft.

### Approved project commands

Commands use an argument list with no shell expansion or shell operators.
`pwd`, `git status --short`, and `git diff --stat` are available by default.
To approve another command, create `~/.config/max/approved_commands.json` yourself:

```json
[
  {
    "argv": ["python3", "-m", "unittest", "discover"],
    "cwd": "/Users/yourname/Desktop/SPEC2RTL"
  }
]
```

Both the complete argument list and resolved working directory must match.
Max cannot grant itself approval. Commands run in the foreground for at most
60 seconds; this tool is for bounded commands, not persistent development servers.
Command output is limited to 8,000 characters. No command approval file is needed
for opening a project in an editor.

### Automated checks

Run the isolated regression suite (without live app actions, network calls, or LLM calls):

```sh
python -B -m unittest discover -s tests -p 'test_*_tools.py'
python -B -m unittest discover -s tests -p test_browser_lifecycle.py
python -B -m unittest discover -s tests -p test_apple_agent.py
```

Other scripts in `tests` are manual integrations and can access the microphone,
open apps, or call live services; run them individually when needed.

## Voice timing

Run `/voice` to capture one request. Max stops after 640 ms of quiet,
measured in 80 ms blocks. If pauses cut off your sentences, set
`MAX_VOICE_SILENCE_MS=1200` in `.env` to restore the previous timing.

## macOS menu bar

Run `uv run max-menu` from the project folder. The first launch uses the macOS
Command Line Tools to build and sign a local `build/Max.app`. Click the
waveform in the menu bar or press Control–Option–Command–M to toggle Max
at the top center of the display under the pointer. The keyboard shortcut
appears in the panel when macOS registers it. Type and press Return
or click the microphone to record and submit one spoken request. Allow microphone
access for Max when prompted. If you previously declined, enable Max in
System Settings → Privacy & Security → Microphone. Click stop or hide the panel
to cancel capture.
Replies stream into the panel. Hiding it keeps submitted tasks running.
While Max works, click the red Stop button, type “stop” and press Return,
or tap the microphone and say “Max, stop.” You can immediately submit a new
request. In the terminal, type `/stop`. Cancellation ends the current request.
Actions already sent to other apps or services may still finish.
The pencil starts a new conversation and the power button quits Max.
Use `uv run max` for the terminal interface.
