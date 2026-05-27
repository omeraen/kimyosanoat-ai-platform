from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlparse, parse_qs, unquote

import requests


BANNED_SUBSTRINGS = (
    "vertexaisearch",
    "google.com/url",
    "www.google.com/url",
    "bing.com/ck",
    "t.co/",
)

REDIRECT_PARAMS = ("q", "url", "u", "target", "redirect", "dest", "destination")


def _is_http_url(url: str) -> bool:
    return isinstance(url, str) and url.startswith(("http://", "https://"))


def _is_private_or_local_host(host: str) -> bool:
    """
    SSRF riskini kamaytirish: localhost/private/link-local IP’larni bloklaymiz.
    """
    if not host:
        return True

    host_l = host.lower().strip()

    # obvious local hostnames
    if host_l in ("localhost",) or host_l.endswith(".local"):
        return True

    # if host is an IP literal
    try:
        ip = ipaddress.ip_address(host_l)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
        )
    except ValueError:
        if re.search(r"(^|\.)localdomain$", host_l):
            return True
        return False


def extract_direct_url(maybe_redirect: str) -> str:
    """
    google.com/url?q=... kabi redirectlardan final urlni ajratib oladi.
    Ajrata olmasa, originalni qaytaradi.
    """
    url = (maybe_redirect or "").strip().strip('"').strip("'")

    if not _is_http_url(url):
        return url

    try:
        u = urlparse(url)
        qs = parse_qs(u.query)

        if "google.com" in u.netloc and u.path.startswith("/url"):
            for p in REDIRECT_PARAMS:
                if p in qs and qs[p]:
                    return unquote(qs[p][0])

        for p in REDIRECT_PARAMS:
            if p in qs and qs[p]:
                candidate = unquote(qs[p][0]).strip()
                if _is_http_url(candidate):
                    return candidate

        return url
    except Exception:
        return url


def sanitize_source_url(url: str, resolve_redirects: bool = False) -> str:
    """
    1) Redirect formatlarni parse qilib direct linkga o‘tkazadi
    2) Taqiqlangan substring bo‘lsa ham parse qilib ko‘radi
    3) xohlasangiz resolve_redirects=True bilan real redirect’ni ham yakuniyga olib keladi (SSRFdan ehtiyot)
    """
    if not url:
        return url

    direct = extract_direct_url(url)

    # yana bir bor trim
    direct = (direct or "").strip()

    if not _is_http_url(direct):
        return direct

    # host safety check
    pu = urlparse(direct)
    if _is_private_or_local_host(pu.hostname or ""):
        # private URL kelib qolsa — xavfsizlik uchun bo‘sh qaytaring (yoki error)
        return ""

    if resolve_redirects:
        # real HTTP redirect’ni yakuniy URLga olib kelish
        # (ba’zi saytlar HEAD’ni bloklaydi, shuning uchun GET stream)
        try:
            r = requests.get(
                direct,
                allow_redirects=True,
                timeout=6,
                stream=True,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            final_url = r.url
            r.close()

            # final ham safe bo‘lsin
            fu = urlparse(final_url)
            if _is_private_or_local_host(fu.hostname or ""):
                return ""
            return final_url
        except Exception:
            return direct

    return direct


def is_banned_or_redirect(url: str) -> bool:
    s = (url or "").lower()
    return any(b in s for b in BANNED_SUBSTRINGS)
