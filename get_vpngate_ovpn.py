import base64
import csv
import io
import os
import socket
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

VPNGATE_CSV_URL = "http://www.vpngate.net/api/iphone/"
OVPN_DIR = os.getenv("OVPN_DIR", "ovpn")
TOP_N = int(os.getenv("OVPN_TOP_N", "3"))
PROBE_TIMEOUT = 3  # detik untuk tes TCP handshake


def check_tcp(ip: str) -> bool:
    """Cek apakah port 1194 (default OpenVPN) terbuka."""
    try:
        with socket.create_connection((ip, 1194), timeout=PROBE_TIMEOUT):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False


def main() -> None:
    resp = requests.get(VPNGATE_CSV_URL, timeout=20)
    resp.raise_for_status()

    lines = [line for line in resp.text.splitlines() if line and not line.startswith("*")]
    reader = csv.DictReader(io.StringIO("\n".join(lines)))

    jp_servers = []
    for row in reader:
        if (row.get("CountryShort") or "").strip().upper() != "JP":
            continue
        b64_cfg = (row.get("OpenVPN_ConfigData_Base64") or "").strip()
        ip = (row.get("IP") or "").strip()
        if not b64_cfg or not ip:
            continue
        try:
            ping = int(row.get("Ping") or 9999)
        except ValueError:
            ping = 9999
        jp_servers.append((ping, ip, b64_cfg))

    if not jp_servers:
        print("Tidak ada server JP ditemukan.", file=sys.stderr)
        sys.exit(1)

    # 1. Urutkan berdasarkan Ping terendah (bukan Score)
    jp_servers.sort(key=lambda x: x[0])
    candidates = jp_servers[:10]  # Ambil 10 kandidat tercepat

    # 2. Paralel probe TCP untuk cek ketersediaan
    print(f"Melakukan TCP probe ke {len(candidates)} kandidat server...")
    alive_servers = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        future_to_server = {ex.submit(check_tcp, ip): (ping, ip, cfg) for ping, ip, cfg in candidates}
        for fut in as_completed(future_to_server):
            ping, ip, cfg = future_to_server[fut]
            if fut.result():
                alive_servers.append((ping, ip, cfg))

    if not alive_servers:
        print("Semua kandidat server JP tidak merespons port 1194.", file=sys.stderr)
        sys.exit(1)

    # 3. Ambil TOP_N server tercepat yang sudah terbukti hidup
    alive_servers.sort(key=lambda x: x[0])
    saved = 0
    os.makedirs(OVPN_DIR, exist_ok=True)
    for f in os.listdir(OVPN_DIR):
        if f.endswith(".ovpn"):
            os.remove(os.path.join(OVPN_DIR, f))

    for ping, ip, b64_cfg in alive_servers:
        if saved >= TOP_N:
            break
        try:
            content = base64.b64decode(b64_cfg).decode("utf-8", errors="ignore")
        except Exception:
            continue
        if "remote " not in content:
            continue
        saved += 1
        path = os.path.join(OVPN_DIR, f"jp{saved}.ovpn")
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"[{saved}] {path} ← {ip} (Ping: {ping}ms, TCP OK)")

    if saved == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
