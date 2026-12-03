import base64
import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

import requests

from decryption import decrypt_key, guest_web

CHANNELS_URL = "https://api.p-c3-e.abema-tv.com/v1/channels"
EPG_URL = "https://raw.githubusercontent.com/dbghelp/Abema-TV-EPG/refs/heads/main/abema.xml"
LICENSE_URL = "https://license.p-c3-e.abema-tv.com/abematv-dash"
TOKEN_URL = "https://api.p-c3-e.abema-tv.com/v1/media/token"

STATE_FILE = os.getenv("ABEMA_STATE_FILE", "abema_state.json")
PLAYLIST_FILE = os.getenv("ABEMA_PLAYLIST_FILE", "playlist.m3u")

MAX_KID_KEY = int(os.getenv("ABEMA_MAX_KID_KEY", "48"))

KEY_PARAMS = {
    "osName": "pc",
    "osVersion": "1.0.0",
    "osLand": "ja",
    "osTimezone": "Asia/Tokyo",
    "appVersion": "v25.1009.2",
}

# ---------------------------------------------------------------------------
# Group rules & display name helper
# ---------------------------------------------------------------------------

GROUP_ORDER = ["Anime", "News", "Special", "Drama", "Sports", "Entertainment", "Other"]

CHANNEL_GROUP_RULES: List[tuple] = [
    ("Anime", [
        "abema-anime",
        "anime-special",
        "jumpfesta",
        "isekai-anime",
        "lovecomedy-anime",
        "dailylife-anime",
        "late-night-anime",
        "anime-live",
        "chibimaruko",
        "atashinchi",
        "chiikawa",
        "pokemon-",
        "conan",
        "onepiece",
        "family-anime",
        "80s-anime",
        "90s-anime",
        "00s-anime",
        "special-plus-7",
    ]),
    ("News", ["abema-news", "news-plus"]),
    ("Special", ["abema-special", "special-plus"]),
    ("Drama", [
        "asia-drama",
        "asia-love-comedy",
        "asia-loveromance",
        "asia-historical",
        "chinese-drama",
        "k-world",
        "drama",
    ]),
    ("Sports", ["world-sports", "fighting-sports", "njpw", "keirin-auto"]),
    ("Entertainment", ["mahjong", "shogi", "hiphop", "fishing", "commercial"]),
]


def get_channel_group(ch_id: str) -> str:
    """Tentukan grup berdasarkan ID channel (first-match-wins)."""
    if not ch_id:
        return "Other"
    for group_name, patterns in CHANNEL_GROUP_RULES:
        for pattern in patterns:
            if ch_id == pattern or ch_id.startswith(pattern):
                return group_name
    return "Other"


def channel_display_name(ch_id: str, api_name: Optional[str] = None) -> str:
    """Nama tampil: '<Nama Dari ID> (<Nama Jepang Asli dari API>)'.

    Aturan nama turunan: '-' → spasi, tiap kata di-title-case.
    Contoh:
      ('abema-anime', 'ABEMA アニメチャンネル')  → 'Abema Anime (ABEMA アニメチャンネル)'
      ('special-plus-7', 'アニメSPECIALチャンネル') → 'Special Plus 7 (アニメSPECIALチャンネル)'
      ('onepiece', None)                        → 'Onepiece'
    """
    if not ch_id:
        return (api_name or "").strip()

    parts = [p for p in ch_id.replace("-", " ").split(" ") if p]
    derived = " ".join(p.capitalize() for p in parts) if parts else ch_id

    api_clean = (api_name or "").strip()
    if not api_clean or api_clean == derived:
        return derived
    return f"{derived} ({api_clean})"


# ---------------------------------------------------------------------------
# Utilitas umum
# ---------------------------------------------------------------------------

def get_proxies() -> Optional[Dict[str, str]]:
    proxy_url = os.getenv("JP_PROXY_URL", "").strip()
    if not proxy_url:
        return None
    return {"http": proxy_url, "https": proxy_url}


def uuid_or_hex_to_base64url(kid_str: str) -> str:
    cleaned = kid_str.strip().replace("-", "")
    if len(cleaned) != 32:
        raise ValueError(f"Panjang KID tidak valid (diharapkan 32 hex chars): {kid_str}")
    raw_bytes = bytes.fromhex(cleaned)
    return base64.urlsafe_b64encode(raw_bytes).decode("ascii").rstrip("=")


def normalize_to_b64url(val: str) -> str:
    s = val.strip()
    if re.fullmatch(r"[0-9a-fA-F]{32}", s):
        return base64.urlsafe_b64encode(bytes.fromhex(s)).decode("ascii").rstrip("=")
    padded = s.replace("-", "+").replace("_", "/")
    padded += "=" * ((4 - len(padded) % 4) % 4)
    try:
        raw = base64.b64decode(padded)
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    except Exception:
        return s.rstrip("=")


def compute_channel_signature(ch_id: str, ch_name: str, logo_url: str, mpd_url: str, ch_raw: Dict[str, Any]) -> str:
    payload = {
        "id": ch_id,
        "name": ch_name,
        "logo_url": logo_url,
        "mpd_url": mpd_url,
        "playback": ch_raw.get("playback"),
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# State I/O
# ---------------------------------------------------------------------------

def load_state(state_path: str) -> Dict[str, Dict[str, Any]]:
    if not os.path.exists(state_path):
        return {}
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("channels"), dict):
            return data["channels"]
        if isinstance(data, dict):
            return data
    except Exception as exc:
        print(f"[Peringatan] Gagal membaca state ({state_path}): {exc}. Mulai dari state kosong.")
    return {}


def save_state(state_path: str, channels_state: Dict[str, Dict[str, Any]]) -> None:
    wrapper = {"channels": dict(sorted(channels_state.items(), key=lambda kv: kv[0]))}
    tmp_path = f"{state_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(wrapper, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, state_path)


def extract_kid_key_list_from_state_entry(old_entry: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Ambil kid_key_list dari state (mendukung migrasi format lama)."""
    if not isinstance(old_entry, dict):
        return []

    if isinstance(old_entry.get("kid_key_list"), list):
        result: List[Dict[str, str]] = []
        seen = set()
        for item in old_entry["kid_key_list"]:
            if not isinstance(item, dict):
                continue
            kid = str(item.get("kid", "")).strip()
            k = str(item.get("k", "")).strip()
            if kid and k and kid not in seen:
                result.append({"kid": kid, "k": k, "kty": str(item.get("kty", "oct"))})
                seen.add(kid)
        return result

    license_obj = old_entry.get("license_obj")
    if isinstance(license_obj, dict):
        result = []
        seen = set()
        for item in license_obj.get("keys", []) or []:
            if not isinstance(item, dict):
                continue
            kid = str(item.get("kid", "")).strip()
            k = str(item.get("k", "")).strip()
            if kid and k and kid not in seen:
                result.append({"kid": kid, "k": k, "kty": str(item.get("kty", "oct"))})
                seen.add(kid)
        return result

    return []


def merge_kid_key_list(
    old_list: List[Dict[str, str]],
    new_keys: List[Dict[str, str]],
    current_kids: Optional[List[str]] = None,
    limit: int = MAX_KID_KEY,
) -> List[Dict[str, str]]:
    merged: Dict[str, Dict[str, str]] = {}

    for item in old_list:
        kid = item.get("kid")
        if kid and kid not in merged:
            merged[kid] = {"kid": kid, "k": item.get("k", ""), "kty": item.get("kty", "oct")}

    for item in new_keys:
        kid = item.get("kid")
        if not kid:
            continue
        if kid in merged:
            del merged[kid]
        merged[kid] = {"kid": kid, "k": item.get("k", ""), "kty": item.get("kty", "oct")}

    if limit > 0 and len(merged) > limit:
        current_set = set(current_kids or [])
        items = list(merged.items())
        current_items = [(k, v) for k, v in items if k in current_set]
        other_items = [(k, v) for k, v in items if k not in current_set]

        kept = current_items[-limit:]
        remaining = limit - len(kept)
        if remaining > 0:
            kept = other_items[-remaining:] + kept

        kept_set = {k for k, _ in kept}
        merged = {k: v for k, v in items if k in kept_set}

    return list(merged.values())


# ---------------------------------------------------------------------------
# HTTP fetchers
# ---------------------------------------------------------------------------

def fetch_channels(session: requests.Session, proxies: Optional[Dict[str, str]]) -> List[Dict[str, Any]]:
    resp = session.get(CHANNELS_URL, proxies=proxies, timeout=20)
    resp.raise_for_status()
    return resp.json().get("channels", [])


def fetch_media_token(session: requests.Session, proxies: Optional[Dict[str, str]]) -> str:
    resp = session.get(TOKEN_URL, params=KEY_PARAMS, proxies=proxies, timeout=20)
    if resp.status_code >= 400:
        raise RuntimeError(f"Token API gagal (HTTP {resp.status_code}): {resp.text[:300]}")
    data = resp.json()
    token = data.get("token") or data.get("mediaToken") or data.get("accessToken")
    if isinstance(token, str) and token.strip():
        return token.strip()
    raise ValueError(f"Token tidak ditemukan pada respons token API: {data}")


def extract_kids_from_mpd(mpd_xml: str) -> List[str]:
    root = ET.fromstring(mpd_xml)
    cenc_ns = "urn:mpeg:cenc:2013"
    found: List[str] = []

    for elem in root.iter():
        kid = elem.attrib.get(f"{{{cenc_ns}}}default_KID") or elem.attrib.get("default_KID")
        if kid:
            val = kid.strip()
            if val and val != "00000000-0000-0000-0000-000000000000" and val not in found:
                found.append(val)

    if not found:
        for match in re.finditer(r'default_KID=["\']([^"\']+)["\']', mpd_xml):
            val = match.group(1).strip()
            if val and val != "00000000-0000-0000-0000-000000000000" and val not in found:
                found.append(val)

    return found


def decrypt_key_item(item: Dict[str, Any], full_response: Dict[str, Any], member_id: str) -> Dict[str, str]:
    kid_val = str(item.get("kid", ""))
    k_val = str(item.get("k", ""))
    kty_val = str(item.get("kty", "oct"))

    if k_val.count(".") >= 2:
        parts = k_val.split(".")
        k_slice, y_slice, hash_iv = parts[0], parts[1], parts[-1]
        dec_json = decrypt_key(dict(full_response), k_slice, y_slice, hash_iv, kid_val, member_id)
        first = (dec_json.get("keys") or [item])[0]
        return {
            "kty": str(first.get("kty", kty_val)),
            "k": normalize_to_b64url(str(first.get("k", k_val))),
            "kid": normalize_to_b64url(str(first.get("kid", kid_val))),
        }

    return {
        "kty": kty_val,
        "k": normalize_to_b64url(k_val),
        "kid": normalize_to_b64url(kid_val),
    }


def fetch_license_keys(
    session: requests.Session,
    token: str,
    channel_id: str,
    kids_b64url: List[str],
    member_id: str,
    proxies: Optional[Dict[str, str]],
) -> List[Dict[str, str]]:
    if not kids_b64url:
        return []

    params = {"t": token, "cid": channel_id, "ct": "channel"}
    payload = {"kids": kids_b64url, "type": "temporary"}
    headers = {"Content-Type": "application/json", "Accept": "application/json"}

    resp = session.post(LICENSE_URL, params=params, json=payload, headers=headers, proxies=proxies, timeout=20)
    try:
        data = resp.json()
    except ValueError:
        resp.raise_for_status()
        return []

    if resp.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
        raise RuntimeError(f"License API gagal (HTTP {resp.status_code}): {json.dumps(data, ensure_ascii=False)}")

    clean_keys: List[Dict[str, str]] = []
    if isinstance(data, dict) and isinstance(data.get("keys"), list):
        for item in data["keys"]:
            if isinstance(item, dict) and "k" in item and "kid" in item:
                clean_keys.append(decrypt_key_item(item, data, member_id))

    return clean_keys


# ---------------------------------------------------------------------------
# M3U builder (dengan grouping)
# ---------------------------------------------------------------------------

def _entry_sort_key(entry: Dict[str, Any]):
    g = get_channel_group(entry["id"])
    try:
        gi = GROUP_ORDER.index(g)
    except ValueError:
        gi = len(GROUP_ORDER)
    return (gi, entry["id"])


def build_m3u(entries: List[Dict[str, Any]], output_path: str = PLAYLIST_FILE) -> None:
    sorted_entries = sorted(entries, key=_entry_sort_key)

    lines: List[str] = [f'#EXTM3U url-tvg="{EPG_URL}" refresh="3600"']

    for item in sorted_entries:
        ch_id = item["id"]
        ch_name = item["name"]
        logo_url = item["logo_url"]
        mpd_url = item["mpd_url"]
        kid_key_list: List[Dict[str, str]] = item.get("kid_key_list") or []
        group = get_channel_group(ch_id)

        lines.append("")
        lines.append(
            f'#EXTINF:-1 tvg-id="{ch_id}" tvg-logo="{logo_url}" group-title="{group}", {ch_name}'
        )
        if kid_key_list:
            trimmed = kid_key_list[-MAX_KID_KEY:] if MAX_KID_KEY > 0 else kid_key_list
            license_obj = {"keys": trimmed, "type": "temporary"}
            license_json = json.dumps(license_obj, ensure_ascii=False, separators=(",", ":"))
            lines.append("#KODIPROP:inputstream.adaptive.license_type=clearkey")
            lines.append(f"#KODIPROP:inputstream.adaptive.license_key={license_json}")
        lines.append(mpd_url)

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).lstrip("\n") + "\n")


# ---------------------------------------------------------------------------
# Helper untuk membuat entry state
# ---------------------------------------------------------------------------

def make_state_entry(
    ch_id: str,
    api_name: str,
    logo_url: str,
    mpd_url: str,
    data_sig: str,
    kid_key_list: List[Dict[str, str]],
) -> Dict[str, Any]:
    return {
        "id": ch_id,
        "name": channel_display_name(ch_id, api_name),
        "api_name": api_name,
        "logo_url": logo_url,
        "mpd_url": mpd_url,
        "data_sig": data_sig,
        "kid_key_list": kid_key_list,
    }


def make_playlist_entry(
    ch_id: str,
    api_name: str,
    logo_url: str,
    mpd_url: str,
    kid_key_list: List[Dict[str, str]],
) -> Dict[str, Any]:
    return {
        "id": ch_id,
        "name": channel_display_name(ch_id, api_name),
        "logo_url": logo_url,
        "mpd_url": mpd_url,
        "kid_key_list": kid_key_list,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    proxies = get_proxies()
    use_ds_host = os.getenv("USE_DS_HOST", "0").strip() == "1"
    prune_removed = os.getenv("PRUNE_REMOVED", "1").strip() == "1"

    prev_channels_state = load_state(STATE_FILE)
    next_channels_state: Dict[str, Dict[str, Any]] = {}
    playlist_entries: List[Dict[str, Any]] = []

    skipped_count = 0
    updated_count = 0
    added_count = 0
    nodrm_count = 0

    with requests.Session() as session:
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        })

        print("[0/3] Login guest & mengambil member_id...")
        ok, guest_info = guest_web(session)
        member_id = guest_info.get("field_1") if ok else None
        if not member_id:
            raise RuntimeError("Gagal mendapatkan member_id dari guest_web.")

        print("[1/3] Mengambil daftar channel...")
        channels = fetch_channels(session, proxies)
        print(f"Ditemukan {len(channels)} channel.")

        token: Optional[str] = None

        def ensure_media_token() -> str:
            nonlocal token
            if not token:
                print("[2/3] Mengambil media token...")
                token = fetch_media_token(session, proxies)
                print("Token berhasil didapatkan.")
            return token

        print("[3/3] Memeriksa perubahan KID & mengakumulasi key...")
        active_ids = set()

        for ch in channels:
            ch_id = ch.get("id", "")
            if not ch_id:
                continue

            # Nama Jepang asli dari API (dipertahankan), nama tampil diturunkan dari ID
            api_name = str(ch.get("name", "") or "")
            ch_name = channel_display_name(ch_id, api_name)

            playback = ch.get("playback") or {}
            mpd_url = playback.get("dash") or playback.get("dashIPTV")
            if not mpd_url:
                continue

            active_ids.add(ch_id)

            if use_ds_host:
                mpd_url = mpd_url.replace(
                    "https://linear-abematv.akamaized.net/",
                    "https://ds-linear-abematv.akamaized.net/",
                )

            logo_url = f"https://image.p-c2-x.abema-tv.com/image/channels/{ch_id}/logo.png"
            # signature tetap pakai api_name untuk mendeteksi perubahan data asli
            data_sig = compute_channel_signature(ch_id, api_name, logo_url, mpd_url, ch)

            old_entry = prev_channels_state.get(ch_id)
            old_kid_keys = extract_kid_key_list_from_state_entry(old_entry)
            old_kid_set = {item["kid"] for item in old_kid_keys}

            try:
                mpd_resp = session.get(mpd_url, proxies=proxies, timeout=20)
                mpd_resp.raise_for_status()

                kids_raw = extract_kids_from_mpd(mpd_resp.text)
                kids_b64url = [uuid_or_hex_to_base64url(k) for k in kids_raw]

                # --- Kasus 1: KID kosong (iklan/jeda) ---
                if not kids_b64url:
                    if old_kid_keys:
                        next_channels_state[ch_id] = make_state_entry(
                            ch_id, api_name, logo_url, mpd_url, data_sig, old_kid_keys
                        )
                        playlist_entries.append(make_playlist_entry(
                            ch_id, api_name, logo_url, mpd_url, old_kid_keys
                        ))
                        skipped_count += 1
                        print(f"  - [{ch_id}] Lewati (KID kosong/iklan, pertahankan {len(old_kid_keys)} key)")
                        continue

                    next_channels_state[ch_id] = make_state_entry(
                        ch_id, api_name, logo_url, mpd_url, data_sig, []
                    )
                    playlist_entries.append(make_playlist_entry(
                        ch_id, api_name, logo_url, mpd_url, []
                    ))
                    nodrm_count += 1
                    print(f"  - [{ch_id}] Tanpa DRM (KID kosong & tidak ada pendahulu)")
                    continue

                # --- Kasus 2: Ada KID ---
                new_kids = [k for k in kids_b64url if k not in old_kid_set]

                if not new_kids and old_kid_keys:
                    next_channels_state[ch_id] = make_state_entry(
                        ch_id, api_name, logo_url, mpd_url, data_sig, old_kid_keys
                    )
                    playlist_entries.append(make_playlist_entry(
                        ch_id, api_name, logo_url, mpd_url, old_kid_keys
                    ))
                    skipped_count += 1
                    print(f"  - [{ch_id}] Lewati (tidak ada KID baru, {len(old_kid_keys)} key tersimpan)")
                    continue

                fetch_kids = new_kids if (new_kids and old_kid_keys) else kids_b64url

                active_token = ensure_media_token()
                new_key_list = fetch_license_keys(
                    session, active_token, ch_id, fetch_kids, member_id, proxies,
                )

                kid_key_list = merge_kid_key_list(
                    old_kid_keys, new_key_list, current_kids=kids_b64url, limit=MAX_KID_KEY,
                )

                next_channels_state[ch_id] = make_state_entry(
                    ch_id, api_name, logo_url, mpd_url, data_sig, kid_key_list
                )
                playlist_entries.append(make_playlist_entry(
                    ch_id, api_name, logo_url, mpd_url, kid_key_list
                ))

                if old_entry is None:
                    added_count += 1
                    alasan = "saluran baru"
                else:
                    updated_count += 1
                    alasan = f"{len(new_kids)} KID baru"

                print(f"  - [{ch_id}] Update ({alasan}) | Total key: {len(kid_key_list)}/{MAX_KID_KEY}")

            except Exception as exc:
                print(f"  - [{ch_id}] Gagal diproses: {exc}")
                if old_entry:
                    fallback_keys = extract_kid_key_list_from_state_entry(old_entry)
                    # api_name masih tersedia di scope loop ini
                    next_channels_state[ch_id] = make_state_entry(
                        ch_id, api_name or old_entry.get("api_name", ""),
                        old_entry.get("logo_url", logo_url),
                        old_entry.get("mpd_url", mpd_url),
                        old_entry.get("data_sig", data_sig),
                        fallback_keys,
                    )
                    playlist_entries.append(make_playlist_entry(
                        ch_id, api_name or old_entry.get("api_name", ""),
                        old_entry.get("logo_url", logo_url),
                        old_entry.get("mpd_url", mpd_url),
                        fallback_keys,
                    ))

        if not prune_removed:
            for old_id, old_entry in prev_channels_state.items():
                if old_id not in active_ids:
                    fallback_keys = extract_kid_key_list_from_state_entry(old_entry)
                    # Pakai api_name tersimpan; kalau tidak ada (state lama), nama tampil
                    # akan jatuh ke nama turunan saja
                    api_name = old_entry.get("api_name", "")
                    next_channels_state[old_id] = make_state_entry(
                        old_id, api_name,
                        old_entry.get("logo_url", ""),
                        old_entry.get("mpd_url", ""),
                        old_entry.get("data_sig", ""),
                        fallback_keys,
                    )
                    playlist_entries.append(make_playlist_entry(
                        old_id, api_name,
                        old_entry.get("logo_url", ""),
                        old_entry.get("mpd_url", ""),
                        fallback_keys,
                    ))

        save_state(STATE_FILE, next_channels_state)
        build_m3u(playlist_entries, PLAYLIST_FILE)

        group_counts: Dict[str, int] = {}
        for e in playlist_entries:
            g = get_channel_group(e["id"])
            group_counts[g] = group_counts.get(g, 0) + 1

        total_keys = sum(len(e.get("kid_key_list") or []) for e in playlist_entries)
        print(
            f"Selesai. Total M3U: {len(playlist_entries)} | "
            f"Baru: {added_count} | Update: {updated_count} | "
            f"Tanpa DRM: {nodrm_count} | Lewati: {skipped_count} | "
            f"Total KID+key: {total_keys} (max {MAX_KID_KEY}/channel)"
        )
        print("Distribusi grup: " + ", ".join(f"{g}={group_counts.get(g, 0)}" for g in GROUP_ORDER))


if __name__ == "__main__":
    main()
