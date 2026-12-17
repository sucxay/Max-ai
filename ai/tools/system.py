import subprocess
import sys
from pathlib import Path
from ai.cancellation import run_process
from langchain.tools import tool 


APP_ALIAS= {
    'vscode': "Visual Code Studio", 
    "chrome" : "Google Chrome",
    "camera" : "Photo Booth",
    "brave": "Brave Browser"

}

def set_volume(level: int):
    """Set system volume 0-100"""
    level = max(0, min(100, level))
    run_process(
        ['osascript', '-e', f'set volume output volume {level}'],
        check=True
    )

def get_volume():
    """Get current volume"""
    result = run_process(
        ["osascript", "-e", "output volume of (get volume settings)"],
        capture_output=True,
        text=True,
        check=True
    )
    return int(result.stdout.strip())

def mute():
    """Mute system volume"""
    run_process(
        ["osascript", "-e", "set volume output muted true"],
        check=True
    )   

def unmute():
    """Unmute system volume"""
    run_process(
        ["osascript", "-e", "set volume output muted false"],
        check=True
    )

@tool
def system_volume(action: str, level: int = 50):
    """Control MacOS volume
    actions: mute, unmute, set, view, get"""
    try:
        normalized_action = action.lower().strip()
        if normalized_action == "set":
            clamped_level = max(0, min(100, level))
            set_volume(clamped_level)
            return f"Volume set to {clamped_level}"
        elif normalized_action == "mute":
            mute()
            return "Volume muted"
        elif normalized_action == "unmute":
            unmute()
            return "Volume unmuted"
        elif normalized_action in ["view", "get"]:
            return f"Current volume is {get_volume()}"
        return f"Unknown action: {action}"
    except subprocess.CalledProcessError as e:
        return f"Failed to execute volume command: {e}"
    except Exception as e:
        return f"Error controlling volume: {e}" 


@tool 
def system_brightness(action :str , level  : int =30):
    """control MacOS brightness
    actions : set , get
    """ 

    try : 
        normalized_action = action.lower().strip()
        if normalized_action=="set":
            level = max(0 , min(100 , level))
            run_process(
                ['brightness', str(level/100)] , 
                check = True , 
                capture_output=True,  
                text = True 

            )
            return f"Brightness set to {level}"
        elif normalized_action =='get':
            result = run_process(
            ["brightness", "-l"],
            capture_output=True,
            text=True,
            check=True
        )
            return result.stdout 
        return f"Unknown action: {action}"
    except subprocess.CalledProcessError as e:
        return f"Failed to execute brightness command: {e}"
    except Exception as e:
        return f"Error controlling brightness: {e}" 


import subprocess
from langchain.tools import tool

APP_ALIASES = {
    "vscode": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "code": "Visual Studio Code",
    "chrome": "Google Chrome",
    "browser": "Google Chrome",
    "safari": "Safari",
    "terminal": "Terminal",
    "spotify": "Spotify",
    "discord": "Discord",
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "finder": "Finder",
    "settings": "System Settings",
    "calculator": "Calculator",
    "notes": "Notes",
    "camera": "Photo Booth",
    "claude": "Claude",
    "claude desktop": "Claude",
    "chatgpt": "ChatGPT",
    "chat gpt": "ChatGPT",
}


# Pass application names and user text as argv, never as AppleScript source.
_TYPE_IN_APP_SCRIPT = '''
on isClaudeComposer(candidate)
    tell application "System Events"
        try
            if role of candidate is not "AXTextArea" then return false
            repeat with labelAttribute in {"AXDescription", "AXTitle"}
                try
                    if value of attribute (contents of labelAttribute) of candidate is "Write your prompt to Claude" then return true
                end try
            end repeat
        end try
    end tell
    return false
end isClaudeComposer

on findClaudeComposer(targetProcess)
    tell application "System Events"
        repeat 16 times
            if not (frontmost of targetProcess) then error "App focus changed before typing."
            try
                set focusedElement to value of attribute "AXFocusedUIElement" of targetProcess
                if my isClaudeComposer(focusedElement) then return focusedElement
            end try
            if (count of windows of targetProcess) > 0 then
                set visibleWindow to front window of targetProcess
                set windowElements to entire contents of visibleWindow
                repeat with candidate in windowElements
                    if my isClaudeComposer(contents of candidate) then return contents of candidate
                end repeat
            end if
            delay 0.25
        end repeat
    end tell
    error "Could not find Claude's message input. Open a Claude chat and try again."
end findClaudeComposer

on hasDraft(composer)
    tell application "System Events" to set draftText to value of attribute "AXValue" of composer
    if draftText is missing value then return false
    repeat with characterValue in characters of (draftText as text)
        if (contents of characterValue) is not in {" ", tab, return, linefeed} then return true
    end repeat
    return false
end hasDraft

on checkClaudeFocus(targetProcess, composer)
    tell application "System Events"
        if not (frontmost of targetProcess) then error "App focus changed."
        if value of attribute "AXFocused" of composer is true then return
    end tell
    error "Claude's message input lost focus."
end checkClaudeFocus

on run argv
    set appName to item 1 of argv
    set promptText to item 2 of argv
    set shouldSubmit to item 3 of argv
    tell application appName
        activate
        set appID to id
    end tell
    set isClaude to appID is "com.anthropic.claudefordesktop"
    tell application "System Events"
        set targetProcess to first application process whose bundle identifier is appID
        set frontmost of targetProcess to true
        repeat 40 times
            if frontmost of targetProcess then exit repeat
            delay 0.1
        end repeat
        if not (frontmost of targetProcess) then error "Could not focus the requested app."
        if isClaude then
            set composer to my findClaudeComposer(targetProcess)
            if my hasDraft(composer) then error "Claude already has a draft. Clear or send it before asking Max to enter a new prompt."
            set value of attribute "AXFocused" of composer to true
            delay 0.15
            my checkClaudeFocus(targetProcess, composer)
        else
            set focusedElement to value of attribute "AXFocusedUIElement" of targetProcess
            set focusedRole to role of focusedElement
            if focusedRole is not in {"AXTextArea", "AXTextField", "AXComboBox"} then
                error "Click the message input in the requested app, then try again."
            end if
        end if
    end tell
    set savedClipboard to the clipboard as record
    try
        set the clipboard to promptText
        tell application "System Events"
            if not (frontmost of targetProcess) then error "App focus changed; text was not pasted."
            if isClaude then my checkClaudeFocus(targetProcess, composer)
            keystroke "v" using command down
            delay 0.3
            if isClaude then
                set pasteVerified to false
                repeat 10 times
                    my checkClaudeFocus(targetProcess, composer)
                    set pastedText to value of attribute "AXValue" of composer
                    if pastedText is not missing value then
                        considering case
                            if (pastedText as text) contains promptText then
                                set pasteVerified to true
                                exit repeat
                            end if
                        end considering
                    end if
                    delay 0.1
                end repeat
                if not pasteVerified then error "Could not verify the pasted text in Claude. Check the composer before retrying."
            end if
            if shouldSubmit is "true" then
                if not (frontmost of targetProcess) then error "App focus changed; prompt was not submitted."
                if isClaude then my checkClaudeFocus(targetProcess, composer)
                key code 36
            end if
        end tell
    on error errorMessage number errorNumber
        set the clipboard to savedClipboard
        error errorMessage number errorNumber
    end try
    set the clipboard to savedClipboard
end run
'''


def permission_hint(permission: str) -> str:
    pane = f"System Settings → Privacy & Security → {permission}"
    if "_max_app_host" in sys.modules:
        from Foundation import NSBundle

        path = NSBundle.mainBundle().bundlePath()
        if permission == "Accessibility":
            return (
                f"In {pane}, enable Max ({path}). If Max is already enabled, "
                "remove that entry and add this copy of Max again."
            )
        return f"In {pane}, allow Max to control System Events."
    if permission == "Accessibility":
        return f"In {pane}, enable the app that launches Max, such as Terminal or Visual Studio Code."
    return f"In {pane}, allow the app that launches Max to control System Events."


def _type_in_app(app_name: str, text: str, submit: bool) -> str:
    app = APP_ALIASES.get(app_name.strip().lower(), app_name.strip())
    target = Path(app).name.casefold().removesuffix(".app")
    if target in {"terminal", "com.apple.terminal", "iterm", "iterm2", "com.googlecode.iterm2",
                  "warp", "dev.warp.warp-stable", "ghostty", "com.mitchellh.ghostty",
                  "alacritty", "kitty", "wezterm"}:
        return "Use Max's approved terminal command tools or its Codex launcher for this app."
    if not app or not text.strip():
        return "Application name and text are required."
    try:
        run_process(
            ["osascript", "-", app, text, str(submit).lower()],
            input=_TYPE_IN_APP_SCRIPT,
            check=True, capture_output=True, text=True, timeout=20,
        )
    except subprocess.TimeoutExpired:
        return "App interaction timed out. Check the app before retrying; text may already have been entered."
    except subprocess.CalledProcessError as exc:
        details = (exc.stderr or str(exc)).strip()
        result = f"Could not complete typing in {app}: {details}"
        if "(-25211)" in details or "assistive access" in details.lower():
            return f"{result} {permission_hint('Accessibility')}"
        if "(-1743)" in details or "Not authorized" in details:
            return f"{result} {permission_hint('Automation')}"
        if submit:
            return f"{result} Check the app before retrying submission."
        return result
    except OSError as exc:
        return f"Could not control {app}: {exc}"
    if submit:
        return f"Pasted text into {app} and pressed Return. Delivery has not been verified."
    return f"Pasted text into the focused input in {app}."


@tool
def type_in_app(app_name: str, text: str) -> str:
    """Open/focus a macOS app and paste exact text into its focused text input without sending.

    Locates Claude's message input automatically. In other apps, select the
    desired input first. Preserves the clipboard.
    Requires macOS Accessibility and Automation permissions.
    """
    return _type_in_app(app_name, text, submit=False)


@tool
def send_app_prompt(app_name: str, text: str) -> str:
    """Open/focus an app, paste exact text in its focused input and press Return once.

    Use when the user explicitly asks to send/submit a prompt, e.g. to Claude or ChatGPT.
    Locates Claude's message input automatically. In other apps, select the
    desired message input first. Return must submit in the app.
    This reports keyboard actions, not verified delivery. Never blindly retry.
    """
    return _type_in_app(app_name, text, submit=True)


@tool
def open_app(app_name: str) -> str:
    """Open a macOS application by its common name or alias."""

    try:
        name = app_name.strip().lower()
        app = APP_ALIASES.get(name, app_name.strip())

        run_process(
            ["open", "-a", app],
            check=True,
            capture_output=True,
            text=True
        )

        return f"Opened {app} successfully."

    except subprocess.CalledProcessError as e:
        return f"Could not open {app_name}: {e.stderr.strip()}"

    except Exception as e:
        return f"Error opening application: {e}"

@tool 
def close_app(app_name: str) -> str:
    """Close a macOS application by its common name or alias."""
    try:
        name = app_name.strip().lower()
        app = APP_ALIASES.get(name, app_name.strip())

        run_process(
            ["killall", app],
            check=True,
            capture_output=True,
            text=True
        )

        return f"Closed {app} successfully."

    except subprocess.CalledProcessError as e:
        return f"Could not close {app_name}: {e.stderr.strip()}"

    except Exception as e:
        return f"Error closing application: {e}"
