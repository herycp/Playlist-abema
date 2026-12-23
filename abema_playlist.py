#!/usr/bin/env python3
"""Penyimpanan key & rendering playlist.m3u (JSON = source of truth)."""

import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from abema_channel import channel_display_name, get_channel_group, is_preserved_news_channel
from abema_config import EPG_URL, GROUP_ORDER, MAX_KEYS_PER_CHANNEL
from abema_media import resolve_conflicting_pairs
from abema_utils import dbg, load_json, merge_keys, save_json, warn

_EXTINF_NAME_RE = re.compile(r'^#EXTINF:(?:[^,"]|"[^"]*")*,\s*(.+)$')


def parse_pl_keys(line: str) -> List[Dict[str, str]]:
    prefix = "#KODIPROP:inputstream.adaptive.license_key="
    s = line.strip()
    if not s.startswith(prefix):
        return []
    try:
        obj = json.loads(s[len(prefix):].strip())
        if isinstance(obj, dict) and isinstance(obj.get("keys"), list):
            return merge_keys([], obj["keys"], MAX_KEYS_PER_CHANNEL, prioritize_new=True)
    except Exception as e:
        warn(f"parse_pl_keys gagal parse JSON KODIPROP: {e}")
    return []


def load_existing_playlist_channels(pl_path: str) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    if not pl_path or not os.path.exists(pl_path):
        return result

    with open(pl_path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("#EXTINF:"):
            extinf = lines[i]
            m_id = re.search(r'tvg-id=["\']([^"\']*)["\']', extinf)
            m_logo = re.search(r'tvg-logo=["\']([^"\']*)["\']', extinf)
            m_name = _EXTINF_NAME_RE.match(extinf.strip())
            tvg_id = (m_id.group(1) if m_id else "").strip()
            logo_url = (m_logo.group(1) if m_logo else "").strip()
            disp_name = (m_name.group(1) if m_name else "").strip()

            i += 1
            keys: List[Dict[str, str]] = []
            mpd_url = ""
            while i < len(lines):
                cur = lines[i]
                cs = cur.strip()
                if cs == "":
                    i += 1
                    if mpd_url:
                        break
                    continue
                if cs.startswith("#EXTINF:"):
                    break
                if cs.startswith("#KODIPROP:inputstream.adaptive.license_key="):
                    keys = parse_pl_keys(cs)
                elif not cs.startswith("#") and not mpd_url:
                    mpd_url = cs
                i += 1

            if tvg_id:
                result[tvg_id] = {
                    "id": tvg_id,
                    "name": disp_name or channel_display_name(tvg_id),
                    "logo_url": logo_url,
                    "mpd_url": mpd_url,
                    "keys": keys,
                    "kids": {k["kid"] for k in keys if k.get("kid")},
                }
            continue
        i += 1

    dbg(f"baca playlist existing ({pl_path}): {len(result)} channel")
    return result


def save_keys_store(
    path: str,
    date_str: str,
    channel_keys: Dict[str, List[Dict[str, str]]],
    program_tracking: Optional[Dict[str, Dict[str, Any]]] = None,
    live_kids: Optional[Dict[str, Dict[str, int]]] = None,
) -> None:
    """Simpan key store. Jika program_tracking/live_kids None, pertahankan isi existing."""
    existing = load_json(path, {})
    if program_tracking is None:
        existing_programs = existing.get("programs") if isinstance(existing, dict) else None
        program_tracking = existing_programs if isinstance(existing_programs, dict) else {}
    if live_kids is None:
        existing_live = existing.get("live_kids") if isinstance(existing, dict) else None
        live_kids = existing_live if isinstance(existing_live, dict) else {}

    payload = {
        "__meta__": {
            "date": date_str,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "max_keys_per_channel": MAX_KEYS_PER_CHANNEL,
        },
        "channels": {
            cid: merge_keys([], ks, MAX_KEYS_PER_CHANNEL, prioritize_new=True)
            for cid, ks in sorted(channel_keys.items())
            if cid and ks
        },
        "programs": program_tracking or {},
        "live_kids": live_kids or {},
    }
    save_json(path, payload)


def load_keys_store(path: str) -> Dict[str, List[Dict[str, str]]]:
    data = load_json(path, {})
    ch_raw = data.get("channels") if isinstance(data, dict) else {}
    out: Dict[str, List[Dict[str, str]]] = {}
    if isinstance(ch_raw, dict):
        for cid, ks in ch_raw.items():
            if cid and isinstance(ks, list):
                out[cid] = merge_keys([], ks, MAX_KEYS_PER_CHANNEL, prioritize_new=True)
    return out


def load_program_tracking(path: str) -> Dict[str, Dict[str, Any]]:
    data = load_json(path, {})
    if not isinstance(data, dict):
        return {}
    progs = data.get("programs")
    if not isinstance(progs, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in progs.items():
        if isinstance(v, dict) and v.get("program_id") and v.get("channel_id"):
            out[k] = v
    return out


def load_live_kids(path: str) -> Dict[str, Dict[str, int]]:
    data = load_json(path, {})
    if not isinstance(data, dict):
        return {}
    raw = data.get("live_kids")
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Dict[str, int]] = {}
    for cid, kmap in raw.items():
        if not cid or not isinstance(kmap, dict):
            continue
        cleaned_map: Dict[str, int] = {}
        for kid, ts in kmap.items():
            if isinstance(kid, str) and kid:
                try:
                    cleaned_map[kid] = int(ts)
                except (TypeError, ValueError):
                    continue
        if cleaned_map:
            out[cid] = cleaned_map
    return out


def _channel_sort_key(entry: Dict[str, Any]):
    cid = str(entry.get("id") or "")
    grp = get_channel_group(cid)
    try:
        g_idx = GROUP_ORDER.index(grp)
    except ValueError:
        g_idx = len(GROUP_ORDER)
    return (g_idx, cid)


def render_and_write_playlist(
    pl_in: str,
    pl_out: str,
    channel_keys: Dict[str, List[Dict[str, str]]],
    api_entries: Optional[List[Dict[str, Any]]] = None,
    purge_old_playlist_keys: bool = False,
    existing_map: Optional[Dict[str, Dict[str, Any]]] = None,
    allow_playlist_key_fallback: bool = False,
) -> None:
    """Render playlist.m3u. channel_keys adalah sumber kebenaran tunggal untuk keys."""
    if existing_map is None:
        existing_map = load_existing_playlist_channels(pl_in)

    if api_entries is not None:
        raw_list = api_entries
    else:
        raw_list = []
        seen_ids: Set[str] = set()
        for cid, info in existing_map.items():
            seen_ids.add(cid)
            raw_list.append({
                "id": cid,
                "name": info.get("name") or channel_display_name(cid),
                "logo_url": info.get("logo_url") or f"https://image.p-c2-x.abema-tv.com/image/channels/{cid}/logo.png",
                "mpd_url": info.get("mpd_url") or "",
                "keys": info.get("keys") or [],
            })
        for cid in sorted(channel_keys.keys()):
            if cid not in seen_ids:
                raw_list.append({
                    "id": cid,
                    "name": channel_display_name(cid),
                    "logo_url": f"https://image.p-c2-x.abema-tv.com/image/channels/{cid}/logo.png",
                    "mpd_url": "",
                    "keys": channel_keys.get(cid, []),
                })

    sorted_entries = sorted(raw_list, key=_channel_sort_key)
    lines: List[str] = [f'#EXTM3U url-tvg="{EPG_URL}" refresh="3600"']

    for item in sorted_entries:
        cid = str(item.get("id") or "").strip()
        if not cid:
            continue
        group = get_channel_group(cid)
        disp_name = str(item.get("name") or channel_display_name(cid)).strip()
        logo_url = str(item.get("logo_url") or f"https://image.p-c2-x.abema-tv.com/image/channels/{cid}/logo.png").strip()
        mpd_url = str(item.get("mpd_url") or "").strip()

        old_pl_keys = (existing_map.get(cid) or {}).get("keys") or []

        if cid in channel_keys:
            # Jangan gabung ulang old_pl_keys mentah agar key yang sudah diarsipkan/dihapus tidak bangkit kembali
            final_keys = merge_keys([], channel_keys[cid], MAX_KEYS_PER_CHANNEL, prioritize_new=True)
        elif allow_playlist_key_fallback and (is_preserved_news_channel(cid) or not purge_old_playlist_keys):
            fallback_src = item.get("keys") or old_pl_keys
            final_keys = merge_keys(old_pl_keys, fallback_src, MAX_KEYS_PER_CHANNEL, prioritize_new=True)
        else:
            final_keys = []

        if final_keys:
            final_keys, _ = resolve_conflicting_pairs(
                final_keys, label=f"render:{cid}", flag_shared_k=False
            )

        # Sinkron penuh channel_keys dengan hasil final yang ditulis ke playlist
        if final_keys:
            channel_keys[cid] = final_keys
        else:
            channel_keys.pop(cid, None)

        dbg(f"playlist [{cid}] group='{group}' keys={len(final_keys)}")
        lines.append("")
        lines.append(f'#EXTINF:-1 tvg-id="{cid}" tvg-logo="{logo_url}" group-title="{group}", {disp_name}')
        if final_keys:
            kj = json.dumps({"keys": final_keys, "type": "temporary"}, ensure_ascii=False, separators=(",", ":"))
            lines.append("#KODIPROP:inputstream.adaptive.license_type=clearkey")
            lines.append(f"#KODIPROP:inputstream.adaptive.license_key={kj}")
        if mpd_url:
            lines.append(mpd_url)

    parent = os.path.dirname(pl_out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{pl_out}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines).lstrip("\n") + "\n")
        os.replace(tmp, pl_out)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    dbg(f"playlist ditanam ulang -> {pl_out} ({len(sorted_entries)} channel)")