"""Read only official Codex app-server summaries through its local stdio interface."""

import desktop
from pathlib import Path
import datetime, hashlib, json, os, queue, subprocess, threading, time


def parse_limits(result):
    bucket = (
        (result.get("rateLimitsByLimitId") or {}).get("codex") or result.get("rateLimits") or {}
    )
    if bucket.get("limitId") not in (None, "codex"):
        return None
    window = next(
        (
            w
            for w in (bucket.get("primary"), bucket.get("secondary"))
            if w and w.get("windowDurationMins") == 10080
        ),
        None,
    )
    if not window:
        return None
    pct, reset = window.get("usedPercent"), window.get("resetsAt")
    if (
        type(pct) not in (int, float)
        or not 0 <= pct <= 100
        or type(reset) != int
        or reset <= time.time()
    ):
        return None
    return {
        "used": pct,
        "reset": reset,
        "key": hashlib.sha256(str(result.get("accountId") or "").encode()).hexdigest()[:16],
    }


def read():
    cmd = desktop.codex()
    if not cmd:
        raise RuntimeError("cli")
    env = os.environ.copy()
    if env.get("METER_HTTPS_PROXY"):
        env.update(
            HTTPS_PROXY=env["METER_HTTPS_PROXY"],
            https_proxy=env["METER_HTTPS_PROXY"],
            NO_PROXY="localhost,127.0.0.1,::1",
            no_proxy="localhost,127.0.0.1,::1",
        )
    command = [cmd, "app-server", "--listen", "stdio://"]
    if desktop.WIN and cmd.lower().endswith((".cmd", ".bat")):
        # Resolve the installed npm launcher through PATH, without interpolating its path into cmd.
        env["PATH"] = str(Path(cmd).parent) + os.pathsep + env.get("PATH", "")
        command = [
            os.environ.get("COMSPEC", "cmd.exe"),
            "/d",
            "/c",
            "codex.cmd",
            "app-server",
            "--listen",
            "stdio://",
        ]
    p = subprocess.Popen(
        command,
        creationflags=desktop.FLAGS,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    inbox = queue.Queue()

    def drain():
        for line in p.stdout:
            try:
                o = json.loads(line)
                if o.get("id") in (1, 2, 3) and "method" not in o:
                    inbox.put(o)
            except (ValueError, AttributeError):
                pass
        inbox.put(None)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()

    def send(**kw):
        p.stdin.write(json.dumps(kw).encode() + b"\n")
        p.stdin.flush()

    deadline = time.monotonic() + 25
    replies = {}
    try:
        send(
            id=1,
            method="initialize",
            params={
                "clientInfo": {
                    "name": "codex_local_meter",
                    "title": "Codex Local Meter",
                    "version": "1.0.0",
                },
                "capabilities": {"experimentalApi": True},
            },
        )
        while len(replies) < 2:
            try:
                o = inbox.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                break
            if o is None:
                break
            if o["id"] == 1:
                if "error" in o:
                    break
                send(method="initialized")
                send(id=2, method="account/rateLimits/read")
                send(id=3, method="account/usage/read")
            else:
                replies[o["id"]] = o.get("result") or {}
    finally:
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            p.terminate()
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        reader.join(1)
        p.stdout.close()
    if 2 not in replies or not replies[2]:
        raise RuntimeError("offline")
    window = parse_limits(replies[2])
    days = {}
    for row in replies.get(3, {}).get("dailyUsageBuckets") or []:
        try:
            d = datetime.date.fromisoformat(row["startDate"]).isoformat()
            if type(row["tokens"]) == int and row["tokens"] >= 0:
                days[d] = row["tokens"]
        except (ValueError, KeyError, TypeError):
            continue
    return {"week": window, "days": days, "ts": int(time.time())}
