#!/usr/bin/env python3
"""Archive mechanism: auto-archive stale VOD & live/orphan KIDs & restore."""

import datetime
import os
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

from abema_channel import is_preserved_news_channel
from abema_config import ARCHIVE_GRACE_SEC, JST, LIVE_KEY_TTL_SEC
from abema_utils import clean_key, dbg, load_json, now_ts, save_json

_ARCHIVE_CACHE_LOCK = threading.Lock()
_ARCHIVE_INDEX_CACHE: Dict[str, Tuple[Tuple[Tuple[str, int, int], ...], Dict[str, List[Dict[str, str]]]]] = {}


def _archive_date_str(ts: int) -> str:
    return datetime.datetime.fromtimestamp(int(ts), tz=JST).strftime("%Y%m%d")


def _archive_file_path(archive_dir: str, date_str: str) -> str:
    return os.path.join(archive_dir, f"{date_str}.json")


def _valid_full_keys(raw_kids: Any) -> List[Dict[str, str]]:
    if not isinstance(raw_kids, list):
        return []
    out: List[Dict[str, str]] = []
    seen: Set[str] = set()
    for k in raw_kids:
        ck = clean_key(k)
        if ck and ck["kid"] not in seen:
            seen.add(ck["kid"])
            out.append(ck)
    return out


def _merge_archived_entry(
    programs: Dict[str, Any],
    key: str,
    entry: Dict[str, Any],
    archived_at: int,
) -> bool:
    """Gabungkan 1 entry arsip ke dict programs (union by kid). Return True jika ada perubahan."""
    new_kids = _valid_full_keys(entry.get("kids") or [])
    if not new_kids:
        return False

    existing = programs.get(key)
    if not isinstance(existing, dict):
        archived_entry = dict(entry)
        archived_entry["kids"] = new_kids
        archived_entry["archived_at"] = archived_at
        programs[key] = archived_entry
        return True

    old_kids = _valid_full_keys(existing.get("kids") or [])
    by_kid: Dict[str, Dict[str, str]] = {k["kid"]: k for k in new_kids}
    changed = len(old_kids) != len(by_kid)
    for ok in old_kids:
        if ok["kid"] not in by_kid:
            by_kid[ok["kid"]] = ok
        elif by_kid[ok["kid"]]["k"] != ok["k"]:
            changed = True

    merged_kids = list(by_kid.values())
    if not changed and len(merged_kids) == len(old_kids):
        return False

    updated = dict(existing)
    updated["kids"] = merged_kids
    updated["archived_at"] = archived_at

    new_lse = entry.get("last_slot_end")
    old_lse = updated.get("last_slot_end")
    if new_lse and (not old_lse or int(new_lse) > int(old_lse)):
        updated["last_slot_end"] = int(new_lse)

    new_ls = entry.get("last_seen")
    old_ls = updated.get("last_seen")
    if new_ls and (not old_ls or int(new_ls) > int(old_ls)):
        updated["last_seen"] = int(new_ls)

    new_fs = entry.get("first_seen")
    old_fs = updated.get("first_seen")
    if new_fs and (not old_fs or int(new_fs) < int(old_fs)):
        updated["first_seen"] = int(new_fs)

    programs[key] = updated
    return True


def _refresh_archive_meta(data: Dict[str, Any], date_str: str, programs: Dict[str, Any]) -> None:
    meta = data.get("__meta__") if isinstance(data.get("__meta__"), dict) else {}
    meta["archive_date"] = date_str
    meta["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    meta["count"] = len(programs)
    total_kids = 0
    for v in programs.values():
        if isinstance(v, dict):
            total_kids += len(_valid_full_keys(v.get("kids") or []))
    meta["total_kids"] = total_kids
    data["__meta__"] = meta


def archive_entry(
    archive_dir: str,
    key: str,
    entry: Dict[str, Any],
    archived_at: int,
    archive_date_ts: int,
) -> Optional[str]:
    """Tulis/gabungkan 1 entry ke file arsip archive/YYYYMMDD.json."""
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

    if not _merge_archived_entry(programs, key, entry, archived_at):
        dbg(f"archive: {key} tidak ada kid baru di {path}, skip")
        return path

    _refresh_archive_meta(data, date_str, programs)
    save_json(path, data)
    return path


def archive_entries_batch(
    archive_dir: str,
    items: List[Tuple[str, Dict[str, Any], int]],
    archived_at: int,
) -> Set[str]:
    """Tulis banyak entry arsip sekaligus (1x write per file tanggal)."""
    written_files: Set[str] = set()
    if not archive_dir or not items:
        return written_files

    os.makedirs(archive_dir, exist_ok=True)
    by_date: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    for key, entry, date_ts in items:
        dstr = _archive_date_str(date_ts)
        by_date.setdefault(dstr, []).append((key, entry))

    for date_str, entries in sorted(by_date.items()):
        path = _archive_file_path(archive_dir, date_str)
        data = load_json(path, {})
        if not isinstance(data, dict):
            data = {}
        programs = data.get("programs")
        if not isinstance(programs, dict):
            programs = {}
        data["programs"] = programs

        dirty = False
        for key, entry in entries:
            if _merge_archived_entry(programs, key, entry, archived_at):
                dirty = True

        if dirty:
            _refresh_archive_meta(data, date_str, programs)
            save_json(path, data)
            written_files.add(path)

    return written_files


def _load_archive_index(archive_dir: str) -> Dict[str, List[Dict[str, str]]]:
    abs_dir = os.path.abspath(archive_dir)
    if not os.path.isdir(abs_dir):
        return {}

    try:
        json_files = sorted(
            (f for f in os.listdir(abs_dir) if f.endswith(".json")),
            reverse=True,
        )
        sig_list: List[Tuple[str, int, int]] = []
        for fname in json_files:
            st = os.stat(os.path.join(abs_dir, fname))
            sig_list.append((fname, st.st_mtime_ns, st.st_size))
        sig = tuple(sig_list)
    except Exception:
        return {}

    with _ARCHIVE_CACHE_LOCK:
        cached = _ARCHIVE_INDEX_CACHE.get(abs_dir)
        if cached and cached[0] == sig:
            return cached[1]

    index: Dict[str, List[Dict[str, str]]] = {}
    # Iterasi terbaru -> terlama: key dari file terbaru menang untuk kid yang sama
    for fname, _mt, _sz in sig:
        path = os.path.join(abs_dir, fname)
        try:
            data = load_json(path, {})
        except Exception:
            continue
        programs = data.get("programs", {}) if isinstance(data, dict) else {}
        if not isinstance(programs, dict):
            continue
        for pkey, entry in programs.items():
            if not isinstance(entry, dict):
                continue
            valid = _valid_full_keys(entry.get("kids") or [])
            if not valid:
                continue
            if pkey not in index:
                index[pkey] = valid
            else:
                seen = {k["kid"] for k in index[pkey]}
                for vk in valid:
                    if vk["kid"] not in seen:
                        index[pkey].append(vk)
                        seen.add(vk["kid"])

    with _ARCHIVE_CACHE_LOCK:
        _ARCHIVE_INDEX_CACHE[abs_dir] = (sig, index)
    return index


def lookup_archived(
    archive_dir: str, cid: str, pid: str
) -> Optional[List[Dict[str, str]]]:
    """Cari entry program di arsip (dengan cache in-memory). Return full keys list atau None."""
    if not archive_dir or not os.path.isdir(archive_dir):
        return None
    key = f"{cid}:{pid}"
    index = _load_archive_index(archive_dir)
    found = index.get(key)
    if found:
        dbg(f"archive lookup: {key} ditemukan ({len(found)} key)")
        return [dict(k) for k in found]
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
    valid_new = _valid_full_keys(full_keys)
    if not valid_new:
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
            "last_slot_end": int(last_slot_end) if last_slot_end else None,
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

    existing = _valid_full_keys(entry.get("kids") or [])
    by_kid = {k["kid"]: k for k in existing}
    for k in valid_new:
        by_kid[k["kid"]] = k
    entry["kids"] = list(by_kid.values())


def cleanup_stale_programs(
    program_tracking: Dict[str, Dict[str, Any]],
    queue_keys: Set[str],
    tomorrow_keys: Set[str],
    channel_keys: Dict[str, List[Dict[str, str]]],
    existing_pl_map: Dict[str, Dict[str, Any]],
    archive_dir: str,
    live_kids: Optional[Dict[str, Dict[str, int]]] = None,
    now: Optional[int] = None,
    grace_sec: int = ARCHIVE_GRACE_SEC,
    live_ttl_sec: int = LIVE_KEY_TTL_SEC,
    allow_live_cleanup: bool = True,
) -> Dict[str, Any]:
    """Archive program_tracking & live/orphan KID yang stale dengan reference counting."""
    if now is None:
        now = now_ts()
    if live_kids is None:
        live_kids = {}

    today_dt = datetime.datetime.fromtimestamp(now, tz=JST).date()
    today_start = int(datetime.datetime.combine(today_dt, datetime.time.min, tzinfo=JST).timestamp())
    today_end = today_start + 86400
    tomorrow_end = today_end + 86400

    stats: Dict[str, Any] = {
        "archived": 0,
        "archived_live": 0,
        "removed_no_kids": 0,
        "kept": 0,
        "protected_shared": 0,
        "files": set(),
        "removed_kids": 0,
        "removed_by_channel": {},
    }

    protected_kids: Dict[str, Set[str]] = {}
    to_expire: List[Tuple[str, str, str, Dict[str, Any]]] = []

    # 1. Klasifikasi program_tracking -> kept vs expire
    for key in list(program_tracking.keys()):
        entry = program_tracking.get(key)
        if not isinstance(entry, dict):
            continue
        k_cid, k_pid = (key.split(":", 1) + [""])[:2]
        cid = str(entry.get("channel_id") or k_cid).strip()
        pid = str(entry.get("program_id") or k_pid).strip()
        ckey = f"{cid}:{pid}"
        last_slot_end = entry.get("last_slot_end")

        keep = False
        if ckey in queue_keys or ckey in tomorrow_keys:
            keep = True
        elif last_slot_end:
            lse = int(last_slot_end)
            if today_start <= lse < tomorrow_end or now < lse + grace_sec:
                keep = True
        else:
            last_seen = entry.get("last_seen")
            if not last_seen:
                entry["last_seen"] = now
                keep = True
            elif now < int(last_seen) + live_ttl_sec:
                keep = True

        if keep:
            stats["kept"] += 1
            valid_kept = _valid_full_keys(entry.get("kids") or [])
            if valid_kept:
                protected_kids.setdefault(cid, set()).update(k["kid"] for k in valid_kept)
        else:
            to_expire.append((key, cid, pid, entry))

    # 2. Siapkan arsip & kandidat penghapusan dari program VOD yang expired
    archive_batch: List[Tuple[str, Dict[str, Any], int]] = []
    candidate_remove: Dict[str, Set[str]] = {}

    for key, cid, _pid, entry in to_expire:
        kids_full = _valid_full_keys(entry.get("kids") or [])
        date_ts = int(entry.get("last_slot_end") or entry.get("last_seen") or now)

        if kids_full:
            archived_payload = dict(entry)
            archived_payload["kids"] = kids_full
            archive_batch.append((key, archived_payload, date_ts))
            stats["archived"] += 1
            candidate_remove.setdefault(cid, set()).update(k["kid"] for k in kids_full)
        else:
            stats["removed_no_kids"] += 1

        del program_tracking[key]

    # 3. Evaluasi shared KID & stale live/orphan key di channel_keys
    remove_by_channel: Dict[str, Set[str]] = {}

    for cid in list(channel_keys.keys()):
        if is_preserved_news_channel(cid):
            continue

        prot = protected_kids.get(cid, set())
        cand_vod = candidate_remove.get(cid, set())
        ch_live_map = live_kids.setdefault(cid, {})
        ch_items = _valid_full_keys(channel_keys.get(cid) or [])
        stale_live_to_archive: List[Dict[str, str]] = []
        oldest_live_ts = now

        for item in ch_items:
            kid = item["kid"]
            if kid in prot:
                if kid in cand_vod:
                    stats["protected_shared"] += 1
                continue

            last_seen = ch_live_map.get(kid)
            if last_seen is not None and now < int(last_seen) + live_ttl_sec:
                # Masih baru terlihat di MPD live -> lindungi meski VOD lama expired
                if kid in cand_vod:
                    stats["protected_shared"] += 1
                continue

            if kid in cand_vod:
                # Sudah diarsipkan sebagai bagian dari program VOD yang expired
                if allow_live_cleanup or last_seen is None:
                    remove_by_channel.setdefault(cid, set()).add(kid)
                continue

            # Pure live / orphan key (tidak ada di program_tracking aktif maupun expired)
            if not allow_live_cleanup:
                continue

            if last_seen is None:
                # Seed awal agar migrasi pertama tidak menghapus key lama sekaligus
                ch_live_map[kid] = now
                continue

            # Sudah lewat LIVE_KEY_TTL_SEC tanpa terlihat lagi di MPD live maupun tracking
            ls_int = int(last_seen)
            if ls_int < oldest_live_ts:
                oldest_live_ts = ls_int
            stale_live_to_archive.append(item)
            remove_by_channel.setdefault(cid, set()).add(kid)

        if stale_live_to_archive:
            live_entry = {
                "channel_id": cid,
                "program_id": "__live__",
                "kids": stale_live_to_archive,
                "last_seen": oldest_live_ts,
                "first_seen": oldest_live_ts,
            }
            archive_batch.append((f"{cid}:__live__", live_entry, oldest_live_ts))
            stats["archived_live"] += len(stale_live_to_archive)

    # 4. Commit batch arsip (1x tulis per file tanggal)
    if archive_batch:
        stats["files"].update(archive_entries_batch(archive_dir, archive_batch, now))

    # 5. Terapkan penghapusan ke channel_keys, existing_pl_map, dan live_kids
    for cid, kid_set in remove_by_channel.items():
        if not kid_set:
            continue
        old = channel_keys.get(cid) or []
        new = [k for k in old if k.get("kid") not in kid_set]
        removed = len(old) - len(new)
        if removed > 0:
            if new:
                channel_keys[cid] = new
            else:
                channel_keys.pop(cid, None)
            stats["removed_kids"] += removed
            stats["removed_by_channel"].setdefault(cid, set()).update(kid_set)

        pl_entry = existing_pl_map.get(cid)
        if pl_entry:
            old_keys = pl_entry.get("keys") or []
            new_keys = [k for k in old_keys if k.get("kid") not in kid_set]
            pl_entry["keys"] = new_keys
            pl_entry["kids"] = {k["kid"] for k in new_keys if k.get("kid")}

        ch_live_map = live_kids.get(cid)
        if isinstance(ch_live_map, dict):
            for kid in kid_set:
                ch_live_map.pop(kid, None)

    # 6. Bersihkan entri stale di live_kids yang sudah tak ada di channel_keys
    if allow_live_cleanup:
        for cid in list(live_kids.keys()):
            ch_live_map = live_kids.get(cid)
            if not isinstance(ch_live_map, dict):
                live_kids.pop(cid, None)
                continue
            active_kids = {k["kid"] for k in (channel_keys.get(cid) or []) if k.get("kid")}
            for kid in list(ch_live_map.keys()):
                if kid not in active_kids and now >= int(ch_live_map[kid] or 0) + live_ttl_sec:
                    del ch_live_map[kid]
            if not ch_live_map and cid not in channel_keys:
                live_kids.pop(cid, None)

    dbg(
        f"cleanup archive: archived={stats['archived']} archived_live={stats['archived_live']} "
        f"no_kids={stats['removed_no_kids']} kept={stats['kept']} "
        f"protected_shared={stats['protected_shared']} "
        f"removed_kids={stats['removed_kids']} files={len(stats['files'])}"
    )
    return stats