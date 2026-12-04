import base64
import csv
import io
import os
import re
import socket
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

VPNGATE_CSV_URL = "http://www.vpngate.net/api/iphone/"
OVPN_DIR = os.getenv("OVPN_DIR", "ovpn")
TOP_N = int(os.getenv("OVPN_TOP_N", "3"))
PROBE_TIMEOUT = 3  # detik untuk tes TCP handshake


def parse_ovpn_config(b64_cfg: str) -> dict:
    """Ekstrak detail remote dari config .ovpn."""
    try:
        content = base64.b64decode(b64_cfg).decode("utf-8", errors="ignore")
    except Exception:
        return None

    # Cari baris 'remote <ip> <port>'
    remote_match = re.search(r'^remote\s+([^\s]+)\s+(\d+)', content, re.MULTILINE)
    # Cari baris 'proto <tcp|udp>'
    proto_match = re.search(r'^proto\s+([a-zA-Z]+)', content, re.MULTILINE)

    if not remote_match or not proto_match:
        return None

    ip = remote_match.group(1)
    port = int(remote_match.group(2))
    proto = proto_match.group(1).lower()

    # Lewati jika menggunakan UDP (sering diblokir di GitHub Actions)
    if proto == "udp":
        return None

    return {"ip": ip, "port": port, "proto": proto, "content": content}


def check_tcp(ip: str, port: int) -> bool:
    """Cek apakah port TCP tertentu terbuka."""
    try:
        with socket.create_connection((ip, port), timeout=PROBE_TIMEOUT):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False


def main() -> None:
    resp = requests.get(VPNGATE_CSV_URL, timeout=20)
    resp.raise_for_status()

    lines = [line for line in resp.text.splitlines() if line and not line.startswith("*")]
    reader = csv.DictReader(io.StringIO("\n".join(lines)))

    candidates = []
    for row in reader:
        if (row.get("CountryShort") or "").strip().upper() != "JP":
            continue
        b64_cfg = (row.get("OpenVPN_ConfigData_Base64") or "").strip()
        if not b64_cfg:
            continue

        # Ekstrak detail dari config
        details = parse_ovpn_config(b64_cfg)
        if not details:
            continue  # Lewati jika UDP atau config tidak valid

        try:
            ping = int(row.get("Ping") or 9999)
        except ValueError:
            ping = 9999

        candidates.append({
            "ping": ping,
            "ip": details["ip"],
            "port": details["port"],
            "proto": details["proto"],
            "content": details["content"]
        })

    if not candidates:
        print("Tidak ada server JP (TCP) yang valid ditemukan.", file=sys.stderr)
        sys.exit(1)

    # 1. Urutkan berdasarkan Ping terendah
    candidates.sort(key=lambda x: x["ping"])
    probe_list = candidates[:10]  # Ambil 10 kandidat tercepat

    # 2. Probe TCP pada port yang sesuai
    print(f"Melakukan TCP probe ke {len(probe_list)} kandidat server...")
    alive_servers = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        future_to_server = {
            ex.submit(check_tcp, s["ip"], s["port"]): s for s in probe_list
        }
        for fut in as_completed(future_to_server):
            server = future_to_server[fut]
            if fut.result():
                alive_servers.append(server)

    if not alive_servers:
        print("Semua kandidat server JP tidak merespons pada port TCP-nya.", file=sys.stderr)
        sys.exit(1)

    # 3. Ambil TOP_N server tercepat yang sudah terbukti hidup
    alive_servers.sort(key=lambda x: x["ping"])
    saved = 0
    os.makedirs(OVPN_DIR, exist_ok=True)
    for f in os.listdir(OVPN_DIR):
        if f.endswith(".ovpn"):
            os.remove(os.path.join(OVPN_DIR, f))

    for server in alive_servers:
        if saved >= TOP_N:
            break
        saved += 1
        path = os.path.join(OVPN_DIR, f"jp{saved}.ovpn")
        with open(path, "w", encoding="utf-8") as f:
            f.write(server["content"])
        print(f"[{saved}] {path} ← {server['ip']} (Ping: {server['ping']}ms, {server['proto'].upper()}:{server['port']} OK)")

    if saved == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
