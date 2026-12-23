#!/usr/bin/env python3
"""Archive mechanism: auto-archive stale VOD program KIDs & restore."""

import datetime
import os
from typing import Any, Dict, List, Optional, Set

from abema_config import ARCHIVE_GRACE_SEC, JST
from abema_utils import dbg, load_json, now_ts, save_json


def _archive_date_str(ts: int) -> str:
    return datetime.datetime.fromtimestamp(int(ts), tz=JST).strftime("%Y%m%d")


def _archive_file_path(archive_dir: str, date_str: str) -> str:
    return os.path.join(archive_dir, f"{date_str}.json")


def archive_entry(
    archive_dir: str,
    key: str,
    entry: Dict[str, Any],
    archived_at: int,
    archive_date_ts: int,
) -> Optional[str]:
    """Tulis 1 entry ke file arsip archive/YYYYMMDD.json."""
    if not archive_dir:
        return None
    os.makedirs(archive_dir, exist_ok=True)
    date_str = _archive_date_str(archive_date_ts)
    path = _archive_file_path(archive_dir, date_str)

    data = load_json(path, {})
    if not isinstance(data, dict):
        data = {}
    programs = data.get("programs")
    if not isinstance(programs, dict):
        programs = {}
    data["programs"] = programs

    if key in programs:
        dbg(f"archive: {key} sudah ada di {path}, skip")
        return path

    archived_entry = dict(entry)
    archived_entry["archived_at"] = archived_at
    programs[key] = archived_entry

    meta = data.get("__meta__") or {}
    meta["archive_date"] = date_str
    meta["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    meta["count"] = len(programs)
    total_kids = 0
    for v in programs.values():
        if isinstance(v, dict):
            total_kids += len(v.get("kids") or [])
    meta["total_kids"] = total_kids
    data["__meta__"] = meta

    save_json(path, data)
    return path


def lookup_archived(
    archive_dir: str, cid: str, pid: str
) -> Optional[List[Dict[str, str]]]:
    """Cari entry program di arsip. Return full keys list atau None."""
    if not archive_dir or not os.path.isdir(archive_dir):
        return None
    key = f"{cid}:{pid}"
    try:
        files = sorted(os.listdir(archive_dir), reverse=True)
    except Exception:
        return None
    for fname in files:
        if not fname.endswith(".json"):
            continue
        path = os.path.join(archive_dir, fname)
        try:
            data = load_json(path, {})
        except Exception:
            continue
        programs = data.get("programs", {}) if isinstance(data, dict) else {}
        if key in programs:
            entry = programs[key]
            kids = entry.get("kids") or []
            valid = [
                {"kid": k["kid"], "k": k.get("k", ""), "kty": k.get("kty", "oct")}
                for k in kids
                if isinstance(k, dict) and k.get("kid") and k.get("k")
            ]
            if valid:
                dbg(f"archive lookup: {key} ditemukan di {fname} ({len(valid)} key)")
                return valid
    return None


def update_tracking_from_schedule(
    program_tracking: Dict[str, Dict[str, Any]],
    schedule_tasks: List[Dict[str, Any]],
    now: Optional[int] = None,
) -> int:
    if now is None:
        now = now_ts()
    by_prog: Dict[str, List[int]] = {}
    for t in schedule_tasks or []:
        if not isinstance(t, dict):
            continue
        cid = str(t.get("channel_id") or "").strip()
        pid = str(t.get("program_id") or "").strip()
        if not cid or not pid:
            continue
        end_at = t.get("end_at")
        if end_at:
            by_prog.setdefault(f"{cid}:{pid}", []).append(int(end_at))

    updated = 0
    for key, ends in by_prog.items():
        entry = program_tracking.get(key)
        if entry is None:
            continue
        max_end = max(ends)
        old_end = int(entry.get("last_slot_end") or 0)
        if max_end > old_end:
            entry["last_slot_end"] = max_end
            updated += 1
        entry["last_seen"] = now

    dbg(f"update_tracking_from_schedule: {updated} entries updated")
    return updated


def record_program_kids(
    program_tracking: Dict[str, Dict[str, Any]],
    channel_id: str,
    program_id: str,
    full_keys: List[Dict[str, str]],
    last_slot_end: Optional[int],
    now: Optional[int] = None,
) -> None:
    """Record full keys yang didapat untuk program."""
    if not full_keys:
        return
    if now is None:
        now = now_ts()
    key = f"{channel_id}:{program_id}"
    entry = program_tracking.get(key)
    if entry is None:
        entry = {
            "channel_id": channel_id,
            "program_id": program_id,
            "kids": [],
            "last_slot_end": last_slot_end,
            "first_seen": now,
            "last_seen": now,
        }
        program_tracking[key] = entry
    else:
        entry["last_seen"] = now
        if last_slot_end:
            cur = entry.get("last_slot_end")
            if cur is None or int(last_slot_end) > int(cur):
                entry["last_slot_end"] = int(last_slot_end)

    existing = entry.get("kids") or []
    by_kid = {k["kid"]: k for k in existing if isinstance(k, dict) and k.get("kid")}
    for k in full_keys:
        if isinstance(k, dict) and k.get("kid") and k.get("k"):
            by_kid[k["kid"]] = {
                "kid": k["kid"],
                "k": k.get("k", ""),
                "kty": k.get("kty", "oct"),
            }
    entry["kids"] = list(by_kid.values())


def cleanup_stale_programs(
    program_tracking: Dict[str, Dict[str, Any]],
    queue_pids: Set[str],
    tomorrow_pids: Set[str],
    channel_keys: Dict[str, List[Dict[str, str]]],
    existing_pl_map: Dict[str, Dict[str, Any]],
    archive_dir: str,
    now: Optional[int] = None,
    grace_sec: int = ARCHIVE_GRACE_SEC,
) -> Dict[str, Any]:
    """Archive program_tracking entries yang stale. Hanya full key yang diarsip."""
    if now is None:
        now = now_ts()

    today_dt = datetime.datetime.fromtimestamp(now, tz=JST).date()
    today_start = int(datetime.datetime.combine(today_dt, datetime.time.min, tzinfo=JST).timestamp())
    today_end = today_start + 86400
    tomorrow_end = today_end + 86400

    stats: Dict[str, Any] = {
        "archived": 0,
        "removed_no_kids": 0,
        "kept": 0,
        "files": set(),
        "removed_kids": 0,
        "removed_by_channel": {},
    }

    for key in list(program_tracking.keys()):
        entry = program_tracking.get(key)
        if not isinstance(entry, dict):
            continue
        cid = str(entry.get("channel_id") or key.split(":")[0])
        pid = str(entry.get("program_id") or key.split(":")[-1])
        last_slot_end = entry.get("last_slot_end")

        in_today = pid in queue_pids
        if last_slot_end and today_start <= int(last_slot_end) < today_end:
            in_today = True

        in_tomorrow = pid in tomorrow_pids
        if last_slot_end and today_end <= int(last_slot_end) < tomorrow_end:
            in_tomorrow = True

        if in_today or in_tomorrow:
            stats["kept"] += 1
            continue

        if not last_slot_end:
            stats["kept"] += 1
            continue

        if now < int(last_slot_end) + grace_sec:
            stats["kept"] += 1
            continue

        kids = entry.get("kids") or []
        kids_full = [k for k in kids if isinstance(k, dict) and k.get("kid") and k.get("k")]

        if kids_full:
            path = archive_entry(archive_dir, key, entry, now, int(last_slot_end))
            if path:
                stats["files"].add(path)
            stats["archived"] += 1
        else:
            stats["removed_no_kids"] += 1

        if kids_full:
            kid_set = {k["kid"] for k in kids_full}
            old = channel_keys.get(cid) or []
            new = [k for k in old if k.get("kid") not in kid_set]
            removed = len(old) - len(new)
            if removed > 0:
                channel_keys[cid] = new
                stats["removed_kids"] += removed
                stats["removed_by_channel"].setdefault(cid, set()).update(kid_set)

        del program_tracking[key]

    for cid, kid_set in (stats["removed_by_channel"] or {}).items():
        pl_entry = existing_pl_map.get(cid)
        if not pl_entry:
            continue
        old_keys = pl_entry.get("keys") or []
        new_keys = [k for k in old_keys if k.get("kid") not in kid_set]
        pl_entry["keys"] = new_keys
        pl_entry["kids"] = {k["kid"] for k in new_keys if k.get("kid")}

    dbg(
        f"cleanup archive: archived={stats['archived']} no_kids={stats['removed_no_kids']} "
        f"kept={stats['kept']} removed_kids={stats['removed_kids']} files={len(stats['files'])}"
    )
    return stats