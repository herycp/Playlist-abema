#!/usr/bin/env python3
"""Sinkronisasi channel live & pemrosesan antrean VOD (multi-slot)."""

import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Set, Tuple

import requests

from abema_archive import lookup_archived, record_program_kids
from abema_channel import (
    channel_display_name, is_preserved_news_channel, is_skipped_channel,
)
from abema_config import (
    CHANNELS_URL, MAX_KEYS_PER_CHANNEL, VOD_END_GRACE_SEC, VOD_PER_CHANNEL_CAP,
)
from abema_media import (
    ensure_media_auth, extract_kids_from_mpd_url, fetch_license_bulk_or_single,
    get_mpd_kids, is_skip_mpd, sanitize_channel_keys,
)
from abema_queue import (
    _active_slot, _get_slot_refs, _latest_slot_end,
    compute_vod_budget, compute_vod_next_try_at,
    is_vod_program_urgent, score_vod_slot,
)
from abema_utils import dbg, fmt_jst, merge_keys, normalize_kids_list, now_ts, warn


# ---------------------------------------------------------------------------
# Abandon detection (time-based only)
# ---------------------------------------------------------------------------

def _detect_abandoned_programs(
    queue_map: Dict[str, Dict[str, Any]], current_time: int
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    per_prog: Dict[str, Dict[str, Any]] = {}
    by_channel: Dict[str, Dict[str, Any]] = {}

    for qkey, item in queue_map.items():
        if not isinstance(item, dict):
            continue
        cid = str(item.get("channel_id") or "").strip()
        if is_skipped_channel(cid):
            continue

        slots = _get_slot_refs(item)
        latest_end = _latest_slot_end(slots) if slots else None
        if latest_end is None:
            end_at = item.get("end_at")
            if end_at:
                latest_end = int(end_at)

        if latest_end and current_time > latest_end + VOD_END_GRACE_SEC:
            per_prog[qkey] = {"latest_end": latest_end}
            entry = by_channel.setdefault(cid, {"count": 0, "latest_end": latest_end})
            entry["count"] += 1
            if latest_end > entry["latest_end"]:
                entry["latest_end"] = latest_end

    return per_prog, by_channel


def _log_abandoned_programs(by_channel: Dict[str, Dict[str, Any]]) -> None:
    for cid, info in by_channel.items():
        dbg(
            f"abandon channel [{cid}] ({info['count']} program): "
            f"semua slot + grace lewat (latest_end: {fmt_jst(info['latest_end'])})"
        )


# ---------------------------------------------------------------------------
# Pending helpers
# ---------------------------------------------------------------------------

def _collect_pending_kids_map(queue_map: Dict[str, Dict[str, Any]]) -> Dict[str, Set[str]]:
    pending: Dict[str, Set[str]] = {}
    for item in (queue_map or {}).values():
        if not isinstance(item, dict):
            continue
        cid = str(item.get("channel_id") or "").strip()
        if not cid or is_skipped_channel(cid):
            continue
        kids = normalize_kids_list(item.get("kids"))
        if kids:
            pending.setdefault(cid, set()).update(kids)
    return pending


def _prune_marked_or_keyed_pending(
    queue_map: Dict[str, Dict[str, Any]],
    channel_keys: Dict[str, List[Dict[str, str]]],
) -> int:
    """Hapus pending jika: (a) time-abandoned AND no saved_kids, atau (b) semua KID ada di channel_keys."""
    if not queue_map:
        return 0

    current_time = now_ts()
    abandoned_per_prog, abandoned_by_ch = _detect_abandoned_programs(queue_map, current_time)
    _log_abandoned_programs(abandoned_by_ch)

    to_remove: List[str] = []
    for qkey, item in queue_map.items():
        if not isinstance(item, dict):
            continue
        cid = str(item.get("channel_id") or "").strip()

        # Time-based abandon (drop jika tidak punya kids)
        if qkey in abandoned_per_prog:
            saved_kids = normalize_kids_list(item.get("kids"))
            if saved_kids:
                # Masih ada KID, tapi tidak full key: coba pruned hanya jika keyed
                pass
            else:
                to_remove.append(qkey)
                continue

        # Solved check: ALL item KIDs ada di channel_keys
        known_kids = {k["kid"] for k in (channel_keys.get(cid) or []) if k.get("kid")}
        item_kids = set(normalize_kids_list(item.get("kids")))
        if item_kids and item_kids.issubset(known_kids):
            matched = sorted(item_kids)
            dbg(f"hapus pending [{qkey}]: semua KID sudah punya key ({matched})")
            to_remove.append(qkey)

    for qkey in to_remove:
        queue_map.pop(qkey, None)
    return len(to_remove)


# ---------------------------------------------------------------------------
# Channel sync
# ---------------------------------------------------------------------------

def fetch_live_channels(session: requests.Session) -> List[Dict[str, Any]]:
    r = session.get(CHANNELS_URL, timeout=20)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict):
        warn("API channels response bukan dict")
        return []
    chs = data.get("channels")
    return chs if isinstance(chs, list) else []


def sync_channels_from_api(
    session: requests.Session,
    channel_keys: Dict[str, List[Dict[str, str]]],
    existing_pl_map: Dict[str, Dict[str, Any]],
    queue_map: Optional[Dict[str, Dict[str, Any]]] = None,
    workers: int = 12,
    prune_removed: bool = True,
    use_ds_host: bool = False,
    reset_keys: bool = False,
    cached_auth: Optional[Tuple[str, Any]] = None,
    program_tracking: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], Optional[Tuple[str, Any]]]:
    raw_channels = fetch_live_channels(session)

    if not raw_channels:
        dbg("API channels kosong, pertahankan entri playlist")
        fallback: List[Dict[str, Any]] = []
        for cid, info in existing_pl_map.items():
            ks = [] if reset_keys and not is_preserved_news_channel(cid) else merge_keys(
                [], info.get("keys") or [], MAX_KEYS_PER_CHANNEL
            )
            if ks:
                channel_keys[cid] = merge_keys(channel_keys.get(cid, []), ks, MAX_KEYS_PER_CHANNEL)
            fallback.append({
                "id": cid,
                "name": info.get("name") or channel_display_name(cid),
                "logo_url": info.get("logo_url") or f"https://image.p-c2-x.abema-tv.com/image/channels/{cid}/logo.png",
                "mpd_url": info.get("mpd_url") or "",
                "keys": channel_keys.get(cid, ks),
            })
        return fallback, cached_auth

    active_items: List[Dict[str, Any]] = []
    active_ids: Set[str] = set()
    skipped_entries: List[Dict[str, Any]] = []

    for ch in raw_channels:
        if not isinstance(ch, dict):
            continue
        cid = str(ch.get("id") or "").strip()
        if not cid:
            continue
        api_name = str(ch.get("name") or "").strip()
        logo_url = f"https://image.p-c2-x.abema-tv.com/image/channels/{cid}/logo.png"
        playback = ch.get("playback") or {}
        mpd_url = str(playback.get("dash") or playback.get("dashIPTV") or "").strip()
        if use_ds_host and mpd_url:
            mpd_url = mpd_url.replace(
                "https://linear-abematv.akamaized.net/",
                "https://ds-linear-abematv.akamaized.net/",
            )

        if is_skipped_channel(cid):
            pl_info = existing_pl_map.get(cid) or {}
            if reset_keys and not is_preserved_news_channel(cid):
                ks = merge_keys([], channel_keys.get(cid, []), MAX_KEYS_PER_CHANNEL)
            else:
                ks = merge_keys(channel_keys.get(cid, []), pl_info.get("keys") or [], MAX_KEYS_PER_CHANNEL, prioritize_new=True)
            if ks:
                channel_keys[cid] = ks
            skipped_entries.append({
                "id": cid,
                "name": channel_display_name(cid, api_name),
                "logo_url": logo_url,
                "mpd_url": mpd_url or pl_info.get("mpd_url") or "",
                "keys": channel_keys.get(cid, ks),
            })
            active_ids.add(cid)
            continue

        if not mpd_url:
            continue

        active_ids.add(cid)
        active_items.append({
            "id": cid, "api_name": api_name,
            "display_name": channel_display_name(cid, api_name),
            "logo_url": logo_url, "mpd_url": mpd_url,
        })

    # MPD fetch
    mpd_map: Dict[str, Tuple[Optional[str], List[str]]] = {}
    if is_skip_mpd():
        dbg("ABEMA_SKIP_MPD: skip seluruh MPD live fetch (gunakan KID cached)")
    else:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = {ex.submit(extract_kids_from_mpd_url, session, it["mpd_url"]): it["id"] for it in active_items}
            for fut in as_completed(futs):
                cid = futs[fut]
                try:
                    mpd_map[cid] = fut.result()
                except Exception as e:
                    mpd_map[cid] = (f"mpd_err:{e}", [])

    entries_out: List[Dict[str, Any]] = []
    need_license_jobs: List[Tuple[str, List[str]]] = []
    # Catat KID target untuk tracking setelah license sukses
    job_kids: Dict[str, List[str]] = {}

    for it in active_items:
        cid = it["id"]
        pl_info = existing_pl_map.get(cid) or {}
        pl_keys = pl_info.get("keys") or []

        if not reset_keys or is_preserved_news_channel(cid):
            existing_keys = merge_keys(channel_keys.get(cid, []), pl_keys, MAX_KEYS_PER_CHANNEL, prioritize_new=True)
        else:
            existing_keys = merge_keys([], channel_keys.get(cid, []), MAX_KEYS_PER_CHANNEL)

        if existing_keys:
            channel_keys[cid] = existing_keys

        # PERBAIKAN: known_key_kids hanya dari existing_keys (channel_keys).
        # Tidak campur pl_kid_set karena pl_kid_set bisa berisi KID yang sudah terpotong.
        known_key_kids: Set[str] = {k["kid"] for k in existing_keys if k.get("kid")}

        err, mpd_kids = mpd_map.get(cid, ("no_kid", []))

        if err or not mpd_kids:
            dbg(f"channel [{cid}] MPD info ({err or 'no_kid'}): skip")
        else:
            missing = [k for k in mpd_kids if k not in known_key_kids]
            if not missing and existing_keys:
                dbg(f"channel [{cid}] semua {len(mpd_kids)} KID sudah punya key")
            elif missing:
                need_license_jobs.append((cid, missing))
                job_kids[cid] = list(missing)
            elif not existing_keys:
                need_license_jobs.append((cid, mpd_kids))
                job_kids[cid] = list(mpd_kids)

        entries_out.append({
            "id": cid, "name": it["display_name"], "logo_url": it["logo_url"],
            "mpd_url": it["mpd_url"], "keys": channel_keys.get(cid, []),
        })

    if need_license_jobs:
        media_token, member_id = ensure_media_auth(session, cached_auth)
        cached_auth = (media_token, member_id)
        lic_lock = threading.Lock()

        def _fetch(cid: str, target_kids: List[str]) -> Tuple[str, List[Dict[str, str]]]:
            ks = fetch_license_bulk_or_single(session, media_token, cid, target_kids, member_id, label=f"live:{cid}")
            return cid, ks

        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(need_license_jobs)))) as ex:
            lfuts = [ex.submit(_fetch, cid, tk) for cid, tk in need_license_jobs]
            for fut in as_completed(lfuts):
                try:
                    cid, new_ks = fut.result()
                    if new_ks:
                        with lic_lock:
                            channel_keys[cid] = merge_keys(
                                channel_keys.get(cid, []), new_ks, MAX_KEYS_PER_CHANNEL, prioritize_new=True
                            )
                except Exception as e:
                    warn(f"gagal ambil lisensi channel live: {e}")

        # PERBAIKAN: sanitize SEBELUM prune, agar konflik dihapus dari channel_keys
        # sebelum item pending dianggap "solved"
        sanitize_channel_keys(channel_keys)

    if queue_map is not None:
        removed = _prune_marked_or_keyed_pending(queue_map, channel_keys)
        if removed:
            dbg(f"total {removed} item pending dihapus")

    if prune_removed:
        for old_cid in list(channel_keys.keys()):
            if old_cid not in active_ids and not is_preserved_news_channel(old_cid):
                del channel_keys[old_cid]
    else:
        for old_cid, info in existing_pl_map.items():
            if old_cid not in active_ids:
                ks = [] if reset_keys and not is_preserved_news_channel(old_cid) else merge_keys(
                    channel_keys.get(old_cid, []), info.get("keys") or [], MAX_KEYS_PER_CHANNEL, prioritize_new=True
                )
                if ks:
                    channel_keys[old_cid] = ks
                entries_out.append({
                    "id": old_cid, "name": info.get("name") or channel_display_name(old_cid),
                    "logo_url": info.get("logo_url") or f"https://image.p-c2-x.abema-tv.com/image/channels/{old_cid}/logo.png",
                    "mpd_url": info.get("mpd_url") or "", "keys": channel_keys.get(old_cid, []),
                })

    for ent in entries_out:
        ent["keys"] = channel_keys.get(ent["id"], [])

    entries_out.extend(skipped_entries)

    dbg(f"sync channels selesai: {len(entries_out)} channel (prune={prune_removed})")
    return entries_out, cached_auth


# ---------------------------------------------------------------------------
# Process queue (VOD) — multi-slot, qkey keys, archive restore, last-chance
# ---------------------------------------------------------------------------

def _finalize_remaining_without_processing(
    queue_map: Dict[str, Dict[str, Any]],
    abandoned_per_prog: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in queue_map.items():
        if not isinstance(v, dict):
            continue
        cid = str(v.get("channel_id") or "").strip()
        if is_skipped_channel(cid):
            continue
        if k in abandoned_per_prog:
            saved_kids = normalize_kids_list(v.get("kids"))
            if saved_kids and not v.get("grace_last_chance_tried"):
                item_copy = dict(v)
                item_copy["grace_last_chance_tried"] = True
                out[k] = item_copy
            continue
        out[k] = dict(v)
    return out


def process_queue(
    queue_map: Dict[str, Dict[str, Any]],
    channel_keys: Dict[str, List[Dict[str, str]]],
    session: requests.Session,
    workers: int = 12,
    refresh_kids: bool = False,
    cached_auth: Optional[Tuple[str, Any]] = None,
    max_vod_per_run: Optional[int] = None,
    program_tracking: Optional[Dict[str, Dict[str, Any]]] = None,
    archive_dir: Optional[str] = None,
) -> Tuple[Dict[str, Dict[str, Any]], Optional[Tuple[str, Any]]]:
    if not queue_map:
        return {}, cached_auth

    current_time = now_ts()

    abandoned_per_prog, abandoned_by_ch = _detect_abandoned_programs(queue_map, current_time)
    _log_abandoned_programs(abandoned_by_ch)

    slot_counts_full: Counter = Counter()
    for v in queue_map.values():
        if not isinstance(v, dict):
            continue
        cid_v = str(v.get("channel_id") or "").strip()
        if is_skipped_channel(cid_v):
            continue
        seen_sids = set()
        for sref in _get_slot_refs(v):
            sid = sref.get("slot_id") or ""
            if sid and sid not in seen_sids:
                slot_counts_full[(cid_v, sid)] += 1
                seen_sids.add(sid)

    # Filter eligible
    eligible: List[Dict[str, Any]] = []
    throttled_count = 0
    abandoned_flag_count = 0

    for qkey, t in queue_map.items():
        if not isinstance(t, dict):
            continue
        cid = str(t.get("channel_id") or "").strip()
        if is_skipped_channel(cid):
            continue

        saved_kids = normalize_kids_list(t.get("kids"))
        is_abandoned = qkey in abandoned_per_prog

        if is_abandoned:
            # Time-abandoned. Kalau punya saved_kids dan belum pernah last-chance,
            # izinkan satu percobaan license terakhir.
            if not saved_kids:
                abandoned_flag_count += 1
                continue
            if t.get("grace_last_chance_tried"):
                abandoned_flag_count += 1
                continue
            eligible.append(t)
            continue

        if not refresh_kids and not saved_kids:
            next_try = t.get("next_mpd_try_at")
            if next_try is not None and int(next_try) > current_time:
                throttled_count += 1
                continue

        eligible.append(t)

    if throttled_count or abandoned_flag_count:
        dbg(
            f"VOD filter: {throttled_count} throttled, "
            f"{abandoned_flag_count} grace abandoned, "
            f"{len(eligible)} eligible"
        )

    if not eligible:
        dbg("tidak ada item eligible untuk diproses")
        return _finalize_remaining_without_processing(queue_map, abandoned_per_prog), cached_auth

    # Separate needs_mpd vs has_kids + archive restore
    needs_mpd: List[Dict[str, Any]] = []
    has_kids: List[Dict[str, Any]] = []

    for t in eligible:
        saved_kids = normalize_kids_list(t.get("kids"))
        if refresh_kids or not saved_kids:
            # Check archive first
            if archive_dir:
                archived = lookup_archived(archive_dir, t["channel_id"], t["program_id"])
                if archived:
                    cid = t["channel_id"]
                    channel_keys[cid] = merge_keys(
                        channel_keys.get(cid, []), archived, MAX_KEYS_PER_CHANNEL, prioritize_new=True
                    )
                    dbg(f"restore archive: {cid}:{t['program_id']} ({len(archived)} key)")
                    if program_tracking is not None:
                        slots_t = _get_slot_refs(t)
                        ends = [s.get("end_at") for s in slots_t if s.get("end_at")]
                        lse = max(int(e) for e in ends) if ends else None
                        record_program_kids(program_tracking, cid, t["program_id"], archived, lse, current_time)
                    continue  # skip, already solved via archive
            needs_mpd.append(t)
        else:
            has_kids.append(t)

    # --skip-mpd short-circuit
    if is_skip_mpd():
        dbg(
            f"ABEMA_SKIP_MPD: skip {len(needs_mpd)} MPD VOD fetch; "
            f"hanya proses {len(has_kids)} item dengan KID cached"
        )
        needs_mpd = []

    # Ranking + budget
    selected_mpd: List[Dict[str, Any]] = []
    if needs_mpd:
        channel_pending = Counter(str(t.get("channel_id") or "") for t in needs_mpd)
        global_pending = len(needs_mpd)
        budget = (
            compute_vod_budget(global_pending)
            if max_vod_per_run is None
            else max_vod_per_run
        )

        scored = []
        for item in needs_mpd:
            cid = str(item.get("channel_id") or "")
            slots = _get_slot_refs(item)
            active = _active_slot(slots, current_time)
            sid_a = (active.get("slot_id") or "") if active else ""
            slot_total = slot_counts_full.get((cid, sid_a), 0)
            score = score_vod_slot(item, channel_pending[cid], global_pending, current_time, slot_total)
            urgent = is_vod_program_urgent(item, current_time, slot_total)
            scored.append((score, urgent, item))

        scored.sort(key=lambda x: (1 if x[1] else 0, x[0]), reverse=True)

        channel_used: Counter = Counter()
        urgent_count = 0
        skipped_cap = 0
        skipped_budget = 0
        non_urgent_selected = 0

        for score, urgent, item in scored:
            cid = str(item.get("channel_id") or "")
            if urgent:
                selected_mpd.append(item)
                channel_used[cid] += 1
                urgent_count += 1
                continue
            if channel_used[cid] >= VOD_PER_CHANNEL_CAP:
                skipped_cap += 1
                continue
            if non_urgent_selected >= budget:
                skipped_budget += 1
                continue
            selected_mpd.append(item)
            channel_used[cid] += 1
            non_urgent_selected += 1

        dbg(
            f"VOD ranking: needs_mpd={len(needs_mpd)}, selected={len(selected_mpd)} "
            f"(urgent={urgent_count}, budget={budget}, cap={VOD_PER_CHANNEL_CAP}, "
            f"skipped_cap={skipped_cap}, skipped_budget={skipped_budget})"
        )

    tasks = selected_mpd + has_kids
    if not tasks:
        dbg("tidak ada item yang diproses run ini")
        return _finalize_remaining_without_processing(queue_map, abandoned_per_prog), cached_auth

    media_token, member_id = ensure_media_auth(session, cached_auth)
    cached_auth = (media_token, member_id)

    dbg(f"proses {len(tasks)} item: MPD={len(selected_mpd)}, reuse_kids={len(has_kids)}")

    # Fetch MPD — PERBAIKAN: key pakai qkey (cid:pid)
    mpd_results: Dict[str, Tuple[Optional[str], List[str]]] = {}
    if selected_mpd:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            fut_mpd = {
                ex.submit(get_mpd_kids, session, t["program_id"]): f"{t['channel_id']}:{t['program_id']}"
                for t in selected_mpd
            }
            for fut in as_completed(fut_mpd):
                qkey = fut_mpd[fut]
                try:
                    mpd_results[qkey] = fut.result()
                except Exception as e:
                    mpd_results[qkey] = (f"mpd_err:{e}", [])

    for t in has_kids:
        qkey = f"{t['channel_id']}:{t['program_id']}"
        saved_kids = normalize_kids_list(t.get("kids"))
        if qkey not in mpd_results:
            mpd_results[qkey] = (None, saved_kids)

    # Build remaining_queue
    state_lock = threading.Lock()
    got_kid_map: Dict[str, Dict[str, str]] = {}
    remaining_queue: Dict[str, Dict[str, Any]] = {}
    selected_qkeys = {f"{t['channel_id']}:{t['program_id']}" for t in selected_mpd}

    for k, v in queue_map.items():
        if not isinstance(v, dict):
            continue
        cid = str(v.get("channel_id") or "").strip()
        if is_skipped_channel(cid):
            continue

        if k in abandoned_per_prog:
            saved_kids = normalize_kids_list(v.get("kids"))
            if saved_kids and not v.get("grace_last_chance_tried"):
                item_copy = dict(v)
                item_copy["grace_last_chance_tried"] = True
                remaining_queue[k] = item_copy
            continue

        item_copy = dict(v)
        pid = str(item_copy.get("program_id") or "")
        qkey = f"{cid}:{pid}"
        err_, kids = mpd_results.get(qkey, (None, []))

        if refresh_kids:
            item_copy.pop("kids", None)

        was_mpd_tried = qkey in selected_qkeys
        if was_mpd_tried:
            prev_attempts = int(item_copy.get("mpd_attempts") or 0)
            item_copy["mpd_attempts"] = prev_attempts + 1
            item_copy["mpd_last_checked_at"] = current_time

            if kids and not err_:
                item_copy["kids"] = kids
                item_copy["reason"] = "key_400_atau_belum_tersedia"
                item_copy["mpd_abandoned"] = False
                item_copy["next_mpd_try_at"] = None
                item_copy.pop("mpd_last_err", None)
            else:
                slots = _get_slot_refs(item_copy)
                next_try, abandoned = compute_vod_next_try_at(current_time, slots)
                item_copy["mpd_abandoned"] = abandoned
                item_copy["next_mpd_try_at"] = next_try
                item_copy["mpd_last_err"] = str(err_) if err_ else "no_kid"
                if abandoned:
                    latest_end = _latest_slot_end(slots)
                    dbg(
                        f"VOD abandoned [{k}]: latest_end={fmt_jst(latest_end) if latest_end else '-'}"
                    )
                else:
                    dbg(f"VOD retry dijadwalkan [{k}]: next_try={fmt_jst(next_try)}")

        remaining_queue[k] = item_copy

    # Bulk license per channel — key pakai qkey
    ch_groups: Dict[str, List[Tuple[str, str, List[str]]]] = {}
    prog_kids_list: List[Tuple[str, str, List[str]]] = []
    for t in tasks:
        cid = t["channel_id"]
        pid = t["program_id"]
        qkey = f"{cid}:{pid}"
        err_, kids = mpd_results.get(qkey, ("no_kid", []))
        if err_ or not kids:
            continue
        prog_kids_list.append((cid, pid, kids))
        ch_groups.setdefault(cid, []).append((cid, pid, kids))

    def _known_kids(cid: str) -> Set[str]:
        with state_lock:
            known = {k["kid"] for k in channel_keys.get(cid, []) if k.get("kid")}
            known |= set(got_kid_map.get(cid, {}).keys())
            return known

    def _record_keys(cid: str, keys: List[Dict[str, str]]) -> None:
        if not keys or is_skipped_channel(cid):
            return
        with state_lock:
            ch_got = got_kid_map.setdefault(cid, {})
            for k in keys:
                ch_got[k["kid"]] = k
            channel_keys[cid] = merge_keys(
                channel_keys.get(cid, []), keys, MAX_KEYS_PER_CHANNEL, prioritize_new=True
            )

    def _work_ch_bulk(cid: str, items: List[Tuple[str, str, List[str]]]) -> None:
        known = _known_kids(cid)
        ch_kids: List[str] = []
        seen: Set[str] = set()
        for _cid, _pid, pks in items:
            for k in pks:
                if k not in known and k not in seen:
                    seen.add(k)
                    ch_kids.append(k)
        if not ch_kids:
            return
        try:
            keys = fetch_license_bulk_or_single(session, media_token, cid, ch_kids, member_id, label=f"ch:{cid}")
            _record_keys(cid, keys)
        except Exception as e:
            warn(f"bulk ch={cid} error: {e}")

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(ch_groups) or 1))) as ex:
        sfuts = [ex.submit(_work_ch_bulk, cid, items) for cid, items in ch_groups.items()]
        for fut in as_completed(sfuts):
            try:
                fut.result()
            except Exception:
                pass

    # Individual retry — hanya untuk KID yang belum masuk channel_keys setelah bulk
    rem_single: List[Tuple[str, str, List[str]]] = []
    with state_lock:
        for cid, pid, pks in prog_kids_list:
            known = {k["kid"] for k in channel_keys.get(cid, []) if k.get("kid")}
            known |= set(got_kid_map.get(cid, {}).keys())
            missing = [k for k in pks if k not in known]
            if missing:
                rem_single.append((cid, pid, missing))

    if rem_single:
        def _work_single(cid: str, pid: str, mkids: List[str]) -> None:
            try:
                keys = fetch_license_bulk_or_single(session, media_token, cid, mkids, member_id, label=f"prog:{pid}")
                _record_keys(cid, keys)
            except Exception as e:
                warn(f"individual prog={pid} ({cid}) error: {e}")

        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            pfuts = [ex.submit(_work_single, cid, pid, mkids) for cid, pid, mkids in rem_single]
            for fut in as_completed(pfuts):
                try:
                    fut.result()
                except Exception:
                    pass

    # Record tracking untuk program yang kids-nya lengkap di channel_keys
    if program_tracking is not None:
        for cid, pid, pks in prog_kids_list:
            ch_keys = channel_keys.get(cid) or []
            pks_set = set(pks)
            full_keys = [k for k in ch_keys if k.get("kid") in pks_set]
            if full_keys:
                qitem = queue_map.get(f"{cid}:{pid}")
                lse = None
                if qitem:
                    slots_t = _get_slot_refs(qitem)
                    ends = [s.get("end_at") for s in slots_t if s.get("end_at")]
                    if ends:
                        lse = max(int(e) for e in ends)
                record_program_kids(program_tracking, cid, pid, full_keys, lse, current_time)

        for t in has_kids:
            cid = t["channel_id"]
            pid = t["program_id"]
            kid_strings = normalize_kids_list(t.get("kids"))
            if not kid_strings:
                continue
            ch_keys = channel_keys.get(cid) or []
            kid_set = set(kid_strings)
            full_keys = [k for k in ch_keys if k.get("kid") in kid_set]
            if full_keys:
                slots_t = _get_slot_refs(t)
                ends = [s.get("end_at") for s in slots_t if s.get("end_at")]
                lse = max(int(e) for e in ends) if ends else None
                record_program_kids(program_tracking, cid, pid, full_keys, lse, current_time)

    # PERBAIKAN: sanitize sebelum prune, pakai `all` (issubset) bukan `any`
    sanitize_channel_keys(channel_keys)

    with state_lock:
        for cid, pid, pks in prog_kids_list:
            known = {k["kid"] for k in channel_keys.get(cid, []) if k.get("kid")}
            pks_set = set(pks)
            # all(): semua KID program harus ada di channel_keys
            if pks_set and pks_set.issubset(known):
                qkey = f"{cid}:{pid}"
                if qkey in remaining_queue:
                    remaining_queue.pop(qkey, None)
                    dbg(f"dapat key (semua KID) -> hapus dari antrean: {qkey}")

    _prune_marked_or_keyed_pending(remaining_queue, channel_keys)
    return remaining_queue, cached_auth