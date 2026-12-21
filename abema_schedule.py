#!/usr/bin/env python3
"""Pengambilan jadwal (media & slot API)."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List

from abema_channel import is_skipped_channel
from abema_http import AbemaClient
from abema_utils import dbg


def _extract_programs_from_slot_payload(payload: Any) -> List[Any]:
    if not isinstance(payload, dict):
        return []
    for candidate in (
        payload.get("programs"),
        (payload.get("slot") or {}).get("programs") if isinstance(payload.get("slot"), dict) else None,
        (payload.get("data") or {}).get("programs") if isinstance(payload.get("data"), dict) else None,
        (payload.get("result") or {}).get("programs") if isinstance(payload.get("result"), dict) else None,
    ):
        if isinstance(candidate, list):
            return candidate
    return []


def _collect_program_ids_recursive(obj: Any, out: List[str], seen: set) -> None:
    if isinstance(obj, list):
        for item in obj:
            _collect_program_ids_recursive(item, out, seen)
    elif isinstance(obj, dict):
        for key in ("programId", "episodeId", "id"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                v = val.strip()
                if key == "id" and (
                    "programs" in obj or "slots" in obj
                    or ("channelId" in obj and "episode" not in obj and "program" not in obj)
                ):
                    continue
                if v not in seen:
                    seen.add(v)
                    out.append(v)
        for k in ("programs", "episodeGroups", "episodes", "items", "slot", "data", "result"):
            if k in obj:
                _collect_program_ids_recursive(obj[k], out, seen)


def _fetch_slot_programs_meta(
    client: AbemaClient,
    slot_id: str,
    fallback_progs: List[Dict[str, str]],
) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen = set()
    try:
        data = client.get_io(f"v1/media/slots/{slot_id}")
        for p in _extract_programs_from_slot_payload(data):
            if isinstance(p, dict):
                pid = str(p.get("id") or p.get("programId") or "").strip()
                ptitle = str(p.get("title") or (p.get("episode") or {}).get("title") or "").strip()
                if pid and pid not in seen:
                    seen.add(pid)
                    out.append({"program_id": pid, "program_title": ptitle})
            elif isinstance(p, str) and p.strip() and p.strip() not in seen:
                seen.add(p.strip())
                out.append({"program_id": p.strip(), "program_title": ""})

        if not out:
            raw_ids: List[str] = []
            _collect_program_ids_recursive(data, raw_ids, set())
            for pid in raw_ids:
                if pid not in seen:
                    seen.add(pid)
                    out.append({"program_id": pid, "program_title": ""})

        if out:
            dbg(f"slot {slot_id}: {len(out)} program (API)")
            return out
    except Exception as e:
        dbg(f"slot {slot_id}: fallback ({e})")

    for fb in fallback_progs or []:
        pid = str(fb.get("program_id") or "").strip()
        if pid and pid not in seen:
            seen.add(pid)
            out.append({"program_id": pid, "program_title": str(fb.get("program_title") or "").strip()})
    dbg(f"slot {slot_id}: {len(out)} program (fallback)")
    return out


def fetch_schedule_tasks(client: AbemaClient, date_str: str, workers: int = 12) -> List[Dict[str, Any]]:
    dbg(f"redownload jadwal v1/media tanggal {date_str} (workers={workers})")
    media = client.get_io("v1/media", {"dateFrom": date_str, "dateTo": date_str})
    slot_jobs: List[Dict[str, Any]] = []

    for cs in media.get("channelSchedules") or []:
        cid = str(cs.get("channelId") or "").strip()
        if is_skipped_channel(cid):
            continue
        for slot in cs.get("slots") or []:
            sid = str(slot.get("id") or "").strip()
            if not sid:
                continue
            fb = [
                {
                    "program_id": str(p["id"]).strip(),
                    "program_title": str(p.get("title") or (p.get("episode") or {}).get("title") or "").strip(),
                }
                for p in (slot.get("programs") or [])
                if isinstance(p, dict) and p.get("id")
            ]
            slot_jobs.append({
                "channel_id": cid,
                "slot_id": sid,
                "slot_title": str(slot.get("title") or "").strip(),
                "start_at": slot.get("startAt"),
                "end_at": slot.get("endAt"),
                "fallback": fb,
            })

    tasks: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        fut_map = {
            ex.submit(_fetch_slot_programs_meta, client, job["slot_id"], job["fallback"]): job
            for job in slot_jobs
        }
        for fut in as_completed(fut_map):
            job = fut_map[fut]
            try:
                progs = fut.result()
            except Exception:
                progs = []
            for p in progs:
                tasks.append({
                    "channel_id": job["channel_id"],
                    "slot_id": job["slot_id"],
                    "slot_title": job["slot_title"],
                    "start_at": job["start_at"],
                    "end_at": job["end_at"],
                    "program_id": p["program_id"],
                    "program_title": p["program_title"],
                })

    dbg(f"jadwal {date_str} -> {len(tasks)} program")
    return tasks