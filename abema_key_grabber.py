#!/usr/bin/env python3
"""
abema_key_grabber.py

Entry point. Urutan eksekusi:
  1. Load state (keys store, playlist existing, queue state)
  2. (Opsional) fetch jadwal -> gabung ke antrean
  3. process_queue (VOD) -> isi channel_keys dari jadwal/antrean
  4. sync_channels_from_api (manifest / MPD channel live) -> DICEK PALING BELAKANG
  5. Sanitasi + save JSON + report + render playlist.

Mode khusus:
  --next-day        : fetch jadwal untuk tanggal esok hari (implies --redownload-schedule)
  --skip-mpd        : skip semua MPD fetch (gunakan KID cached). Untuk mode tanpa VPN.
  --quiet / -q      : matikan log [debug].

Auto-bootstrap: jika queue_state.json kosong, script otomatis fetch jadwal
hari ini meski --redownload-schedule tidak diberikan.
"""

import argparse

from abema_channel import is_preserved_news_channel
from abema_config import MAX_KEYS_PER_CHANNEL, NEWS_CHANNELS
from abema_http import AbemaClient, make_session
from abema_media import sanitize_channel_keys, set_skip_mpd
from abema_playlist import (
    load_existing_playlist_channels,
    load_keys_store,
    render_and_write_playlist,
    save_keys_store,
)
from abema_queue import (
    curate_queue,
    load_queue_state,
    save_queue_state,
    write_pending_report,
)
from abema_schedule import fetch_schedule_tasks
from abema_sync import process_queue, sync_channels_from_api
from abema_utils import dbg, err, load_json, merge_keys, now_ts, set_debug, target_date_str


def main() -> None:
    p = argparse.ArgumentParser(
        description="Abema Key Grabber: Mengambil dan memperbarui key (KID & K) untuk channel live dan VOD Abema TV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument(
        "--redownload-schedule", "--refresh-schedule", dest="redownload_schedule",
        action="store_true",
        help="Unduh ulang jadwal VOD untuk tanggal target. Note: --next-day meng-implisitkan flag ini.",
    )
    p.add_argument(
        "--refresh-kids", action="store_true",
        help="Abaikan KID yang tersimpan di queue/JSON dan ekstrak ulang dari MPD.",
    )
    p.add_argument(
        "--next-day", action="store_true",
        help="Gunakan tanggal esok hari (+1 hari JST) untuk jadwal. Implies --redownload-schedule.",
    )
    p.add_argument(
        "--schedule-date",
        help="Tentukan tanggal jadwal spesifik dengan format YYYYMMDD (contoh: 20241231).",
    )
    p.add_argument(
        "--workers", type=int, default=12,
        help="Jumlah worker/thread paralel untuk HTTP request.",
    )
    p.add_argument(
        "--reset-keys", action="store_true",
        help="Hapus semua key lama di JSON & playlist (kecuali channel berita), lalu ambil ulang dari awal.",
    )
    p.add_argument(
        "--no-sync-channels", action="store_true",
        help="Lewati pengecekan manifest/MPD channel live (hanya proses jadwal VOD & antrean).",
    )
    p.add_argument(
        "--keep-removed", action="store_true",
        help="Pertahankan channel yang sudah tidak ada di API di dalam playlist.m3u.",
    )
    p.add_argument(
        "--use-ds-host", action="store_true",
        help="Ganti host MPD linear ke ds-linear-abema.akamaized.net.",
    )
    p.add_argument(
        "--playlist-only", action="store_true",
        help="Hanya render ulang playlist.m3u dari data JSON yang ada (tanpa network request).",
    )
    p.add_argument(
        "--skip-mpd", action="store_true",
        help="Skip semua MPD fetch (gunakan KID cached). Berguna saat VPN tidak aktif.",
    )
    p.add_argument(
        "--quiet", "-q", action="store_true",
        help="Mode senyap: sembunyikan log [debug].",
    )
    p.add_argument(
        "--keys-file", default="vod_kid_key.json",
        help="Path ke file penyimpanan key (JSON).",
    )
    p.add_argument(
        "--queue-file", default="queue_state.json",
        help="Path ke file antrean VOD yang belum dapat key (JSON).",
    )
    p.add_argument(
        "--report-file", default="pending_report.md",
        help="Path ke file laporan antrean dalam format Markdown.",
    )
    p.add_argument(
        "--playlist-in", default="playlist.m3u",
        help="Path playlist input (sumber key lama).",
    )
    p.add_argument(
        "--playlist-out", default="playlist.m3u",
        help="Path playlist output (hasil render).",
    )
    p.add_argument(
        "--merge-keys", dest="merge_keys_file",
        help="Gabungkan key dari file JSON eksternal lalu update playlist (tanpa network request).",
    )
    args = p.parse_args()

    set_debug(not args.quiet)
    if args.skip_mpd:
        set_skip_mpd(True)
        dbg("--skip-mpd aktif: semua MPD fetch akan dilewati (hanya license KID cached)")

    # --next-day implies --redownload-schedule
    if args.next_day and not args.redownload_schedule:
        dbg("--next-day: meng-implisitkan --redownload-schedule")
        args.redownload_schedule = True

    # Auto-bootstrap: queue kosong -> fetch jadwal otomatis
    if not args.redownload_schedule and not args.playlist_only and not args.merge_keys_file:
        raw_probe = load_json(args.queue_file, {})
        probe_items = raw_probe.get("items", {}) if isinstance(raw_probe, dict) else {}
        if not probe_items:
            dbg("queue kosong -> auto-enable --redownload-schedule untuk bootstrap")
            args.redownload_schedule = True

    cur_date = target_date_str(args.schedule_date, bool(args.next_day))
    old_channel_keys = load_keys_store(args.keys_file)
    existing_pl_map = load_existing_playlist_channels(args.playlist_in)

    if args.reset_keys:
        dbg("--reset-keys: purge (kecuali news)")
        channel_keys = {
            cid: list(ks) for cid, ks in old_channel_keys.items()
            if is_preserved_news_channel(cid)
        }
        for ncid in NEWS_CHANNELS:
            if ncid in existing_pl_map and existing_pl_map[ncid].get("keys"):
                channel_keys[ncid] = merge_keys(
                    channel_keys.get(ncid, []), existing_pl_map[ncid]["keys"], MAX_KEYS_PER_CHANNEL,
                )
    else:
        channel_keys = {cid: list(ks) for cid, ks in old_channel_keys.items()}
        for cid, info in existing_pl_map.items():
            if info.get("keys"):
                channel_keys[cid] = merge_keys(
                    channel_keys.get(cid, []), info["keys"], MAX_KEYS_PER_CHANNEL,
                )

    if args.merge_keys_file:
        ext = load_json(args.merge_keys_file, {})
        ext_ch = ext.get("channels") if isinstance(ext, dict) and isinstance(ext.get("channels"), dict) else ext
        if isinstance(ext_ch, dict):
            for cid, ks in ext_ch.items():
                if cid and isinstance(ks, list):
                    channel_keys[cid] = merge_keys(channel_keys.get(cid, []), ks, MAX_KEYS_PER_CHANNEL)
        sanitize_channel_keys(channel_keys)
        save_keys_store(args.keys_file, cur_date, channel_keys)
        render_and_write_playlist(
            args.playlist_in, args.playlist_out, channel_keys,
            api_entries=None, purge_old_playlist_keys=bool(args.reset_keys),
            existing_map=existing_pl_map,
        )
        print(f"[merge-keys] selesai -> {args.playlist_out}")
        return

    if args.playlist_only:
        sanitize_channel_keys(channel_keys)
        render_and_write_playlist(
            args.playlist_in, args.playlist_out, channel_keys,
            api_entries=None, purge_old_playlist_keys=bool(args.reset_keys),
            existing_map=existing_pl_map,
        )
        print(f"[playlist] selesai -> {args.playlist_out}")
        return

    # Alur utama
    raw_q_data = load_json(args.queue_file, {})
    raw_q_meta = raw_q_data.get("__meta__", {}) if isinstance(raw_q_data, dict) else {}
    schedule_refreshed_at = raw_q_meta.get("schedule_refreshed_at")

    queue_map = load_queue_state(args.queue_file)
    dbg(f"antrean awal: {len(queue_map)} item")

    cached_auth = None
    api_entries = None
    shared_session = make_session(pool_size=max(32, args.workers * 2))

    # Step 1: Jadwal dulu
    schedule_fetched_ok = not args.redownload_schedule
    if args.redownload_schedule:
        try:
            client = AbemaClient(shared_session)
            fresh_tasks = fetch_schedule_tasks(client, cur_date, workers=args.workers)
            queue_map = curate_queue([list(queue_map.values()), fresh_tasks])
            schedule_refreshed_at = now_ts()
            schedule_fetched_ok = True
            dbg(f"antrean setelah redownload ({cur_date}): {len(queue_map)}")
        except Exception as e:
            err(f"gagal redownload schedule: {e}")
            schedule_fetched_ok = False

    # Step 2: VOD queue
    try:
        queue_map, cached_auth = process_queue(
            queue_map, channel_keys, session=shared_session, workers=args.workers,
            refresh_kids=bool(args.refresh_kids), cached_auth=cached_auth,
        )
    except Exception as e:
        err(f"process_queue error: {e}")

    # Step 3: Manifest / MPD channel live (PALING BELAKANG)
    if not args.no_sync_channels:
        api_entries, cached_auth = sync_channels_from_api(
            session=shared_session,
            channel_keys=channel_keys,
            existing_pl_map=existing_pl_map,
            queue_map=queue_map,
            workers=args.workers,
            prune_removed=not bool(args.keep_removed),
            use_ds_host=bool(args.use_ds_host),
            reset_keys=bool(args.reset_keys),
            cached_auth=cached_auth,
        )

    # Step 4: Sanitasi & simpan
    sanitize_channel_keys(channel_keys)
    save_keys_store(args.keys_file, cur_date, channel_keys)

    # Preserve old queue date kalau fetch jadwal gagal, agar restock tidak ter-skip di run berikutnya
    if args.redownload_schedule and not schedule_fetched_ok:
        cur_date_for_save = raw_q_meta.get("date") or cur_date
        dbg(f"schedule fetch gagal; queue date dipertahankan: {cur_date_for_save}")
    else:
        cur_date_for_save = cur_date

    save_queue_state(
        args.queue_file, cur_date_for_save, queue_map,
        extra_meta={"schedule_refreshed_at": schedule_refreshed_at},
    )
    write_pending_report(args.report_file, queue_map, cur_date)
    render_and_write_playlist(
        args.playlist_in, args.playlist_out, channel_keys,
        api_entries=api_entries, purge_old_playlist_keys=bool(args.reset_keys),
        existing_map=existing_pl_map,
    )

    total_keys = sum(len(v) for v in channel_keys.values())
    saved_kids = sum(1 for v in queue_map.values() if isinstance(v, dict) and v.get("kids"))
    print(
        f"[done] date={cur_date} queue_date={cur_date_for_save} "
        f"channels_with_keys={len(channel_keys)} total_keys={total_keys} "
        f"remaining_queue={len(queue_map)} saved_kids={saved_kids} report={args.report_file}"
    )


if __name__ == "__main__":
    main()