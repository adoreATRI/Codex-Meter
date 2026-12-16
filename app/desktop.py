"""Small desktop adapters. All state belongs to the current OS user."""

import os, sys, shutil, subprocess, time, threading
from pathlib import Path

WIN = os.name == "nt"
ROOT = Path(__file__).resolve().parent
VERSION = "2.0.0"
URL = "http://127.0.0.1:18765/"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def state():
    if WIN:
        return Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local") / "CodexMeter"
    return Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "codex-meter"


def codex():
    # Prefer the CLI selected by the user's PATH. The GUI's PATH may omit npm.
    found = shutil.which("codex")
    if found:
        return found
    home = Path.home()
    candidates = [
        home / ".local/bin/codex",
        home / ".codex/bin/codex",
        home / ".codex/packages/standalone/current/bin/codex",
    ]
    if WIN:
        candidates = [
            home / ".local/bin/codex.exe",
            home / ".codex/bin/codex.exe",
            home / ".codex/packages/standalone/current/bin/codex.exe",
            Path(os.getenv("APPDATA") or home / "AppData/Roaming") / "npm/codex.cmd",
            Path(os.getenv("LOCALAPPDATA") or home / "AppData/Local")
            / "Microsoft/WindowsApps/codex.exe",
        ]
    for p in candidates:
        if p.is_file() and (WIN or os.access(p, os.X_OK)):
            return str(p)
    return None


def notify(body):
    if WIN:
        try:
            return windows_notify(body)
        except Exception:
            return False
    try:
        return (
            subprocess.run(
                [
                    "notify-send",
                    "-a",
                    "Codex Meter",
                    "-i",
                    "dialog-information",
                    "Codex 用量提醒",
                    body,
                ],
                timeout=5,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def windows_notify(text):
    import ctypes as c
    from ctypes import wintypes as w

    class Icon(c.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("window", w.HWND),
            ("id", w.UINT),
            ("flags", w.UINT),
            ("callback", w.UINT),
            ("icon", w.HICON),
            ("tip", w.WCHAR * 128),
            ("state", w.DWORD),
            ("mask", w.DWORD),
            ("info", w.WCHAR * 256),
            ("timeout", w.UINT),
            ("title", w.WCHAR * 64),
            ("kind", w.DWORD),
            ("guid", c.c_byte * 16),
            ("balloonIcon", w.HICON),
        ]

    result = []
    ready = threading.Event()

    def display():
        try:
            user = c.WinDLL("user32")
            user.CreateWindowExW.restype = w.HWND
            user.CreateWindowExW.argtypes = [
                w.DWORD,
                w.LPCWSTR,
                w.LPCWSTR,
                w.DWORD,
                c.c_int,
                c.c_int,
                c.c_int,
                c.c_int,
                w.HWND,
                w.HMENU,
                w.HINSTANCE,
                c.c_void_p,
            ]
            user.DestroyWindow.argtypes = [w.HWND]
            user.LoadIconW.restype = w.HICON
            user.LoadIconW.argtypes = [w.HINSTANCE, c.c_void_p]
            shell = c.WinDLL("shell32").Shell_NotifyIconW
            shell.argtypes = [w.DWORD, c.POINTER(Icon)]
            window = user.CreateWindowExW(
                0, "STATIC", "Codex Meter", 0, 0, 0, 0, 0, None, None, None, None
            )
            if not window:
                return
            item = Icon()
            item.size = c.sizeof(item)
            item.window = window
            item.id = 1
            item.flags = 6
            item.icon = user.LoadIconW(None, 32516)
            item.tip = "Codex Meter"
            try:
                if not shell(0, c.byref(item)):
                    return
                item.flags = 16
                item.info = text[:245]
                item.title = "Codex 用量提醒"
                item.kind = 1
                item.timeout = 12000
                result.append(bool(shell(1, c.byref(item))))
                ready.set()
                time.sleep(18)
            finally:
                shell(2, c.byref(item))
                user.DestroyWindow(window)
        finally:
            ready.set()

    threading.Thread(target=display, daemon=True).start()
    ready.wait(5)
    return bool(result and result[0])


def startup_path():
    if WIN:
        import ctypes

        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 7, None, 0, buf) != 0:
            raise OSError("Startup folder unavailable")
        return Path(buf.value) / "Codex Meter.cmd"
    return (
        Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
        / "autostart/codex-meter.desktop"
    )


def auto_status():
    try:
        p = startup_path()
        return p.is_file() and "CodexMeter-Login" in p.read_text(encoding="utf8")
    except (OSError, UnicodeError):
        return False


def set_auto(enabled):
    p = startup_path()
    if p.is_symlink() or (p.exists() and not auto_status()):
        raise OSError("unmanaged file")
    if not enabled:
        if p.exists():
            p.unlink()
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    if WIN:
        exe = Path(sys.executable).with_name("pythonw.exe")
        if not exe.exists():
            exe = Path(sys.executable)

        def escaped(s):
            return str(s).replace("%", "%%")

        content = (
            '@echo off\nrem CodexMeter-Login\nchcp 65001 >nul\n"'
            + escaped(exe)
            + '" -B "'
            + escaped(ROOT / "launch.py")
            + '" --silent <nul >nul 2>&1\n'
        )
    else:

        def quote(s):
            return (
                '"'
                + "".join(
                    {"%": "%%", '"': r'\\"', "\\": r"\\\\", "$": r"\\$", "`": r"\\`"}.get(c, c)
                    for c in str(s)
                )
                + '"'
            )

        content = (
            "[Desktop Entry]\nType=Application\nName=Codex Meter\nComment=CodexMeter-Login\nTerminal=false\nExec="
            + quote(sys.executable)
            + " -B "
            + quote(ROOT / "launch.py")
            + " --silent\n"
        )
    temp = p.with_suffix(".tmp")
    with temp.open("x", encoding="utf8", newline="\r\n" if WIN else "\n") as f:
        f.write(content)
    os.replace(temp, p)
