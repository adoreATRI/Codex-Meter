"""Test the packaged dashboard with synthetic fixtures and isolated state."""

import datetime
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def run():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        logs = base / "sessions"
        logs.mkdir()
        now = int(time.time())
        events = [{"type": "turn_context", "payload": {"model": "gpt-6.2-sol"}}]
        for i in range(5):
            events.append(
                {
                    "timestamp": datetime.datetime.fromtimestamp(
                        now - 60 + i, datetime.timezone.utc
                    ).isoformat(),
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "last_token_usage": {
                                "input_tokens": 100,
                                "cached_input_tokens": 20,
                                "output_tokens": 10,
                            },
                            "total_token_usage": {"total_tokens": 110 * (i + 1)},
                        },
                        "rate_limits": {
                            "primary": {
                                "window_minutes": 10080,
                                "used_percent": i,
                                "resets_at": now + 86400,
                            }
                        },
                    },
                }
            )
        (logs / "rollout-example.jsonl").write_text(
            "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in events + [events[-1]])
        )
        env = dict(
            os.environ,
            CODEX_HOME=tmp,
            HOME=tmp,
            USERPROFILE=tmp,
            PATH=tmp,
            LOCALAPPDATA=tmp,
            APPDATA=tmp,
            XDG_CONFIG_HOME=tmp,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(ROOT / "app/local.py"),
                "--web",
                str(port),
                "--portable",
                "--db",
                str(base / "test.db"),
            ],
            env=env,
            cwd=tmp,
        )

        def request(path, body=None, origin=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                if body is None:
                    conn.request("GET", path)
                else:
                    conn.request(
                        "POST",
                        path,
                        json.dumps(body),
                        {
                            "Content-Type": "application/json",
                            "Origin": origin or f"http://127.0.0.1:{port}",
                        },
                    )
                resp = conn.getresponse()
                return resp.status, resp.read()
            finally:
                conn.close()

        try:
            for _ in range(100):
                try:
                    status, data = request("/data")
                    if status == 200 and json.loads(data).get("personal"):
                        break
                except OSError:
                    pass
                time.sleep(0.1)
            else:
                raise AssertionError("local service failed to load fixtures")
            d = json.loads(data)
            assert d["logSource"] and d["week"]["used"] == 4
            assert d["rows"][0]["total"] == 550 and d["personal"]["count"] == 3
            assert request("/")[0] == 200
            assert request("/prefs", {}, "https://example.com")[0] == 403
            assert request("/prefs", dict(d["prefs"], personal=26.5))[0] == 200
            assert json.loads(request("/data")[1])["prefs"]["personal"] == 26.5
            assert request("/stop", {})[0] == 200
            assert proc.wait(timeout=10) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    print("PASS: isolated startup, dedup, quota, settings and shutdown")


if __name__ == "__main__":
    run()
