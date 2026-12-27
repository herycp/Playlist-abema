#!/usr/bin/env python3
"""Konstanta & konfigurasi untuk abema_key_grabber."""

import datetime
import os

# Catatan: disarankan mengatur ABEMA_AKS_SECRET melalui environment variable
# jika repositori ini bersifat publik.
_DEFAULT_AKS_SECRET = (
    b"v+Gjs=25Aw5erR!J8ZuvRrCx*rGswhB&qdHd_SYerEWdU&a?3DzN9BRbp5KwY4hEmcj5#fykMjJ="
    b"AuWz5GSMY-d@H7DMEh3M@9n2G552Us$$k9cD=3TxwWe86!x#Zyhe"
)
_env_aks = os.getenv("ABEMA_AKS_SECRET", "").strip()
AKS_SECRET = _env_aks.encode("utf-8") if _env_aks else _DEFAULT_AKS_SECRET

ABEMA_IO_BASE = "https://api.abema.io"
CHANNELS_URL = "https://api.p-c3-e.abema-tv.com/v1/channels"
EPG_URL = "https://raw.githubusercontent.com/herycp/epg-Abema/main/dist/epg/abema-en.xml"
P3_TOKEN_URL = "https://api.p-c3-e.abema-tv.com/v1/media/token"
P3_LICENSE_URL = "https://license.p-c3-e.abema-tv.com/abematv-dash"
VOD_MPD_FMT = "https://vod-abematv.akamaized.net/program/{program_id}/manifest.mpd"

KEY_PARAMS = {
    "osName": "pc", "osVersion": "1.0.0", "osLand": "ja",
    "osTimezone": "Asia/Tokyo", "appVersion": "v25.1009.2",
}

# 0 = nonaktif (mengandalkan archive + LIVE_KEY_TTL_SEC untuk pembersihan).
# Bisa diisi nilai besar (mis. 500) jika ingin safety cap darurat di playlist.m3u.
MAX_KEYS_PER_CHANNEL = 0
NEWS_CHANNELS = {"abema-news", "news-plus", "abema-news-2"}
SKIP_CHANNELS = {"abema-news", "news-plus", "abema-news-2", "commercial"}
PENDING_DELETE_TAG = "listnug_akan_dihapus"
JST = datetime.timezone(datetime.timedelta(hours=9))

GROUP_ORDER = [
    "Anime World", "Sports & Racing", "Asian & K-Drama", "Variety & Specials",
    "Mindset, Music & Hobby", "News & Live", "Commercial / Promo", "Abema Channels",
]

CHANNEL_GROUP_RULES = [
    ("News & Live", ["abema-news", "news-plus", "news-"]),
    ("Commercial / Promo", ["commercial"]),
    ("Anime World", [
        "abema-anime", "anime-special", "jumpfesta", "isekai-anime",
        "lovecomedy-anime", "dailylife-anime", "late-night-anime", "anime-live",
        "bungosd", "bungou-stray-dogs", "bungo-stray-dogs",
        "chibimaruko", "atashinchi", "chiikawa", "pokemon-", "conan",
        "onepiece", "family-anime", "80s-anime", "90s-anime", "00s-anime",
        "retro-80s", "retro-90s", "retro-00s",
        "special-plus-7", "anime", "doraemon", "tenipuri", "sponge-bob","monogatari","shinchan",
    ]),
    ("Sports & Racing", [
        "boatrace", "motorsport", "motor-sport", "keirin-auto", "keirin",
        "autorace", "auto-race", "fighting-sports", "world-sports", "njpw",
        "baseball", "soccer", "golf", "tennis", "sports", "rizin","noah",
    ]),
    ("Asian & K-Drama", [
        "asia-drama", "asia-love-comedy", "asia-loveromance", "asia-historical",
        "chinese-drama", "k-world", "korean-drama", "drama",
    ]),
    ("Variety & Specials", [
        "abema-special", "special-plus", "abema-basic", "variety", "original", "special",
    ]),
    ("Mindset, Music & Hobby", [
        "mahjong", "shogi", "poker","hiphop", "fishing", "music", "pet", "outdoor", "travel",
    ]),
]

CURATED_CHANNEL_TITLES = {
    "abema-anime": "ABEMA Anime", "anime-live": "Anime Live Stage", "anime-special": "Anime Special",
    "isekai-anime": "Isekai Fantasy Anime", "lovecomedy-anime": "RomCom Anime", "dailylife-anime": "Slice of Life Anime",
    "late-night-anime": "Late Night Anime", "family-anime": "Family & Classic Anime", "80s-anime": "80s Retro Anime",
    "90s-anime": "90s Retro Anime", "00s-anime": "2000s Retro Anime", "anime-80s": "80s Retro Anime",
    "anime-90s": "90s Retro Anime", "anime-00s": "2000s Retro Anime", "retro-80s": "80s Retro Anime",
    "retro-90s": "90s Retro Anime", "retro-00s": "2000s Retro Anime", "special-plus-7": "Special Plus 7",
    "jumpfesta": "Jump Festa", "bungosd": "Bungou Stray Dogs", "bungou-stray-dogs": "Bungou Stray Dogs",
    "bungo-stray-dogs": "Bungou Stray Dogs", "onepiece": "ONE PIECE", "conan": "Detective Conan",
    "pokemon": "Pokemon", "chiikawa": "Chiikawa", "chibimaruko": "Chibi Maruko-chan", "atashinchi": "Atashin'chi",
    "boatrace": "BOATRACE Live", "motorsport": "Motorsport Arena", "keirin-auto": "Keirin & Auto Race",
    "keirin": "Keirin Racing", "fighting-sports": "Combat & Fighting", "world-sports": "World Sports",
    "njpw": "NJPW Pro-Wrestling", "asia-drama": "Asian Drama", "asia-love-comedy": "Asian RomCom Drama",
    "asia-loveromance": "Asian Romance Drama", "asia-historical": "Asian Historical Drama",
    "chinese-drama": "C-Drama Hub", "k-world": "K-World & K-Drama", "abema-special": "ABEMA Special",
    "special-plus": "Special Plus", "abema-news": "ABEMA News 24/7", "news-plus": "ABEMA News Plus",
    "mahjong": "M-League Mahjong", "shogi": "Shogi Championship", "hiphop": "Hip-Hop & Beats",
    "fishing": "Angling & Fishing", "commercial": "ABEMA Promo & CM", "tenipuri": "Tenis Prince", "sponge-bob": "Spongebob Squarepants","noah":"PRO WRESTLING NOAH",
}

# ===========================================================================
# VOD MPD throttling
# ===========================================================================
VOD_END_GRACE_SEC = 1800   # 30 menit grace setelah end_at
# Tidak ada VOD_MAX_ATTEMPTS — penghentian hanya berbasis waktu/jadwal

# ===========================================================================
# VOD MPD ranking
# ===========================================================================
VOD_RANK_TIME_ON_AIR      = 1000
VOD_RANK_TIME_IMMINENT    = 920
VOD_RANK_TIME_SOON        = 700
VOD_RANK_TIME_APPROACHING = 520
VOD_RANK_TIME_NEAR        = 320
VOD_RANK_TIME_DAY         = 160
VOD_RANK_TIME_FAR         = 60
VOD_RANK_TIME_POST        = 400
VOD_RANK_TIME_UNKNOWN     = 150

VOD_RANK_CH_UNDER         = 250
VOD_RANK_CH_LOW           = 200
VOD_RANK_CH_MED           = 120
VOD_RANK_CH_HIGH          = 60
VOD_RANK_CH_SATURATED     = 20

VOD_RANK_STARVE_NEVER_OR_1H = 200
VOD_RANK_STARVE_30M         = 150
VOD_RANK_STARVE_10M         = 100
VOD_RANK_STARVE_5M          = 50

VOD_RANK_ORDER_FIRST      = 150
VOD_RANK_ORDER_EARLY      = 120
VOD_RANK_ORDER_MID        = 90
VOD_RANK_ORDER_LATE       = 50
VOD_RANK_ORDER_TAIL       = 20

VOD_RANK_TIMESHIFT_URGENT = 80
VOD_RANK_FAIL_1           = -10
VOD_RANK_FAIL_3           = -30
VOD_RANK_FAIL_5           = -60
VOD_RANK_FAIL_10          = -100

VOD_BUDGET_TIER_SMALL     = 50
VOD_BUDGET_TIER_MED       = 30
VOD_BUDGET_TIER_LARGE     = 40
VOD_BUDGET_TIER_HUGE      = 50

VOD_PER_CHANNEL_CAP       = 4
VOD_URGENT_WINDOW_SEC     = 1800

# ===========================================================================
# Archive
# ===========================================================================
ARCHIVE_DIR = "archive"
ARCHIVE_GRACE_SEC = VOD_END_GRACE_SEC
LIVE_KEY_TTL_SEC = 48 * 3600  # 48 jam tidak terlihat di MPD live / tracking -> arsip & hapus