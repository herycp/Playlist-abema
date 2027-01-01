# Laporan Sisa Antrean (Pending Report)

- **Tanggal Target:** `20270101`
- **Update Terakhir:** `2027-01-01 22:31 JST`
- **Total Channel:** 20
- **Total Program di Queue:** 89
- **Total Punya KID (menunggu key):** 16
- **Total Key Ready di Store:** 0

## Ringkasan Status

| Kategori | Jumlah | Keterangan |
|---|---:|---|
| ✅ Key Ready | 0 | Semua KID ada di channel_keys |
| 🔑 KID Only | 16 | Punya KID, key `k` belum lengkap |
| ⛔ Abandoned | 0 | Grace lewat |
| 🔥 Urgent (eligible) | 0 | Est. on-air / ≤30m |
| ⚡ Ready (eligible) | 37 | Siap dicek MPD |
| ⏳ Throttled | 36 | Menunggu next_try |

- **Total MPD attempts:** 4209
- **Antrian MPD aktif:** 37 (urgent: 0, ready: 37)
- **Budget adaptive:** 37
- **Estimasi diproses run berikutnya:** 37

> **Catatan:** Grace period = **30 menit** setelah `end_at` slot terakhir. Urgency berdasarkan estimasi window program di slot aktif (order × avg durasi). KID solved berlaku untuk semua slot. Tanggal ditampilkan (`MM/DD`) jika slot bukan hari ini (JST).

---

## Channel: `abema-anime` (1 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `316-1_s40_p25` - | 🕐 23:30–01/02 00:00 | 1 | — | 10 | — | 🔑 KID Only |

---

## Channel: `abema-special` (1 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `90-1612_s2027_p10` - | 🕐 23:00–01/02 00:30 | 0 | 1050.0 | 19 | ~22:37 JST (5m) | ⏳ Throttled |

---

## Channel: `anime-live` (4 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `675-7_s1_p1` - | 🕐 23:00–23:30 | 1 | — | 1 | — | 🔑 KID Only |
| 2 | `25-175_s1_p1` - | 🕐 23:30–01/02 00:30 | 1 | — | 1 | — | 🔑 KID Only |
| 3 | `218-896_s10012_p27` - | — | 0 | 320.0 | 297 | ~23:01 JST (29m) | ⏳ Throttled |
| 4 | `218-896_s10013_p27` - | — | 0 | 320.0 | 263 | ~23:01 JST (29m) | ⏳ Throttled |

---

## Channel: `anime-special-3` (25 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `199-59_s3_p1` - | ⏱️ 16:30–22:30 | 0 | 560.0 | 22 | **Ready now** | ⚡ Ready |
| 2 | `199-25_s2_p1` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 1110.0 | 30 | ~22:36 JST (4m) | 🔥 Urgent |
| 3 | `199-59_s3_p2` - | ⏱️ 16:30–22:30 | 0 | 630.0 | 18 | **Ready now** | ⚡ Ready |
| 4 | `199-25_s2_p2` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 780.0 | 26 | ~22:36 JST (4m) | ⏳ Throttled |
| 5 | `199-59_s3_p3` - | ⏱️ 16:30–22:30 | 0 | 630.0 | 17 | **Ready now** | ⚡ Ready |
| 6 | `199-25_s2_p3` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 780.0 | 24 | ~22:36 JST (4m) | ⏳ Throttled |
| 7 | `199-59_s3_p4` - | ⏱️ 16:30–22:30 | 0 | 650.0 | 14 | **Ready now** | ⚡ Ready |
| 8 | `199-25_s2_p4` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 720.0 | 20 | **Ready now** | ⚡ Ready |
| 9 | `199-59_s3_p5` - | ⏱️ 16:30–22:30 | 0 | 650.0 | 16 | **Ready now** | ⚡ Ready |
| 10 | `199-25_s2_p5` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 570.0 | 21 | ~22:36 JST (4m) | ⏳ Throttled |
| 11 | `199-59_s3_p6` - | ⏱️ 16:30–22:30 | 0 | 610.0 | 14 | **Ready now** | ⚡ Ready |
| 12 | `199-25_s2_p6` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 530.0 | 17 | **Ready now** | ⚡ Ready |
| 13 | `199-59_s3_p7` - | ⏱️ 16:30–22:30 | 0 | 610.0 | 13 | **Ready now** | ⚡ Ready |
| 14 | `199-25_s2_p7` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 530.0 | 16 | **Ready now** | ⚡ Ready |
| 15 | `199-59_s3_p8` - | ⏱️ 16:30–22:30 | 0 | 610.0 | 13 | **Ready now** | ⚡ Ready |
| 16 | `199-25_s2_p8` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 530.0 | 16 | **Ready now** | ⚡ Ready |
| 17 | `199-59_s3_p9` - | ⏱️ 16:30–22:30 | 0 | 610.0 | 13 | **Ready now** | ⚡ Ready |
| 18 | `199-25_s2_p9` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 530.0 | 16 | **Ready now** | ⚡ Ready |
| 19 | `199-59_s3_p10` - | ⏱️ 16:30–22:30 | 0 | 610.0 | 12 | **Ready now** | ⚡ Ready |
| 20 | `199-25_s2_p10` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 530.0 | 16 | **Ready now** | ⚡ Ready |
| 21 | `199-59_s3_p11` - | ⏱️ 16:30–22:30 | 0 | 530.0 | 12 | **Ready now** | ⚡ Ready |
| 22 | `199-25_s2_p11` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 500.0 | 14 | **Ready now** | ⚡ Ready |
| 23 | `199-59_s3_p12` - | ⏱️ 16:30–22:30 | 0 | 430.0 | 11 | **Ready now** | ⚡ Ready |
| 24 | `199-25_s2_p12` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 500.0 | 14 | **Ready now** | ⚡ Ready |
| 25 | `199-25_s2_p13` - | ⏱️ 10:00–16:30, 🔥 22:30–01/02 05:00 | 0 | 500.0 | 14 | **Ready now** | ⚡ Ready |

---

## Channel: `asia-drama-4` (3 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `462-129_s1_p8` - | 🕐 23:30–01/02 00:20 | 1 | — | 1 | — | 🔑 KID Only |
| 2 | `462-129_s1_p9` - | 🕐 23:30–01/02 00:20 | 1 | — | 1 | — | 🔑 KID Only |
| 3 | `462-129_s1_p10` - | 🕐 23:30–01/02 00:20 | 1 | — | 1 | — | 🔑 KID Only |

---

## Channel: `asia-historical` (3 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `472-224_s1_p1` - | ⚡ 22:45–01/02 00:40 | 1 | — | 1 | — | 🔑 KID Only |
| 2 | `472-224_s1_p2` - | ⚡ 22:45–01/02 00:40 | 1 | — | 1 | — | 🔑 KID Only |
| 3 | `472-224_s1_p3` - | ⚡ 22:45–01/02 00:40 | 1 | — | 1 | — | 🔑 KID Only |

---

## Channel: `asia-love-comedy` (1 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `504-36_s1_p15` - | 🕐 22:50–01/02 00:10 | 1 | — | 1 | — | 🔑 KID Only |

---

## Channel: `asia-loveromance` (2 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `193-198_s1_p2` - | 📆 23:50–01/02 01:55 | 1 | — | 1 | — | 🔑 KID Only |
| 2 | `193-198_s1_p3` - | 📆 23:50–01/02 01:55 | 1 | — | 1 | — | 🔑 KID Only |

---

## Channel: `drama-3` (6 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `182-1166_s1_p1` - | ⏱️ 08:00–13:00, 🔥 20:00–01/02 01:00 | 0 | 700.0 | 48 | ~22:36 JST (4m) | ⏳ Throttled |
| 2 | `182-1166_s1_p2` - | ⏱️ 08:00–13:00, 🔥 20:00–01/02 01:00 | 0 | 720.0 | 45 | **Ready now** | ⚡ Ready |
| 3 | `182-1166_s1_p3` - | ⏱️ 08:00–13:00, 🔥 20:00–01/02 01:00 | 0 | 720.0 | 47 | **Ready now** | ⚡ Ready |
| 4 | `182-1166_s1_p4` - | ⏱️ 08:00–13:00, 🔥 20:00–01/02 01:00 | 0 | 1240.0 | 36 | ~22:36 JST (4m) | 🔥 Urgent |
| 5 | `182-1166_s1_p5` - | ⏱️ 08:00–13:00, 🔥 20:00–01/02 01:00 | 0 | 940.0 | 28 | ~22:36 JST (4m) | ⏳ Throttled |
| 6 | `182-1166_s1_p6` - | ⏱️ 08:00–13:00, 🔥 20:00–01/02 01:00 | 0 | 720.0 | 19 | ~22:36 JST (4m) | ⏳ Throttled |

---

## Channel: `drama-5` (4 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `615-19_s2_p18` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 700.0 | 78 | ~22:36 JST (4m) | ⏳ Throttled |
| 2 | `615-19_s2_p19` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 700.0 | 78 | ~22:36 JST (4m) | ⏳ Throttled |
| 3 | `615-19_s2_p20` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 700.0 | 78 | ~22:36 JST (4m) | ⏳ Throttled |
| 4 | `615-19_s2_p21` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 700.0 | 78 | ~22:36 JST (4m) | ⏳ Throttled |

---

## Channel: `fighting-sports` (2 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `154-150_s40_p6` - | — | 0 | 350.0 | 362 | ~23:01 JST (29m) | ⏳ Throttled |
| 2 | `154-150_s50_p6` - | — | 0 | 350.0 | 323 | ~23:01 JST (29m) | ⏳ Throttled |

---

## Channel: `fishing` (2 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `813-1_s1_p1` - | ⏱️ 00:00–01:00, ⏱️ 03:00–04:00, ⏱️ 06:00–07:00, ⏱️ 09:00–10:00, ⏱️ 13:00–14:00, ⏱️ 17:00–18:00, ⏱️ 20:00–21:00, 🕐 23:00–01/02 00:00 | 0 | 1050.0 | 93 | ~22:37 JST (5m) | ⏳ Throttled |
| 2 | `813-1_s1_p3` - | ⏱️ 12/30 23:00–12/31 00:00, ⏱️ 12/31 02:00–03:00, ⏱️ 12/31 05:00–06:00, ⏱️ 12/31 08:00–09:00, ⏱️ 12/31 11:00–12:00, ⏱️ 12/31 14:00–15:00, ⏱️ 12/31 17:00–18:00, ⏱️ 12/31 20:00–21:00, ⏱️ 12/31 23:00–00:00, ⏱️ 02:00–03:00, ⏱️ 05:00–06:00, ⏱️ 08:00–09:00, ⏱️ 11:00–12:00, ⏱️ 12:00–13:00, ⏱️ 14:00–15:00, ⏱️ 16:00–17:00, ⏱️ 19:00–20:00, 🔥 22:00–23:00 | 0 | 1300.0 | 100 | ~22:36 JST (4m) | 🔥 Urgent |

---

## Channel: `keirin-auto` (3 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `477-4_s1_p2821` - | — | 0 | 320.0 | 329 | ~23:01 JST (29m) | ⏳ Throttled |
| 2 | `477-4_s1_p2822` - | — | 0 | 320.0 | 289 | ~23:01 JST (29m) | ⏳ Throttled |
| 3 | `477-4_s1_p2832` - | 🔥 20:30–23:45 | 0 | 1300.0 | 35 | ~22:36 JST (4m) | 🔥 Urgent |

---

## Channel: `mahjong` (3 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `630-11_s10004_p5` - | 🔥 12:00–23:00 | 0 | 1300.0 | 81 | ~22:36 JST (4m) | 🔥 Urgent |
| 2 | `726-2_s7_p10` - | 🕐 23:00–01/02 02:00 | 1 | — | 1 | — | 🔑 KID Only |
| 3 | `726-2_s7_p11` - | 🕐 23:00–01/02 02:00 | 1 | — | 1 | — | 🔑 KID Only |

---

## Channel: `pokemon-1` (12 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `2-27_s1_p6` - | 🔥 19:00–01/02 01:00 | 0 | 620.0 | 25 | **Ready now** | ⚡ Ready |
| 2 | `2-27_s1_p7` - | 🔥 19:00–01/02 01:00 | 0 | 520.0 | 23 | **Ready now** | ⚡ Ready |
| 3 | `2-27_s1_p8` - | 🔥 19:00–01/02 01:00 | 0 | 1070.0 | 20 | ~22:36 JST (4m) | 🔥 Urgent |
| 4 | `2-27_s1_p9` - | 🔥 19:00–01/02 01:00 | 0 | 770.0 | 16 | ~22:36 JST (4m) | 🔥 Urgent |
| 5 | `2-27_s1_p10` - | 🔥 19:00–01/02 01:00 | 0 | 770.0 | 11 | ~22:36 JST (4m) | ⏳ Throttled |
| 6 | `2-27_s1_p11` - | 🔥 19:00–01/02 01:00 | 0 | 710.0 | 10 | **Ready now** | ⚡ Ready |
| 7 | `2-27_s1_p12` - | 🔥 19:00–01/02 01:00 | 0 | 600.0 | 8 | ~22:36 JST (4m) | ⏳ Throttled |
| 8 | `2-27_s1_p13` - | 🔥 19:00–01/02 01:00 | 0 | 670.0 | 24 | **Ready now** | ⚡ Ready |
| 9 | `2-27_s1_p14` - | 🔥 19:00–01/02 01:00 | 0 | 620.0 | 24 | **Ready now** | ⚡ Ready |
| 10 | `2-27_s1_p15` - | 🔥 19:00–01/02 01:00 | 0 | 770.0 | 22 | **Ready now** | ⚡ Ready |
| 11 | `2-27_s1_p16` - | 🔥 19:00–01/02 01:00 | 0 | 770.0 | 21 | **Ready now** | ⚡ Ready |
| 12 | `2-27_s1_p17` - | 🔥 19:00–01/02 01:00 | 0 | 720.0 | 20 | **Ready now** | ⚡ Ready |

---

## Channel: `pokemon-2` (6 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `2-26_s1_p131` - | 🔥 21:40–01/02 00:40 | 0 | 700.0 | 27 | ~22:36 JST (4m) | ⏳ Throttled |
| 2 | `2-26_s1_p132` - | 🔥 21:40–01/02 00:40 | 0 | 700.0 | 27 | ~22:36 JST (4m) | ⏳ Throttled |
| 3 | `2-26_s1_p133` - | 🔥 21:40–01/02 00:40 | 0 | 750.0 | 24 | **Ready now** | ⚡ Ready |
| 4 | `2-26_s1_p134` - | 🔥 21:40–01/02 00:40 | 0 | 750.0 | 23 | **Ready now** | ⚡ Ready |
| 5 | `2-26_s1_p135` - | 🔥 21:40–01/02 00:40 | 0 | 700.0 | 22 | ~22:36 JST (4m) | ⏳ Throttled |
| 6 | `2-26_s1_p136` - | 🔥 21:40–01/02 00:40 | 0 | 700.0 | 23 | ~22:36 JST (4m) | ⏳ Throttled |

---

## Channel: `poker` (1 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `804-1_s20_p17` - | 🕐 23:00–01/02 05:15 | 1 | — | 1 | — | 🔑 KID Only |

---

## Channel: `shogi` (1 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `268-31_s10000_p30` - | — | 0 | 320.0 | 362 | ~23:01 JST (29m) | ⏳ Throttled |

---

## Channel: `special-plus` (1 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `221-283_s1_p61` - | 🕐 23:30–01/02 00:15 | 1 | — | 1 | — | 🔑 KID Only |

---

## Channel: `sponge-bob` (8 program)

| No | Program | Slots | KIDs | Score | Try | Next Try | Status |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `615-20_s5_p2` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 770.0 | 40 | **Ready now** | ⚡ Ready |
| 2 | `615-20_s5_p3` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 670.0 | 45 | **Ready now** | ⚡ Ready |
| 3 | `615-20_s5_p4` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 740.0 | 42 | **Ready now** | ⚡ Ready |
| 4 | `615-20_s5_p5` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 640.0 | 42 | **Ready now** | ⚡ Ready |
| 5 | `615-20_s5_p6` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 1150.0 | 36 | ~22:36 JST (4m) | 🔥 Urgent |
| 6 | `615-20_s5_p7` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 850.0 | 32 | ~22:36 JST (4m) | 🔥 Urgent |
| 7 | `615-20_s5_p8` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 850.0 | 29 | ~22:36 JST (4m) | ⏳ Throttled |
| 8 | `615-20_s5_p9` - | ⏱️ 12:00–16:00, ⏱️ 16:00–20:00, 🔥 20:00–01/02 00:00 | 0 | 650.0 | 41 | ~22:36 JST (4m) | ⏳ Throttled |
