#!/usr/bin/env python3
"""Penamaan & pengelompokan channel."""

import re
from typing import List, Optional, Tuple

from abema_config import (
    CHANNEL_GROUP_RULES, CURATED_CHANNEL_TITLES, NEWS_CHANNELS, SKIP_CHANNELS,
)


def is_skipped_channel(cid: Optional[str]) -> bool:
    c = str(cid or "").strip().lower()
    return not c or c in SKIP_CHANNELS


def is_preserved_news_channel(cid: Optional[str]) -> bool:
    return str(cid or "").strip().lower() in NEWS_CHANNELS


def get_channel_group(ch_id: str) -> str:
    cid = str(ch_id or "").strip().lower()
    if not cid:
        return "Abema Channels"
    for group_name, patterns in CHANNEL_GROUP_RULES:
        for pat in patterns:
            p = pat.lower()
            if cid == p or cid.startswith(p):
                return group_name
    return "Abema Channels"


def _split_trailing_number(slug: str) -> Tuple[str, str]:
    s = re.sub(r"[_\s]+", "-", slug.strip().lower())
    if s in CURATED_CHANNEL_TITLES:
        return s, ""

    m = re.match(r"^(.*?)-(\d+)$", s)
    if m:
        candidate_base, num_part = m.group(1), m.group(2)
        if candidate_base in CURATED_CHANNEL_TITLES or not s.endswith("-plus-7"):
            return candidate_base, num_part
        return s, ""

    m_retro_prefix = re.match(r"^(80s|90s|00s)(?:-anime)?$", s)
    if m_retro_prefix:
        return f"{m_retro_prefix.group(1)}-anime", ""

    m_retro_suffix = re.match(r"^(?:retro-)?anime-(80s|90s|00s)$", s)
    if m_retro_suffix:
        return f"{m_retro_suffix.group(1)}-anime", ""

    return s, ""


def _format_slug_words(slug: str) -> str:
    parts = [p for p in re.split(r"[-_]+", slug) if p]
    formatted: List[str] = []
    for w in parts:
        lw = w.lower()
        if lw == "00s":
            formatted.append("2000s")
        elif lw in {"80s", "90s"}:
            formatted.append(lw)
        elif lw in {"tv", "ch", "hd", "4k", "cm", "live", "vip", "pro"}:
            formatted.append(w.upper())
        elif lw == "k":
            formatted.append("K")
        elif lw == "njpw":
            formatted.append("NJPW")
        else:
            formatted.append(w.capitalize())
    return " ".join(formatted)


def channel_display_name(ch_id: str, api_name: Optional[str] = None) -> str:
    cid = str(ch_id or "").strip()
    api_clean = str(api_name or "").strip()

    if cid:
        base_slug, num_suffix = _split_trailing_number(cid)
        if base_slug in CURATED_CHANNEL_TITLES:
            base_title = CURATED_CHANNEL_TITLES[base_slug]
        else:
            base_title = _format_slug_words(base_slug) or cid
        nice_title = f"{base_title} {num_suffix}".strip() if num_suffix else base_title
    else:
        nice_title = api_clean

    if not api_clean or api_clean.lower() == nice_title.lower():
        return nice_title
    if nice_title.lower() in api_clean.lower():
        return api_clean
    return f"{nice_title} ({api_clean})"