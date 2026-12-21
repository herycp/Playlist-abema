from concurrent.futures import ThreadPoolExecutor
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import argparse
import base64
import binascii
import datetime
import hashlib
import hmac
import html
import re
import subprocess
import sys
import threading
import time
import uuid
import requests

HOST = "127.0.0.1"
PORT = 51041

PREFIX_VIDEO = "/video.abema"
PREFIX_LIVE = "/live.abema"
PREFIX_PLAYLIST = "/playlist/"
FAKE_CM_PATH = "/fake-cm.ts"

SCRIPT_DIR = Path(__file__).resolve().parent
FAKE_CM_GENERATOR_SCRIPT = SCRIPT_DIR / "make_fake_ts.py"
CM_FAKE_TS_PATH = SCRIPT_DIR / "cm_fake.ts"
CM_NOTICE_PNG_PATH = SCRIPT_DIR / "cm_notice.png"

# Timetable & license key cache TTL (seconds)
TIMETABLE_CACHE_TTL = 300
LICENSE_CACHE_TTL = 600

# Optional default values
DEFAULT_MAX_RES: int | None = None
DEFAULT_MAX_BW: int | None = None
DEFAULT_PACE_KBPS: float = 0.0
DEFAULT_CM_CUT: bool = False
DEFAULT_IGNORE_DISCONT: bool = False
DEFAULT_DEBUG_CM: bool = False

PROPAGATED_STREAM_PARAMS = (
    "max_res",
    "max_bw",
    "pace_kbps",
    "cm_cut",
    "ignore_discont",
    "debug_cm",
)

USAGE_GUIDE = """
====================================================================
                    ABEMA PROXY SERVER USAGE GUIDE
====================================================================
1. IPTV Playlist & EPG Endpoints:
   - M3U Playlist : http://{host}:{port}/playlist/abema.m3u
   - XMLTV EPG    : http://{host}:{port}/playlist/abema.xml
   - Playlist with global options for ALL channels:
     http://{host}:{port}/playlist/abema.m3u?max_res=480&pace_kbps=2000&cm_cut=1
   - Force refresh timetable cache:
     http://{host}:{port}/playlist/abema.m3u?refresh=1

2. Stream Proxy Prefixes:
   - Live TV      : http://{host}:{port}/live.abema/<upstream_host>/<path>.m3u8
   - VOD / Video  : http://{host}:{port}/video.abema/<upstream_host>/<path>.m3u8

3. Optional Query Parameters:
   - max_res=<height>   : Cap maximum resolution in master playlist (e.g. 720, 480)
   - max_bw=<bps>       : Cap maximum bandwidth in bits/sec (e.g. 2500000)
   - pace_kbps=<kbps>   : Throttle segment chunk delivery to player (e.g. 2000; 0 = unlimited)
   - cm_cut=1           : Route CM segments/blocks to local {fake_cm_path}
   - ignore_discont=1   : Remove #EXT-X-DISCONTINUITY tags from HLS manifests
   - debug_cm=1         : Print manifest tag & URI summary to [CM-INSPECT] logs
   - refresh=1          : Force fetch fresh timetable data

4. Fake CM Generator Guide ({generator_script}):
   - If {fake_ts_path} does not exist when the server starts, the server
     automatically runs: {python_bin} {generator_script}
   - Generate or update the notice image & TS segment manually:
     {python_bin} {generator_script}
   - Use your own image in the same folder (e.g. custom.png) without
     overwriting the generated image:
     {python_bin} {generator_script} --image custom.png --no-generate-image
   - Set clip duration in seconds (e.g. 3 seconds):
     {python_bin} {generator_script} --duration 3
   - Related files in script directory:
     * Image  : {notice_png_path}
     * Fake TS: {fake_ts_path}

5. Caching & Controls:
   - Timetable cache TTL is {ttl}s; license key cache TTL is {key_ttl}s
     with background pre-fetching when parsing HLS manifests.
   - Standalone AbemaTV auth & AES-128-ECB key decryption (no yt-dlp needed).
   - Press Ctrl+C to stop the server.
====================================================================
"""

CLIENT_DISCONNECT_ERRORS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
LICENSE_EXECUTOR = ThreadPoolExecutor(max_workers=4)


def _is_valid_ts_file(ts_path: Path) -> bool:
    if not ts_path.is_file():
        return False
    try:
        data = ts_path.read_bytes()
        return len(data) >= 188 and data[0] == 0x47
    except OSError:
        return False


def load_fake_cm_ts(
    ts_path: Path = CM_FAKE_TS_PATH,
    generator_script: Path = FAKE_CM_GENERATOR_SCRIPT,
) -> bytes:
    """Read cm_fake.ts from the script folder; if missing, run the generator script."""
    if _is_valid_ts_file(ts_path):
        return ts_path.read_bytes()

    if not generator_script.is_file():
        print(f"[FakeCM] Warning: {generator_script} not found.")
        return b""

    print(f"[FakeCM] {ts_path.name} not found, running {generator_script.name}...")
    proc = subprocess.run(
        [sys.executable, str(generator_script), "--output", str(ts_path)],
        cwd=str(SCRIPT_DIR),
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.stdout:
        print(proc.stdout.strip())
    if proc.returncode != 0:
        err_msg = proc.stderr.strip() if proc.stderr else f"exit code {proc.returncode}"
        print(f"[FakeCM] Failed running {generator_script.name}: {err_msg}")
        return b""

    if _is_valid_ts_file(ts_path):
        return ts_path.read_bytes()

    print(f"[FakeCM] Generated file {ts_path.name} is invalid.")
    return b""


CM_FAKE_TS = load_fake_cm_ts()


def build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=2,
        connect=2,
        read=1,
        backoff_factor=0.25,
        status_forcelist=(502, 503, 504),
        allowed_methods=frozenset(["GET", "HEAD", "POST"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32, max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
        }
    )
    return session


SESSION = build_session()


def _decode_base58(value: str, alphabet: str = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz") -> int:
    base = len(alphabet)
    num = 0
    for ch in value:
        idx = alphabet.find(ch)
        if idx < 0:
            raise ValueError(f"Invalid base58 character: {ch!r}")
        num = num * base + idx
    return num


def _aes_ecb_decrypt(ciphertext: bytes, key: bytes) -> bytes:
    cipher = Cipher(algorithms.AES(key), modes.ECB())
    decryptor = cipher.decryptor()
    return decryptor.update(ciphertext) + decryptor.finalize()


class AbemaNativeClient:
    """Standalone AbemaTV API & HLS license key client without yt-dlp."""

    _STRTABLE = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    _HKEY = bytes.fromhex("3AF0298C219469522A313570E8583005A642E73EDD58E3EA2FB7339D3DF1597E")
    _SECRETKEY = (
        b"v+Gjs=25Aw5erR!J8ZuvRrCx*rGswhB&qdHd_SYerEWdU&a?3DzN9BRbp5KwY4hEmcj5#fykMjJ="
        b"AuWz5GSMY-d@H7DMEh3M@9n2G552Us$$k9cD=3TxwWe86!x#Zyhe"
    )

    def __init__(self, http_session: requests.Session):
        self.session = http_session
        self.lock = threading.Lock()
        self.device_id: str | None = None
        self.user_token: str | None = None
        self.media_token: str | None = None
        self.media_token_fetched_at: float = 0.0
        self.media_token_ttl: float = 300.0

    @classmethod
    def generate_aks(cls, device_id: str) -> str:
        dev_bytes = device_id.encode("utf-8")
        now_ts = int(time.time())
        ts_1hour = int((now_ts // 3600 + 1) * 3600)
        time_struct = time.gmtime(ts_1hour)
        ts_1hour_bytes = str(ts_1hour).encode("utf-8")

        tmp = b""

        def mix_once(nonce: bytes):
            nonlocal tmp
            h = hmac.new(cls._SECRETKEY, digestmod=hashlib.sha256)
            h.update(nonce)
            tmp = h.digest()

        def mix_tmp(count: int):
            for _ in range(max(0, count)):
                mix_once(tmp)

        def mix_twist(nonce: bytes):
            encoded = base64.urlsafe_b64encode(tmp).rstrip(b"=")
            mix_once(encoded + nonce)

        mix_once(cls._SECRETKEY)
        mix_tmp(time_struct.tm_mon)
        mix_twist(dev_bytes)
        mix_tmp(time_struct.tm_mday % 5)
        mix_twist(ts_1hour_bytes)
        mix_tmp(time_struct.tm_hour % 5)

        return base64.urlsafe_b64encode(tmp).rstrip(b"=").decode("utf-8")

    def ensure_user_token(self, force_new: bool = False) -> str:
        with self.lock:
            if self.user_token and self.device_id and not force_new:
                return self.user_token

        device_id = str(uuid.uuid4())
        aks = self.generate_aks(device_id)
        resp = self.session.post(
            "https://api.abema.io/v1/users",
            json={
                "deviceId": device_id,
                "applicationKeySecret": aks,
            },
            headers={"Content-Type": "application/json"},
            timeout=(6, 15),
        )
        resp.raise_for_status()
        payload = resp.json()
        token = payload["token"]

        with self.lock:
            self.device_id = device_id
            self.user_token = token
            self.media_token = None
            self.media_token_fetched_at = 0.0
        return token

    def get_media_token(self, invalidate: bool = False) -> str:
        now = time.monotonic()
        with self.lock:
            if (
                not invalidate
                and self.media_token
                and (now - self.media_token_fetched_at) < self.media_token_ttl
            ):
                return self.media_token

        user_token = self.ensure_user_token(force_new=invalidate)
        resp = self.session.get(
            "https://api.abema.io/v1/media/token",
            params={
                "osName": "android",
                "osVersion": "6.0.1",
                "osLang": "ja_JP",
                "osTimezone": "Asia/Tokyo",
                "appId": "tv.abema",
                "appVersion": "3.27.1",
            },
            headers={"Authorization": f"bearer {user_token}"},
            timeout=(6, 15),
        )
        if resp.status_code == 401 and not invalidate:
            user_token = self.ensure_user_token(force_new=True)
            resp = self.session.get(
                "https://api.abema.io/v1/media/token",
                params={
                    "osName": "android",
                    "osVersion": "6.0.1",
                    "osLang": "ja_JP",
                    "osTimezone": "Asia/Tokyo",
                    "appId": "tv.abema",
                    "appVersion": "3.27.1",
                },
                headers={"Authorization": f"bearer {user_token}"},
                timeout=(6, 15),
            )

        resp.raise_for_status()
        token = resp.json()["token"]
        with self.lock:
            self.media_token = token
            self.media_token_fetched_at = time.monotonic()
        return token

    def call_api(self, endpoint: str, query: dict | None = None) -> dict:
        clean_ep = endpoint.lstrip("/")
        user_token = self.ensure_user_token(force_new=False)
        resp = self.session.get(
            f"https://api.abema.io/{clean_ep}",
            params=query or {},
            headers={"Authorization": f"bearer {user_token}"},
            timeout=(6, 20),
        )
        if resp.status_code == 401:
            user_token = self.ensure_user_token(force_new=True)
            resp = self.session.get(
                f"https://api.abema.io/{clean_ep}",
                params=query or {},
                headers={"Authorization": f"bearer {user_token}"},
                timeout=(6, 20),
            )
        resp.raise_for_status()
        return resp.json()

    def get_videokey_from_ticket(self, ticket: str) -> bytes:
        media_token = self.get_media_token(invalidate=False)
        resp = self.session.post(
            "https://license.abema.io/abematv-hls",
            params={"t": media_token},
            json={"kv": "a", "lt": ticket},
            headers={"Content-Type": "application/json"},
            timeout=(6, 15),
        )
        if resp.status_code in (401, 403):
            media_token = self.get_media_token(invalidate=True)
            resp = self.session.post(
                "https://license.abema.io/abematv-hls",
                params={"t": media_token},
                json={"kv": "a", "lt": ticket},
                headers={"Content-Type": "application/json"},
                timeout=(6, 15),
            )

        resp.raise_for_status()
        lic = resp.json()

        with self.lock:
            dev_id = self.device_id or ""

        key_num = _decode_base58(lic["k"], alphabet=self._STRTABLE)
        enc_video_key = key_num.to_bytes(16, byteorder="big")

        msg = f"{lic['cid']}{dev_id}".encode("utf-8")
        enc_key = hmac.new(self._HKEY, msg, digestmod=hashlib.sha256).digest()

        return _aes_ecb_decrypt(enc_video_key, enc_key)


ABEMA_CLIENT = AbemaNativeClient(SESSION)


class ProxyState:
    def __init__(
        self,
        timetable_ttl: int = TIMETABLE_CACHE_TTL,
        license_ttl: int = LICENSE_CACHE_TTL,
    ):
        self.lock = threading.Lock()
        self.last_orig_host = None
        self.cm_status_by_channel = {}

        # Timetable cache
        self.timetable_ttl = timetable_ttl
        self.timetable_data = None
        self.timetable_fetched_at = 0.0

        # License key cache: ticket -> (fetched_at_monotonic, bytes_key)
        self.license_ttl = license_ttl
        self.license_cache: dict[str, tuple[float, bytes]] = {}
        self.license_inflight: dict[str, threading.Event] = {}

    def get_timetable(self, force_refresh: bool = False):
        now = time.monotonic()
        with self.lock:
            is_valid = (
                self.timetable_data is not None
                and not force_refresh
                and (now - self.timetable_fetched_at) < self.timetable_ttl
            )
            if is_valid:
                return self.timetable_data
            stale_data = self.timetable_data

        try:
            fresh_data = ABEMA_CLIENT.call_api("v1/timetable/dataSet", {"debug": "false"})
            if not isinstance(fresh_data, dict):
                raise ValueError("Invalid timetable payload")

            with self.lock:
                self.timetable_data = fresh_data
                self.timetable_fetched_at = time.monotonic()
            return fresh_data
        except Exception:
            if stale_data is not None:
                return stale_data
            raise

    def prefetch_license_key(self, ticket: str):
        if not ticket:
            return
        with self.lock:
            cached = self.license_cache.get(ticket)
            if cached is not None and (time.monotonic() - cached[0]) < self.license_ttl:
                return
            if ticket in self.license_inflight:
                return
        LICENSE_EXECUTOR.submit(self._safe_prefetch_worker, ticket)

    def _safe_prefetch_worker(self, ticket: str):
        try:
            self.get_license_key(ticket, timeout=8.0)
        except Exception:
            pass

    def get_license_key(self, ticket: str, timeout: float = 8.0) -> bytes:
        deadline = time.monotonic() + timeout
        while True:
            now = time.monotonic()
            with self.lock:
                cached = self.license_cache.get(ticket)
                if cached is not None:
                    fetched_at, key_bytes = cached
                    if (now - fetched_at) < self.license_ttl:
                        return key_bytes

                inflight_event = self.license_inflight.get(ticket)
                if inflight_event is None:
                    event = threading.Event()
                    self.license_inflight[ticket] = event
                    is_owner = True
                else:
                    is_owner = False

            if not is_owner:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("License key wait timed out")
                inflight_event.wait(timeout=remaining)
                continue

            try:
                key_bytes = ABEMA_CLIENT.get_videokey_from_ticket(ticket)
                with self.lock:
                    self.license_cache[ticket] = (time.monotonic(), key_bytes)
                return key_bytes
            finally:
                with self.lock:
                    ev = self.license_inflight.pop(ticket, None)
                    if ev is not None:
                        ev.set()


STATE = ProxyState(
    timetable_ttl=TIMETABLE_CACHE_TTL,
    license_ttl=LICENSE_CACHE_TTL,
)


def _parse_bool_param(query: dict, key: str, default: bool) -> bool:
    if key not in query or not query[key]:
        return default
    val = query[key][0].strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


def _parse_optional_int(query: dict, key: str, default: int | None) -> int | None:
    if key not in query or not query[key]:
        return default
    val = query[key][0].strip()
    if val == "" or val.lower() in ("none", "off", "0"):
        return None
    return int(val) if val.isdigit() else default


def _parse_pace_kbps(query: dict, default: float) -> float:
    if "pace_kbps" not in query or not query["pace_kbps"]:
        return default
    val = query["pace_kbps"][0].strip()
    try:
        parsed = float(val)
        return max(0.0, parsed)
    except ValueError:
        return default


def _extract_propagated_params(query: dict) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for key in PROPAGATED_STREAM_PARAMS:
        if key in query and query[key]:
            raw_val = query[key][0].strip()
            if raw_val != "":
                pairs.append((key, raw_val))
    return pairs


def _append_query_params(url: str, extra_pairs: list[tuple[str, str]], overwrite: bool = True) -> str:
    if not extra_pairs:
        return url
    parts = urlsplit(url)
    existing = dict(parse_qsl(parts.query, keep_blank_values=True))
    for k, v in extra_pairs:
        if overwrite or k not in existing:
            existing[k] = v
    new_query = urlencode(existing)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))


def _build_upstream_query_string(raw_query: str) -> str:
    if not raw_query:
        return ""
    proxy_only_keys = set(PROPAGATED_STREAM_PARAMS) | {"refresh"}
    kept = [
        (k, v)
        for k, v in parse_qsl(raw_query, keep_blank_values=True)
        if k not in proxy_only_keys
    ]
    return urlencode(kept)


class AbemaProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self._handle_request(send_body=True)

    def do_HEAD(self):
        self._handle_request(send_body=False)

    def _safe_write(self, data: bytes) -> bool:
        try:
            self.wfile.write(data)
            return True
        except CLIENT_DISCONNECT_ERRORS:
            return False

    def _safe_send_error(self, code: int, message: str):
        try:
            if not self.wfile.closed:
                self.send_error(code, message)
        except CLIENT_DISCONNECT_ERRORS:
            pass
        except Exception:
            pass

    def _serve_cm_fake_ts(self, send_body: bool):
        if not CM_FAKE_TS:
            self._safe_send_error(404, "Fake CM TS not available")
            return
        self.send_response(200)
        self.send_header("Content-Type", "video/mp2t")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(CM_FAKE_TS)))
        self.end_headers()
        if send_body:
            self._safe_write(CM_FAKE_TS)

    def _handle_request(self, send_body: bool):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path == FAKE_CM_PATH:
                self._serve_cm_fake_ts(send_body=send_body)
                return

            ignore_discont = _parse_bool_param(query, "ignore_discont", DEFAULT_IGNORE_DISCONT)
            cm_cut_enabled = _parse_bool_param(query, "cm_cut", DEFAULT_CM_CUT)
            debug_cm = _parse_bool_param(query, "debug_cm", DEFAULT_DEBUG_CM)
            force_refresh = _parse_bool_param(query, "refresh", False)
            max_height = _parse_optional_int(query, "max_res", DEFAULT_MAX_RES)
            max_bandwidth = _parse_optional_int(query, "max_bw", DEFAULT_MAX_BW)
            pace_kbps = _parse_pace_kbps(query, DEFAULT_PACE_KBPS)
            propagated_params = _extract_propagated_params(query)

            if path.startswith(PREFIX_PLAYLIST):
                if not send_body:
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._serve_playlist_or_epg(
                    path[len(PREFIX_PLAYLIST):],
                    force_refresh=force_refresh,
                    propagated_params=propagated_params,
                )
                return

            if path.startswith(PREFIX_LIVE):
                self._proxy_abema_stream(
                    prefix=PREFIX_LIVE,
                    rest_path=path[len(PREFIX_LIVE):],
                    raw_query=parsed.query,
                    ignore_discont=ignore_discont,
                    cm_cut_enabled=cm_cut_enabled,
                    debug_cm=debug_cm,
                    max_height=max_height,
                    max_bandwidth=max_bandwidth,
                    pace_kbps=pace_kbps,
                    propagated_params=propagated_params,
                    send_body=send_body,
                )
                return

            if path.startswith(PREFIX_VIDEO):
                self._proxy_abema_stream(
                    prefix=PREFIX_VIDEO,
                    rest_path=path[len(PREFIX_VIDEO):],
                    raw_query=parsed.query,
                    ignore_discont=ignore_discont,
                    cm_cut_enabled=False,
                    debug_cm=debug_cm,
                    max_height=max_height,
                    max_bandwidth=max_bandwidth,
                    pace_kbps=pace_kbps,
                    propagated_params=propagated_params,
                    send_body=send_body,
                )
                return

            with STATE.lock:
                orig = STATE.last_orig_host

            if orig:
                target_url = f"https://{orig}{self.path}"
                self.send_response(301)
                self.send_header("Location", target_url)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._safe_send_error(404, "Not Found")

        except CLIENT_DISCONNECT_ERRORS:
            return
        except Exception as exc:
            self._safe_send_error(500, f"Handler error: {exc}")

    def _proxy_abema_stream(
        self,
        prefix: str,
        rest_path: str,
        raw_query: str,
        ignore_discont: bool,
        cm_cut_enabled: bool,
        debug_cm: bool,
        max_height: int | None,
        max_bandwidth: int | None,
        pace_kbps: float,
        propagated_params: list[tuple[str, str]],
        send_body: bool,
    ):
        key_prefix = "/key/"
        if rest_path.startswith(key_prefix):
            ticket = rest_path[len(key_prefix):]
            self._serve_license_key(ticket, send_body=send_body)
            return

        trimmed = rest_path.lstrip("/")
        if "/" not in trimmed:
            self._safe_send_error(400, "Invalid upstream path")
            return

        upstream_host, upstream_path = trimmed.split("/", 1)
        is_likely_m3u8 = upstream_path.lower().endswith(".m3u8")

        if cm_cut_enabled and not is_likely_m3u8 and self._is_cm_segment_uri(upstream_path):
            self._serve_cm_fake_ts(send_body=send_body)
            return

        upstream_query = _build_upstream_query_string(raw_query)
        upstream_url = f"https://{upstream_host}/{upstream_path}"
        if upstream_query:
            upstream_url = f"{upstream_url}?{upstream_query}"

        with STATE.lock:
            STATE.last_orig_host = upstream_host

        try:
            timeout_cfg = (6, 15) if is_likely_m3u8 else (6, 30)
            resp = SESSION.get(upstream_url, timeout=timeout_cfg, stream=not is_likely_m3u8)

            try:
                content_type = resp.headers.get("Content-Type", "application/octet-stream")
                is_m3u8 = is_likely_m3u8 or ("mpegurl" in content_type.lower())

                if is_m3u8:
                    raw_bytes = resp.content
                    if resp.status_code == 200:
                        text = raw_bytes.decode("utf-8", errors="replace")
                        channel_key = self._extract_channel_key(upstream_host, upstream_path)

                        if debug_cm:
                            self._inspect_cm_markers(channel_key, upstream_path, text)

                        tickets = re.findall(
                            r'URI="[^"]*?://[^"]*/([^"/\?]+)(?:\?[^"]*)?"', text
                        )
                        for t in set(tickets):
                            STATE.prefetch_license_key(t)
                        text = re.sub(r'URI="[^"]*?://', f'URI="{prefix}/key/', text)

                        text = self._filter_master_manifest(
                            text, max_height=max_height, max_bandwidth=max_bandwidth
                        )

                        if cm_cut_enabled:
                            text = self._apply_cm_cut(channel_key, text)

                        if ignore_discont:
                            text = re.sub(
                                r"^#EXT-X-DISCONTINUITY.*$", "", text, flags=re.MULTILINE
                            )

                        text = self._rewrite_relative_uris(
                            prefix,
                            upstream_host,
                            upstream_url,
                            text,
                            propagated_params=propagated_params,
                        )
                        raw_bytes = text.encode("utf-8")

                    self.send_response(resp.status_code)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Content-Length", str(len(raw_bytes)))
                    self.end_headers()
                    if send_body:
                        self._safe_write(raw_bytes)
                else:
                    self.send_response(resp.status_code)
                    self.send_header("Content-Type", content_type)
                    content_length = resp.headers.get("Content-Length")
                    if content_length:
                        self.send_header("Content-Length", content_length)
                    self.end_headers()

                    if send_body:
                        bytes_per_sec = (pace_kbps * 1024.0 / 8.0) if pace_kbps > 0 else 0.0
                        chunk_size = 65536
                        for chunk in resp.iter_content(chunk_size=chunk_size):
                            if not chunk:
                                continue
                            t_start = time.monotonic()
                            if not self._safe_write(chunk):
                                break
                            if bytes_per_sec > 0:
                                expected_dt = len(chunk) / bytes_per_sec
                                elapsed = time.monotonic() - t_start
                                if expected_dt > elapsed:
                                    time.sleep(expected_dt - elapsed)
            finally:
                resp.close()

        except CLIENT_DISCONNECT_ERRORS:
            return
        except Exception as exc:
            self._safe_send_error(502, f"Proxy fetch error: {exc}")

    def _serve_license_key(self, ticket: str, send_body: bool):
        try:
            key_data = STATE.get_license_key(ticket)
            self.send_response(200)
            self.send_header("Content-Type", "binary/octet-stream")
            self.send_header("Cache-Control", f"public, max-age={LICENSE_CACHE_TTL}")
            self.send_header("Content-Length", str(len(key_data)))
            self.end_headers()
            if send_body:
                self._safe_write(key_data)
        except CLIENT_DISCONNECT_ERRORS:
            return
        except Exception as exc:
            self._safe_send_error(500, f"License error: {exc}")

    @staticmethod
    def _filter_master_manifest(
        manifest_text: str,
        max_height: int | None = None,
        max_bandwidth: int | None = None,
    ) -> str:
        if "#EXT-X-STREAM-INF" not in manifest_text:
            return manifest_text
        if max_height is None and max_bandwidth is None:
            return manifest_text

        lines = manifest_text.splitlines()
        filtered_lines = []
        skip_next_uri = False
        kept_variants = 0

        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()

            if stripped.startswith("#EXT-X-STREAM-INF"):
                bw_match = re.search(r"BANDWIDTH=(\d+)", stripped)
                res_match = re.search(r"RESOLUTION=\d+x(\d+)", stripped)

                bw = int(bw_match.group(1)) if bw_match else None
                height = int(res_match.group(1)) if res_match else None

                too_high = False
                if max_height is not None and height is not None and height > max_height:
                    too_high = True
                if max_bandwidth is not None and bw is not None and bw > max_bandwidth:
                    too_high = True

                if too_high:
                    skip_next_uri = True
                    i += 1
                    continue

                filtered_lines.append(line)
                kept_variants += 1
                skip_next_uri = False
                i += 1
                continue

            if skip_next_uri:
                if stripped and not stripped.startswith("#"):
                    skip_next_uri = False
                    i += 1
                    continue

            filtered_lines.append(line)
            i += 1

        if kept_variants == 0:
            return manifest_text

        return "\n".join(filtered_lines) + "\n"

    def _rewrite_relative_uris(
        self,
        prefix: str,
        upstream_host: str,
        base_url: str,
        manifest_text: str,
        propagated_params: list[tuple[str, str]] | None = None,
    ) -> str:
        extra_pairs = propagated_params or []
        rewritten_lines = []
        for line in manifest_text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                rewritten_lines.append(line)
                continue

            if stripped == FAKE_CM_PATH or stripped.startswith(f"{FAKE_CM_PATH}?"):
                rewritten_lines.append(stripped)
                continue

            if stripped.startswith(PREFIX_LIVE) or stripped.startswith(PREFIX_VIDEO):
                rewritten_lines.append(_append_query_params(stripped, extra_pairs, overwrite=False))
                continue

            abs_url = urljoin(base_url, stripped)
            parsed_abs = urlparse(abs_url)
            if parsed_abs.scheme in ("http", "https") and parsed_abs.netloc:
                proxied = f"{prefix}/{parsed_abs.netloc}{parsed_abs.path}"
                if parsed_abs.query:
                    proxied = f"{proxied}?{parsed_abs.query}"
                proxied = _append_query_params(proxied, extra_pairs, overwrite=False)
                rewritten_lines.append(proxied)
            else:
                proxied = f"{prefix}/{upstream_host}/{stripped.lstrip('/')}"
                proxied = _append_query_params(proxied, extra_pairs, overwrite=False)
                rewritten_lines.append(proxied)

        return "\n".join(rewritten_lines) + "\n"

    @staticmethod
    def _extract_channel_key(upstream_host: str, upstream_path: str) -> str:
        match = re.search(r"channel/([^/]+)/", upstream_path)
        if match:
            return match.group(1)
        return f"{upstream_host}:{upstream_path}"

    @staticmethod
    def _inspect_cm_markers(channel_key: str, upstream_path: str, manifest_text: str):
        key_lines = [
            ln.strip()
            for ln in manifest_text.splitlines()
            if ln.strip().startswith("#EXT-X-KEY")
        ]
        disc_count = sum(
            1
            for ln in manifest_text.splitlines()
            if ln.strip().startswith("#EXT-X-DISCONTINUITY")
        )
        cue_lines = [ln.strip() for ln in manifest_text.splitlines() if "CUE" in ln]
        uris = [
            ln.strip()
            for ln in manifest_text.splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        tsad_count = sum(1 for u in uris if "/tsad/" in u.lower() or u.lower().startswith("tsad/"))
        print(
            f"[CM-INSPECT:{channel_key}:{upstream_path}] keys={key_lines} disc={disc_count} "
            f"cues={cue_lines} tsad={tsad_count} sample_uris={uris[:3]}"
        )

    @staticmethod
    def _is_cm_segment_uri(uri: str) -> bool:
        clean = uri.strip().lower()
        return "/tsad/" in clean or clean.startswith("tsad/")

    @classmethod
    def _apply_cm_cut(cls, channel_key: str, manifest_text: str) -> str:
        if "#EXT-X-STREAM-INF" in manifest_text:
            return manifest_text

        cm_key_tag = "#EXT-X-KEY:METHOD=NONE"
        active_key_tag = "#EXT-X-KEY:"
        cue_out_tag = "#EXT-X-CUE-OUT"
        cue_in_tag = "#EXT-X-CUE-IN"

        lines = manifest_text.splitlines()
        has_cm_marker = any((cm_key_tag in ln) or (cue_out_tag in ln) for ln in lines)

        with STATE.lock:
            in_cm = STATE.cm_status_by_channel.get(channel_key, False)
            if in_cm and not has_cm_marker:
                if any((active_key_tag in ln and cm_key_tag not in ln) for ln in lines):
                    in_cm = False

            out_lines: list[str] = []
            pending_extinf: str | None = None

            for raw_line in lines:
                line = raw_line
                stripped = raw_line.strip()

                if not stripped:
                    continue

                if cm_key_tag in stripped or cue_out_tag in stripped:
                    in_cm = True
                    pending_extinf = None
                    continue

                if cue_in_tag in stripped:
                    in_cm = False
                    pending_extinf = None
                    continue

                if stripped.startswith(active_key_tag) and cm_key_tag not in stripped:
                    in_cm = False
                    out_lines.append(line)
                    continue

                if stripped.startswith("#EXTINF"):
                    pending_extinf = line
                    continue

                if not stripped.startswith("#"):
                    if in_cm or cls._is_cm_segment_uri(stripped):
                        pending_extinf = None
                        continue

                    if pending_extinf is not None:
                        out_lines.append(pending_extinf)
                        pending_extinf = None
                    out_lines.append(line)
                    continue

                out_lines.append(line)

            STATE.cm_status_by_channel[channel_key] = in_cm

        cleaned = []
        remaining_segments = 0
        for idx, line in enumerate(out_lines):
            stripped = line.strip()
            if stripped.startswith("#EXTINF"):
                next_line = out_lines[idx + 1].strip() if idx + 1 < len(out_lines) else ""
                if not next_line or next_line.startswith("#"):
                    continue
            if stripped and not stripped.startswith("#"):
                remaining_segments += 1
            cleaned.append(line)

        if remaining_segments == 0 and (channel_key == "commercial" or has_cm_marker):
            for _ in range(3):
                cleaned.append("#EXTINF:2.0,")
                cleaned.append(FAKE_CM_PATH)

        result = "\n".join(cleaned)
        return (result + "\n") if result else manifest_text

    def _serve_playlist_or_epg(
        self,
        sub_path: str,
        force_refresh: bool = False,
        propagated_params: list[tuple[str, str]] | None = None,
    ):
        try:
            timetable = STATE.get_timetable(force_refresh=force_refresh)
            if ".m3u" in sub_path:
                body = self._build_m3u_playlist(
                    timetable, propagated_params=propagated_params or []
                ).encode("utf-8")
                content_type = "application/x-mpegurl; charset=utf-8"
            else:
                body = self._build_xmltv_epg(timetable).encode("utf-8")
                content_type = "application/xml; charset=utf-8"

            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self._safe_write(body)
        except CLIENT_DISCONNECT_ERRORS:
            return
        except Exception as exc:
            self._safe_send_error(500, f"Timetable error: {exc}")

    def _build_m3u_playlist(
        self,
        timetable: dict,
        propagated_params: list[tuple[str, str]] | None = None,
    ) -> str:
        extra_pairs = propagated_params or []
        host_header = self.headers.get("Host", f"{HOST}:{PORT}")
        base_http = f"http://{host_header}"
        tvg_url = f"{base_http}{PREFIX_PLAYLIST}abema.xml"

        lines = [f'#EXTM3U url-tvg="{tvg_url}" refresh="3600"\n']
        for ch in timetable.get("channels", []):
            ch_id = ch.get("id", "")
            title = ch.get("name", ch_id)
            logo = f"https://image.p-c2-x.abema-tv.com/image/channels/{ch_id}/logo.png"
            stream_url = (
                f"{base_http}{PREFIX_LIVE}/ds-linear-abematv.akamaized.net/"
                f"channel/{ch_id}/playlist.m3u8"
            )
            stream_url = _append_query_params(stream_url, extra_pairs)
            lines.append(f'#EXTINF:-1 tvg-id="{ch_id}" tvg-logo="{logo}", {title}')
            lines.append(f"{stream_url}\n")

        return "\n".join(lines)

    def _build_xmltv_epg(self, timetable: dict) -> str:
        lines = ["<?xml version='1.0' encoding='UTF-8'?>", "<tv>"]
        for ch in timetable.get("channels", []):
            ch_id = html.escape(str(ch.get("id", "")))
            title = html.escape(str(ch.get("name", ch_id)))
            logo = html.escape(
                f"https://image.p-c2-x.abema-tv.com/image/channels/{ch_id}/logo.png"
            )
            lines.append(
                f'<channel id="{ch_id}">\n'
                f'  <display-name>{title}</display-name>\n'
                f'  <icon src="{logo}" />\n'
                f"</channel>"
            )

        for slot in timetable.get("slots", []):
            ch_id = html.escape(str(slot.get("channelId", "")))
            start = self._format_xmltv_ts(slot.get("startAt", 0))
            stop = self._format_xmltv_ts(slot.get("endAt", 0))
            title = html.escape(str(slot.get("title", "")))
            desc = html.escape(str(slot.get("content", "")))
            prog_id = html.escape(str(slot.get("displayProgramId", "")))
            icon = html.escape(
                f"https://image.p-c2-x.abema-tv.com/image/programs/{prog_id}/thumb001.png"
            )
            lines.append(
                f'<programme channel="{ch_id}" start="{start}" stop="{stop}">\n'
                f"  <title>{title}</title>\n"
                f"  <desc>{desc}</desc>\n"
                f'  <icon src="{icon}" />\n'
                f"</programme>"
            )

        lines.append("</tv>")
        return "\n".join(lines)

    @staticmethod
    def _format_xmltv_ts(utime) -> str:
        dt = datetime.datetime.fromtimestamp(float(utime), datetime.timezone.utc)
        return dt.strftime("%Y%m%d%H%M%S +0000")

    def log_message(self, fmt, *args):
        print(f"[AbemaProxy] {fmt % args}")


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        import sys

        _, exc_value, _ = sys.exc_info()
        if isinstance(exc_value, CLIENT_DISCONNECT_ERRORS):
            return
        super().handle_error(request, client_address)


def _format_usage_guide(host: str, port: int) -> str:
    return USAGE_GUIDE.format(
        host=host,
        port=port,
        ttl=TIMETABLE_CACHE_TTL,
        key_ttl=LICENSE_CACHE_TTL,
        fake_cm_path=FAKE_CM_PATH,
        fake_ts_path=CM_FAKE_TS_PATH,
        notice_png_path=CM_NOTICE_PNG_PATH,
        generator_script=FAKE_CM_GENERATOR_SCRIPT.name,
        python_bin=sys.executable,
    )


def parse_args():
    parser = argparse.ArgumentParser(
        description="Local AbemaTV proxy server for IPTV/HLS.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_format_usage_guide(HOST, PORT),
    )
    parser.add_argument("--host", default=HOST, help=f"Bind address (default: {HOST})")
    parser.add_argument("--port", type=int, default=PORT, help=f"Server port (default: {PORT})")
    parser.add_argument(
        "--quiet-banner",
        action="store_true",
        help="Hide the detailed usage banner when the server starts",
    )
    return parser.parse_args()


def run_server(host: str = HOST, port: int = PORT, show_banner: bool = True):
    server = QuietThreadingHTTPServer((host, port), AbemaProxyHandler)
    server.daemon_threads = True
    if show_banner:
        print(_format_usage_guide(host, port))
    print(f"Server running at http://{host}:{port} (press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    args = parse_args()
    run_server(host=args.host, port=args.port, show_banner=not args.quiet_banner)
