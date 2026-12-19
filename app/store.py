"""SQLite with transactional events and image evidence, private to this process."""
from __future__ import annotations
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from .gate import now_local
from .rules import TITLE

REVIEWS = ("需关注", "误报", "无法判断")

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches(
  id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, created TEXT NOT NULL,
  source_kind TEXT NOT NULL, count INTEGER NOT NULL, duration_ms REAL NOT NULL,
  forced INTEGER NOT NULL, gate_json TEXT NOT NULL, models_json TEXT NOT NULL,
  summary TEXT NOT NULL, site_id TEXT NOT NULL, site_name TEXT NOT NULL,
  sequence_id TEXT NOT NULL, event_count INTEGER NOT NULL, unknown_count INTEGER NOT NULL,
  cleared TEXT
);
CREATE TABLE IF NOT EXISTS parameters(
  batch_id TEXT PRIMARY KEY REFERENCES batches(id), values_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS frames(
  batch_id TEXT NOT NULL REFERENCES batches(id), idx INTEGER NOT NULL, frame_id INTEGER NOT NULL,
  sequence_id TEXT NOT NULL, site_id TEXT NOT NULL, site_name TEXT NOT NULL,
  captured_at TEXT, time_source TEXT NOT NULL, allowed INTEGER NOT NULL, blocked TEXT NOT NULL,
  meta_json TEXT NOT NULL, raw_json TEXT NOT NULL, result_json TEXT NOT NULL,
  PRIMARY KEY(batch_id, idx)
);
CREATE TABLE IF NOT EXISTS images(
  batch_id TEXT NOT NULL, idx INTEGER NOT NULL, png BLOB NOT NULL,
  PRIMARY KEY(batch_id,idx), FOREIGN KEY(batch_id,idx) REFERENCES frames(batch_id,idx)
);
CREATE TABLE IF NOT EXISTS events(
  id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, idx INTEGER NOT NULL,
  kind TEXT CHECK(kind IN ('cover','parcel')) NOT NULL, captured_at TEXT,
  site_id TEXT NOT NULL, site_name TEXT NOT NULL, held_s REAL, reason TEXT NOT NULL,
  person INTEGER NOT NULL, created TEXT NOT NULL,
  FOREIGN KEY(batch_id,idx) REFERENCES frames(batch_id,idx),
  UNIQUE(batch_id,idx,person,kind)
);
CREATE TABLE IF NOT EXISTS evidence(
  event_id TEXT REFERENCES events(id), batch_id TEXT NOT NULL, idx INTEGER NOT NULL,
  PRIMARY KEY(event_id,idx), FOREIGN KEY(batch_id,idx) REFERENCES frames(batch_id,idx)
);
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id), created TEXT NOT NULL,
  status TEXT CHECK(status IN ('需关注','误报','无法判断')) NOT NULL, note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gate_log(
  id INTEGER PRIMARY KEY, action TEXT NOT NULL, revision TEXT NOT NULL, at TEXT NOT NULL,
  start TEXT NOT NULL, end TEXT NOT NULL, expires_at TEXT, operator TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_time ON batches(created DESC);
CREATE INDEX IF NOT EXISTS by_batch ON events(batch_id);
CREATE INDEX IF NOT EXISTS by_event ON reviews(event_id,id DESC);
"""


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def stamp():
    return now_local().isoformat(timespec="milliseconds")


def short_id(prefix):
    return prefix + uuid.uuid4().hex[:16].upper()


class NotFound(LookupError):
    pass


class Store:
    def __init__(self, path):
        self.root = Path(path).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / "desk08.sqlite3"
        with self.connection() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def connection(self, write=False):
        c = sqlite3.connect(self.db, timeout=8)
        try:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA secure_delete=ON")
            c.execute("PRAGMA temp_store=MEMORY")
            if write:
                c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def log_gate(self, action, revision, at, start, end, expires):
        with self.connection(True) as c:
            c.execute("INSERT INTO gate_log(action,revision,at,start,end,expires_at,operator) VALUES(?,?,?,?,?,?,?)",
                      (action, revision, at, start, end, expires, "本机值班席"))

    def template(self):
        with self.connection() as c:
            row = c.execute("SELECT start,end FROM gate_log WHERE action='手动开启' ORDER BY id DESC LIMIT 1").fetchone()
            return tuple(row) if row else None

    def gate_log(self):
        with self.connection() as c:
            return [dict(r) for r in c.execute("SELECT action,at,start,end,operator,expires_at FROM gate_log ORDER BY id DESC LIMIT 20")]

    def lookup(self, request_id):
        with self.connection() as c:
            row = c.execute("SELECT id FROM batches WHERE request_id=?", (request_id,)).fetchone()
            return row[0] if row else None

    def commit_run(self, request_id, frames, results, events, cfg, models, gate, source_kind, duration_ms, forced):
        bid = short_id("B08-")
        at = stamp()
        first = frames[0]
        label = "、".join(dict.fromkeys(TITLE[e["kind"]] for e in events))
        if not label:
            if not any(f["allowed"] for f in frames):
                label = "时段 / 开关已抑制"
            elif all(r["unknown"] for r in results):
                label = "无法判断"
            elif any(any(obj["direct"] for obj in r["covers"]) for r in results):
                label = "停留证据不足"
            else:
                label = "未提示"
        with self.connection(True) as c:
            existing = c.execute("SELECT id FROM batches WHERE request_id=?", (request_id,)).fetchone()
            if existing:
                return existing[0]
            c.execute("""INSERT INTO batches VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)""",
                      (bid, request_id, at, source_kind, len(frames), duration_ms, int(forced),
                       dump(gate), dump(models), label, first["site_id"], first["site_name"], first["sequence_id"],
                       len(events), sum(int(r["unknown"]) for r in results)))
            c.execute("INSERT INTO parameters VALUES(?,?)", (bid, dump(cfg)))
            for idx, (f, result) in enumerate(zip(frames, results)):
                meta = {k: v for k, v in f.items() if k not in ("raw", "file", "upload", "idx", "result", "image")}
                c.execute("INSERT INTO frames VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (bid, idx, f["frame_id"], f["sequence_id"], f["site_id"], f["site_name"], f["captured_at"],
                           f["time_source"], int(f["allowed"]), f["blocked"], dump(meta), dump(f["raw"]), dump(result)))
                c.execute("INSERT INTO images VALUES(?,?,?)", (bid, idx, f["file"].read_bytes()))
            for ev in events:
                identity = short_id("E08-")
                f = frames[ev["at"]]
                c.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (identity, bid, ev["at"], ev["kind"], f["captured_at"], f["site_id"], f["site_name"],
                           ev.get("held_s"), ev["reason"], ev["person"], at))
                c.executemany("INSERT INTO evidence VALUES(?,?,?)", [(identity, bid, i) for i in ev["evidence"]])
        return bid

    def _get_events(self, c, bid):
        rows = []
        for event in c.execute("SELECT * FROM events WHERE batch_id=? ORDER BY idx,rowid", (bid,)):
            item = dict(event)
            item["title"] = TITLE[item["kind"]]
            item["evidence"] = [row[0] for row in c.execute("SELECT idx FROM evidence WHERE event_id=? ORDER BY idx", (item["id"],))]
            item["reviews"] = [dict(r) for r in c.execute("SELECT id,created,status,note FROM reviews WHERE event_id=? ORDER BY id DESC", (item["id"],))]
            item["status"] = item["reviews"][0]["status"] if item["reviews"] else "待复核"
            rows.append(item)
        return rows

    def detail(self, bid):
        with self.connection() as c:
            row = c.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
            if not row:
                raise NotFound("找不到本机分析记录")
            result = dict(row)
            result["gate"] = json.loads(result.pop("gate_json"))
            result["models"] = json.loads(result.pop("models_json"))
            result["parameters"] = json.loads(c.execute("SELECT values_json FROM parameters WHERE batch_id=?", (bid,)).fetchone()[0])
            result["events"] = self._get_events(c, bid)
            result["frames"] = []
            for row in c.execute("SELECT idx,meta_json,raw_json,result_json FROM frames WHERE batch_id=? ORDER BY idx", (bid,)):
                frame = json.loads(row["meta_json"])
                frame.update(idx=row["idx"], raw=json.loads(row["raw_json"]), result=json.loads(row["result_json"]),
                             image=None if result["cleared"] else f"/api/runs/{bid}/image/{row['idx']}")
                result["frames"].append(frame)
            return result

    def history(self, status="", query="", kind="", limit=80):
        filters, values = [], []
        if kind or status:
            parts = ["e.batch_id=b.id"]
            if kind:
                parts.append("e.kind=?")
                values.append(kind)
            if status:
                parts.append("COALESCE((SELECT status FROM reviews r WHERE r.event_id=e.id ORDER BY r.id DESC LIMIT 1),'待复核')=?")
                values.append(status)
            filters.append("EXISTS(SELECT 1 FROM events e WHERE " + " AND ".join(parts) + ")")
        if query:
            filters.append("""(instr(lower(b.id || ' ' || b.site_name || ' ' || b.created || ' ' || b.site_id || ' ' || b.sequence_id),lower(?))>0
                             OR EXISTS(SELECT 1 FROM events e WHERE e.batch_id=b.id AND instr(lower(e.id),lower(?))>0)
                             OR EXISTS(SELECT 1 FROM frames f WHERE f.batch_id=b.id AND instr(lower(f.site_name || ' ' || f.site_id || ' ' || f.sequence_id), lower(?))>0))""")
            values.extend([query, query, query])
        condition = " WHERE " + " AND ".join(filters) if filters else ""
        sql = """SELECT b.id,created,source_kind,count,duration_ms,forced,summary,site_id,site_name,sequence_id,
            event_count,unknown_count,cleared,(SELECT count(*) FROM events e WHERE e.batch_id=b.id AND
            NOT EXISTS(SELECT 1 FROM reviews r WHERE r.event_id=e.id)) AS pending FROM batches b""" + condition
        with self.connection() as c:
            return [dict(r) for r in c.execute(sql + " ORDER BY b.rowid DESC LIMIT ?", [*values, limit])]

    def pending(self):
        with self.connection() as c:
            rows = c.execute("""SELECT id,batch_id,idx,site_name,created,kind FROM events e WHERE NOT EXISTS
                              (SELECT 1 FROM reviews r WHERE r.event_id=e.id) ORDER BY rowid DESC LIMIT 20""")
            return [dict(r, title=TITLE[r["kind"]]) for r in rows]

    def image(self, bid, idx):
        with self.connection() as c:
            row = c.execute("SELECT png FROM images WHERE batch_id=? AND idx=?", (bid, idx)).fetchone()
            if row is None:
                raise NotFound("本机图像不存在或已清理")
            return row[0]

    def clear_images(self, bid):
        with self.connection(True) as c:
            if not c.execute("SELECT 1 FROM batches WHERE id=?", (bid,)).fetchone():
                raise NotFound("记录不存在")
            n = c.execute("DELETE FROM images WHERE batch_id=?", (bid,)).rowcount
            c.execute("UPDATE batches SET cleared=COALESCE(cleared,?) WHERE id=?", (stamp(), bid))
            return n

    def review(self, event_id, status, note):
        if status not in REVIEWS or len(note) > 300:
            raise ValueError("请选择有效复核结论，备注不超过 300 字")
        note = note.strip()
        with self.connection(True) as c:
            row = c.execute("SELECT batch_id FROM events WHERE id=?", (event_id,)).fetchone()
            if row is None:
                raise NotFound("找不到该提示事件")
            existing = c.execute("SELECT status,note FROM reviews WHERE event_id=? ORDER BY id DESC LIMIT 1", (event_id,)).fetchone()
            if existing is None or tuple(existing) != (status, note):
                c.execute("INSERT INTO reviews(event_id,created,status,note) VALUES(?,?,?,?)", (event_id, stamp(), status, note))
            return row[0]
