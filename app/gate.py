"""One manually armed shift, Beijing time. No schedule is armed on process start."""
from __future__ import annotations
import datetime as dt
import math
import re
import threading
import uuid

LOCAL = dt.timezone(dt.timedelta(hours=8), "UTC+08:00")


def now_local():
    return dt.datetime.now(LOCAL)


def parse_time(value):
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?", value):
        raise ValueError("请输入有效时间，例如 09:00:00")
    return dt.time.fromisoformat(value)


def shift(now, start, end):
    a, b = parse_time(start), parse_time(end)
    if a == b:
        raise ValueError("起止时间不能相同。跨午夜时，结束时刻可早于开始时刻。")
    begin = dt.datetime.combine(now.date(), a, LOCAL)
    until = dt.datetime.combine(now.date(), b, LOCAL)
    day = dt.timedelta(days=1)
    if b < a:
        if now < until:
            begin -= day
        else:
            until += day
    elif now >= until:
        begin += day
        until += day
    return begin, until


class Gate:
    def __init__(self, log, clock=now_local, template=None):
        self.clock = clock
        self.log = log
        self.lock = threading.RLock()
        self.enabled = False
        self.revision = uuid.uuid4().hex
        self.start, self.end = template or ("09:00:00", "18:00:00")
        self.begin = self.until = self.armed = None
        self.note = "默认关闭"
        self.audit_error = ""
        self._record("启动关闭")

    def _record(self, action):
        try:
            self.log(action, self.revision, self.clock().isoformat(timespec="seconds"),
                     self.start, self.end, self.until.isoformat() if self.until else None)
            self.audit_error = ""
        except Exception:
            # Safety-critical default: failed audit cannot enable an unlogged session.
            self.enabled = False
            self.begin = self.until = self.armed = None
            self.note = "操作未保存，保持关闭"
            self.audit_error = "值班操作未保存，请检查磁盘和数据库权限"
            self.revision = uuid.uuid4().hex

    def set(self, enabled, start=None, end=None):
        with self.lock:
            now = self.clock()
            if enabled:
                begin, until = shift(now, start or "", end or "")
                self.start, self.end = parse_time(start).isoformat(), parse_time(end).isoformat()
                self.begin, self.until, self.armed = begin, until, now
                self.enabled = True
                self.note = ""
            else:
                self.enabled = False
                self.begin = self.until = self.armed = None
                self.note = "手动关闭"
            self.revision = uuid.uuid4().hex
            self._record("手动开启" if enabled else "手动关闭")
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            now = self.clock()
            if self.enabled and (now >= self.until or now < self.armed):
                self.enabled = False
                self.note = "到期已关闭" if now >= self.until else "时钟回拨，已关闭"
                self.revision = uuid.uuid4().hex
                self._record(self.note)
                self.begin = self.until = self.armed = None
            active = bool(self.enabled and self.begin <= now < self.until)
            boundary = self.until if active else self.begin
            return {"enabled": self.enabled, "active": active, "start": self.start, "end": self.end,
                    "now": now.isoformat(timespec="milliseconds"), "timezone": "北京时间 UTC+08:00",
                    "begin_at": self.begin.isoformat() if self.begin else None,
                    "expires_at": self.until.isoformat() if self.until else None,
                    "armed_at": self.armed.isoformat() if self.armed else None,
                    "remaining": max(0, math.ceil((boundary - now).total_seconds())) if boundary else 0,
                    "status": "时段内生效" if active else "已启用，时段外" if self.enabled else self.note,
                    "revision": self.revision, "audit_error": self.audit_error}

    def decision(self, opened, meta, virtual_offset):
        """Require the *same* live shift at admission and completion.

        Imported, real capture time must belong to the currently armed shift.
        Synthetic frames are a clearly marked replay from request start. Their
        offsets never advance the service clock and can never extend a shift.
        """
        current = self.snapshot()
        if not opened["active"]:
            return False, opened["status"]
        if not current["active"] or current["revision"] != opened["revision"]:
            return False, current["status"] if not current["active"] else "值班设置已变更"
        if meta.get("captured_at"):
            expires = dt.datetime.fromisoformat(opened["expires_at"])
            if meta["time_source"] == "simulated":
                simulated = dt.datetime.fromisoformat(opened["now"]) + dt.timedelta(seconds=virtual_offset)
                if simulated >= expires:
                    return False, "模拟回放超出本次时段"
            else:
                stamp = dt.datetime.fromisoformat(meta["captured_at"])
                if not max(dt.datetime.fromisoformat(opened["begin_at"]), dt.datetime.fromisoformat(opened["armed_at"])) <= stamp < expires:
                    return False, "采集时刻不在本次手动启用期间"
                if stamp > self.clock():
                    return False, "采集时间晚于当前时刻"
        return True, ""
