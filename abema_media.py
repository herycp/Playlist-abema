#!/usr/bin/env python3
"""MPD parsing, lisensi, dekripsi, konflik, rate limit, auth state, skip flag."""

import random
import sys
import threading
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Set, Tuple

import requests

from abema_config import KEY_PARAMS, P3_LICENSE_URL, P3_TOKEN_URL, VOD_MPD_FMT
from abema_utils import b64url_norm, clean_key, dbg, normalize_kids_list, warn

try:
    from decryption import decrypt_key, guest_web
except ImportError as e:
    print(f"[fatal] Gagal import 'decryption': {e}", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# Skip MPD flag
# ---------------------------------------------------------------------------

_SKIP_MPD = False


def set_skip_mpd(skip: bool) -> None:
    global _SKIP_MPD
    _SKIP_MPD = bool(skip)


def is_skip_mpd() -> bool:
    return _SKIP_MPD


# ---------------------------------------------------------------------------
# Global rate limit (anti-thundering herd pada 429)
# ---------------------------------------------------------------------------

_RL_LOCK = threading.Lock()
_RL_UNTIL = 0.0


def _rl_is_active() -> bool:
    with _RL_LOCK:
        return time.time() < _RL_UNTIL


def _rl_activate(seconds: float = 10.0) -> None:
    global _RL_UNTIL
    with _RL_LOCK:
        _RL_UNTIL = max(_RL_UNTIL, time.time() + seconds)


def rl_wait_if_active(max_wait: float = 15.0) -> float:
    """Tunggu sisa cooldown global 429 (maks max_wait detik). Return durasi tidur."""
    with _RL_LOCK:
        rem = _RL_UNTIL - time.time()
    if rem <= 0:
        return 0.0
    sleep_sec = min(rem, max_wait)
    dbg(f"global rate limit aktif: menunggu {sleep_sec:.2f}s sebelum retry")
    time.sleep(sleep_sec)
    return sleep_sec


# ---------------------------------------------------------------------------
# Auth state thread-safe untuk refresh token 401/403
# ---------------------------------------------------------------------------

def make_auth_state(token: str, member_id: Any) -> Dict[str, Any]:
    return {
        "token": token,
        "member_id": member_id,
        "lock": threading.Lock(),
    }


def _refresh_media_token(
    session: requests.Session,
    failed_token: str,
    auth_state: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    if auth_state is not None:
        with auth_state["lock"]:
            cur = auth_state.get("token")
            if cur and cur != failed_token:
                return str(cur)
            r = session.get(P3_TOKEN_URL, params=KEY_PARAMS, timeout=15)
            r.raise_for_status()
            data_tok = r.json() or {}
            new_token = data_tok.get("token") or data_tok.get("mediaToken")
            if new_token and new_token != failed_token:
                auth_state["token"] = new_token
                return str(new_token)
            return None

    r = session.get(P3_TOKEN_URL, params=KEY_PARAMS, timeout=15)
    r.raise_for_status()
    data_tok = r.json() or {}
    new_token = data_tok.get("token") or data_tok.get("mediaToken")
    if new_token and new_token != failed_token:
        return str(new_token)
    return None


# ---------------------------------------------------------------------------
# MPD
# ---------------------------------------------------------------------------

def extract_kids_from_mpd_xml(xml_text: str) -> List[str]:
    root = ET.fromstring(xml_text)
    ns = "urn:mpeg:cenc:2013"
    out: List[str] = []
    zero_kid = b64url_norm("00000000-0000-0000-0000-000000000000")
    for el in root.iter():
        kid = el.attrib.get(f"{{{ns}}}default_KID") or el.attrib.get("default_KID")
        if not kid:
            continue
        for part in kid.split():
            v = b64url_norm(part.strip())
            if v and v != zero_kid and v not in out:
                out.append(v)
    return out


def extract_kids_from_mpd_url(session: requests.Session, mpd_url: str) -> Tuple[Optional[str], List[str]]:
    if _SKIP_MPD:
        return "mpd_skipped", []
    if not mpd_url:
        return "no_mpd_url", []
    try:
        r = session.get(mpd_url, timeout=15)
        if r.status_code != 200:
            return f"mpd_{r.status_code}", []
        kids = normalize_kids_list(extract_kids_from_mpd_xml(r.text))
        return (None, kids) if kids else ("no_kid", [])
    except Exception as e:
        return f"mpd_err:{e}", []


def get_mpd_kids(session: requests.Session, pid: str) -> Tuple[Optional[str], List[str]]:
    if _SKIP_MPD:
        return "mpd_skipped", []
    return extract_kids_from_mpd_url(session, VOD_MPD_FMT.format(program_id=pid))


# ---------------------------------------------------------------------------
# Resolusi konflik key
# ---------------------------------------------------------------------------

def resolve_conflicting_pairs(
    candidates: List[Dict[str, str]],
    label: str = "",
    flag_shared_k: bool = False,
) -> Tuple[List[Dict[str, str]], Set[str]]:
    """Validasi pasangan (kid, k).

    - flag_shared_k=True  (dipakai saat batch response awal dengan retry tersedia):
      Tandai KID yang punya >1 k ATAU berbagi k yang sama agar diverifikasi ulang
      secara individual.
    - flag_shared_k=False (pasca-retry, sanitasi, dan render):
      * 1 kid -> >1 k : pertahankan entri pertama (terbaru/prioritas) dan log warn.
      * 1 k -> >1 kid : izinkan key reuse (valid di ClearKey/CENC) dan log dbg.
    """
    tag = f" [{label}]" if label else ""
    cleaned: List[Dict[str, str]] = []
    for item in candidates:
        ck = clean_key(item)
        if ck:
            cleaned.append(ck)

    kid_to_ks: Dict[str, Set[str]] = {}
    k_to_kids: Dict[str, Set[str]] = {}
    for item in cleaned:
        kid_to_ks.setdefault(item["kid"], set()).add(item["k"])
        k_to_kids.setdefault(item["k"], set()).add(item["kid"])

    if not flag_shared_k:
        for k_val, kids in k_to_kids.items():
            if len(kids) > 1:
                dbg(f"shared key{tag}: k dipakai oleh {len(kids)} kid ({sorted(kids)})")
        valid: List[Dict[str, str]] = []
        seen_kids: Set[str] = set()
        for item in cleaned:
            kid = item["kid"]
            if kid in seen_kids:
                if len(kid_to_ks[kid]) > 1:
                    warn(f"konflik{tag}: kid='{kid}' punya >1 k, pertahankan entri pertama")
                continue
            seen_kids.add(kid)
            valid.append(item)
        return valid, set()

    conflicted_kids: Set[str] = set()
    conflicted_ks: Set[str] = set()

    for kid, ks in kid_to_ks.items():
        if len(ks) > 1:
            conflicted_kids.add(kid)
            conflicted_ks.update(ks)
            dbg(f"konflik{tag}: kid='{kid}' punya >1 k ({len(ks)}) -> verifikasi individual")

    for k_val, kids in k_to_kids.items():
        if len(kids) > 1:
            conflicted_ks.add(k_val)
            conflicted_kids.update(kids)
            dbg(f"konflik{tag}: k dipakai >1 kid ({sorted(kids)}) -> verifikasi individual")

    changed = True
    while changed:
        changed = False
        for item in cleaned:
            kid = item["kid"]
            k_val = item["k"]
            if kid in conflicted_kids and k_val not in conflicted_ks:
                conflicted_ks.add(k_val)
                changed = True
            elif k_val in conflicted_ks and kid not in conflicted_kids:
                conflicted_kids.add(kid)
                changed = True

    valid = []
    seen_kids = set()
    for item in cleaned:
        kid = item["kid"]
        k_val = item["k"]
        if kid in conflicted_kids or k_val in conflicted_ks:
            continue
        if kid not in seen_kids:
            seen_kids.add(kid)
            valid.append(item)

    if conflicted_kids:
        dbg(f"verifikasi konflik{tag}: {len(conflicted_kids)} kid ditandai, {len(valid)} langsung valid")
    return valid, conflicted_kids


def sanitize_channel_keys(channel_keys: Dict[str, List[Dict[str, str]]]) -> None:
    for cid in list(channel_keys.keys()):
        sanitized, _ = resolve_conflicting_pairs(
            channel_keys[cid], label=f"san:{cid}", flag_shared_k=False
        )
        if sanitized:
            channel_keys[cid] = sanitized
        else:
            channel_keys.pop(cid, None)


# ---------------------------------------------------------------------------
# Lisensi
# ---------------------------------------------------------------------------

def fetch_license_bulk_or_single(
    session: requests.Session,
    token: str,
    cid: str,
    kids: List[str],
    member_id: Any,
    label: str = "",
    conflict_retry_left: int = 1,
    attempt: int = 1,
    auth_retry_left: int = 1,
    auth_state: Optional[Dict[str, Any]] = None,
    _rl_check_skip: bool = True,
) -> List[Dict[str, str]]:
    if not kids:
        return []
    tag = f" [{label}]" if label else ""
    active_token = str(auth_state.get("token") if auth_state and auth_state.get("token") else token)

    if _rl_check_skip and attempt == 1 and _rl_is_active():
        dbg(f"lisensi{tag}: global rate limit aktif, skip {len(kids)} KID")
        return []

    dbg(f"lisensi{tag} cid={cid} kids={len(kids)} retry_left={conflict_retry_left} attempt={attempt}")

    try:
        r = session.post(
            P3_LICENSE_URL,
            params={"t": active_token, "cid": cid, "ct": "channel"},
            json={"kids": kids},
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            timeout=15,
        )
    except Exception as e:
        warn(f"lisensi{tag} request error: {e}")
        return []

    if r.status_code in (401, 403):
        if auth_retry_left <= 0:
            warn(f"lisensi{tag} {r.status_code} auth error cid={cid}, batas refresh habis")
            return []
        warn(f"lisensi{tag} {r.status_code} auth error cid={cid}, coba refresh token")
        try:
            new_token = _refresh_media_token(session, active_token, auth_state=auth_state)
            if new_token:
                dbg(f"lisensi{tag}: token refreshed, retry")
                return fetch_license_bulk_or_single(
                    session, new_token, cid, kids, member_id,
                    label=label,
                    conflict_retry_left=conflict_retry_left,
                    attempt=attempt,
                    auth_retry_left=auth_retry_left - 1,
                    auth_state=auth_state,
                    _rl_check_skip=False,
                )
        except Exception as e:
            warn(f"lisensi{tag} refresh token gagal: {e}")
        return []

    if r.status_code == 400 and len(kids) > 1:
        mid = len(kids) // 2
        dbg(f"lisensi{tag} 400 -> pecah {len(kids)} menjadi [{mid}] + [{len(kids) - mid}]")
        left = fetch_license_bulk_or_single(
            session, active_token, cid, kids[:mid], member_id, label,
            conflict_retry_left, attempt, auth_retry_left, auth_state, _rl_check_skip=False,
        )
        right = fetch_license_bulk_or_single(
            session, active_token, cid, kids[mid:], member_id, label,
            conflict_retry_left, attempt, auth_retry_left, auth_state, _rl_check_skip=False,
        )
        combined = left + right
        valid, _ = resolve_conflicting_pairs(combined, label=f"{label}:split", flag_shared_k=False)
        return valid

    if r.status_code == 400:
        dbg(f"lisensi{tag} 400 individual kid={kids[0]} body={r.text[:200]}")
        return []

    if r.status_code == 429:
        _rl_activate(10.0)
        if attempt <= 3:
            delay = min(15.0, (1.5 * (2 ** (attempt - 1)))) + random.uniform(0.1, 0.7)
            warn(f"lisensi{tag} 429 rate-limited, backoff {delay:.2f}s (attempt {attempt})")
            time.sleep(delay)
            return fetch_license_bulk_or_single(
                session, active_token, cid, kids, member_id, label,
                conflict_retry_left, attempt + 1, auth_retry_left, auth_state, _rl_check_skip=False,
            )
        warn(f"lisensi{tag} 429 rate-limited, menyerah setelah {attempt} percobaan.")
        return []

    try:
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        warn(f"lisensi{tag} response error: {e}")
        return []

    if not isinstance(data, dict):
        warn(f"lisensi{tag} response bukan dict: {type(data).__name__}")
        return []

    raw_items = data.get("keys") or []
    base_resp = {k: v for k, v in data.items() if k != "keys"}

    candidates: List[Dict[str, str]] = []
    for it in raw_items:
        if not isinstance(it, dict) or "kid" not in it or "k" not in it:
            continue
        kid_v = str(it["kid"]).strip()
        k_v = str(it["k"]).strip()
        kty_v = str(it.get("kty") or "oct")
        norm_kid = b64url_norm(kid_v)
        if not norm_kid:
            continue

        if k_v.count(".") >= 2:
            parts = k_v.split(".")
            single_resp = {**base_resp, "keys": [dict(it)]}
            try:
                dec = decrypt_key(single_resp, parts[0], parts[1], parts[2], kid_v, member_id)
            except Exception as e:
                dbg(f"decrypt error kid={norm_kid}: {e}")
                continue
            dec_list = dec.get("keys") if isinstance(dec, dict) and isinstance(dec.get("keys"), list) else []
            # Strict matching: harus ada kid yang cocok. Tidak ada fallback ke dec_list[0].
            matched = next(
                (c for c in dec_list if isinstance(c, dict) and b64url_norm(str(c.get("kid", ""))) == norm_kid),
                None,
            )
            if not matched:
                dbg(f"decrypt mismatch kid={norm_kid}: tidak ada match di dec_list ({len(dec_list)} item)")
                continue
            norm_k = b64url_norm(str(matched.get("k", "")))
            norm_kty = str(matched.get("kty", kty_v))
        else:
            norm_k = b64url_norm(k_v)
            norm_kty = kty_v

        ck = clean_key({"kid": norm_kid, "k": norm_k, "kty": norm_kty})
        if ck:
            candidates.append(ck)

    valid_keys, conflicted_kids = resolve_conflicting_pairs(
        candidates,
        label=f"{label}:batch",
        flag_shared_k=(conflict_retry_left > 0 and len(kids) > 1),
    )

    if conflicted_kids and conflict_retry_left > 0:
        dbg(f"ulangi individual {len(conflicted_kids)} kid berkonflik/shared{tag}")
        retried: List[Dict[str, str]] = []
        for bad_kid in sorted(conflicted_kids):
            retried.extend(fetch_license_bulk_or_single(
                session, active_token, cid, [bad_kid], member_id,
                label=f"{label}:retry:{bad_kid}",
                conflict_retry_left=conflict_retry_left - 1,
                attempt=attempt,
                auth_retry_left=auth_retry_left,
                auth_state=auth_state,
                _rl_check_skip=False,
            ))
        # Hasil retry individual sudah terverifikasi ketat -> izinkan key reuse sah (flag_shared_k=False)
        combined, _ = resolve_conflicting_pairs(
            retried + valid_keys,
            label=f"{label}:post_retry",
            flag_shared_k=False,
        )
        return combined

    return valid_keys


def ensure_media_auth(
    session: requests.Session,
    cached_auth: Optional[Tuple[str, Any]],
) -> Tuple[str, Any]:
    if cached_auth and cached_auth[0] and cached_auth[1]:
        return cached_auth
    ok_g, info_g = guest_web(session)
    member_id = info_g.get("field_1") if ok_g else None
    if not member_id:
        raise RuntimeError("Gagal mendapatkan member_id dari guest_web")
    tok_res = session.get(P3_TOKEN_URL, params=KEY_PARAMS, timeout=15)
    tok_res.raise_for_status()
    data = tok_res.json() or {}
    media_token = data.get("token") or data.get("mediaToken")
    if not media_token:
        raise RuntimeError("Gagal mendapatkan media_token")
    return media_token, member_id