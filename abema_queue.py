#!/usr/bin/env python3
"""Antrean sisa belum dapat key + laporan (multi-slot)."""

import datetime
import os
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Set, Tuple

from abema_channel import is_skipped_channel
from abema_config import (
    JST,
    PENDING_DELETE_TAG,
    VOD_BUDGET_TIER_HUGE,
    VOD_BUDGET_TIER_LARGE,
    VOD_BUDGET_TIER_MED,
    VOD_BUDGET_TIER_SMALL,
    VOD_END_GRACE_SEC,
    VOD_RANK_CH_HIGH,
    VOD_RANK_CH_LOW,
    VOD_RANK_CH_MED,
    VOD_RANK_CH_SATURATED,
    VOD_RANK_CH_UNDER,
    VOD_RANK_FAIL_1,
    VOD_RANK_FAIL_10,
    VOD_RANK_FAIL_3,
    VOD_RANK_FAIL_5,
    VOD_RANK_ORDER_EARLY,
    VOD_RANK_ORDER_FIRST,
    VOD_RANK_ORDER_LATE,
    VOD_RANK_ORDER_MID,
    VOD_RANK_ORDER_TAIL,
    VOD_RANK_STARVE_10M,
    VOD_RANK_STARVE_30M,
    VOD_RANK_STARVE_5M,
    VOD_RANK_STARVE_NEVER_OR_1H,
    VOD_RANK_TIME_APPROACHING,
    VOD_RANK_TIME_DAY,
    VOD_RANK_TIME_FAR,
    VOD_RANK_TIME_IMMINENT,
    VOD_RANK_TIME_NEAR,
    VOD_RANK_TIME_ON_AIR,
    VOD_RANK_TIME_POST,
    VOD_RANK_TIME_SOON,
    VOD_RANK_TIME_UNKNOWN,
    VOD_RANK_TIMESHIFT_URGENT,
    VOD_URGENT_WINDOW_SEC,
)
from abema_utils import (
    dbg, fmt_jst, load_json, normalize_kids_list, now_ts, save_json, union_kids,
)


# ---------------------------------------------------------------------------
# Slot reference helpers
# ---------------------------------------------------------------------------

def _get_slot_refs(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    slots = item.get("slots")
    if isinstance(slots, list) and slots:
        return [dict(s) for s in slots if isinstance(s, dict)]
    airings = item.get("airings")
    if isinstance(airings, list) and airings:
        return [dict(s) for s in airings if isinstance(s, dict)]
    start_at = item.get("start_at")
    end_at = item.get("end_at")
    if start_at is not None or end_at is not None:
        return [{
            "slot_id": str(item.get("slot_id") or "").strip(),
            "slot_title": str(item.get("slot_title") or "").strip(),
            "start_at": int(start_at) if start_at else None,
            "end_at": int(end_at) if end_at else None,
        }]
    return []


def _active_slot(slots: List[Dict[str, Any]], now: int) -> Optional[Dict[str, Any]]:
    if not slots:
        return None
    on_air = [
        s for s in slots
        if s.get("start_at") and s.get("end_at")
        and int(s["start_at"]) <= now < int(s["end_at"])
    ]
    if on_air:
        return min(on_air, key=lambda s: s["start_at"])
    upcoming = [s for s in slots if s.get("start_at") and int(s["start_at"]) > now]
    if upcoming:
        return min(upcoming, key=lambda s: s["start_at"])
    past = [s for s in slots if s.get("end_at")]
    if past:
        return max(past, key=lambda s: s["end_at"])
    return slots[0] if slots else None


def _latest_slot_end(slots: List[Dict[str, Any]]) -> Optional[int]:
    ends = [int(s["end_at"]) for s in slots if s.get("end_at")]
    return max(ends) if ends else None


def _merge_slot_refs(
    existing: List[Dict[str, Any]],
    new_refs: List[Dict[str, Any]],
    now: int,
) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    seen: set = set()

    def _akey(s: Dict[str, Any]) -> str:
        sid = s.get("slot_id")
        if sid:
            return f"slot:{sid}"
        return f"t:{s.get('start_at')}:{s.get('end_at')}"

    for s in existing:
        end_at = s.get("end_at")
        if end_at and (now - int(end_at)) > (VOD_END_GRACE_SEC + 86400):
            continue
        ak = _akey(s)
        if ak not in seen:
            seen.add(ak)
            result.append(dict(s))

    for s in new_refs:
        ak = _akey(s)
        if ak in seen:
            for i, existing_s in enumerate(result):
                if _akey(existing_s) == ak:
                    result[i] = dict(s)
                    break
        else:
            seen.add(ak)
            result.append(dict(s))

    result.sort(key=lambda s: (s.get("start_at") if s.get("start_at") else 9999999999))
    return result


# ---------------------------------------------------------------------------
# Order & estimation
# ---------------------------------------------------------------------------

def _parse_program_order(program_id: str) -> int:
    """Ekstrak urutan program. Prioritas pola `_pN` di akhir ID."""
    pid = str(program_id or "")
    m = re.search(r"_p(\d+)$", pid)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    m2 = re.search(r"(\d+)$", pid)
    if m2:
        try:
            return int(m2.group(1))
        except ValueError:
            pass
    return 999999


def _clamped_order(program_id: str, slot_total: int) -> int:
    order = _parse_program_order(program_id)
    if order <= 0 or order == 999999 or (slot_total > 0 and order > slot_total):
        return 1
    return order


def _estimate_prog_window_in_slot(
    slot: Dict[str, Any], item: Dict[str, Any], slot_total: int
) -> Tuple[Optional[int], Optional[int]]:
    slot_start = slot.get("start_at")
    slot_end = slot.get("end_at")
    if not slot_start or not slot_end:
        return (
            int(slot_start) if slot_start else None,
            int(slot_end) if slot_end else None,
        )
    slot_dur = int(slot_end) - int(slot_start)
    if slot_dur <= 0 or slot_total <= 0:
        return int(slot_start), int(slot_end)
    prog_dur = slot_dur / slot_total
    order = _clamped_order(str(item.get("program_id") or ""), slot_total)
    est_air = int(slot_start) + int((order - 1) * prog_dur)
    est_end = est_air + int(prog_dur)
    return est_air, est_end


def _is_program_gated_by_order(
    slot: Dict[str, Any], item: Dict[str, Any], now: int, slot_total: int
) -> bool:
    start_at = slot.get("start_at")
    end_at = slot.get("end_at")
    if not start_at or not end_at or slot_total <= 0:
        return False
    elapsed = now - int(start_at)
    if elapsed < 0:
        return True
    slot_dur = int(end_at) - int(start_at)
    if slot_dur <= 0:
        return False
    avg_dur = slot_dur / slot_total
    order = _clamped_order(str(item.get("program_id") or ""), slot_total)
    if order <= 1:
        return False
    threshold = int((order - 1) * avg_dur * 0.8)
    return elapsed < threshold


# ---------------------------------------------------------------------------
# VOD throttle (slot-based, tanpa max attempts)
# ---------------------------------------------------------------------------

def compute_vod_next_try_at(
    now: int, slots: List[Dict[str, Any]], attempts: int = 0
) -> Tuple[Optional[int], bool]:
    """Throttle berbasis slot. Tanpa batas percobaan (attempts diabaikan)."""
    latest_end = _latest_slot_end(slots)
    if latest_end and now > latest_end + VOD_END_GRACE_SEC:
        return None, True
    if not slots:
        return None, True
    active = _active_slot(slots, now)
    if not active:
        return None, True

    start_at = active.get("start_at")
    end_at = active.get("end_at")
    if not start_at:
        return now + 1800, False

    delta = int(start_at) - now
    if delta > 12 * 3600:
        interval = 2 * 3600
    elif delta > 6 * 3600:
        interval = 3600
    elif delta > 2 * 3600:
        interval = 1800
    elif delta > 1800:
        interval = 900
    elif delta > 0:
        interval = 300
    elif end_at and now < int(end_at):
        interval = 300
    else:
        interval = 600

    next_try = now + interval
    if start_at and int(start_at) > now and next_try > int(start_at):
        next_try = int(start_at)
    return next_try, False


def compute_initial_vod_next_try_at(
    now: int, slots: List[Dict[str, Any]]
) -> Optional[int]:
    next_try, abandoned = compute_vod_next_try_at(now, slots, 0)
    return None if abandoned else next_try


# ---------------------------------------------------------------------------
# VOD scoring
# ---------------------------------------------------------------------------

def score_vod_slot(
    item: Dict[str, Any],
    channel_pending: int,
    global_pending: int,
    now: int,
    slot_total: int = 0,
) -> float:
    slots = _get_slot_refs(item)
    active = _active_slot(slots, now)

    time_score = VOD_RANK_TIME_UNKNOWN
    if active:
        est_air, est_end = _estimate_prog_window_in_slot(active, item, slot_total)
        if est_air is not None:
            delta = int(est_air) - now
            if delta <= 0 and (est_end is None or now < int(est_end)):
                time_score = VOD_RANK_TIME_ON_AIR
            elif delta <= 0:
                time_score = VOD_RANK_TIME_POST
            elif delta <= 900:
                time_score = VOD_RANK_TIME_IMMINENT
            elif delta <= 3600:
                time_score = VOD_RANK_TIME_SOON
            elif delta <= 7200:
                time_score = VOD_RANK_TIME_APPROACHING
            elif delta <= 21600:
                time_score = VOD_RANK_TIME_NEAR
            elif delta <= 43200:
                time_score = VOD_RANK_TIME_DAY
            else:
                time_score = VOD_RANK_TIME_FAR

    if channel_pending <= 2:
        channel_score = VOD_RANK_CH_UNDER
    elif channel_pending <= 5:
        channel_score = VOD_RANK_CH_LOW
    elif channel_pending <= 15:
        channel_score = VOD_RANK_CH_MED
    elif channel_pending <= 30:
        channel_score = VOD_RANK_CH_HIGH
    else:
        channel_score = VOD_RANK_CH_SATURATED

    last_checked = item.get("mpd_last_checked_at")
    if not last_checked or (now - int(last_checked)) >= 3600:
        starve_score = VOD_RANK_STARVE_NEVER_OR_1H
    elif (now - int(last_checked)) >= 1800:
        starve_score = VOD_RANK_STARVE_30M
    elif (now - int(last_checked)) >= 600:
        starve_score = VOD_RANK_STARVE_10M
    elif (now - int(last_checked)) >= 300:
        starve_score = VOD_RANK_STARVE_5M
    else:
        starve_score = 0

    order = _clamped_order(str(item.get("program_id") or ""), slot_total)
    if order <= 1:
        order_score = VOD_RANK_ORDER_FIRST
    elif order <= 3:
        order_score = VOD_RANK_ORDER_EARLY
    elif order <= 5:
        order_score = VOD_RANK_ORDER_MID
    elif order <= 10:
        order_score = VOD_RANK_ORDER_LATE
    else:
        order_score = VOD_RANK_ORDER_TAIL

    ts = item.get("timeshift_available")
    timeshift_score = VOD_RANK_TIMESHIFT_URGENT if ts is False else 0

    attempts = int(item.get("mpd_attempts") or 0)
    if attempts >= 10:
        fail_penalty = VOD_RANK_FAIL_10
    elif attempts >= 5:
        fail_penalty = VOD_RANK_FAIL_5
    elif attempts >= 3:
        fail_penalty = VOD_RANK_FAIL_3
    elif attempts >= 1:
        fail_penalty = VOD_RANK_FAIL_1
    else:
        fail_penalty = 0

    if global_pending > 200:
        time_mod = 0.70
    elif global_pending > 100:
        time_mod = 0.85
    else:
        time_mod = 1.0

    return (
        time_score * time_mod
        + channel_score
        + starve_score
        + order_score
        + timeshift_score
        + fail_penalty
    )


def is_vod_program_urgent(
    item: Dict[str, Any], now: int, slot_total: int = 0
) -> bool:
    slots = _get_slot_refs(item)
    active = _active_slot(slots, now)
    if not active:
        return False
    if _is_program_gated_by_order(active, item, now, slot_total):
        return False
    est_air, est_end = _estimate_prog_window_in_slot(active, item, slot_total)
    if est_air is None:
        return False
    delta = int(est_air) - now
    if delta <= 0 and (est_end is None or now < int(est_end)):
        return True
    if 0 < delta <= VOD_URGENT_WINDOW_SEC:
        return True
    return False


def compute_vod_budget(global_pending: int) -> int:
    if global_pending <= VOD_BUDGET_TIER_SMALL:
        return global_pending
    if global_pending <= 100:
        return VOD_BUDGET_TIER_MED
    if global_pending <= 200:
        return VOD_BUDGET_TIER_LARGE
    return VOD_BUDGET_TIER_HUGE


# ---------------------------------------------------------------------------
# Formatters
# ---------------------------------------------------------------------------

def _fmt_eta(next_try_at: Optional[int], now: int) -> str:
    if next_try_at is None:
        return "—"
    next_i = int(next_try_at)
    if next_i <= now:
        return "**Ready now**"
    diff = next_i - now
    if diff < 60:
        rel = f"{diff}s"
    elif diff < 3600:
        rel = f"{diff // 60}m"
    elif diff < 86400:
        rel = f"{diff // 3600}h {(diff % 3600) // 60}m"
    else:
        rel = f"{diff // 86400}d"
    abs_str = datetime.datetime.fromtimestamp(next_i, tz=JST).strftime("%H:%M")
    if diff >= 86400:
        abs_str = datetime.datetime.fromtimestamp(next_i, tz=JST).strftime("%m-%d %H:%M")
    return f"~{abs_str} JST ({rel})"


def _slot_status_icon(start_at, end_at, now: int) -> str:
    if not start_at:
        return "❓"
    s = int(start_at)
    e = int(end_at) if end_at else None
    if s <= now and (e is None or now < e):
        return "🔥"
    if s <= now and e is not None and now >= e:
        return "⏱️"
    delta = s - now
    if delta <= 900:
        return "⚡"
    if delta <= 3600:
        return "🕐"
    if delta <= 7200:
        return "📆"
    if delta <= 21600:
        return "📅"
    return "🗓️"


def _format_slot_refs(slots: List[Dict[str, Any]], now: int) -> str:
    if not slots:
        return "—"
    now_dt = datetime.datetime.fromtimestamp(now, tz=JST)
    parts: List[str] = []
    for s in sorted(slots, key=lambda x: (x.get("start_at") or 9999999999)):
        start_at = s.get("start_at")
        end_at = s.get("end_at")
        icon = _slot_status_icon(start_at, end_at, now)

        st = ""
        en = ""
        s_dt = None
        if start_at:
            s_dt = datetime.datetime.fromtimestamp(int(start_at), tz=JST)
            st = s_dt.strftime("%H:%M") if s_dt.date() == now_dt.date() else s_dt.strftime("%m/%d %H:%M")
        if end_at:
            e_dt = datetime.datetime.fromtimestamp(int(end_at), tz=JST)
            if s_dt and s_dt.date() == e_dt.date():
                en = e_dt.strftime("%H:%M")
            else:
                en = e_dt.strftime("%H:%M") if e_dt.date() == now_dt.date() else e_dt.strftime("%m/%d %H:%M")

        if st and en:
            parts.append(f"{icon} {st}–{en}")
        elif st:
            parts.append(f"{icon} {st}")
    return ", ".join(parts) if parts else "—"


def _is_time_abandoned(slots: List[Dict[str, Any]], now: int) -> bool:
    latest_end = _latest_slot_end(slots)
    return bool(latest_end and now > latest_end + VOD_END_GRACE_SEC)


def _classify_program_status(
    item: Dict[str, Any],
    now: int,
    slots: Optional[List[Dict[str, Any]]] = None,
    slot_total: int = 0,
    known_kids: Optional[Set[str]] = None,
) -> Tuple[str, str]:
    if slots is None:
        slots = _get_slot_refs(item)
    kids = normalize_kids_list(item.get("kids"))
    if kids:
        if known_kids is not None and set(kids).issubset(known_kids):
            return ("✅", "Key Ready")
        return ("🔑", "KID Only")
    time_ab = _is_time_abandoned(slots, now)
    if time_ab:
        return ("⛔", "Grace passed")
    if is_vod_program_urgent(item, now, slot_total):
        return ("🔥", "Urgent")
    nxt = item.get("next_mpd_try_at")
    if nxt is not None and int(nxt) > now:
        return ("⏳", "Throttled")
    return ("⚡", "Ready")


# ---------------------------------------------------------------------------
# Kurasi & load/save
# ---------------------------------------------------------------------------

def curate_queue(source_batches: List[List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """Dedup by channel_id:program_id. Setiap program punya list `slots` (bisa rerun)."""
    by_key: Dict[str, Dict[str, Any]] = {}
    raw_total = 0
    now = now_ts()

    for batch in source_batches:
        for t in batch or []:
            raw_total += 1
            cid = str(t.get("channel_id") or "").strip()
            pid = str(t.get("program_id") or "").strip()
            if is_skipped_channel(cid) or not pid:
                continue

            key = f"{cid}:{pid}"
            prev = by_key.get(key) or {}

            kids = union_kids(t.get("kids") or [], prev.get("kids") or [])
            reason = str(t.get("reason") or prev.get("reason") or "belum dapat key").strip()

            t_slot_refs = _get_slot_refs(t)
            if not t_slot_refs:
                t_slot_refs = [{
                    "slot_id": str(t.get("slot_id") or "").strip(),
                    "slot_title": str(t.get("slot_title") or "").strip(),
                    "start_at": int(t["start_at"]) if t.get("start_at") else None,
                    "end_at": int(t["end_at"]) if t.get("end_at") else None,
                }]

            prev_slots = _get_slot_refs(prev)
            prev_slot_ids = {str(s.get("slot_id") or "") for s in prev_slots if s.get("slot_id")}
            new_slot_added = False
            for sr in t_slot_refs:
                sid = str(sr.get("slot_id") or "")
                if sid and sid not in prev_slot_ids:
                    new_slot_added = True
                    break

            slots = _merge_slot_refs(prev_slots, t_slot_refs, now)

            prev_attempts = prev.get("mpd_attempts")
            new_attempts = t.get("mpd_attempts")
            attempts = int(new_attempts) if new_attempts is not None else int(prev_attempts or 0)

            prev_abandoned = prev.get("mpd_abandoned")
            new_abandoned = t.get("mpd_abandoned")
            abandoned = bool(new_abandoned) if new_abandoned is not None else bool(prev_abandoned or False)

            prev_next = prev.get("next_mpd_try_at")
            new_next = t.get("next_mpd_try_at")
            next_try = new_next if new_next is not None else prev_next

            prev_last = prev.get("mpd_last_checked_at")
            new_last = t.get("mpd_last_checked_at")
            last_checked = new_last if new_last is not None else prev_last

            last_err = t.get("mpd_last_err") or prev.get("mpd_last_err")
            del_status = str(t.get("delete_status") or prev.get("delete_status") or "").strip()

            prev_glct = prev.get("grace_last_chance_tried")
            new_glct = t.get("grace_last_chance_tried")
            glct = bool(new_glct) if new_glct is not None else bool(prev_glct or False)

            prev_ts = prev.get("timeshift_available")
            new_ts = t.get("timeshift_available")
            ts_avail = new_ts if new_ts is not None else prev_ts

            if new_slot_added and not kids:
                attempts = 0
                abandoned = False
                next_try = None
                last_checked = None
                last_err = None
                del_status = ""
                glct = False

            if not kids:
                time_ab = _is_time_abandoned(slots, now)
                if time_ab:
                    abandoned = True
                    next_try = None
                elif abandoned:
                    abandoned = False
                    next_try = None

                if next_try is None and not abandoned and slots:
                    nt = compute_initial_vod_next_try_at(now, slots)
                    next_try = nt
                    if nt is None:
                        abandoned = True

            item: Dict[str, Any] = {
                "channel_id": cid,
                "program_id": pid,
                "program_title": str(t.get("program_title") or prev.get("program_title") or "").strip(),
                "slots": slots,
                "reason": reason,
                "mpd_attempts": attempts,
                "next_mpd_try_at": next_try,
                "mpd_abandoned": abandoned,
                "mpd_last_checked_at": int(last_checked) if last_checked else None,
            }
            if kids:
                item["kids"] = kids
            if del_status:
                item["delete_status"] = del_status
            if last_err:
                item["mpd_last_err"] = last_err
            if glct:
                item["grace_last_chance_tried"] = True
            if ts_avail is not None:
                item["timeshift_available"] = bool(ts_avail)

            if key in by_key:
                prev_kids_len = len(normalize_kids_list(prev.get("kids")))
                by_key.pop(key)
                dbg(
                    f"antrean duplikat {key}: kids lama={prev_kids_len} baru={len(kids)}, "
                    f"slots={len(slots)}, attempts={attempts}, abandoned={abandoned}"
                )
            by_key[key] = item

    dbg(f"kurasi antrean: {raw_total} entri -> {len(by_key)} unik")
    return by_key


def load_queue_state(path: str) -> Dict[str, Dict[str, Any]]:
    data = load_json(path, {})
    now = now_ts()

    if isinstance(data, dict) and isinstance(data.get("items"), dict):
        items = data["items"]
        out: Dict[str, Dict[str, Any]] = {}
        for k, v in items.items():
            if not isinstance(v, dict):
                continue
            if "channel_id" not in v or "program_id" not in v:
                continue
            if "kids" in v:
                v["kids"] = normalize_kids_list(v["kids"])

            if "slots" not in v:
                v["slots"] = _get_slot_refs(v)
                v.pop("airings", None)
                v.pop("start_at", None)
                v.pop("end_at", None)
                v.pop("slot_id", None)
                v.pop("slot_title", None)

            if "mpd_attempts" not in v:
                v["mpd_attempts"] = 0
            if "mpd_abandoned" not in v:
                v["mpd_abandoned"] = False
            if "mpd_last_checked_at" not in v:
                v["mpd_last_checked_at"] = None
            if "next_mpd_try_at" not in v:
                v["next_mpd_try_at"] = None

            kids = normalize_kids_list(v.get("kids"))
            slots = v.get("slots") or []
            if not kids:
                time_ab = _is_time_abandoned(slots, now)
                if time_ab:
                    v["mpd_abandoned"] = True
                    v["next_mpd_try_at"] = None
                else:
                    if v.get("mpd_abandoned"):
                        v["mpd_abandoned"] = False
                        v["next_mpd_try_at"] = None
                    if v.get("next_mpd_try_at") is None and not v["mpd_abandoned"] and slots:
                        nt = compute_initial_vod_next_try_at(now, slots)
                        v["next_mpd_try_at"] = nt
                        if nt is None:
                            v["mpd_abandoned"] = True

            out[k] = v
        return out

    if isinstance(data, dict):
        return curate_queue([list(data.values())])
    if isinstance(data, list):
        return curate_queue([data])
    return {}


def save_queue_state(
    path: str,
    date_str: str,
    queue_map: Dict[str, Dict[str, Any]],
    extra_meta: Optional[Dict[str, Any]] = None,
) -> None:
    now = now_ts()
    items_with_kids = sum(1 for v in queue_map.values() if isinstance(v, dict) and v.get("kids"))
    marked_for_delete = sum(
        1 for v in queue_map.values()
        if isinstance(v, dict) and v.get("delete_status") == PENDING_DELETE_TAG
    )
    abandoned_count = sum(
        1 for v in queue_map.values()
        if isinstance(v, dict)
        and not v.get("kids")
        and _is_time_abandoned(_get_slot_refs(v), now)
    )
    throttled_count = sum(
        1 for v in queue_map.values()
        if isinstance(v, dict)
        and not v.get("kids")
        and not _is_time_abandoned(_get_slot_refs(v), now)
        and (v.get("next_mpd_try_at") or 0) > now
    )
    total_attempts = sum(
        int(v.get("mpd_attempts") or 0) for v in queue_map.values() if isinstance(v, dict)
    )
    meta = {
        "date": date_str,
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "remaining": len(queue_map),
        "items_with_saved_kids": items_with_kids,
        "marked_for_delete": marked_for_delete,
        "mpd_abandoned": abandoned_count,
        "currently_throttled": throttled_count,
        "total_mpd_attempts": total_attempts,
    }
    if extra_meta:
        meta.update(extra_meta)
    save_json(path, {
        "__meta__": meta,
        "items": queue_map,
    })


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def write_pending_report(
    md_path: str,
    queue_map: Dict[str, Dict[str, Any]],
    date_str: str,
    channel_keys: Optional[Dict[str, List[Dict[str, str]]]] = None,
) -> None:
    now = now_ts()
    known_by_ch: Optional[Dict[str, Set[str]]] = None
    if channel_keys is not None:
        known_by_ch = {
            cid: {k["kid"] for k in ks if isinstance(k, dict) and k.get("kid")}
            for cid, ks in channel_keys.items()
        }

    slot_counts: Counter = Counter()
    for qkey, item in queue_map.items():
        if not isinstance(item, dict):
            continue
        if is_skipped_channel(item.get("channel_id")):
            continue
        cid = str(item.get("channel_id") or "").strip()
        seen_sids = set()
        for sref in _get_slot_refs(item):
            sid = sref.get("slot_id") or ""
            if sid and sid not in seen_sids:
                slot_counts[(cid, sid)] += 1
                seen_sids.add(sid)

    key_ready_count = 0
    kid_only_count = 0
    abandoned_count = 0
    urgent_count = 0
    ready_count = 0
    throttled_count = 0
    total_attempts = 0
    eligible_by_channel: Counter = Counter()
    eligible_count = 0

    all_items: List[Tuple[str, Dict[str, Any]]] = []
    for qkey, item in queue_map.items():
        if not isinstance(item, dict):
            continue
        if is_skipped_channel(item.get("channel_id")):
            continue
        all_items.append((qkey, item))
        total_attempts += int(item.get("mpd_attempts") or 0)

        cid = str(item.get("channel_id") or "").strip()
        kids = normalize_kids_list(item.get("kids"))
        if kids:
            ch_known = known_by_ch.get(cid, set()) if known_by_ch is not None else None
            if ch_known is not None and set(kids).issubset(ch_known):
                key_ready_count += 1
            else:
                kid_only_count += 1
            continue

        slots = _get_slot_refs(item)
        if _is_time_abandoned(slots, now):
            abandoned_count += 1
            continue

        nxt = item.get("next_mpd_try_at")
        if nxt is not None and int(nxt) > now:
            throttled_count += 1
            continue

        eligible_by_channel[cid] += 1
        eligible_count += 1

    global_pending = eligible_count
    budget = compute_vod_budget(global_pending)

    for qkey, item in all_items:
        kids = normalize_kids_list(item.get("kids"))
        if kids:
            continue
        slots = _get_slot_refs(item)
        if _is_time_abandoned(slots, now):
            continue
        nxt = item.get("next_mpd_try_at")
        if nxt is not None and int(nxt) > now:
            continue

        cid = str(item.get("channel_id") or "").strip()
        active = _active_slot(slots, now)
        sid_a = (active.get("slot_id") or "") if active else ""
        slot_total = slot_counts.get((cid, sid_a), 0)

        if is_vod_program_urgent(item, now, slot_total):
            urgent_count += 1
        else:
            ready_count += 1

    estimated_processed = urgent_count + min(budget, ready_count)

    grouped: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    for qkey, item in all_items:
        cid = str(item.get("channel_id") or "-").strip()
        grouped.setdefault(cid, []).append((qkey, item))

    grace_min = int(VOD_END_GRACE_SEC // 60)

    lines: List[str] = [
        "# Laporan Sisa Antrean (Pending Report)",
        "",
        f"- **Tanggal Target:** `{date_str}`",
        f"- **Update Terakhir:** `{fmt_jst(now)}`",
        f"- **Total Channel:** {len(grouped)}",
        f"- **Total Program di Queue:** {len(all_items)}",
        f"- **Total Punya KID (menunggu key):** {kid_only_count}",
        f"- **Total Key Ready di Store:** {key_ready_count}",
        "",
        "## Ringkasan Status",
        "",
        "| Kategori | Jumlah | Keterangan |",
        "|---|---:|---|",
        f"| ✅ Key Ready | {key_ready_count} | Semua KID ada di channel_keys |",
        f"| 🔑 KID Only | {kid_only_count} | Punya KID, key `k` belum lengkap |",
        f"| ⛔ Abandoned | {abandoned_count} | Grace lewat |",
        f"| 🔥 Urgent (eligible) | {urgent_count} | Est. on-air / ≤30m |",
        f"| ⚡ Ready (eligible) | {ready_count} | Siap dicek MPD |",
        f"| ⏳ Throttled | {throttled_count} | Menunggu next_try |",
        "",
        f"- **Total MPD attempts:** {total_attempts}",
        f"- **Antrian MPD aktif:** {global_pending} (urgent: {urgent_count}, ready: {ready_count})",
        f"- **Budget adaptive:** {budget}",
        f"- **Estimasi diproses run berikutnya:** {estimated_processed}",
        "",
        f"> **Catatan:** Grace period = **{grace_min} menit** setelah `end_at` slot terakhir. "
        "Urgency berdasarkan estimasi window program di slot aktif (order × avg durasi). "
        "KID solved berlaku untuk semua slot. "
        "Tanggal ditampilkan (`MM/DD`) jika slot bukan hari ini (JST).",
        "",
    ]

    if not grouped:
        lines.append("Semua program sudah mendapatkan key (`0` item tersisa).")
    else:
        for cid in sorted(grouped.keys()):
            programs = grouped[cid]
            ch_known = known_by_ch.get(cid, set()) if known_by_ch is not None else None
            lines.extend([
                "---",
                "",
                f"## Channel: `{cid}` ({len(programs)} program)",
                "",
                "| No | Program | Slots | KIDs | Score | Try | Next Try | Status |",
                "|---:|---|---|---:|---:|---:|---|---|",
            ])

            programs_sorted = sorted(
                programs,
                key=lambda x: _parse_program_order(str(x[1].get("program_id") or "")),
            )

            for idx, (qkey, prog) in enumerate(programs_sorted, start=1):
                pid = str(prog.get("program_id") or "-")
                ptitle = str(prog.get("program_title") or "-").replace("|", "/").replace("\n", " ").strip()
                kids_cnt = len(normalize_kids_list(prog.get("kids")))
                attempts_p = int(prog.get("mpd_attempts") or 0)
                slots = _get_slot_refs(prog)
                slots_str = _format_slot_refs(slots, now)

                active = _active_slot(slots, now)
                sid_a = (active.get("slot_id") or "") if active else ""
                slot_total = slot_counts.get((cid, sid_a), 0)

                icon, label = _classify_program_status(prog, now, slots, slot_total, known_kids=ch_known)

                is_ab = _is_time_abandoned(slots, now)

                if kids_cnt > 0 or is_ab:
                    score_str = "—"
                else:
                    sc = score_vod_slot(prog, eligible_by_channel.get(cid, 0), global_pending, now, slot_total)
                    score_str = f"{sc:.1f}"

                if kids_cnt > 0 or is_ab:
                    eta_str = "—"
                else:
                    eta_str = _fmt_eta(prog.get("next_mpd_try_at"), now)

                lines.append(
                    f"| {idx} | `{pid}` {ptitle} | {slots_str} | {kids_cnt} | "
                    f"{score_str} | {attempts_p} | {eta_str} | {icon} {label} |"
                )
            lines.append("")

    parent = os.path.dirname(md_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    dbg(f"pending report ditulis -> {md_path} ({len(all_items)} item)")