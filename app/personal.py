"""Calibrate a local workload proxy against complete Codex weekly percentage steps."""

import datetime, hashlib, json, os, re, statistics, time
from pathlib import Path

# Relative Standard speed weights (credits / million, not an included-plan exchange rate).
# https://learn.chatgpt.com/docs/pricing#token-rates
RATES = {
    "gpt-6.3-astra": (200, 10, 1000),
    "gpt-6.2-astra": (200, 10, 1000),
    "gpt-6.2-sol": (50, 2.5, 250),
    "gpt-6.2-sol-work": (50, 2.5, 250),
    "gpt-6.1-sol": (50, 2.5, 250),
    "gpt-6.1-terra": (25, 1.25, 125),
    "gpt-6-astra": (250, 25, 1250),
    "gpt-6-sol": (50, 5, 250),
    "gpt-6-luna": (2.5, 0.25, 12.5),
    "gpt-5.6-sol": (125, 12.5, 750),
    "gpt-5.6-terra": (50, 5, 250),
    "gpt-5.6-luna": (5, 0.5, 30),
}
WEEK = 604800


def weight(model, i, c, o):
    a, b, d = RATES[model]
    return ((i - c) * a + c * b + o * d) / 1e6


def calibrate(points):
    # Keep consecutive 1-point rises only. A short reversal in an integer
    # snapshot does not reset an interval. Discard the first/last partial steps.
    last = None
    high = None
    left = None
    mass = 0
    good = True
    samples = []
    for ts, p, cost in points:
        if last is not None and ts - last > 1200:
            good = False
        if cost is None:
            good = False
        else:
            mass += cost
        last = ts
        if high is None:
            high = p
            continue
        if p <= high:
            continue
        if left is not None and p == high + 1 and good and mass > left:
            samples.append(mass - left)
        left, high, good = mass, p, True
    return samples


def setup(db):
    db.execute(
        """create table if not exists activity(
        account text,reset integer,k text,t real,p real,n integer,cost real,
        primary key(account,reset,k))"""
    )
    db.execute(
        """create table if not exists rates(
        account text primary key,reset integer,perpoint real,samples integer)"""
    )
    db.execute(
        """create table if not exists log_usage(
        k text primary key,t integer,d text,model text,i integer,c integer,o integer)"""
    )
    db.execute("create index if not exists log_day on log_usage(d)")
    db.commit()


def point(event, model, prev, reset, usage=None, latest=None):
    p = event["payload"]
    if event.get("type") != "event_msg" or p.get("type") != "token_count":
        return prev, None
    info = p.get("info") or {}
    u = (info.get("total_token_usage") or {}).get("total_tokens")
    if not isinstance(u, int) or u <= 0 or prev == u:
        return prev, None
    ts = datetime.datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")).timestamp()
    if ts > time.time() + 60 or ts < time.time() - 31 * 86400:
        return u, None
    t = info["last_token_usage"]
    i, c, o = t["input_tokens"], t.get("cached_input_tokens", 0), t["output_tokens"]
    if not all(type(x) == int and 0 <= x <= 10**12 for x in (i, c, o)) or c > i or not i + o:
        return u, None
    key = hashlib.sha256(str((event["timestamp"], u, i, c, o)).encode()).hexdigest()[:32]
    if usage is not None:
        from collector import day

        usage.append((key, int(ts), day(ts), model or "unknown", i, c, o))
    rl = p.get("rate_limits") or {}
    if rl.get("limit_id") not in (None, "codex"):
        return u, None
    w = next(
        (
            a
            for a in (rl.get("primary"), rl.get("secondary"))
            if a and a.get("window_minutes") == 10080
        ),
        None,
    )
    if not w or type(w.get("resets_at")) != int:
        return u, None
    pct = w["used_percent"]
    if type(pct) not in (float, int) or not 0 <= pct <= 100:
        return u, None
    end = w["resets_at"]
    if (
        latest is not None
        and end - WEEK - 5 <= ts < end
        and end > time.time()
        and ts > latest.get("timestamp", 0)
    ):
        latest.update(timestamp=ts, used=pct, reset=end)
    if not reset or not reset - WEEK <= ts < reset or abs(end - reset) > 5:
        return u, None
    return u, (key, ts, pct, i + o, weight(model, i, c, o) if model in RATES else None)


class Scanner:
    def __init__(self, home=None, logs=False):
        self.logs = logs
        self.latest = {}
        self.home = Path(home or os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        self.offsets = {}
        self.cycle = None

    def read(self, path, reset, st, usage):
        pos, model, prev = self.offsets.get((st.st_dev, st.st_ino), (0, None, None))
        if st.st_size == pos:
            return [], None
        if pos > st.st_size:
            pos, model, prev = 0, None, None
        rows = []
        with path.open("rb") as f:
            f.seek(pos)
            while True:
                line = f.readline(1024 * 1024)
                if not line:
                    break
                head = line[:170]
                if not line.endswith(b"\n"):
                    if len(line) < 1024 * 1024:
                        break
                    while line and not line.endswith(b"\n"):
                        line = f.readline(1024 * 1024)
                    if not line:
                        break
                pos = f.tell()
                # Filter envelope before parsing. Do not decode chat, tools or instructions.
                if b'"type":"turn_context"' in head[:110]:
                    # Model is a top-level field of the turn payload.
                    match = re.search(rb'(?<!\\)"model":"([a-zA-Z0-9._-]{1,80})"', line)
                    model = match[1].decode() if match else None
                elif b'"type":"token_count"' in head and b'"type":"event_msg"' in head:
                    try:
                        prev, row = point(json.loads(line), model, prev, reset, usage, self.latest)
                        if row:
                            rows.append(row)
                    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
                        continue
        return rows, (pos, model, prev)

    def scan(self, db, w):
        w = w or {"key": "", "reset": 0}
        reset = w["reset"]
        usage = [] if self.logs else None
        cutoff = time.time() - 31 * 86400 if self.logs else reset - WEEK - 60
        if self.cycle != (w["key"], reset):
            self.offsets.clear()
            self.cycle = (w["key"], reset)
        updates = {}
        batch = []
        errors = 0
        for directory in ("sessions", "archived_sessions"):
            for path in (self.home / directory).rglob("rollout-*.jsonl"):
                try:
                    if path.is_symlink():
                        continue
                    st = path.stat()
                    if st.st_mtime < cutoff:
                        continue
                    rows, new = self.read(path, reset, st, usage)
                    if new:
                        updates[st.st_dev, st.st_ino] = new
                    batch.extend((w["key"], reset, *row) for row in rows)
                except FileNotFoundError:
                    continue
                except OSError:
                    errors += 1
        with db:
            if usage:
                db.executemany("insert or ignore into log_usage values(?,?,?,?,?,?,?)", usage)
                db.execute("delete from log_usage where t<?", (cutoff,))
            db.executemany("insert or ignore into activity values(?,?,?,?,?,?,?)", batch)
            db.execute("delete from activity where reset<?", (time.time() - WEEK,))
        self.offsets.update(updates)
        return errors


def estimate(db, w):
    key, reset = w["key"], w["reset"]
    rows = db.execute(
        "select t,p,cost,n from activity where account=? and reset=? order by t,k", (key, reset)
    ).fetchall()
    samples = calibrate((t, p, cost) for t, p, cost, n in rows)
    ref = db.execute("select reset,perpoint,samples from rates where account=?", (key,)).fetchone()
    rate = None
    source = "waiting"
    count = len(samples)
    if count >= 3:
        rate = statistics.median(samples)
        source = "current"
        if not ref or ref != (reset, rate, count):
            with db:
                db.execute(
                    "insert or replace into rates values(?,?,?,?)", (key, reset, rate, count)
                )
    elif ref and 0 < reset - ref[0] <= WEEK * 2 + 60:
        rate = ref[1]
        source = "prior"
        count = ref[2]
    tokens = sum(r[3] for r in rows)
    unknown = sum(r[3] for r in rows if r[2] is None)
    mass = sum(r[2] or 0 for r in rows)
    used = min(100, mass / rate) if rate and tokens > unknown else None
    return dict(
        used=used,
        source=source,
        count=count,
        tokens=tokens,
        unknown=unknown,
        first=int(rows[0][0]) if rows else 0,
        last=int(rows[-1][0]) if rows else 0,
        reset=reset,
        checked=int(time.time()),
        rate=rate,
        weight=round(mass, 2),
    )
