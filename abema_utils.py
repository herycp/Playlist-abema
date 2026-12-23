#!/usr/bin/env python3
"""Utilitas umum: debug, base64, JSON, key merge, waktu."""

import base64
import datetime
import json
import os
import re
import shutil
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Set

from abema_config import JST, MAX_KEYS_PER_CHANNEL

_debug_state = {"enabled": True}
_print_lock = threading.Lock()
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")


def set_debug(enabled: bool) -> None:
    _debug_state["enabled"] = bool(enabled)


def dbg(msg: str) -> None:
    if _debug_state["enabled"]:
        with _print_lock:
            print(f"[debug] {msg}")


def warn(msg: str) -> None:
    with _print_lock:
        print(f"[warn] {msg}", file=sys.stderr)


def err(msg: str) -> None:
    with _print_lock:
        print(f"[error] {msg}", file=sys.stderr)


def now_ts() -> int:
    return int(time.time())


def fmt_jst(ts: Optional[int]) -> str:
    if not ts:
        return "-"
    return datetime.datetime.fromtimestamp(int(ts), tz=JST).strftime("%Y-%m-%d %H:%M JST")


def target_date_str(schedule_date: Optional[str], next_day: bool) -> str:
    if schedule_date:
        s = schedule_date.strip()
        if not re.fullmatch(r"\d{8}", s):
            raise ValueError(f"Format tanggal tidak valid (harus YYYYMMDD): {schedule_date!r}")
        datetime.datetime.strptime(s, "%Y%m%d")
        return s
    dt = datetime.datetime.now(JST) + (datetime.timedelta(days=1) if next_day else datetime.timedelta(0))
    return dt.strftime("%Y%m%d")


def b64url_norm(val: str) -> str:
    """Normalisasi KID/key base64url. Return '' jika tidak valid."""
    s = str(val or "").strip()
    if not s:
        return ""
    if _UUID_RE.fullmatch(s) or _HEX32_RE.fullmatch(s):
        hx = s.replace("-", "")
        try:
            return base64.urlsafe_b64encode(bytes.fromhex(hx)).decode("ascii").rstrip("=")
        except Exception:
            return ""
    padded = s.replace("-", "+").replace("_", "/")
    padded += "=" * ((4 - len(padded) % 4) % 4)
    try:
        raw = base64.b64decode(padded, validate=True)
        if not raw:
            return ""
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    except Exception:
        return ""


def normalize_kids_list(raw_kids: Any) -> List[str]:
    if not isinstance(raw_kids, list):
        return []
    out: List[str] = []
    seen: Set[str] = set()
    for k in raw_kids:
        if not isinstance(k, str):
            continue
        nk = b64url_norm(k)
        if nk and nk not in seen:
            seen.add(nk)
            out.append(nk)
    return out


def union_kids(*lists: List[str]) -> List[str]:
    out: List[str] = []
    seen: Set[str] = set()
    for lst in lists:
        for k in normalize_kids_list(lst):
            if k not in seen:
                seen.add(k)
                out.append(k)
    return out


def clean_key(obj: Any) -> Optional[Dict[str, str]]:
    """Validasi key ClearKey. KID dan k wajib 16 bytes (22 char base64url tanpa padding)."""
    if not isinstance(obj, dict):
        return None
    kid = b64url_norm(obj.get("kid", ""))
    k = b64url_norm(obj.get("k", ""))
    if not kid or not k:
        return None
    if len(kid) != 22 or len(k) != 22:
        dbg(f"clean_key: skip panjang tidak valid (kid_len={len(kid)}, k_len={len(k)})")
        return None
    try:
        raw_kid = base64.urlsafe_b64decode(kid + "==")
        raw_k = base64.urlsafe_b64decode(k + "==")
    except Exception:
        return None
    if len(raw_kid) != 16 or len(raw_k) != 16:
        return None
    return {"kid": kid, "k": k, "kty": str(obj.get("kty") or "oct")}


def merge_keys(
    old_list: List[Dict[str, str]],
    new_list: List[Dict[str, str]],
    limit: int = MAX_KEYS_PER_CHANNEL,
    prioritize_new: bool = False,
) -> List[Dict[str, str]]:
    """Gabungkan old_list dan new_list berdasarkan kid.

    - prioritize_new=True : new_list di posisi depan dan menang untuk kid yang sama.
    - prioritize_new=False: old_list di posisi depan dan menang untuk kid yang sama.
    - limit <= 0          : tanpa pemotongan.
    """
    by_kid: Dict[str, Dict[str, str]] = {}
    order: List[str] = []

    if prioritize_new:
        first, second = new_list or [], old_list or []
    else:
        first, second = old_list or [], new_list or []

    for raw in first:
        item = clean_key(raw)
        if not item:
            continue
        kid = item["kid"]
        if kid not in by_kid:
            order.append(kid)
        by_kid[kid] = item

    for raw in second:
        item = clean_key(raw)
        if not item:
            continue
        kid = item["kid"]
        if kid not in by_kid:
            order.append(kid)
            by_kid[kid] = item

    merged = [by_kid[k] for k in order]
    if limit and limit > 0 and len(merged) > limit:
        dropped = len(merged) - limit
        warn(f"merge_keys: terpotong {len(merged)} -> {limit} key (membuang {dropped} key di ekor)")
        return merged[:limit]
    return merged


def load_json(path: str, default: Any) -> Any:
    if not path or not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        warn(f"gagal baca {path}: {e}")
        try:
            backup = f"{path}.bak.{int(time.time())}"
            shutil.copy2(path, backup)
            warn(f"backup file korup -> {backup}")
        except Exception:
            pass
        return default


def save_json(path: str, data: Any) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise