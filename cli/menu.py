"""Native macOS menu bar UI. AppKit owns the main thread."""
import asyncio
import threading

import AppKit as A
import objc
from dotenv import load_dotenv
from PyObjCTools.AppHelper import callAfter

from ai.voice.voice_input import VoiceInput
from cli.requests import stream_reply


def symbol(name, label):
    return A.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, label)


class MaxPanel(A.NSPanel):
    def canBecomeKeyWindow(self):
        return True


class MaxMenu(A.NSObject):
    def applicationDidFinishLaunching_(self, notification):
        self.history = []
        self.voice = self.pending = None
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.item = A.NSStatusBar.systemStatusBar().statusItemWithLength_(A.NSSquareStatusItemLength)
        icon = self.item.button()
        icon.setImage_(symbol("waveform", "Max"))
        icon.setToolTip_("Ask Max")
        icon.setTarget_(self)
        icon.setAction_("toggle:")
        self.buildPanel()

    def buildPanel(self):
        panel = self.panel = MaxPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            A.NSMakeRect(0, 0, 484, 380), A.NSWindowStyleMaskBorderless,
            A.NSBackingStoreBuffered, False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(A.NSColor.clearColor())
        panel.setLevel_(A.NSFloatingWindowLevel)
        panel.setHasShadow_(True)
        panel.setHidesOnDeactivate_(False)
        panel.setCollectionBehavior_(A.NSWindowCollectionBehaviorMoveToActiveSpace |
                                     A.NSWindowCollectionBehaviorFullScreenAuxiliary)
        panel.setAppearance_(A.NSAppearance.appearanceNamed_(A.NSAppearanceNameDarkAqua))
        root = A.NSVisualEffectView.alloc().initWithFrame_(panel.contentView().bounds())
        root.setMaterial_(A.NSVisualEffectMaterialHUDWindow)
        root.setState_(A.NSVisualEffectStateActive)
        root.setWantsLayer_(True)
        root.layer().setCornerRadius_(24)
        root.layer().setMasksToBounds_(True)
        panel.setContentView_(root)

        def add(view, x, y, w, h):
            view.setFrame_(A.NSMakeRect(x, y, w, h))
            root.addSubview_(view)
            return view

        def button(image, title, action, x, y, size=30):
            b = A.NSButton.buttonWithImage_target_action_(symbol(image, title), self, action)
            b.setBordered_(False)
            b.setToolTip_(title)
            return add(b, x, y, size, size)

        brand = add(A.NSImageView.alloc().init(), 22, 329, 30, 30)
        brand.setImage_(symbol("waveform.circle.fill", "Max"))
        brand.setImageScaling_(A.NSImageScaleProportionallyUpOrDown)
        brand.setContentTintColor_(A.NSColor.systemTealColor())
        name = add(A.NSTextField.labelWithString_("Max"), 60, 332, 50, 24)
        name.setFont_(A.NSFont.boldSystemFontOfSize_(19))
        self.status = add(A.NSTextField.labelWithString_("Ready"), 113, 334, 230, 18)
        self.status.setTextColor_(A.NSColor.secondaryLabelColor())
        self.clearButton = button("square.and.pencil", "New conversation", "clear:", 356, 329)
        button("power", "Quit Max", "quit:", 396, 329)
        button("xmark", "Hide Max", "toggle:", 436, 329)

        scroll = add(A.NSScrollView.alloc().init(), 19, 86, 446, 222)
        scroll.setDrawsBackground_(False)
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        self.output = A.NSTextView.alloc().initWithFrame_(A.NSMakeRect(0, 0, 446, 222))
        self.output.setEditable_(False)
        self.output.setDrawsBackground_(False)
        self.output.setFont_(A.NSFont.systemFontOfSize_(18))
        self.output.setTextColor_(A.NSColor.labelColor())
        self.output.setAutoresizingMask_(A.NSViewWidthSizable)
        self.output.textContainer().setWidthTracksTextView_(True)
        scroll.setDocumentView_(self.output)
        self.output.setString_("What can I help with?")
        field = self.field = add(A.NSTextField.alloc().init(), 20, 21, 353, 38)
        field.setBezelStyle_(A.NSTextFieldRoundedBezel)
        field.setFont_(A.NSFont.systemFontOfSize_(17))
        field.setPlaceholderString_(" Ask Max anything…")
        field.setTarget_(self)
        field.setAction_("send:")
        field.cell().setScrollable_(True)
        field.cell().setSendsActionOnEndEditing_(False)
        self.mic = button("mic.fill", "Speak to Max", "listen:", 380, 21, 38)
        self.sendButton = button("arrow.up.circle.fill", "Send", "send:", 424, 21, 38)
        self.sendButton.setContentTintColor_(A.NSColor.systemTealColor())
        self.sendButton.setImageScaling_(A.NSImageScaleProportionallyUpOrDown)

    def toggle_(self, sender):
        if self.panel.isVisible():
            self.panel.orderOut_(None)
            self.stopVoice()
            return
        window = self.item.button().window()
        screen = window.screen().visibleFrame()
        x = min(A.NSMidX(window.frame()) - 242, A.NSMaxX(screen) - 496)
        self.panel.setFrameTopLeftPoint_((max(A.NSMinX(screen) + 12, x), A.NSMaxY(screen) - 10))
        A.NSApp.activateIgnoringOtherApps_(True)
        self.panel.makeKeyAndOrderFront_(None)
        self.panel.makeFirstResponder_(self.field)

    def clear_(self, sender):
        self.history.clear()
        self.output.setString_("What can I help with?")
        self.field.setStringValue_("")

    @objc.python_method
    def busy(self, active, status):
        self.status.setStringValue_(status)
        for control in (self.field, self.sendButton, self.clearButton):
            control.setEnabled_(not active)
        self.mic.setEnabled_(not active or self.voice is not None)
        self.mic.setImage_(symbol("stop.fill", "Cancel recording") if self.voice
                           else symbol("mic.fill", "Speak to Max"))
        if not active:
            self.panel.makeFirstResponder_(self.field)

    def listen_(self, sender):
        if self.voice:
            self.stopVoice()
            return
        if self.pending:
            return
        from _max_app_host import microphone_status, request_microphone

        voice = VoiceInput(
            lambda text: callAfter(self.voiceEvent, voice, "text", text),
            lambda: callAfter(self.voiceEvent, voice, "status", "Transcribing…"),
            lambda error: callAfter(self.voiceEvent, voice, "error", error),
        )
        self.voice = voice
        status = microphone_status()
        if status == 0:  # AVAuthorizationStatusNotDetermined
            self.busy(True, "Waiting for microphone access…")
            request_microphone(lambda granted: callAfter(self.microphoneReady, voice, granted))
        else:
            self.microphoneReady(voice, status == 3)  # AVAuthorizationStatusAuthorized

    @objc.python_method
    def microphoneReady(self, voice, granted):
        if voice is not self.voice:
            return
        if not granted:
            self.voiceEvent(
                voice, "error",
                "Allow Max in System Settings → Privacy & Security → Microphone, "
                "then click the microphone again.",
            )
            return
        self.busy(True, "Listening…")
        voice.start()

    def stopVoice(self):
        if self.voice:
            voice, self.voice = self.voice, None
            self.loop.call_soon_threadsafe(self.loop.run_in_executor, None, voice.stop)
            self.busy(False, "Ready")

    @objc.python_method
    def voiceEvent(self, voice, kind, value):
        if voice is not self.voice:
            return
        if kind == "status":
            self.status.setStringValue_(value)
            return
        self.voice = None
        if kind == "error":
            self.output.setString_(value)
            self.busy(False, "Voice unavailable")
        else:
            draft = self.field.stringValue().strip()
            self.field.setStringValue_((draft + " " + value).strip())
            if draft:
                self.busy(False, "Review and send")
            else:
                self.send_(None)

    def send_(self, sender):
        message = self.field.stringValue().strip()
        if not message or self.pending or self.voice:
            return
        self.field.setStringValue_("")
        self.busy(True, "Thinking…")
        self.question = message
        self.output.setString_(message)
        self.pending = asyncio.run_coroutine_threadsafe(self.ask(message), self.loop)

    @objc.python_method
    async def ask(self, message):
        try:
            from ai.router.graph import voice_graph
            await stream_reply(voice_graph, message, self.history,
                               lambda kind, value: callAfter(self.update, kind, value))
        except Exception:
            callAfter(self.update, "error", "Request failed. Check your connection and API settings.")

    @objc.python_method
    def update(self, kind, value):
        if kind == "status":
            self.status.setStringValue_(value)
            return
        self.output.setString_(self.question + "\n\n" + value)
        self.output.scrollRangeToVisible_((self.output.textStorage().length(), 0))
        if kind in ("done", "error"):
            self.pending = None
            self.busy(False, "Ready" if kind == "done" else "Request failed")

    def quit_(self, sender):
        self.stopVoice()
        if self.pending:
            self.pending.cancel()
        asyncio.run_coroutine_threadsafe(self.shutdown(), self.loop)

    @objc.python_method
    async def shutdown(self):
        try:
            from ai.agents.browser_agent import close_browser_agent
            await close_browser_agent()
        finally:
            callAfter(A.NSApp.terminate_, None)


def _run_app():
    load_dotenv()
    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    delegate = MaxMenu.alloc().init()
    app.setDelegate_(delegate)
    app.run()


def run():
    """Support environments with the original console-script entry point."""
    from cli.menu_launcher import run as launch

    launch()


if __name__ == "__main__":
    _run_app()
