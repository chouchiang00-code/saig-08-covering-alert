"""Local, image-only model adapter. The model entry point only receives RGB pixels.

The adapter never consumes filenames, source labels, test annotations or hashes of
pictures. Only numerical observations are returned. Embeddings die with this call.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

ort.disable_telemetry_events()
cv2.setNumThreads(1)
cv2.ocl.setUseOpenCL(False)

ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = ROOT / "weights"
MEAN = np.asarray([123.675, 116.28, 103.53], dtype=np.float32)
STD = np.asarray([58.395, 57.12, 57.375], dtype=np.float32)
PERSON_MIN = 0.24
MAX_PERSONS = 8
MODEL_IDS = {
    "yolox_s.onnx": ("YOLOX-S", "2022nov / 0.1.1rc0", "640×640 BGR"),
    "rtmpose-m.onnx": ("RTMPose-m", "body7 e48f03d0", "192×256 RGB"),
    "siglip2.onnx": ("SigLIP 2 B/16", "int8 dedd1e35", "224×224 RGB"),
    "model-fixedmask.onnx": ("Grounding DINO Tiny", "fixedmask fp32 982ee3f0", "800×800 RGB"),
}
DINO_PROMPTS = ("person", "cardboard box", "wrapped parcel", "large package", "hand", "backpack", "shopping bag")
# BERT WordPiece matching is read from a versioned vocabulary at load time.
MAX_KP = 17


def elapsed(t):
    return round((time.perf_counter() - t) * 1000, 2)


def checksum(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def clamp(box, w, h):
    x1, y1, x2, y2 = box
    return [max(0, min(int(round(v)), bound)) for v, bound in zip((x1, y1, x2, y2), (w, h, w, h))]


def area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def iou(a, b):
    overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return overlap / max(1, area(a) + area(b) - overlap)


def dedup(objects, cutoff=.48, count=MAX_PERSONS):
    kept = []
    for obj in sorted(objects, key=lambda row: -row["score"]):
        if area(obj["box"]) and not any(iou(obj["box"], other["box"]) > cutoff for other in kept):
            kept.append(obj)
            if len(kept) >= count:
                break
    return kept


def text_tokens(vocab_path: Path):
    vocab = {v: i for i, v in enumerate(vocab_path.read_text(encoding="utf-8").splitlines())}
    ids, segments = [vocab["[CLS]"]], {}
    for phrase in DINO_PROMPTS:
        start = len(ids)
        for word in phrase.split():
            a = 0
            while a < len(word):
                for b in range(len(word), a, -1):
                    piece = ("##" if a else "") + word[a:b]
                    if piece in vocab:
                        ids.append(vocab[piece])
                        a = b
                        break
                else:
                    raise ValueError("物体词表与模型不兼容")
        segments[phrase] = slice(start, len(ids))
        ids.append(vocab["."])
    ids.append(vocab["[SEP]"])
    return np.asarray([ids], np.int64), segments


def object_context(box, w, h):
    x1, y1, x2, y2 = box
    height, width = y2 - y1, x2 - x1
    cx = (x1 + x2) / 2
    span = max(width * 1.25, height * 1.15)
    return clamp((cx - span / 2, y1 - height * .04, cx + span / 2, y2 + height * .04), w, h)


def head_roi(box, points, w, h):
    # Keep only a local object crop, never face landmarks or an identity vector.
    x1, y1, x2, y2 = box
    body_h = y2 - y1
    top = [p for p in points[:5] if p[2] > .38 and y1 - .04 * body_h < p[1] < y1 + .42 * body_h]
    shoulders = [p for p in points[5:7] if p[2] > .32]
    if top:
        cx = sum(p[0] for p in top) / len(top)
        cy = sum(p[1] for p in top) / len(top)
    else:
        cx = sum(p[0] for p in shoulders) / len(shoulders) if shoulders else (x1 + x2) / 2
        cy = y1 + .10 * body_h
    depth = max(.235 * body_h, 2.45 * (cy - y1))
    size = min(.53 * body_h, depth)
    return clamp((cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2), w, h)


def sharpness(rgb):
    if min(rgb.shape[:2]) < 2:
        return 0.0
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if max(gray.shape) > 600:
        gray = cv2.resize(gray, (0, 0), fx=600 / max(gray.shape), fy=600 / max(gray.shape), interpolation=cv2.INTER_AREA)
    return round(float(cv2.Laplacian(gray, cv2.CV_32F).var()), 2)


class MissingModel(RuntimeError):
    pass


class Detector:
    def __init__(self, root=WEIGHTS):
        self.root = Path(root).resolve()
        self.manifest = json.loads((ROOT / "weights.lock.json").read_text(encoding="utf-8"))
        self.lock = threading.RLock()
        self.stamps = {}
        self.error = ""
        self.sessions = {}
        self.load_ms = 0
        self.names = []
        self.options = ort.SessionOptions()
        self.options.intra_op_num_threads = min(6, max(1, (os.cpu_count() or 4) // 2))
        self.options.inter_op_num_threads = 1
        self.options.log_severity_level = 3
        self.options.enable_cpu_mem_arena = False
        self.options.enable_mem_pattern = False
        self.options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.options.add_session_config_entry("session.inter_op.allow_spinning", "0")
        grids, strides = [], []
        for stride in (8, 16, 32):
            s = 640 // stride
            yy, xx = np.meshgrid(np.arange(s), np.arange(s), indexing="ij")
            grids.append(np.stack([xx, yy], axis=-1).reshape(-1, 2))
            strides.append(np.full((s * s, 1), stride, dtype=np.float32))
        self.grids = np.concatenate(grids).astype(np.float32)
        self.strides = np.concatenate(strides)

    def _verify(self):
        changed = False
        for name, expected in self.manifest.items():
            path = self.root / name
            if not path.is_file():
                raise MissingModel(f"未加载，缺少 weights/{name}。请按 README 准备权重后重试。")
            st = path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
            if self.stamps.get(name) == stamp:
                continue
            if st.st_size != expected["bytes"] or checksum(path) != expected["sha256"]:
                raise MissingModel(f"weights/{name} 校验失败。请恢复与本包同版本的原始文件。")
            changed = True
            self.stamps[name] = stamp
        return changed

    def load(self):
        with self.lock:
            t = time.perf_counter()
            try:
                if not self._verify() and len(self.sessions) == len(MODEL_IDS):
                    return
                self.sessions.clear()
                self.names = json.loads((self.root / "prompts.json").read_text(encoding="utf-8"))
                self.bank = np.load(self.root / "prompt_bank.npy", allow_pickle=False)
                self.groups = {k: [i for i, (kind, _) in enumerate(self.names) if kind == k] for k, _ in self.names}
                self.ids, self.segments = text_tokens(self.root / "vocab.txt")
                for name in MODEL_IDS:
                    self.sessions[name] = ort.InferenceSession(str(self.root / name), self.options, providers=["CPUExecutionProvider"])
                self.load_ms = elapsed(t)
                self.error = ""
            except Exception as exc:
                self.sessions.clear()
                self.error = str(exc) if isinstance(exc, MissingModel) else "模型加载失败，请检查模型、运行库与可用内存。"
                raise MissingModel(self.error) from exc

    def info(self):
        return {
            "loaded": len(self.sessions) == len(MODEL_IDS) and not self.error,
            "error": self.error,
            "device": "CPUExecutionProvider",
            "threads": self.options.intra_op_num_threads,
            "runtime": f"ONNX Runtime {ort.__version__}",
            "load_ms": self.load_ms,
            "models": [{"file": n, "name": v[0], "version": v[1], "input": v[2], **self.manifest[n]} for n, v in MODEL_IDS.items()],
            "auxiliary": {k: v["sha256"] for k, v in self.manifest.items() if k not in MODEL_IDS},
            "ground_prompt": ". ".join(DINO_PROMPTS) + ".",
            "ground_thresholds": {"person": .27, "parcel": .23, "hand": .22, "bag": .30, "nms": .52},
            "labels": {"YOLOX-S": "COCO 0 → person", "RTMPose-m": "腕、肘、肩、髋、膝、踝，仅保留躯干与四肢",
                       "SigLIP 2": "按文本组平均余弦相似度，非概率。全脸覆盖物需强于普通口罩、无遮挡、背身和低质量对照。",
                       "Grounding DINO": "短语内 token 的 sigmoid 均值。在出现包裹候选或需补查人体时调用。"},
            "text_prompts": self.names,
            "source": "app/vision.py · Detector.infer → detect_people / body / classify / ground",
        }

    def detect_people(self, rgb):
        h, w = rgb.shape[:2]
        ratio = 640 / max(w, h)
        tw, th = max(1, int(w * ratio)), max(1, int(h * ratio))
        padded = np.full((640, 640, 3), 114, np.float32)
        padded[:th, :tw] = cv2.resize(rgb[:, :, ::-1], (tw, th), interpolation=cv2.INTER_LINEAR)
        data = np.ascontiguousarray(padded.transpose(2, 0, 1)[None])
        pred = self.sessions["yolox_s.onnx"].run(["output"], {"images": data})[0][0]
        scores = pred[:, 4] * pred[:, 5]
        rows = scores >= PERSON_MIN
        xy = (pred[rows, :2] + self.grids[rows]) * self.strides[rows] / ratio
        wh = np.exp(pred[rows, 2:4]) * self.strides[rows] / ratio
        boxes = np.concatenate((xy - wh / 2, xy + wh / 2), axis=1)
        people = [{"box": clamp(box, w, h), "score": round(float(s), 4), "source": "YOLOX-S"}
                  for box, s in zip(boxes, scores[rows])]
        best = dedup(people, .50, 64)
        return best[:MAX_PERSONS], {"pre_nms": int(rows.sum()), "person_max": round(float(scores.max()), 4),
                                    "nms_kept": len(best), "person_conf": PERSON_MIN, "nms": .50, "cap": MAX_PERSONS}

    def body(self, rgb, box):
        x1, y1, x2, y2 = box
        scale = max((x2 - x1) / 192, (y2 - y1) / 256) * 1.25
        left = (x1 + x2) / 2 - 96 * scale
        top = (y1 + y2) / 2 - 128 * scale
        transform = np.asarray([[1 / scale, 0, -left / scale], [0, 1 / scale, -top / scale]], np.float32)
        roi = cv2.warpAffine(rgb, transform, (192, 256), flags=cv2.INTER_LINEAR)
        x = np.ascontiguousarray(((roi.astype(np.float32) - MEAN) / STD).transpose(2, 0, 1)[None])
        sx, sy = self.sessions["rtmpose-m.onnx"].run(["simcc_x", "simcc_y"], {"input": x})
        cx = sx[0].argmax(-1) * scale / 2 + left
        cy = sy[0].argmax(-1) * scale / 2 + top
        confidence = np.minimum(sx[0].max(-1), sy[0].max(-1))
        return [[round(float(a), 1), round(float(b), 1), round(float(s), 4)] for a, b, s in zip(cx, cy, confidence)]

    def classify(self, crops):
        # Compare local visual input to a fixed bank of *text* only. No cached
        # embeddings or logits of any demonstration/test picture are loaded.
        batch = np.stack([np.asarray(im.resize((224, 224), Image.Resampling.BILINEAR)) for im in crops])
        x = np.ascontiguousarray((batch.astype(np.float32) / 127.5 - 1).transpose(0, 3, 1, 2))
        feats = self.sessions["siglip2.onnx"].run(["pooler_output"], {"pixel_values": x})[0]
        feats /= np.maximum(np.linalg.norm(feats, axis=1, keepdims=True), 1e-8)
        sims = feats @ self.bank.T
        return [{k: round(float(np.mean(row[idx])), 5) for k, idx in self.groups.items()} for row in sims]

    def ground(self, rgb):
        h, w = rgb.shape[:2]
        img = cv2.resize(rgb, (800, 800), interpolation=cv2.INTER_LINEAR)
        x = np.ascontiguousarray(((img.astype(np.float32) - MEAN) / STD).transpose(2, 0, 1)[None])
        inputs = {"pixel_values": x, "pixel_mask": np.ones((1, 800, 800), dtype=np.int64),
                  "input_ids": self.ids, "attention_mask": np.ones_like(self.ids),
                  "token_type_ids": np.zeros_like(self.ids)}
        logits, locations = self.sessions["model-fixedmask.onnx"].run(["logits", "pred_boxes"], inputs)
        scores = 1 / (1 + np.exp(-np.clip(logits[0], -60, 60)))
        xy = locations[0, :, :2] * [w, h]
        wh = locations[0, :, 2:] * [w, h]
        boxes = np.concatenate((xy - wh / 2, xy + wh / 2), axis=1)
        summary = {}
        found = {"people": [], "parcels": [], "hands": [], "bags": []}
        for phrase, seg in self.segments.items():
            values = scores[:, seg].mean(axis=1)
            summary[phrase] = round(float(values.max()), 4)
            kind = {"person": "people", "hand": "hands", "backpack": "bags", "shopping bag": "bags"}.get(phrase, "parcels")
            threshold = {"people": .27, "parcels": .23, "hands": .22, "bags": .30}[kind]
            for i in np.flatnonzero(values >= threshold):
                found[kind].append({"box": clamp(boxes[i], w, h), "score": round(float(values[i]), 4),
                                    "phrase": phrase, "source": "Grounding DINO"})
        return {k: dedup(v, .52, 16) for k, v in found.items()}, summary

    @staticmethod
    def package_candidate(score):
        # Permissive proposal threshold only. Exact geometry is checked in rules.py.
        return (score["carry"] >= .102 and score["carry"] >= max(score["normal"], score["bag"]) - .006
                or score["box"] >= .10 and score["carry"] >= .085
                or score["ground"] >= .128 and score["box"] >= .084)

    def infer(self, image: Image.Image):
        """Run a fresh forward pass, input strictly an RGB image with no metadata."""
        with self.lock:
            self.load()
            start = time.perf_counter()
            rgb = np.asarray(image.convert("RGB"))
            h, w = rgb.shape[:2]
            timings = {}
            evidence = {"size": [w, h], "persons": [], "parcels": [], "hands": [], "bags": [], "ground_people": [],
                        "sharpness": sharpness(rgb), "timings_ms": timings, "quality": "ok"}
            if min(w, h) < 80 or evidence["sharpness"] < 6:
                evidence["quality"] = "too_small" if min(w, h) < 80 else "blur"
            t = time.perf_counter()
            people, stats = self.detect_people(rgb)
            evidence["yolox"] = stats
            timings["YOLOX-S"] = elapsed(t)
            t = time.perf_counter()
            source = Image.fromarray(rgb)
            crops = [source]
            def add_pose(person):
                x1, y1, x2, y2 = person["box"]
                if y2 - y1 < 70 or x2 - x1 < 16:
                    person["too_small"] = True
                    return
                points = self.body(rgb, person["box"])
                head = head_roi(person["box"], points, w, h)
                person["joints"] = {str(i): points[i] for i in range(5, MAX_KP)}
                person["head"] = head
                x1, y1, x2, y2 = head
                person["head_sharpness"] = sharpness(rgb[y1:y2, x1:x2])
                person["context"] = object_context(person["box"], w, h)
                person["crop_index"] = len(crops)
                crops.extend([source.crop(head), source.crop(person["context"])])
            for person in people:
                add_pose(person)
            timings["RTMPose-m"] = elapsed(t)
            t = time.perf_counter()
            scores = []
            for offset in range(0, len(crops), 5):
                scores += self.classify(crops[offset:offset + 5])
            timings["SigLIP 2"] = elapsed(t)
            evidence["scene"] = scores[0]
            def set_scores(person):
                if "crop_index" not in person:
                    return
                idx = person.pop("crop_index")
                person["head_scores"] = {k: scores[idx][k] for k in ("full", "hood", "partial", "open", "rear", "unclear")}
                person["body_scores"] = {k: scores[idx+1][k] for k in ("carry", "box", "normal", "bag", "ground", "stage", "plain")}
            for person in people:
                set_scores(person)
            check_package = self.package_candidate(scores[0]) or any(
                self.package_candidate(p["body_scores"]) for p in people if "body_scores" in p)
            retry_person = not people and evidence["quality"] == "ok"
            if check_package or retry_person:
                evidence["ground_reason"] = "核对包裹与接触位置" if check_package else "首次未检出人体，开放词汇补查"
                t = time.perf_counter()
                found, maxima = self.ground(rgb)
                timings["Grounding DINO"] = elapsed(t)
                evidence["grounding"] = maxima
                evidence["parcels"] = found["parcels"]
                evidence["hands"] = found["hands"]
                evidence["bags"] = found["bags"]
                evidence["ground_people"] = found["people"]
                for person in found["people"]:
                    if len(people) >= MAX_PERSONS or any(iou(p["box"], person["box"]) > .30 for p in people):
                        continue
                    obj = dict(person)
                    t = time.perf_counter()
                    add_pose(obj)
                    timings["RTMPose-m"] += elapsed(t)
                    if "crop_index" in obj:
                        t = time.perf_counter()
                        scores += self.classify(crops[-2:])
                        timings["SigLIP 2"] += elapsed(t)
                        set_scores(obj)
                    people.append(obj)
            evidence["persons"] = people
            evidence["total_ms"] = elapsed(start)
            return evidence
