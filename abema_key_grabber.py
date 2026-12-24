#!/usr/bin/env python3
"""
abema_key_grabber.py

Entry point dengan archive VOD + live/orphan TTL, reconcile, dan sanitasi konsisten.

Mode khusus:
  --reconcile        : Sinkronkan keys JSON <-> playlist. Metadata playlist
                       (mpd_url, logo, name, channel list) DIPERTAHANKAN.
                       JSON prioritized untuk keys; playlist sebagai backup.
  --cleanup-archive  : Paksa cleanup archive (manual).
  --skip-mpd         : Skip semua MPD fetch. Untuk mode tanpa VPN.
  --next-day         : Fetch jadwal esok hari (implies --redownload-schedule).
"""

import argparse

from abema_archive import cleanup_stale_programs, update_tracking_from_schedule
from abema_channel import is_preserved_news_channel
from abema_config import (
    ARCHIVE_DIR, ARCHIVE_GRACE_SEC, LIVE_KEY_TTL_SEC, MAX_KEYS_PER_CHANNEL, NEWS_CHANNELS,
)
from abema_http import AbemaClient, make_session
from abema_media import is_skip_mpd, sanitize_channel_keys, set_skip_mpd
from abema_playlist import (
    load_existing_playlist_channels,
    load_keys_store,
    load_live_kids,
    load_program_tracking,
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
from abema_utils import (
    dbg,
    err,
    load_json,
    merge_keys,
    now_ts,
    set_debug,
    target_date_str,
    warn,
)


def main() -> None:
    p = argparse.ArgumentParser(
        description="Abema Key Grabber: Mengambil dan memperbarui key (KID & K) untuk channel live dan VOD Abema TV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--redownload-schedule", "--refresh-schedule", dest="redownload_schedule", action="store_true",
                   help="Unduh ulang jadwal VOD untuk tanggal target.")
    p.add_argument("--refresh-kids", action="store_true",
                   help="Abaikan KID yang tersimpan dan ekstrak ulang dari MPD.")
    p.add_argument("--next-day", action="store_true",
                   help="Gunakan tanggal esok hari (+1 hari JST). Implies --redownload-schedule.")
    p.add_argument("--schedule-date",
                   help="Tanggal jadwal spesifik format YYYYMMDD.")
    p.add_argument("--workers", type=int, default=12,
                   help="Jumlah worker paralel.")
    p.add_argument("--reset-keys", action="store_true",
                   help="Purge semua key lama di JSON & playlist (kecuali news).")
    p.add_argument("--no-sync-channels", action="store_true",
                   help="Lewati sync channel live.")
    p.add_argument("--keep-removed", action="store_true",
                   help="Pertahankan channel yang tidak ada di API.")
    p.add_argument("--use-ds-host", action="store_true",
                   help="Ganti host MPD linear.")
    p.add_argument("--playlist-only", action="store_true",
                   help="Hanya render ulang playlist.")
    p.add_argument("--skip-mpd", action="store_true",
                   help="Skip semua MPD fetch. Untuk mode tanpa VPN.")
    p.add_argument("--quiet", "-q", action="store_true",
                   help="Mode senyap.")
    p.add_argument("--keys-file", default="vod_kid_key.json",
                   help="Path key store (JSON = source of truth untuk keys).")
    p.add_argument("--queue-file", default="queue_state.json",
                   help="Path queue state.")
    p.add_argument("--report-file", default="pending_report.md",
                   help="Path pending report.")
    p.add_argument("--playlist-in", default="playlist.m3u",
                   help="Path playlist input.")
    p.add_argument("--playlist-out", default="playlist.m3u",
                   help="Path playlist output.")
    p.add_argument("--merge-keys", dest="merge_keys_file",
                   help="Gabungkan key dari file JSON eksternal.")
    p.add_argument("--archive-dir", default=ARCHIVE_DIR,
                   help="Direktori arsip KID/key.")
    p.add_argument("--cleanup-archive", action="store_true",
                   help="Jalankan cleanup archive manual (meski bukan --next-day).")
    p.add_argument("--reconcile", action="store_true",
                   help="Sinkronkan keys JSON <-> playlist tanpa network. "
                        "Metadata playlist (mpd_url/logo/name/channel list) dipertahankan; "
                        "JSON prioritized untuk keys; playlist backup.")
    args = p.parse_args()

    set_debug(not args.quiet)
    if args.skip_mpd:
        set_skip_mpd(True)
        dbg("--skip-mpd aktif: semua MPD fetch akan dilewati")

    if args.next_day and not args.redownload_schedule:
        dbg("--next-day: implies --redownload-schedule")
        args.redownload_schedule = True

    cur_date = target_date_str(args.schedule_date, bool(args.next_day))

    # -------------------------------------------------------------------------
    # MODE RECONCILE: sinkronkan keys JSON <-> playlist, metadata dipertahankan
    # -------------------------------------------------------------------------
    if args.reconcile:
        dbg("--reconcile: sinkronkan keys JSON <-> playlist (metadata playlist dipertahankan)")

        existing_map = load_existing_playlist_channels(args.playlist_in)
        channel_keys = load_keys_store(args.keys_file)
        program_tracking = load_program_tracking(args.keys_file)
        live_kids = load_live_kids(args.keys_file)

        pl_ids = set(existing_map.keys())
        json_ids = set(channel_keys.keys())
        json_only = json_ids - pl_ids
        pl_only = pl_ids - json_ids

        dbg(f"reconcile: playlist={len(pl_ids)} ch, JSON={len(json_ids)} ch")
        dbg(f"  - playlist-only: {len(pl_only)} ch (metadata+keys playlist dipertahankan)")
        dbg(f"  - JSON-only: {len(json_only)} ch (akan ditambah dengan mpd_url kosong)")

        if json_only:
            warn(
                f"reconcile: {len(json_only)} channels hanya ada di JSON dan tidak ada di playlist "
                f"(akan ditambah dengan mpd_url kosong; jalankan sync normal untuk mengisi URL): "
                f"{sorted(json_only)[:10]}"
            )
        if pl_only:
            dbg(
                f"reconcile: {len(pl_only)} channels di playlist tanpa entry JSON keys "
                f"(metadata dipertahankan; keys dari playlist jika ada): "
                f"{sorted(pl_only)[:10]}"
            )

        # Gabungkan secara eksplisit: JSON menang atas backup playlist
        for cid, info in existing_map.items():
            pl_keys = info.get("keys") or []
            if pl_keys:
                channel_keys[cid] = merge_keys(
                    pl_keys, channel_keys.get(cid, []), MAX_KEYS_PER_CHANNEL, prioritize_new=True
                )

        sanitize_channel_keys(channel_keys)

        render_and_write_playlist(
            args.playlist_in,
            args.playlist_out,
            channel_keys,
            api_entries=None,
            purge_old_playlist_keys=False,
            existing_map=existing_map,
            allow_playlist_key_fallback=False,
        )

        save_keys_store(
            args.keys_file,
            cur_date,
            channel_keys,
            program_tracking=program_tracking,
            live_kids=live_kids,
        )

        total_ch = len(channel_keys)
        total_keys = sum(len(v) for v in channel_keys.values())
        print(
            f"[reconcile] selesai -> {args.playlist_out} "
            f"(playlist={len(pl_ids)} + json_only={len(json_only)} = {total_ch} ch, "
            f"{total_keys} keys)"
        )
        return

    # Auto-bootstrap: queue kosong -> fetch jadwal
    if not args.redownload_schedule and not args.playlist_only and not args.merge_keys_file:
        raw_probe = load_json(args.queue_file, {})
        probe_items = raw_probe.get("items", {}) if isinstance(raw_probe, dict) else {}
        if not probe_items:
            dbg("queue kosong -> auto-enable --redownload-schedule")
            args.redownload_schedule = True

    old_channel_keys = load_keys_store(args.keys_file)
    program_tracking = load_program_tracking(args.keys_file)
    live_kids = load_live_kids(args.keys_file)
    existing_pl_map = load_existing_playlist_channels(args.playlist_in)

    # -------------------------------------------------------------------------
    # Load channel_keys. JSON selalu prioritas; playlist hanya backup.
    # -------------------------------------------------------------------------
    if args.reset_keys:
        dbg("--reset-keys: purge (kecuali news)")
        channel_keys = {
            cid: list(ks) for cid, ks in old_channel_keys.items()
            if is_preserved_news_channel(cid)
        }
        for ncid in NEWS_CHANNELS:
            pl_ks = (existing_pl_map.get(ncid) or {}).get("keys") or []
            if pl_ks:
                # JSON news keys menang atas playlist backup
                channel_keys[ncid] = merge_keys(
                    pl_ks,
                    channel_keys.get(ncid, []),
                    MAX_KEYS_PER_CHANNEL,
                    prioritize_new=True,
                )
        program_tracking = {
            k: v for k, v in program_tracking.items()
            if is_preserved_news_channel(str(v.get("channel_id") or k.split(":", 1)[0]))
        }
        live_kids = {
            cid: kmap for cid, kmap in live_kids.items()
            if is_preserved_news_channel(cid)
        }
    else:
        channel_keys = {cid: list(ks) for cid, ks in old_channel_keys.items()}
        for cid, info in existing_pl_map.items():
            if info.get("keys"):
                channel_keys[cid] = merge_keys(
                    info["keys"],
                    channel_keys.get(cid, []),
                    MAX_KEYS_PER_CHANNEL,
                    prioritize_new=True,
                )

    if args.merge_keys_file:
        ext = load_json(args.merge_keys_file, {})
        ext_ch = ext.get("channels") if isinstance(ext, dict) and isinstance(ext.get("channels"), dict) else ext
        if isinstance(ext_ch, dict):
            for cid, ks in ext_ch.items():
                if cid and isinstance(ks, list):
                    channel_keys[cid] = merge_keys(
                        channel_keys.get(cid, []), ks, MAX_KEYS_PER_CHANNEL, prioritize_new=True
                    )
        sanitize_channel_keys(channel_keys)
        render_and_write_playlist(
            args.playlist_in,
            args.playlist_out,
            channel_keys,
            api_entries=None,
            purge_old_playlist_keys=bool(args.reset_keys),
            existing_map=existing_pl_map,
            allow_playlist_key_fallback=False,
        )
        save_keys_store(
            args.keys_file,
            cur_date,
            channel_keys,
            program_tracking=program_tracking,
            live_kids=live_kids,
        )
        print(f"[merge-keys] selesai -> {args.playlist_out}")
        return

    if args.playlist_only:
        sanitize_channel_keys(channel_keys)
        render_and_write_playlist(
            args.playlist_in,
            args.playlist_out,
            channel_keys,
            api_entries=None,
            purge_old_playlist_keys=bool(args.reset_keys),
            existing_map=existing_pl_map,
            allow_playlist_key_fallback=False,
        )
        save_keys_store(
            args.keys_file,
            cur_date,
            channel_keys,
            program_tracking=program_tracking,
            live_kids=live_kids,
        )
        print(f"[playlist] selesai -> {args.playlist_out}")
        return

    # -------------------------------------------------------------------------
    # Alur utama
    # -------------------------------------------------------------------------
    raw_q_data = load_json(args.queue_file, {})
    raw_q_meta = raw_q_data.get("__meta__", {}) if isinstance(raw_q_data, dict) else {}
    schedule_refreshed_at = raw_q_meta.get("schedule_refreshed_at")

    queue_map = load_queue_state(args.queue_file)
    dbg(
        f"antrean awal: {len(queue_map)} item, tracking: {len(program_tracking)} program, "
        f"live_kids_ch: {len(live_kids)}"
    )

    cached_auth = None
    api_entries = None
    shared_session = make_session(pool_size=max(32, args.workers * 2))

    # Step 1: Jadwal
    fresh_tasks = []
    schedule_fetched_ok = not args.redownload_schedule
    if args.redownload_schedule:
        try:
            client = AbemaClient(shared_session)
            fresh_tasks = fetch_schedule_tasks(client, cur_date, workers=args.workers)
            queue_map = curate_queue([list(queue_map.values()), fresh_tasks])
            schedule_refreshed_at = now_ts()
            schedule_fetched_ok = True
            if program_tracking:
                update_tracking_from_schedule(program_tracking, fresh_tasks, schedule_refreshed_at)
            dbg(f"antrean setelah redownload ({cur_date}): {len(queue_map)}")
        except Exception as e:
            err(f"gagal redownload schedule: {e}")
            schedule_fetched_ok = False

    # Step 2: VOD queue
    try:
        queue_map, cached_auth = process_queue(
            queue_map, channel_keys, session=shared_session, workers=args.workers,
            refresh_kids=bool(args.refresh_kids), cached_auth=cached_auth,
            program_tracking=program_tracking,
            archive_dir=args.archive_dir,
        )
    except Exception as e:
        err(f"process_queue error: {e}")

    # Snapshot pasangan cid:pid aktif sebelum sync live mem-prune item pending yang solved
    protected_queue_keys = {
        f"{str(v.get('channel_id')).strip()}:{str(v.get('program_id')).strip()}"
        for v in queue_map.values()
        if isinstance(v, dict) and v.get("channel_id") and v.get("program_id")
    }

    # Step 3: Sync channels (live) — dijalankan SEBELUM cleanup agar live_kids terbaru terlindungi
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
            program_tracking=program_tracking,
            live_kids=live_kids,
        )

    # Step 4: Cleanup archive (VOD + live/orphan TTL + reference counting)
    do_cleanup = (args.next_day and schedule_fetched_ok) or args.cleanup_archive
    dbg(
        f"[archive-gate] do_cleanup={do_cleanup} "
        f"(next_day={args.next_day}, schedule_fetched_ok={schedule_fetched_ok}, "
        f"cleanup_archive={args.cleanup_archive})"
    )
    if do_cleanup:
        current_queue_keys = {
            f"{str(v.get('channel_id')).strip()}:{str(v.get('program_id')).strip()}"
            for v in queue_map.values()
            if isinstance(v, dict) and v.get("channel_id") and v.get("program_id")
        }
        queue_keys = protected_queue_keys | current_queue_keys
        tomorrow_keys = (
            {
                f"{str(t.get('channel_id')).strip()}:{str(t.get('program_id')).strip()}"
                for t in fresh_tasks
                if t.get("channel_id") and t.get("program_id")
            }
            if args.next_day and schedule_fetched_ok
            else set()
        )
        allow_live_cleanup = (not args.no_sync_channels) and (not is_skip_mpd())
        try:
            stats = cleanup_stale_programs(
                program_tracking=program_tracking,
                queue_keys=queue_keys,
                tomorrow_keys=tomorrow_keys,
                channel_keys=channel_keys,
                existing_pl_map=existing_pl_map,
                archive_dir=args.archive_dir,
                live_kids=live_kids,
                now=now_ts(),
                grace_sec=ARCHIVE_GRACE_SEC,
                live_ttl_sec=LIVE_KEY_TTL_SEC,
                allow_live_cleanup=allow_live_cleanup,
            )
            print(
                f"[cleanup] archived={stats['archived']} "
                f"archived_live={stats['archived_live']} "
                f"no_kids={stats['removed_no_kids']} kept={stats['kept']} "
                f"protected_shared={stats['protected_shared']} "
                f"removed_kids={stats['removed_kids']} files={len(stats['files'])} "
                f"live_cleanup={allow_live_cleanup}"
            )
        except Exception as e:
            err(f"cleanup_stale_programs error: {e}")
    else:
        print(
            f"[cleanup] dilewati (next_day={args.next_day}, "
            f"schedule_fetched_ok={schedule_fetched_ok}, "
            f"cleanup_archive={args.cleanup_archive})"
        )

    # Step 5: Sanitasi -> Render (sinkron channel_keys <-> playlist) -> Save JSON & queue
    sanitize_channel_keys(channel_keys)

    render_and_write_playlist(
        args.playlist_in,
        args.playlist_out,
        channel_keys,
        api_entries=api_entries,
        purge_old_playlist_keys=bool(args.reset_keys),
        existing_map=existing_pl_map,
        allow_playlist_key_fallback=False,
    )

    save_keys_store(
        args.keys_file,
        cur_date,
        channel_keys,
        program_tracking=program_tracking,
        live_kids=live_kids,
    )

    if args.redownload_schedule and not schedule_fetched_ok:
        cur_date_for_save = raw_q_meta.get("date") or cur_date
        dbg(f"schedule fetch gagal; queue date dipertahankan: {cur_date_for_save}")
    else:
        cur_date_for_save = cur_date

    save_queue_state(
        args.queue_file, cur_date_for_save, queue_map,
        extra_meta={"schedule_refreshed_at": schedule_refreshed_at},
    )
    write_pending_report(args.report_file, queue_map, cur_date, channel_keys=channel_keys)

    total_keys = sum(len(v) for v in channel_keys.values())
    total_live_tracked = sum(len(v) for v in live_kids.values() if isinstance(v, dict))
    saved_kids = sum(1 for v in queue_map.values() if isinstance(v, dict) and v.get("kids"))
    print(
        f"[done] date={cur_date} queue_date={cur_date_for_save} "
        f"channels_with_keys={len(channel_keys)} total_keys={total_keys} "
        f"remaining_queue={len(queue_map)} saved_kids={saved_kids} "
        f"tracking={len(program_tracking)} live_kids={total_live_tracked} "
        f"report={args.report_file}"
    )


if __name__ == "__main__":
    main()