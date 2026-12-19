"""Combine isolated import, CPU inference, per-shift rules and one DB transaction."""
from __future__ import annotations
from pathlib import Path
import csv
import io
import re
import tempfile
import threading
import time

from PIL import Image
from .gate import Gate
from .inputs import MAX_FILES, MAX_PIXEL_SUM, background, changed, decode, read_index, validate_pixels
from .rules import Thresholds, evaluate
from .store import Store
from .vision import Detector, WEIGHTS, elapsed


class Busy(Exception):
    pass


def csv_export(result):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["批次", "请求号", "序号", "组号", "点位", "点位名称", "采集时间", "时间来源", "本次生效",
                     "状态", "说明", "模型毫秒", "事件编号", "提示类型", "停留秒", "复核状态", "复核备注"])
    for f in result["frames"]:
        for e in [ev for ev in result["events"] if ev["idx"] == f["idx"]] or [{}]:
            review = (e.get("reviews") or [{}])[0]
            row = [result["id"], result["request_id"], f["frame_id"], f["sequence_id"], f["site_id"], f["site_name"],
                   f.get("captured_at", ""), f["time_source"], "是" if f["allowed"] else "否",
                   f["result"]["status"], f["result"]["message"], f["raw"]["total_ms"], e.get("id", ""),
                   e.get("title", ""), e.get("held_s", ""), e.get("status", ""), review.get("note", "")]
            writer.writerow([safe(v) for v in row])
    return stream.getvalue().encode("utf-8-sig")


class Desk:
    def __init__(self, directory, weights=WEIGHTS, clock=None):
        self.store = Store(directory)
        self.staging = self.store.root / "temporary"
        self.staging.mkdir(exist_ok=True)
        self.gate = Gate(self.store.log_gate, template=self.store.template(), **({"clock": clock} if clock else {}))
        self.net = Detector(weights)
        self.work = threading.Lock()
        self.progress = None
        self.preloading = False
        self.simulation = clock is not None

    def warmup(self):
        self.preloading = True
        try:
            self.net.load()
        finally:
            self.preloading = False

    def state(self):
        return {"gate": self.gate.snapshot(), "vision": self.net.info(), "preloading": self.preloading,
                "simulation": self.simulation, "progress": self.progress}

    def execute(self, request_id, paths, read, index, source_kind, dwell, forced=False, site_id="S08",
                site_name="本机测试点", repeat=None, admitted=None):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{8,72}", request_id):
            raise ValueError("无效请求编号，请重新分析")
        existing = self.store.lookup(request_id)
        if existing:
            return self.store.detail(existing)
        if not self.work.acquire(blocking=False):
            raise Busy("本机正在分析另一批图片，请等待完成")
        started = time.perf_counter()
        opened = admitted or self.gate.snapshot()
        try:
            cfg = Thresholds(dwell=dwell)
            if repeat:
                prior = self.store.detail(repeat)
                if prior["cleared"]:
                    raise ValueError("该批图片已清理，请重新导入")
                source_kind = prior["source_kind"]
                records = [{k: x[k] for k in ("sequence_id", "frame_id", "relative_path", "captured_at",
                                              "site_id", "site_name", "time_source", "offset")} | {"upload": i}
                           for i, x in enumerate(prior["frames"])]
                read = lambda i: self.store.image(repeat, i)
                forced = True
            else:
                records = read_index(index, paths, source_kind, site_id, site_name)
            total = len(records)
            self.progress = {"request_id": request_id, "stage": "校验图片", "done": 0, "total": total}
            # Re-encode validated pixels without EXIF/GPS. Staging never uses client filenames.
            with tempfile.TemporaryDirectory(dir=self.staging, prefix="batch-") as folder:
                seen, previous = set(), None
                byte_count = pixels = 0
                for pos, record in enumerate(records):
                    t = time.perf_counter()
                    content = read(record["upload"])
                    byte_count += len(content)
                    if byte_count > MAX_FILES and not repeat:
                        raise ValueError("单批总大小不能超过 128 MB")
                    if repeat:
                        with Image.open(io.BytesIO(content), formats=["PNG"]) as file:
                            image = file.convert("RGB")
                    else:
                        image = decode(content, record["relative_path"])
                    pixels += image.width * image.height
                    if pixels > MAX_PIXEL_SUM:
                        raise ValueError("图组像素总量过高，请分组复验")
                    validate_pixels(image, seen)
                    current = background(image)
                    record["scene_break"] = changed(previous, current)
                    previous = current
                    record["file"] = Path(folder) / f"{pos:04}.png"
                    image.save(record["file"], format="PNG", compress_level=2)
                    record["input_ms"] = elapsed(t)
                    self.progress = {**self.progress, "done": pos + 1}
                    del content, image
                self.progress = {**self.progress, "stage": "检查本地权重", "done": 0}
                self.net.load()
                for pos, record in enumerate(records):
                    self.progress = {**self.progress, "stage": "本地模型推理", "done": pos}
                    with Image.open(record["file"]) as picture:
                        record["raw"] = self.net.infer(picture)
                    self.progress = {**self.progress, "done": pos + 1}
                self.progress = {**self.progress, "stage": "核对时段与证据"}
                with self.gate.lock:
                    for f in records:
                        f["allowed"], f["blocked"] = self.gate.decision(opened, f, f["offset"])
                    t = time.perf_counter()
                    results, events = evaluate(records, cfg)
                    snapshot = {"admission": opened, "completion": self.gate.snapshot(), "rule_ms": elapsed(t)}
                    if opened["revision"] != snapshot["completion"]["revision"]:
                        for f in records:
                            f["allowed"], f["blocked"] = False, "本轮时段已结束或设置已变更"
                        results, events = evaluate(records, cfg)
                    bid = self.store.commit_run(request_id, records, results, events, cfg.values(), self.net.info(),
                                                snapshot, source_kind, elapsed(started), forced)
            return self.store.detail(bid)
        finally:
            self.progress = None
            self.work.release()

    def recalculate(self, bid, dwell):
        data = self.store.detail(bid)
        cfg = Thresholds(dwell=dwell)
        # Only recalculate if the original gate was active and is still the same live shift.
        # It is a dry-run, separate from the event table and human review history.
        snapshot = self.gate.snapshot()
        check = data["gate"]["admission"]
        if not snapshot["active"] or snapshot["revision"] != check["revision"]:
            for f in data["frames"]:
                f.update(allowed=False, blocked="原时段已结束，不补发提示")
        results, provisional = evaluate(data["frames"], cfg)
        return {"id": bid, "mode": "规则复算", "parameters": cfg.values(), "results": results,
                "hypothetical": provisional, "created": 0}
