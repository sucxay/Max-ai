"""Native macOS menu bar UI. AppKit owns the main thread."""
import asyncio
import threading
import math
import time

import AppKit as A
import objc
from dotenv import load_dotenv
from PyObjCTools.AppHelper import callAfter

from ai.voice.voice_input import VoiceInput
from ai.tools.command_confirmation import CommandSession, command_session
from ai.cancellation import stop_signal
from cli.requests import is_stop_request, stream_reply
from cli import private_login


def symbol(name, label):
    return A.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, label)


WIDTH = 540
BACKGROUND_ALPHA = 0.5
SHORTCUT = "⌃⌥⌘M"


def color(r, g, b, a=1):
    return A.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, a)


class ListeningSurface(A.NSView):
    timer = None
    voice = None
    amplitude = 0.0

    def mouseDownCanMoveWindow(self):
        return True

    @objc.python_method
    def listen(self, voice):
        if self.timer:
            self.timer.invalidate()
            self.timer = None
        self.voice = voice
        self.amplitude = 0.0
        self.still = A.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()
        if voice and not self.still:
            self.timer = A.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1 / 30, self, "tick:", None, True)
        self.setNeedsDisplay_(True)

    def tick_(self, timer):
        self.amplitude += (self.voice.level - self.amplitude) * 0.35
        self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        bounds = self.bounds()
        if self.voice:
            t = 0 if self.still else time.monotonic()
            pulse = 0.07 * math.sin(2 * t) + 0.13 * self.amplitude
            purple = color(.39 + pulse, .14, .72 + pulse, BACKGROUND_ALPHA)
            blue = color(.04, .27 + pulse, .76 + pulse, BACKGROUND_ALPHA)
            black = color(0, 0, 0, BACKGROUND_ALPHA)
            # Each transition straddles a third boundary symmetrically.
            gradient = A.NSGradient.alloc().initWithColors_atLocations_colorSpace_(
                [purple, purple, blue, blue, black, black],
                [0, .21, 2 / 3 - .21, 1 / 3 + .21, .79, 1],
                A.NSColorSpace.sRGBColorSpace())
            gradient.drawInRect_angle_(bounds, 0)
            color(1, 1, 1, .93).setFill()
            for i in range(-32, 33):
                envelope = math.cos(i * math.pi / 66) ** 2
                wave = abs(math.sin(i * .34 + 3 * t) * math.cos(i * .12 - 2 * t))
                height = 3 + envelope * (10 + 46 * self.amplitude) * wave
                bar = A.NSMakeRect(WIDTH / 2 + 6 * i - 1.5, 105 - height / 2, 3, height)
                A.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(bar, 1.5, 1.5).fill()
        else:
            color(.085, .085, .10, BACKGROUND_ALPHA).setFill()
            A.NSRectFill(bounds)
        color(1, 1, 1, .085).setFill()
        A.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            A.NSMakeRect(16, 16, 508, 54), 16, 16).fill()
        color(1, 1, 1, .16).setStroke()
        A.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            A.NSInsetRect(bounds, .5, .5), 23.5, 23.5).stroke()


class MaxPanel(A.NSPanel):
    def canBecomeKeyWindow(self):
        return True


class MaxMenu(A.NSObject):
    @objc.python_method
    def commandApprovals(self):
        if not hasattr(self, "_commandApprovals"):
            self._commandApprovals = CommandSession()
        return self._commandApprovals

    def applicationDidFinishLaunching_(self, notification):
        self.history = []
        self.voice = self.pending = None
        self.cancelEvent = None
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.item = A.NSStatusBar.systemStatusBar().statusItemWithLength_(A.NSSquareStatusItemLength)
        icon = self.item.button()
        icon.setImage_(symbol("waveform", "Max"))
        icon.setToolTip_("Ask Max")
        icon.setTarget_(self)
        icon.setAction_("toggle:")
        from _max_app_host import register_shortcut
        self.shortcut = register_shortcut(lambda: callAfter(self.toggle_, None))
        if self.shortcut:
            icon.setToolTip_(f"Toggle Max  {SHORTCUT}")
        self.buildPanel()

    def buildPanel(self):
        panel = self.panel = MaxPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            A.NSMakeRect(0, 0, WIDTH, 136), A.NSWindowStyleMaskBorderless,
            A.NSBackingStoreBuffered, False)
        panel.setOpaque_(False)
        panel.setMovable_(True)
        panel.setMovableByWindowBackground_(True)
        self.positions = {}
        panel.setBackgroundColor_(A.NSColor.clearColor())
        panel.setLevel_(A.NSFloatingWindowLevel)
        panel.setHasShadow_(True)
        panel.setHidesOnDeactivate_(False)
        panel.setCollectionBehavior_(A.NSWindowCollectionBehaviorMoveToActiveSpace |
                                     A.NSWindowCollectionBehaviorFullScreenAuxiliary)
        panel.setAppearance_(A.NSAppearance.appearanceNamed_(A.NSAppearanceNameDarkAqua))
        root = self.surface = ListeningSurface.alloc().initWithFrame_(panel.contentView().bounds())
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

        brand = add(A.NSImageView.alloc().init(), 22, 88, 24, 24)
        brand.setImage_(symbol("waveform", "Max"))
        brand.setImageScaling_(A.NSImageScaleProportionallyUpOrDown)
        name = add(A.NSTextField.labelWithString_("Max"), 53, 89, 43, 23)
        name.setFont_(A.NSFont.systemFontOfSize_weight_(18, A.NSFontWeightSemibold))
        self.status = add(A.NSTextField.labelWithString_(""), 102, 90, 225, 18)
        self.status.setTextColor_(color(1, 1, 1, .8))
        if self.shortcut:
            shortcut = A.NSButton.buttonWithTitle_target_action_(SHORTCUT, self, "toggle:")
            shortcut.setBordered_(False)
            shortcut.setFont_(A.NSFont.systemFontOfSize_(13))
            shortcut.setToolTip_("Show or hide Max · Control Option Command M")
            add(shortcut, 332, 85, 68, 30)
        self.clearButton = button("square.and.pencil", "New conversation", "clear:", 410, 85)
        button("power", "Quit Max", "quit:", 450, 85)
        button("xmark", "Hide Max", "toggle:", 490, 85)
        for view in root.subviews():
            view.setAutoresizingMask_(A.NSViewMinYMargin)

        scroll = self.scroll = add(A.NSScrollView.alloc().init(), 20, 86, 500, 214)
        scroll.setHidden_(True)
        scroll.setDrawsBackground_(False)
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        self.output = A.NSTextView.alloc().initWithFrame_(A.NSMakeRect(0, 0, 500, 214))
        self.output.setEditable_(False)
        self.output.setDrawsBackground_(False)
        self.output.setFont_(A.NSFont.systemFontOfSize_(17))
        self.output.setTextColor_(A.NSColor.labelColor())
        self.output.setAutoresizingMask_(A.NSViewWidthSizable)
        self.output.textContainer().setWidthTracksTextView_(True)
        scroll.setDocumentView_(self.output)
        field = self.field = add(A.NSTextField.alloc().init(), 32, 31, 390, 24)
        field.setBezeled_(False)
        field.setDrawsBackground_(False)
        field.setFocusRingType_(A.NSFocusRingTypeNone)
        field.setFont_(A.NSFont.systemFontOfSize_(18))
        field.setPlaceholderAttributedString_(A.NSAttributedString.alloc().initWithString_attributes_(
            "Ask Max anything", {A.NSForegroundColorAttributeName: color(1, 1, 1, .58),
                                 A.NSFontAttributeName: field.font()}))
        field.setTarget_(self)
        field.setAction_("send:")
        field.cell().setScrollable_(True)
        field.cell().setSendsActionOnEndEditing_(False)
        self.mic = button("mic.fill", "Speak to Max", "listen:", 426, 24, 38)
        self.sendButton = button("arrow.up.circle.fill", "Send", "send:", 474, 24, 38)
        self.sendButton.setContentTintColor_(A.NSColor.whiteColor())
        self.sendButton.setImageScaling_(A.NSImageScaleProportionallyUpOrDown)
        self.stopButton = button("stop.circle.fill", "Stop task", "stopTask:", 474, 24, 38)
        self.stopButton.setContentTintColor_(A.NSColor.systemRedColor())
        self.stopButton.setImageScaling_(A.NSImageScaleProportionallyUpOrDown)
        self.stopButton.setHidden_(True)

    def toggle_(self, sender):
        if self.panel.isVisible():
            display = self.panel.screen()
            if display:
                frame = self.panel.frame()
                self.positions[display.deviceDescription()["NSScreenNumber"]] = (
                    frame.origin.x, A.NSMaxY(frame))
            self.panel.orderOut_(None)
            self.stopVoice()
            return
        mouse = A.NSEvent.mouseLocation()
        display = next((screen for screen in A.NSScreen.screens()
                        if A.NSPointInRect(mouse, screen.frame())), A.NSScreen.mainScreen())
        screen = display.visibleFrame()
        default = (round(A.NSMidX(screen) - WIDTH / 2), A.NSMaxY(screen) - 12)
        left, top = self.positions.get(display.deviceDescription()["NSScreenNumber"], default)
        self.positionPanel(screen, left, top, self.panel.frame().size.height)
        A.NSApp.activateIgnoringOtherApps_(True)
        self.panel.makeKeyAndOrderFront_(None)
        self.panel.makeFirstResponder_(self.field)

    @objc.python_method
    def positionPanel(self, screen, left, top, height):
        left = max(A.NSMinX(screen), min(left, A.NSMaxX(screen) - WIDTH))
        top = min(A.NSMaxY(screen), max(top, A.NSMinY(screen) + height))
        self.panel.setFrame_display_(A.NSMakeRect(left, top - height, WIDTH, height), True)

    @objc.python_method
    def layoutPanel(self, listening=False):
        show_text = bool(self.output.string()) and not listening
        height = 218 if listening else 376 if show_text else 136
        frame = self.panel.frame()
        self.scroll.setHidden_(not show_text)
        display = self.panel.screen() or A.NSScreen.mainScreen()
        self.positionPanel(display.visibleFrame(), frame.origin.x, A.NSMaxY(frame), height)
        self.surface.listen(self.voice if listening else None)

    def clear_(self, sender):
        self.commandApprovals().pending = None
        self.history.clear()
        self.output.setString_("")
        self.layoutPanel()
        self.field.setStringValue_("")

    @objc.python_method
    def busy(self, active, status):
        self.status.setStringValue_("" if status == "Ready" else status)
        self.layoutPanel(listening=status == "Listening…")
        working = self.pending is not None
        self.stopButton.setHidden_(not working)
        self.sendButton.setHidden_(working)
        self.sendButton.setEnabled_(not active)
        self.clearButton.setEnabled_(not active)
        self.field.setEnabled_(self.voice is None)
        self.mic.setToolTip_("Cancel recording" if self.voice else
                             "Say stop to cancel this task" if working else "Speak to Max")
        self.mic.setImage_(symbol("stop.fill", "Cancel recording") if self.voice
                           else symbol("mic.fill", "Speak to Max"))
        if not active:
            self.panel.makeFirstResponder_(self.field)

    def listen_(self, sender):
        if self.voice:
            self.stopVoice()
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
            self.busy(bool(self.pending), "Working…" if self.pending else "Ready")

    @objc.python_method
    def voiceEvent(self, voice, kind, value):
        if voice is not self.voice:
            return
        if kind == "status":
            self.busy(True, value)
            return
        self.voice = None
        if self.pending:
            if kind == "text" and is_stop_request(value):
                self.stopTask_(None)
            else:
                self.busy(True, "Working · Say “stop” to cancel")
            return
        if kind == "error":
            self.output.setString_(value)
            self.busy(False, "Voice unavailable")
        else:
            draft = self.field.stringValue().strip()
            if private_login.is_private(value) or private_login.is_private(draft):
                self.field.setStringValue_("")
                self.submitMessage((draft + " " + value).strip(), spoken=True)
                return
            self.field.setStringValue_((draft + " " + value).strip())
            if draft:
                self.busy(False, "Review and send")
            else:
                self.send_(None)

    def send_(self, sender):
        message = self.field.stringValue().strip()
        if not message or self.voice:
            return
        if self.pending:
            if is_stop_request(message):
                self.field.setStringValue_("")
                self.stopTask_(None)
            else:
                self.status.setStringValue_("Stop the current task first")
            return
        self.field.setStringValue_("")
        self.submitMessage(message)

    @objc.python_method
    def submitMessage(self, message, spoken=False):
        self.question = "Private login" if private_login.is_private(message) else message
        self.output.setString_(self.question)
        self.cancelEvent = threading.Event()
        self.pending = asyncio.run_coroutine_threadsafe(
            self.ask(message, spoken, self.cancelEvent, self.history.copy()), self.loop)
        self.busy(True, "Thinking…")

    def stopTask_(self, sender):
        self.commandApprovals().pending = None
        if self.pending is None:
            return
        self.cancelEvent.set()
        self.pending.cancel()
        self.pending = self.cancelEvent = None
        self.stopVoice()
        self.busy(False, "Stopped")

    @objc.python_method
    async def ask(self, message, spoken, cancel, history):
        def emit(kind, value):
            if not cancel.is_set():
                callAfter(self.update, cancel, kind, value, history)

        token = stop_signal.set(cancel)
        approvals = self.commandApprovals()
        approval_token = command_session.set(approvals)
        try:
            if cancel.is_set():
                return
            if private_login.is_private(message):
                approvals.pending = None
                reply = await private_login.remember(message, spoken=spoken)
                emit("done", reply)
                return
            from ai.router.graph import voice_graph
            await stream_reply(voice_graph, message, history, emit)
        except Exception:
            if not cancel.is_set():
                approvals.pending = None
            emit("error", "Request failed. Check your connection and API settings.")
        finally:
            command_session.reset(approval_token)
            stop_signal.reset(token)

    @objc.python_method
    def update(self, cancel, kind, value, history):
        if cancel is not self.cancelEvent:
            return
        if kind == "status":
            if not self.voice:
                self.status.setStringValue_(value)
            return
        self.output.setString_(self.question + "\n\n" + value)
        self.output.scrollRangeToVisible_((self.output.textStorage().length(), 0))
        if kind in ("done", "error"):
            if kind == "done":
                self.history = history
            self.pending = self.cancelEvent = None
            self.stopVoice()
            self.busy(False, "Ready" if kind == "done" else "Request failed")

    def quit_(self, sender):
        self.stopTask_(None)
        self.stopVoice()
        asyncio.run_coroutine_threadsafe(self.shutdown(), self.loop)

    @objc.python_method
    async def shutdown(self):
        try:
            from ai.agents.browser_agent import close_browser_agent
            from ai.agents import login
            await asyncio.gather(close_browser_agent(), login.shutdown(), return_exceptions=True)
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
