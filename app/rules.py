"""Transparent, group-local, stateless evaluation of image observations.

Only geometry and time from this supplied sequence can link a temporary target.
A replay recomputes these rules without re-running a model or emitting events.
"""
from __future__ import annotations
import math
from dataclasses import asdict, dataclass
from datetime import datetime

TITLE = {"cover": "全脸遮挡持续停留", "parcel": "携带超大件包裹"}
FAILURES = {"blur": "画面模糊，无法判断", "too_small": "图片过小，无法判断"}


@dataclass(frozen=True)
class Thresholds:
    dwell: float = 5.0
    max_gap: float = 3.0
    max_drift: float = .16
    cover_cosine: float = .117
    cover_margin: float = .011
    parcel_detector: float = .285
    parcel_edge: float = .55
    parcel_area: float = .12
    compact_area: float = .20
    support_span: float = .45
    shoulder_multiple: float = 2.0
    torso_multiple: float = 1.0
    top_zone: float = .15
    min_carry: float = .098
    min_contact: float = .32
    min_points: int = 3

    def __post_init__(self):
        if not math.isfinite(self.dwell) or not 1 <= self.dwell <= 180:
            raise ValueError("停留阈值需在 1 到 180 秒之间")

    def values(self):
        return asdict(self)


def center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def height(box):
    return max(1, box[3] - box[1])


def overlap(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1, (a[2] - a[0]) * height(a))


def duplicated_skeleton(a, b):
    scale = max(height(a["box"]), height(b["box"]))
    shared = [k for k in ("5", "6", "7", "8", "11", "12", "13", "14")
              if a["joints"][k][2] >= .42 and b["joints"][k][2] >= .42]
    return len(shared) >= 4 and sum(math.dist(a["joints"][k][:2], b["joints"][k][:2])
                                    <= .055 * scale for k in shared) >= .75 * len(shared)


def valid_people(raw):
    people = []
    for idx in sorted(range(len(raw["persons"])), key=lambda i: -height(raw["persons"][i]["box"])):
        item = raw["persons"][idx]
        box = item["box"]
        if item.get("too_small") or "head_scores" not in item:
            continue
        # A cardboard box may hide the torso and produce an extra head/leg fragment.
        if any(duplicated_skeleton(item, other) or (overlap(box, other["box"]) >= .80 and height(box) < height(other["box"]) * .58)
               or (math.dist(center(box), center(other["box"])) < .07 * height(box)
                   and abs(height(box) - height(other["box"])) < .12 * height(box))
               for _, other in people):
            continue
        people.append((idx, item))
    return people


def cover_observation(raw, idx, person, cfg):
    s = person["head_scores"]
    obj = max(s["full"], s["hood"])
    contrast = max(s[k] for k in ("partial", "open", "rear", "unclear"))
    margin = obj - contrast
    head = person["head"]
    stage = any(v["stage"] > v["plain"] + .008 for v in (raw["scene"], person["body_scores"]))
    reason = "局部图像支持全脸覆盖物"
    matched = False
    uncertain = False
    if min(head[2] - head[0], height(head)) < 28 or person["head_sharpness"] < 10:
        reason, uncertain = "局部细节不足，无法判断", True
    elif stage:
        reason = "场景或道具语境不明，不累积停留"
    elif s["partial"] >= obj and s["partial"] >= contrast - .002 and s["partial"] > .109:
        reason = "局部更符合普通口罩，排除全脸遮挡"
    elif obj < cfg.cover_cosine or margin < cfg.cover_margin:
        reason = "没有足够的全脸覆盖物证据"
    else:
        matched = True
    return {"person": idx, "box": head, "direct": matched, "unknown": uncertain, "reason": reason,
            "cosine": round(obj, 5), "contrast": round(contrast, 5), "margin": round(margin, 5),
            "held_s": 0.0, "span": 1, "state": "待观察" if matched else "未触发"}


def point_distance(point, box):
    x, y = point[:2]
    return math.hypot(max(0, box[0] - x, x - box[2]), max(0, box[1] - y, y - box[3]))


def parcel_pair(raw, idx, person, pkg_idx, parcel, cfg):
    b, obj = person["box"], parcel["box"]
    h = height(b)
    width, depth = obj[2] - obj[0], height(obj)
    cx, cy = center(obj)
    bw = max(1, b[2] - b[0])
    dist = abs(center(b)[0] - cx) / h
    rel_y, bottom = (cy - b[1]) / h, (obj[3] - b[1]) / h
    max_edge = max(width, depth) / h
    scale_area = width * depth / (h * h)
    width_ratio = width / h
    shoulder = [person["joints"][k] for k in ("5", "6") if person["joints"][k][2] >= .32]
    visible_scale = any(person["joints"][k][2] >= .32 and b[1] + .52 * h < person["joints"][k][1] <= b[3] + .05 * h
                        for k in ("13", "14", "15", "16"))
    if shoulder and any(pt[1] < b[1] or pt[1] > b[1] + h * .43 for pt in shoulder):
        visible_scale = False
    aligned = dist <= .44 and .08 < rel_y < .72 and bottom < .87 and obj[3] >= b[1] + h * .20
    joints = [person["joints"][k] for k in ("9", "10") if person["joints"][k][2] >= cfg.min_contact]
    contacts = [j for j in joints if point_distance(j, obj) <= .072 * h and abs(j[0] - center(b)[0]) < .43 * h]
    hands = [hand for hand in raw.get("hands", []) if hand["score"] >= .25
             and point_distance(center(hand["box"]), obj) <= .06 * h
             and abs(center(hand["box"])[0] - center(b)[0]) <= .43 * h
             and .08 <= (center(hand["box"])[1] - b[1]) / h <= .77]
    # Distinct detections of a single palm otherwise look like two contacts.
    unique = []
    for hand in sorted(hands, key=lambda hit: -hit["score"]):
        rect = hand["box"]
        if any(max(overlap(rect, prior), overlap(prior, rect)) > .50 or
               math.dist(center(rect), center(prior)) < .055*h for prior in unique):
            continue
        unique.append(rect)
    # A hand on top of a large object is not sufficient lifting evidence.
    palm_centers = [center(o) for o in unique]
    supports = [p for p in contacts if (p[1] - obj[1]) / depth >= cfg.top_zone]
    palms = [p for p in palm_centers if (p[1] - obj[1]) / depth >= cfg.top_zone]
    top_only = bool((contacts or palm_centers) and not supports and not palms)
    # A squat, square parcel can hide most of a torso with a shorter longest edge.
    # Demand two spatially distinct supporting points from the same evidence stream.
    def support_span(points):
        xs = [p[0] for p in points]
        if len(xs) < 2 or min(xs) >= cx or max(xs) <= cx:
            return 0.0
        return (max(xs) - min(xs)) / max(1, width)
    wrist_span, palm_span = support_span(supports), support_span(palms)
    span = max(wrist_span, palm_span)
    hand_ok = bool(supports or (palm_span >= cfg.support_span and shoulder))
    # When the head or feet are partly obscured, cross-check scale against a
    # second reference. Never infer a large parcel from a narrow profile alone.
    consistent = (min(wrist_span, palm_span) >= cfg.support_span and
                  all(any((w[0]-cx)*(p[0]-cx)>0 and math.dist(w[:2], p) <= .09*h
                          for p in palms) for w in supports))
    shoulder_width = math.dist(shoulder[0][:2], shoulder[1][:2]) if len(shoulder) == 2 else 0.
    hips = [person["joints"][k] for k in ("11", "12") if person["joints"][k][2] >= .40]
    torso = (sum(p[1] for p in hips) - sum(p[1] for p in shoulder)) / 2 if len(hips)==len(shoulder)==2 else 0.
    torso_ref = (.11*h <= shoulder_width <= .36*h and .20*h <= torso <= .45*h and
                 all(v[2] >= .40 for v in shoulder) and abs(shoulder[0][1]-shoulder[1][1]) <= .12*h)
    wide = (consistent and torso_ref and scale_area >= cfg.parcel_area and
            width >= cfg.shoulder_multiple * shoulder_width and depth >= cfg.torso_multiple * torso)
    compact = scale_area >= cfg.compact_area and span >= cfg.support_span
    large = max_edge >= cfg.parcel_edge and scale_area >= cfg.parcel_area
    scores = person["body_scores"]
    carry = scores["carry"]
    margin = carry - max(scores["normal"], scores["bag"])
    # Two independent detectors supporting both sides may resolve a small,
    # positive contrast against ordinary carry controls. Negative scores veto.
    strong_support = bool(consistent and margin > 0 and carry > scores.get("ground", 0))
    linked = carry >= cfg.min_carry and (margin >= .006 or strong_support)
    bag = any(overlap(obj, v["box"]) > .6 and v["score"] > parcel["score"] + .02 for v in raw.get("bags", []))
    reason = "箱体尺度、离地位置与手部接触均相符"
    ok = False
    if parcel["score"] < cfg.parcel_detector:
        reason = "包裹检测得分不足"
    elif bag:
        reason = "与普通箱包证据混淆，暂不提示"
    elif not visible_scale or not shoulder or bw / h > 1.1:
        reason = "身体参照不完整，无法可靠判定大小"
    elif not large and not compact and not wide:
        reason = "包裹与身高的相对尺度不足"
    elif max_edge > 1.5 or depth / h > .78:
        reason = "尺度可能受透视或截断影响"
    elif not aligned:
        reason = "包裹在低处或未与躯干对应"
    elif top_only:
        reason = "仅见触碰箱顶，缺少侧面或底部承托依据"
    elif not hand_ok:
        reason = "没有可靠手部接触证据"
    elif not linked:
        reason = "未找到足够的携带动作证据"
    else:
        ok = True
        if not large and not compact:
            reason = "箱体超过躯干参照，双腕与手掌均支持两侧承托"
        elif not large:
            reason = "箱体投影面积大、离地且有双侧手部接触"
        elif margin < .006:
            reason = "箱体离地，双腕和手掌分别对应两侧"
    return {"person": idx, "size_basis": "长边与面积" if large else "面积与双侧接触" if compact else "躯干与双侧承托" if wide else "不足",
            "width_vs_shoulders": round(width/shoulder_width,3) if torso_ref else None,
            "depth_vs_torso": round(depth/torso,3) if torso_ref else None,
            "top_only": top_only, "bilateral_agreement": consistent,
            "support_span": round(span, 3), "parcel": pkg_idx, "box": obj, "direct": ok, "reason": reason,
            "detector": parcel["score"], "edge_ratio": round(max_edge, 3), "area_ratio": round(scale_area, 3),
            "width_ratio": round(width_ratio, 3), "bottom_ratio": round(bottom, 3), "center_offset": round(dist, 3),
            "wrist_count": len(contacts), "hand_count": len(unique), "raw_hand_count": len(hands), "contact_points": [p[:2] for p in contacts],
            "carry": round(carry, 5), "carry_margin": round(margin, 5), "motion": "单张无位移依据",
            "contact_gap": bool(not hand_ok and linked and reason == "没有可靠手部接触证据")}


def parcel_candidates(raw, people, cfg):
    candidates = []
    for i, parcel in enumerate(raw["parcels"]):
        links = [parcel_pair(raw, idx, p, i, parcel, cfg) for idx, p in people]
        if not links:
            continue
        links.sort(key=lambda q: (-q["direct"], -q["wrist_count"], -q["hand_count"], q["center_offset"], -q["carry"]))
        top = links[0]
        if (len(links) > 1 and top["direct"] and links[1]["direct"]
                and abs(links[1]["center_offset"] - top["center_offset"]) < .09
                and links[1]["wrist_count"] == top["wrist_count"]):
            top.update(direct=False, reason="多人空间归属不清，暂不提示")
        candidates.append(top)
    return sorted(candidates, key=lambda q: (-q["direct"], -q["detector"]))


def same_person(track, person, cfg):
    # Reject competing nearby tracks, abrupt jumps and slow drift beyond the start.
    box = person["box"]
    h = height(box)
    if not .78 <= h / height(track["last"]) <= 1.28:
        return False
    return (math.dist(center(box), center(track["last"])) <= .13 * h and
            math.dist(center(box), center(track["first"])) <= cfg.max_drift * h)


def continuity(previous, frame, cfg):
    if not previous:
        return "新图组"
    if any(frame.get(k) != previous.get(k) for k in ("sequence_id", "site_id", "site_name", "time_source")):
        return "点位或图组切换"
    if not previous["allowed"] or not frame["allowed"]:
        return "时段或开关隔断"
    if frame["frame_id"] != previous["frame_id"] + 1:
        return "序号缺口，重新计时"
    if any(abs(a-b) > max(2, .005*a) for a,b in zip(frame["raw"]["size"], previous["raw"]["size"])) or frame.get("scene_break"):
        return "画幅或背景变化，重新计时"
    if not frame.get("captured_at") or not previous.get("captured_at"):
        return "缺连续采集时间"
    gap = (datetime.fromisoformat(frame["captured_at"]) - datetime.fromisoformat(previous["captured_at"])).total_seconds()
    if not .001 <= gap <= cfg.max_gap:
        return "采集时间中断，重新计时"
    return ""


def evaluate(frames, cfg):
    """No I/O. A fresh call always starts with empty group-local state."""
    previous, tracks, carrying = None, [], []
    events, results = [], []
    for pos, frame in enumerate(frames):
        raw = frame["raw"]
        allowed = frame["allowed"]
        barrier = continuity(previous, frame, cfg)
        if barrier:
            tracks, carrying = [], []
        people = valid_people(raw)
        unknown = raw["quality"] != "ok" or not people
        if raw["quality"] != "ok":
            people = []
        observations = [cover_observation(raw, idx, person, cfg) for idx, person in people]
        links = parcel_candidates(raw, people, cfg)
        fired, current, now_carrying = [], [], []
        potential = [o for o in observations if o["direct"]]
        associations = {}
        for obj in potential:
            person = raw["persons"][obj["person"]]
            associations[obj["person"]] = [n for n, tr in enumerate(tracks) if same_person(tr, person, cfg)]
        for obj in potential:
            box = raw["persons"][obj["person"]]["box"]
            if not allowed or not frame.get("captured_at"):
                obj.update(state="已抑制" if not allowed else "单图候选", reason="未启用，不计时" if not allowed else "单图不能证明持续停留")
                continue
            stamp = datetime.fromisoformat(frame["captured_at"])
            match = associations[obj["person"]]
            if len(match) == 1 and sum(match[0] in v for v in associations.values()) == 1:
                tr = tracks[match[0]]
            else:
                tr = {"first": box, "started": stamp, "seen": [], "notified": False}
            tr["seen"].append(pos)
            tr["last"] = box
            current.append(tr)
            seconds = (stamp - tr["started"]).total_seconds()
            obj.update(held_s=round(seconds, 3), span=len(tr["seen"]), state="累计观察")
            if tr["notified"]:
                obj.update(state="已提示", reason="持续观察中，同一过程不重复提示")
            elif seconds > cfg.dwell and len(tr["seen"]) >= cfg.min_points:
                obj.update(state="达到条件", reason="同一位置的连续遮挡证据超过阈值")
                tr["notified"] = True
                fired.append({"kind": "cover", "at": pos, "person": obj["person"], "evidence": list(tr["seen"]),
                              "held_s": obj["held_s"], "reason": obj["reason"]})
            else:
                obj["reason"] = f"连续观察 {seconds:g} 秒，需超过 {cfg.dwell:g} 秒且至少 {cfg.min_points} 张"
        for link in links:
            if not allowed or (not link["direct"] and not link.get("contact_gap")):
                continue
            pbox = raw["persons"][link["person"]]["box"]
            objbox = link["box"]
            linked = next((item for item in carrying if overlap(objbox, item["box"]) > .32
                           and math.dist(center(pbox), center(item["person"])) < .47 * height(pbox)), None)
            # Only suppress duplicates through one weak-contact observation.
            # Geometry + continued presence of a large parcel are still required.
            # Such a frame never initiates an event or supplies positive evidence.
            if not link["direct"] and (not linked or linked.get("weak")):
                continue
            if linked:
                x, y = center(pbox)
                old_x, old_y = center(linked["person"])
                u, v = center(objbox)
                old_u, old_v = center(linked["box"])
                mismatch = math.hypot(x - old_x - u + old_u, y - old_y - v + old_v) / height(pbox)
                if mismatch > .18:
                    link.update(direct=False, reason="相邻图片中物体与人体位移不一致", motion="移动不一致")
                    continue
                moving = math.hypot(x - old_x, y - old_y) > .035 * height(pbox)
                link["motion"] = "相邻图同向移动" if moving else "相邻图相对位置稳定"
                link["reason"] = (link["motion"] + "，同一过程不重复提示" if link["direct"]
                                  else "手部短暂遮挡，本帧不作携带判断")
            if any(overlap(objbox, other["box"]) > .65 for other in now_carrying):
                continue
            now_carrying.append({"box": objbox, "person": pbox, "weak": not link["direct"]})
            if not linked and not any(ev["kind"] == "parcel" and ev["person"] == link["person"] for ev in fired):
                fired.append({"kind": "parcel", "at": pos, "person": link["person"], "evidence": [pos],
                              "reason": link["reason"]})
        tracks, carrying = current, now_carrying
        if observations and all(o["unknown"] for o in observations) and not links:
            unknown = True
        if raw["quality"] != "ok":
            message = FAILURES[raw["quality"]]
        elif not raw["persons"]:
            message = "未检出可关联的人体"
        elif not people:
            message = "目标过小，无法判断"
        elif fired:
            message = "、".join(dict.fromkeys(TITLE[e["kind"]] for e in fired)) + "，请人工复核"
        elif potential:
            message = max(potential, key=lambda o: o["held_s"])["reason"]
        elif links:
            message = links[0]["reason"]
        else:
            message = observations[0]["reason"]
        if not allowed:
            message = frame.get("blocked", "开关关闭") + "，不新增提示"
        results.append({"covers": observations, "parcels": links, "message": message, "barrier": barrier,
                        "fired": [ev["kind"] for ev in fired], "unknown": unknown, "allowed": allowed,
                        "status": "抑制" if not allowed else "提示" if fired else "无法判断" if unknown else "观察" if potential else "未提示"})
        events.extend(fired)
        previous = frame
    return results, events
