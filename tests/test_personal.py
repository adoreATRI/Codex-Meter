"""Offline regression tests. Only synthetic activity, in-memory SQL and a fake notifier."""

import datetime, json, sqlite3, tempfile, time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import local as l, personal as p


def test():
    db = sqlite3.connect(":memory:")
    l.init(db)
    p.setup(db)
    db.executescript(
        "create table meter_local(k text primary key,v text); create table meter_alerts(ts integer,msg text,ok integer);"
    )
    now = int(time.time())
    w = {"key": "test", "reset": now + 86400, "used": 7}
    snap = {"ts": now, "week": w}
    l.put(db, "snapshot", snap)
    assert l.prefs(db)["personal"] == 33.3
    for v in (-1, True, 100.1, 33.33, None, "80"):
        assert not l.validate(dict(l.DEFAULT, personal=v))
    assert p.weight("gpt-6.2-sol", 1000000, 1000000, 0) == 2.5
    assert p.calibrate([(0, 0, 1), (10, 1, 1), (2000, 2, 30), (2010, 3, 4), (2030, 5, 7)]) == [4]
    with tempfile.TemporaryDirectory() as folder:
        direct = Path(folder, "sessions")
        direct.mkdir()
        f = direct / "rollout-demo.jsonl"

        def line(n):
            event = {
                "timestamp": datetime.datetime.fromtimestamp(
                    now - 100 + n, datetime.timezone.utc
                ).isoformat(),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {
                            "input_tokens": 100,
                            "cached_input_tokens": 0,
                            "output_tokens": 0,
                        },
                        "total_token_usage": {"total_tokens": 100 * (n + 1)},
                    },
                    "rate_limits": {
                        "primary": {
                            "window_minutes": 10080,
                            "used_percent": n,
                            "resets_at": w["reset"] + 1,
                        }
                    },
                },
            }
            return json.dumps(event, separators=(",", ":")) + "\n"

        f.write_text(
            '{"type":"turn_context","payload":{"model":"gpt-6.2-sol"}}\n'
            + line(0)
            + line(1) * 2
            + line(2)
            + line(3)
        )
        scanner = p.Scanner(folder)
        l.refresh_personal(db, scanner)
        assert l.data(db)["personal"]["used"] is None
        with f.open("a") as stream:
            stream.write(line(4))
        for scan in (scanner, scanner, p.Scanner(folder)):
            l.refresh_personal(db, scan)
            info = l.data(db)["personal"]
            assert info["tokens"] == 500 and info["count"] == 3 and abs(info["used"] - 5) < 0.001
        assert p.estimate(db, dict(w, key="another"))["tokens"] == 0
        nextweek = dict(w, reset=w["reset"] + 604800)
        assert p.estimate(db, nextweek)["source"] == "prior"
        assert l.current_personal(db, nextweek) is None
    calls = []
    old = l.notify
    l.notify = lambda s: calls.append(s) or True
    try:
        l.put(db, "prefs", dict(l.DEFAULT, personal=25))

        def check(used, n):
            l.put(db, "personal", dict(info, account="test", used=used))
            l.alerts(db)
            assert len(calls) == n

        check(19.99, 0)
        check(20, 1)
        check(23.75, 2)
        check(23.85, 2)
        l.put(db, "offline", True)
        check(25, 2)
        l.put(db, "offline", False)
        check(25, 3)
        check(27, 3)
        assert all("个人" in msg for msg in calls) and "达到上限" in calls[-1]
        l.put(db, "prefs", dict(l.DEFAULT, personal=0))
        check(80, 3)
        l.put(db, "prefs", dict(l.DEFAULT, personal=40, enabled=False))
        check(80, 3)
        l.put(db, "prefs", dict(l.DEFAULT, personal=40))
        l.put(db, "snapshot", dict(snap, ts=now - 920))
        check(80, 3)
    finally:
        l.notify = old
    print(
        "PASS: weighting, idle gaps, reset, dedup, incremental parsing, settings, desktop alert tiers, stale and disabled"
    )


if __name__ == "__main__":
    test()
