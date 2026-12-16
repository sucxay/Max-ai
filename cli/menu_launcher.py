"""Build and open the local macOS app that owns microphone permission."""

import hashlib
from pathlib import Path
import plistlib
import subprocess
import sys
import sysconfig


def build_app() -> Path:
    project = Path(__file__).resolve().parents[1]
    source = Path(__file__).with_name("menu_host.m")
    app = project / "build" / "Max.app"
    contents = app / "Contents"
    executable = contents / "MacOS" / "Max"
    plist = plistlib.dumps({
        "CFBundleExecutable": "Max",
        "CFBundleIdentifier": "local.max.voice-menu",
        "CFBundleName": "Max",
        "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1",
        "LSUIElement": True,
        "MaxProjectDirectory": str(project),
        "MaxPythonExecutable": sys.executable,
        "NSMicrophoneUsageDescription": "Max records audio when you click the microphone to transcribe your request.",
    })
    entitlements = plistlib.dumps({"com.apple.security.device.audio-input": True})
    stamp = app.parent / ".max-host-build"
    build_id = hashlib.sha256(source.read_bytes() + plist + entitlements).hexdigest()
    if executable.is_file() and stamp.is_file() and stamp.read_text() == build_id:
        return app

    executable.parent.mkdir(parents=True, exist_ok=True)
    sdk_include = sysconfig.get_path("include")
    libdir = sysconfig.get_config_var("LIBDIR")
    subprocess.run([
        "/usr/bin/xcrun", "clang", "-fobjc-arc", "-I", sdk_include,
        str(source), "-L", libdir, "-lpython" + sysconfig.get_config_var("VERSION"),
        "-framework", "Carbon", "-framework", "Foundation", "-framework", "AVFoundation", "-o", str(executable),
    ], check=True)
    (contents / "Info.plist").write_bytes(plist)
    entitlements_path = app.parent / "max-entitlements.plist"
    entitlements_path.write_bytes(entitlements)
    # Desktop folders synced by File Provider can attach Finder metadata.
    for attribute in ("com.apple.FinderInfo", "com.apple.ResourceFork"):
        subprocess.run(
            ["/usr/bin/xattr", "-rd", attribute, str(app)],
            capture_output=True,
        )
    subprocess.run([
        "/usr/bin/codesign", "--force", "--sign", "-", "--entitlements",
        str(entitlements_path), str(app),
    ], check=True)
    stamp.write_text(build_id)
    return app


def run() -> None:
    subprocess.run(["/usr/bin/open", "-a", str(build_app())], check=True)
