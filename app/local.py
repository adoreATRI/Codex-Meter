"""Cross-platform loopback-only Codex dashboard. No upload worker, cloud keys or AWS requests."""

import argparse, datetime, json, os, sqlite3, shutil, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from contextlib import closing
import official, personal, math
import desktop
from desktop import notify
from collector import collect, init, ZONE

ROOT = Path(__file__).resolve().parent
DEFAULT = {"enabled": True, "warn": 80, "high": 95, "budget": 0, "personal": 33.3}


def validate(x):
    return (
        isinstance(x, dict)
        and set(x) == set(DEFAULT)
        and type(x["enabled"]) is bool
        and all(type(x[k]) is int for k in ("warn", "high", "budget"))
        and type(x["personal"]) in (float, int)
        and 0 <= x["personal"] <= 100
        and math.isclose(round(x["personal"], 1), x["personal"], abs_tol=1e-9)
        and 1 <= x["warn"] < x["high"] < 100
        and 0 <= x["budget"] <= 10**12
    )


def clock():
    return int(time.time())


def today():
    return datetime.datetime.now(ZONE).date()


def monday():
    return (today() - datetime.timedelta(days=today().weekday())).isoformat()


portable = False
scanning = threading.Event()


def get(db, k, default):
    row = db.execute("select v from meter_local where k=?", (k,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, k, x):
    with db:
        db.execute("insert or replace into meter_local values(?,?)", (k, json.dumps(x)))


def prefs(db):
    return {**DEFAULT, **get(db, "prefs", {})}


def current_personal(db, w):
    info = get(db, "personal", {})
    if (
        not w
        or w["reset"] <= clock()
        or info.get("account") != w["key"]
        or info.get("reset") != w["reset"]
    ):
        return None
    return {k: v for k, v in info.items() if k != "account"}


def refresh_personal(db, scanner):
    snap = get(db, "snapshot", {})
    w = snap.get("week")
    if not w or w["reset"] <= clock():
        w = None
    if not w and not scanner.logs:
        return
    problems = scanner.scan(db, w)
    if scanner.logs and not desktop.codex() and scanner.latest:
        last = scanner.latest
        if last["reset"] > clock() and int(last["timestamp"]) >= snap.get("ts", 0):
            reset = last["reset"]
            if w and abs(reset - w["reset"]) <= 5:
                reset = w["reset"]
            fallback = {"key": "local-" + str(reset), "reset": reset, "used": last["used"]}
            if not w or (w["key"], w["reset"]) != (fallback["key"], reset):
                problems = scanner.scan(db, fallback)
            w = fallback
            put(
                db,
                "snapshot",
                {"week": w, "ts": int(last["timestamp"]), "days": {}, "logSource": True},
            )
            put(db, "offline", False)
    if not w:
        return
    info = personal.estimate(db, w)
    info.update(errors=problems, account=w["key"])
    put(db, "personal", info)


def alerts(db):
    cfg = prefs(db)
    if not cfg["enabled"]:
        return
    sources = []
    snap = get(db, "snapshot", {})
    w = snap.get("week")
    if w and w["reset"] > clock() and clock() - snap["ts"] < 900:
        sources.append(
            ("week", f"{w['key']}-{w['reset']}", w["used"], f"账号周额度已用 {w['used']}%")
        )
    est = current_personal(db, w)
    if (
        cfg["personal"]
        and est
        and est["used"] is not None
        and clock() - est["checked"] < 120
        and clock() - snap["ts"] < 900
        and not get(db, "offline", False)
    ):
        limit = cfg["personal"]
        pct = est["used"] * 100 / limit
        ident = f"{w['key']}-{w['reset']}-{limit:.1f}"
        sources.append(
            (
                "personal",
                ident,
                pct,
                f"个人估算已用整周额度的 {est['used']:.1f}%，个人上限 {limit:g}%（已用上限的 {pct:.1f}%）",
            )
        )
    if cfg["budget"]:
        if portable:
            total = db.execute(
                "select coalesce(sum(i+o),0) from log_usage where d between ? and ?",
                (monday(), today().isoformat()),
            ).fetchone()[0]
        else:
            total = db.execute(
                "select coalesce(sum(n),0) from daily where kind='total' and d between ? and ?",
                (monday(), today().isoformat()),
            ).fetchone()[0]
        pct = total * 100 / cfg["budget"]
        sources.append(
            (
                "tokens",
                monday() + "-" + str(cfg["budget"]),
                pct,
                f"本机本周已用 {total:,} Token，占预算的 {pct:.1f}%",
            )
        )
    for name, cycle, pct, text in sources:
        reached = [n for n in (cfg["warn"], cfg["high"], 100) if pct >= n]
        if not reached:
            continue
        prev = get(db, "sent-" + name, {})
        if prev.get("cycle") == cycle and prev["level"] >= max(reached):
            continue
        if clock() - get(db, "failed-" + name, 0) < 300:
            continue
        ok = notify(text + "。" + ("已达到上限。" if pct >= 100 else "请留意剩余用量。"))
        if ok:
            put(db, "sent-" + name, {"cycle": cycle, "level": max(reached)})
        else:
            put(db, "failed-" + name, clock())
        with db:
            db.execute("insert into meter_alerts values(?,?,?)", (clock(), text, int(ok)))


def connect():
    return sqlite3.connect(args.db, timeout=8)


def data(db):
    start = (today() - datetime.timedelta(days=29)).isoformat()
    rows = {}
    if portable:
        for d, m, i, c, o in db.execute(
            "select d,model,sum(i),sum(c),sum(o) from log_usage where d between ? and ? group by d,model order by d",
            (start, today().isoformat()),
        ):
            rows[d, m] = dict(date=d, model=m, input=i, cached_input=c, output=o, total=i + o)
        last = db.execute("select coalesce(max(t),0) from log_usage").fetchone()[0]
    else:
        for d, m, k, v in db.execute(
            "select d,model,kind,n from daily where d between ? and ? order by d",
            (start, today().isoformat()),
        ):
            rows.setdefault((d, m), dict(date=d, model=m))[k] = v
        last = db.execute("select coalesce(max(ts),0) from status").fetchone()[0]
    snap = get(db, "snapshot", {})
    w = snap.get("week")
    return dict(
        today=today().isoformat(),
        monday=monday(),
        rows=list(rows.values()),
        prefs=prefs(db),
        personal=current_personal(db, w),
        synced=snap.get("ts", 0),
        logSource=bool(snap.get("logSource")),
        officialDays=snap.get("days", {}),
        week={"used": w["used"], "reset": w["reset"]} if w and w["reset"] > clock() else None,
        last=last,
        desktop=dict(
            portable=portable,
            system="Windows" if desktop.WIN else "Linux",
            version=desktop.VERSION,
            cli=bool(desktop.codex()),
            scan=scanning.is_set(),
            auto=desktop.auto_status() if portable else None,
            notify=desktop.WIN or bool(shutil.which("notify-send")),
        ),
        offline=get(db, "offline", False),
        busy=busy.is_set(),
        history=db.execute("select * from meter_alerts order by rowid desc limit 8").fetchall(),
    )


wake = threading.Event()
refresh = threading.Event()
busy = threading.Event()


def account():
    with closing(connect()) as db:
        while True:
            refresh.clear()
            if portable and not desktop.codex():
                wake.set()
                refresh.wait(300)
                continue
            busy.set()
            try:
                snap = official.read()
                # Official reset timestamps can vary by a second between replies.
                old = get(db, "snapshot", {}).get("week") or {}
                w = snap.get("week")
                if w and old.get("key") == w["key"] and abs(old["reset"] - w["reset"]) <= 5:
                    w["reset"] = old["reset"]
                put(db, "snapshot", snap)
                put(db, "offline", False)
            except Exception as exc:
                print("Account refresh unavailable:", type(exc).__name__, flush=True)
                put(db, "offline", True)
            finally:
                busy.clear()
            wake.set()
            refresh.wait(300)


def monitor():
    scanner = personal.Scanner(logs=portable)
    with closing(connect()) as db:
        while True:
            wake.clear()
            if not args.offline_test:
                if portable:
                    scanning.set()
                try:
                    refresh_personal(db, scanner)
                except Exception as exc:
                    print("Personal estimate unavailable:", type(exc).__name__, flush=True)
            scanning.clear()
            try:
                alerts(db)
            except Exception as exc:
                print("Reminder failed:", type(exc).__name__, flush=True)
            wake.wait(30)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, status, body=None, mime="application/json"):
        if body is None:
            body = b""
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        for k, v in [
            ("Content-Type", mime),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
            (
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            ),
        ]:
            self.send_header(k, v)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def allowed(self):
        return self.headers.get("Host") == "127.0.0.1:" + str(self.server.server_port)

    def do_GET(self):
        if not self.allowed() or self.server.server_port != args.web:
            return self.reply(403)
        if self.path == "/":
            return self.reply(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/health":
            return self.reply(200, b"codex-meter-local-v2", "text/plain")
        if self.path == "/data":
            with closing(connect()) as db:
                db.execute("begin")
                return self.reply(200, data(db))
        self.reply(404)

    def do_POST(self):
        global last_action
        if not self.allowed():
            return self.reply(403)
        metric = self.server.server_port == args.metrics
        if metric:
            if (
                self.path != "/v1/metrics"
                or self.headers.get("Origin")
                or self.headers.get_content_type() != "application/x-protobuf"
            ):
                return self.reply(403)
        elif (
            self.headers.get("Origin") != "http://127.0.0.1:" + str(args.web)
            or self.headers.get_content_type() != "application/json"
        ):
            return self.reply(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (8000000 if metric else 512):
                return self.reply(413)
            raw = self.rfile.read(size)
            with closing(connect()) as db:
                if metric:
                    db.execute("begin immediate")
                    if collect(db, raw):
                        wake.set()
                    return self.reply(200, b"", "application/x-protobuf")
                payload = json.loads(raw)
                if (
                    self.path == "/prefs"
                    and isinstance(payload, dict)
                    and "personal" not in payload
                ):
                    payload["personal"] = prefs(db)["personal"]
                if self.path == "/prefs" and validate(payload):
                    put(db, "prefs", payload)
                    wake.set()
                elif (
                    self.path == "/autostart"
                    and portable
                    and isinstance(payload, dict)
                    and type(payload.get("enabled")) is bool
                ):
                    with action_lock:
                        desktop.set_auto(payload["enabled"])
                elif self.path == "/stop" and portable:
                    self.reply(200, {"ok": True})
                    self.server.shutdown()
                    return
                elif self.path in ("/refresh", "/test"):
                    with action_lock:
                        now = time.monotonic()
                        if now - last_action.get(self.path, -999) < (
                            20 if self.path == "/refresh" else 5
                        ):
                            return self.reply(429)
                        last_action[self.path] = now
                    if self.path == "/refresh":
                        if not busy.is_set():
                            refresh.set()
                    elif not notify("这是一条测试通知。关闭看板后，后台仍会检查用量。"):
                        return self.reply(503)
                else:
                    return self.reply(400)
                self.reply(200, {"ok": True})
        except Exception as exc:
            print("Request failed:", type(exc).__name__, flush=True)
            self.reply(400)


class Server(ThreadingHTTPServer):
    allow_reuse_address = not desktop.WIN

    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(12)
        return conn, addr


last_action = {}
action_lock = threading.Lock()


def run():
    global args, portable
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("--db", type=Path, default=ROOT / "state" / "meter.sqlite3")
    p.add_argument("--metrics", type=int, default=14318)
    p.add_argument("--web", type=int, default=18765)
    p.add_argument("--portable", action="store_true")
    p.add_argument("--offline-test", action="store_true")
    args = p.parse_args()
    portable = args.portable
    args.db.parent.mkdir(exist_ok=True, parents=True)
    with closing(connect()) as db:
        init(db)
        personal.setup(db)
        db.executescript(
            "create table if not exists meter_local(k text primary key,v text); create table if not exists meter_alerts(ts integer,msg text,ok integer);"
        )
    from contextlib import ExitStack

    with ExitStack() as resources:
        web = resources.enter_context(Server(("127.0.0.1", args.web), Handler))
        jobs = [monitor]
        if not portable:
            receiver = resources.enter_context(Server(("127.0.0.1", args.metrics), Handler))
            jobs.append(receiver.serve_forever)
        for job in jobs + ([] if args.offline_test else [account]):
            threading.Thread(target=job, daemon=True).start()
        web.serve_forever()


if __name__ == "__main__":
    run()
