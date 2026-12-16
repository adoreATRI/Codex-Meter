"""Codex usage meter. Python 3.10+, local OTLP receiver for Codex Meter."""

import hashlib, json, re, time
from datetime import datetime, timezone, timedelta


ZONE = timezone(timedelta(hours=8))
TYPES = ("total", "input", "cached_input", "output", "reasoning_output")


def day(ts):
    return datetime.fromtimestamp(ts, ZONE).date().isoformat()


def init(db):
    db.executescript(
        """
    create table if not exists readings (k text primary key, val integer);
    create table if not exists daily (d text, model text, kind text, n integer, primary key(d,model,kind));
    create table if not exists status (id integer primary key, ts integer);
    """
    )


def collect(db, raw):
    from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
        ExportMetricsServiceRequest,
    )

    batch = ExportMetricsServiceRequest.FromString(raw)
    found = 0
    now = int(time.time())
    with db:
        for resource in batch.resource_metrics:
            rid = sorted(
                (a.key, a.value.SerializeToString().hex())
                for a in resource.resource.attributes
                if a.key in ("service.name", "service.instance.id", "process.pid")
            )
            for scope in resource.scope_metrics:
                for metric in scope.metrics:
                    if metric.name.split(".")[-2:] != [
                        "turn",
                        "token_usage",
                    ] or not metric.HasField("histogram"):
                        continue
                    mode = metric.histogram.aggregation_temporality
                    if mode not in (1, 2):
                        continue
                    for p in metric.histogram.data_points:
                        if (
                            not p.HasField("sum")
                            or not p.sum.is_integer()
                            or not 0 <= p.sum <= 10**15
                            or not p.count
                        ):
                            continue
                        attrs = {a.key: a.value.string_value for a in p.attributes}
                        kind = attrs.get("token_type")
                        if kind not in TYPES:
                            continue
                        model = attrs.get("model", "")
                        if not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", model):
                            model = "unknown"
                        start = p.start_time_unix_nano
                        ts = p.time_unix_nano // 10**9
                        if (mode == 2 and not start) or not 1577836800 < ts <= now + 300:
                            continue
                        # Keep only a local digest of stream attributes. A cumulative
                        # stream has a stable start time. Delta retries reuse the end time.
                        fields = [
                            rid,
                            scope.scope.name,
                            metric.name,
                            mode,
                            start,
                            sorted(
                                (a.key, a.value.SerializeToString().hex()) for a in p.attributes
                            ),
                        ]
                        if mode == 1:
                            fields.append(p.time_unix_nano)
                        k = hashlib.sha256(json.dumps(fields).encode()).hexdigest()
                        prev = db.execute("select val from readings where k=?", (k,)).fetchone()
                        value = int(p.sum)
                        if prev and (mode == 1 or value <= prev[0]):
                            continue
                        inc = value - (prev[0] if prev else 0)
                        db.execute("insert or replace into readings values(?,?)", (k, value))
                        db.execute(
                            "insert into daily values(?,?,?,?) on conflict(d,model,kind) do update set n=n+excluded.n",
                            (day(ts), model, kind, inc),
                        )
                        found += 1
        if found:
            db.execute("insert or replace into status values(1,?)", (now,))
    return found
