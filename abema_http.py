#!/usr/bin/env python3
"""HTTP session & auth ABEMA."""

import base64
import hashlib
import hmac
import threading
import time
import uuid
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from abema_config import AKS_SECRET, ABEMA_IO_BASE
from abema_utils import dbg, now_ts


def make_session(pool_size: int = 32) -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=2, connect=2, read=1, backoff_factor=0.2,
        status_forcelist=(502, 503, 504),
        allowed_methods=frozenset(["GET", "POST"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size, max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Origin": "https://abema.tv",
        "Referer": "https://abema.tv/",
    })
    return s


def gen_aks(device_id: str) -> str:
    dev_b = device_id.encode("utf-8")
    ts_1h = int((now_ts() // 3600 + 1) * 3600)
    t = time.gmtime(ts_1h)
    ts_b = str(ts_1h).encode("utf-8")
    tmp = b""

    def mix(data: bytes) -> None:
        nonlocal tmp
        tmp = hmac.new(AKS_SECRET, data, hashlib.sha256).digest()

    def mix_n(n: int) -> None:
        for _ in range(max(0, n)):
            mix(tmp)

    def mix_twist(nonce: bytes) -> None:
        mix(base64.urlsafe_b64encode(tmp).rstrip(b"=") + nonce)

    mix(AKS_SECRET)
    mix_n(t.tm_mon)
    mix_twist(dev_b)
    mix_n(t.tm_mday % 5)
    mix_twist(ts_b)
    mix_n(t.tm_hour % 5)
    return base64.urlsafe_b64encode(tmp).rstrip(b"=").decode("utf-8")


class AbemaClient:
    def __init__(self, session: requests.Session):
        self.session = session
        self.lock = threading.Lock()
        self.token: Optional[str] = None

    def get_token(self, force: bool = False) -> str:
        # Perbaikan race condition: hold lock selama HTTP POST
        with self.lock:
            if self.token and not force:
                return self.token
            dev_id = str(uuid.uuid4())
            dbg(f"login api.abema.io (device_id={dev_id})")
            r = self.session.post(
                f"{ABEMA_IO_BASE}/v1/users",
                json={"deviceId": dev_id, "applicationKeySecret": gen_aks(dev_id)},
                headers={"Content-Type": "application/json"},
                timeout=15,
            )
            r.raise_for_status()
            tok = r.json()["token"]
            self.token = tok
            return tok

    def get_io(self, path: str, params: Optional[dict] = None) -> dict:
        tok = self.get_token()
        r = self.session.get(
            f"{ABEMA_IO_BASE}/{path.lstrip('/')}",
            params=params or {},
            headers={"Authorization": f"bearer {tok}"},
            timeout=15,
        )
        if r.status_code == 401:
            dbg(f"401 pada {path}, refresh token")
            tok = self.get_token(force=True)
            r = self.session.get(
                f"{ABEMA_IO_BASE}/{path.lstrip('/')}",
                params=params or {},
                headers={"Authorization": f"bearer {tok}"},
                timeout=15,
            )
        r.raise_for_status()
        return r.json()