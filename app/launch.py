"""Start once per user, then open the dashboard in the default browser."""

import os, sys, subprocess, time, http.client, webbrowser
import desktop


def running():
    c = http.client.HTTPConnection("127.0.0.1", 18765, timeout=1)
    try:
        c.request("GET", "/health")
        r = c.getresponse()
        return r.status == 200 and r.read(50) == b"codex-meter-local-v2"
    except (OSError, http.client.HTTPException):
        return False
    finally:
        c.close()


def error(message):
    if desktop.WIN:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Codex Meter", 16)
    else:
        print(message, file=sys.stderr)
        desktop.notify(message)


def main():
    os.umask(0o077)
    silent = "--silent" in sys.argv
    state = desktop.state()
    state.mkdir(parents=True, exist_ok=True)
    if not running():
        log = state / "service.log"
        if log.exists() and log.stat().st_size > 512000:
            log.replace(state / "service.old.log")
        opts = {"creationflags": desktop.FLAGS} if desktop.WIN else {"start_new_session": True}
        with log.open("ab") as dest:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-Bu",
                    str(desktop.ROOT / "local.py"),
                    "--portable",
                    "--db",
                    str(state / "meter.sqlite3"),
                ],
                cwd=desktop.ROOT,
                stdin=subprocess.DEVNULL,
                stdout=dest,
                stderr=dest,
                **opts
            )
        for i in range(70):
            if running():
                break
            if proc.poll() is not None and i >= 5:
                break
            time.sleep(0.12)
        if not running():
            if not silent:
                error("看板未能启动。请检查 18765 端口是否已被旧版占用，或查看日志。\n" + str(log))
            return 1
    if not silent:
        if desktop.WIN:
            os.startfile(desktop.URL)
        elif not webbrowser.open(desktop.URL):
            print("浏览器打开 " + desktop.URL)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        if "--silent" not in sys.argv:
            error(
                "看板启动或打开失败。请确认已完整解压，并尝试访问 "
                + desktop.URL
                + " ("
                + type(exc).__name__
                + ")"
            )
        sys.exit(1)
