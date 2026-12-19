"""Strict image and CSV import. No labels, paths to local resources, or video."""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
import warnings
from datetime import datetime
from pathlib import PurePosixPath

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .gate import LOCAL

MAX_COUNT = 80
MAX_PIXELS = 22_000_000
MAX_PIXEL_SUM = 140_000_000
MAX_FILE = 14 * 1024 * 1024
MAX_FILES = 128 * 1024 * 1024
MAX_INDEX = 256 * 1024
FIELDS = ("sequence_id", "frame_id", "relative_path", "captured_at", "site_id", "site_name", "time_source")
TYPES = {"ai": "AI 合成", "public": "已获许可的公开非监控图片", "consented": "经同意的自摄图"}
ALLOWED = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}


def bounded_text(value, n=64):
    if not isinstance(value, str):
        raise ValueError("文本字段缺失")
    value = unicodedata.normalize("NFC", value).strip()
    if not 0 < len(value) <= n or any(unicodedata.category(c).startswith("C") for c in value):
        raise ValueError(f"请使用 1 至 {n} 个可见字符")
    return value


def clean_path(name):
    value = bounded_text(name, 260).replace("\\", "/")
    parts = value.split("/")
    if ":" in value or any(p in ("", ".", "..") for p in parts):
        raise ValueError("文件路径应为目录内相对路径")
    if PurePosixPath(value).suffix.lower() not in ALLOWED:
        raise ValueError("仅支持 JPG、PNG、静态 WebP 图片，不接受视频、动图或压缩包")
    return value


def read_index(content, paths, source_kind, site_id, site_name):
    if source_kind not in TYPES:
        raise ValueError("请确认图片来源和使用权限")
    if not 1 <= len(paths) <= MAX_COUNT:
        raise ValueError(f"选择 1 至 {MAX_COUNT} 张图片")
    names = [clean_path(p) for p in paths]
    by_key = {p.casefold(): i for i, p in enumerate(names)}
    if len(by_key) != len(names):
        raise ValueError("文件相对路径重复，请保留唯一文件名")
    if not content:
        if len(names) > 1:
            raise ValueError("连续图组需要 CSV 时间索引，不能从上传时间或文件名猜测顺序")
        return [{"upload": 0, "sequence_id": "single", "frame_id": 1, "relative_path": names[0],
                 "captured_at": None, "site_id": bounded_text(site_id), "site_name": bounded_text(site_name),
                 "time_source": "single", "offset": 0}]
    if len(content) > MAX_INDEX:
        raise ValueError("CSV 超过 256 KB")
    try:
        decoded = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(decoded, newline=""), strict=True)
        if not reader.fieldnames or len(reader.fieldnames) != len(FIELDS) or set(reader.fieldnames) != set(FIELDS):
            raise ValueError("CSV 只允许 7 列，字段依次为 " + ",".join(FIELDS))
        entries = list(reader)
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("CSV 编码或格式异常，请使用 UTF-8") from exc
    if len(entries) != len(names):
        raise ValueError(f"CSV 行数 {len(entries)} 与上传图片数量 {len(names)} 不一致")
    used, seen, records = set(), set(), []
    last_group = start = last_stamp = last_seq = None
    aliases = {"simulated": "simulated", "模拟": "simulated", "captured": "captured", "实拍": "captured"}
    for line, row in enumerate(entries, 2):
        if None in row or any(not row.get(k) for k in FIELDS):
            raise ValueError(f"CSV 第 {line} 行有缺失字段或额外列")
        path = clean_path(row["relative_path"])
        item = by_key.get(path.casefold())
        if item is None:
            simple = [i for i, v in enumerate(names) if v.partition("/")[2].casefold() == path.casefold()]
            if len(simple) != 1:
                raise ValueError(f"CSV 第 {line} 行无法唯一匹配已选择的图片")
            item = simple[0]
        if item in used:
            raise ValueError(f"CSV 第 {line} 行引用重复图片")
        used.add(item)
        frame_id = row["frame_id"].strip()
        if not re.fullmatch(r"[0-9]{1,9}", frame_id):
            raise ValueError(f"CSV 第 {line} 行 frame_id 应为非负整数")
        num = int(frame_id)
        try:
            stamp = datetime.fromisoformat(row["captured_at"].strip())
            if stamp.tzinfo is None or stamp.utcoffset() is None:
                raise ValueError()
            stamp = stamp.astimezone(LOCAL)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"CSV 第 {line} 行时间须含时区，例如 2026-12-19T10:00:00+08:00") from exc
        clock = aliases.get(row["time_source"].strip().lower())
        if not clock or (clock == "simulated" and source_kind != "ai"):
            raise ValueError("实拍请用 captured。仅已标明的合成图可以用 simulated 模拟时间")
        seq, site, desc = (bounded_text(row[k]) for k in ("sequence_id", "site_id", "site_name"))
        group = (seq, site)
        if group != last_group:
            if group in seen:
                raise ValueError(f"CSV 第 {line} 行图组交错，请将每组连续排列")
            seen.add(group)
            start, last_group = stamp, group
        else:
            if records[-1]["site_name"] != desc or records[-1]["time_source"] != clock:
                raise ValueError(f"CSV 第 {line} 行点位名称或时基发生变化")
            if num <= last_seq or stamp <= last_stamp:
                raise ValueError(f"CSV 第 {line} 行时间或序号重复、倒序")
        records.append({"upload": item, "sequence_id": seq, "frame_id": num, "relative_path": path,
                        "captured_at": stamp.isoformat(), "site_id": site, "site_name": desc, "time_source": clock,
                        "offset": (stamp - start).total_seconds()})
        last_seq, last_stamp = num, stamp
    return records


def decode(content, path):
    expected = ALLOWED[PurePosixPath(clean_path(path)).suffix.lower()]
    if not content or len(content) > MAX_FILE:
        raise ValueError("单张图片不能为空且不能超过 14 MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content), formats=("PNG", "JPEG", "WEBP")) as pic:
                if pic.format != expected or getattr(pic, "is_animated", False) or getattr(pic, "n_frames", 1) != 1:
                    raise ValueError("扩展名与内容不符，或图片包含多帧")
                if pic.width * pic.height > MAX_PIXELS or max(pic.size) > 12000:
                    raise ValueError("图片超过 2200 万像素或单边 12000 像素")
                pic.load()
                aligned = ImageOps.exif_transpose(pic)
                if aligned.mode in ("RGBA", "LA") or "transparency" in aligned.info:
                    rgba = aligned.convert("RGBA")
                    rgb = Image.new("RGB", rgba.size, (255, 255, 255))
                    rgb.paste(rgba, mask=rgba.getchannel("A"))
                else:
                    rgb = aligned.convert("RGB")
                rgb.info.clear()
                return rgb
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning,
            OSError, SyntaxError, OverflowError, EOFError) as exc:
        raise ValueError("图片损坏、尺寸异常或解码失败，请换图重试") from exc


def validate_pixels(image, seen):
    # A duplicate guard only; no matching against any prior image or dataset.
    key = hashlib.sha256(str(image.size).encode("ascii") + image.tobytes()).digest()
    if key in seen:
        raise ValueError("同一任务包含完全相同的像素，不能把单图复制为连续证据")
    seen.add(key)


def background(image):
    """Small in-memory comparison of scene boundaries to reset a sequence.

    The central area is excluded to avoid following a person. No descriptor is
    saved, no class decision uses the result, and no other batch is consulted.
    """
    small = np.asarray(image.resize((32, 24), Image.Resampling.BILINEAR), dtype=np.float32)
    return np.concatenate((small[:, :6], small[:, -6:]), axis=1)


def changed(a, b):
    if a is None or b is None:
        return False
    return float(np.mean(np.abs(a - b))) > 44.0
