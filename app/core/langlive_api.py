#!/usr/bin/python
# coding=utf-8
"""LangLive API client (Live Y only)."""

import json
import os
import ssl
import urllib.request
from dataclasses import dataclass

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
LANGWEB_INFO = "https://api.lang.live/langweb/v1/room/liveinfo?room_id=%s"


@dataclass
class StreamInfo:
    uid: str
    is_live: bool = False
    live_url: str = ""
    flv_url: str = ""
    session_id: str = ""
    nickname: str = ""
    avatar_url: str = ""
    liveimg_url: str = ""
    title: str = ""
    hotvalue: int = 0
    cdn_id: int = 0


class LangLiveClient:
    def __init__(self, timeout=10.0):
        self.timeout = float(timeout)
        self._ctx = ssl.create_default_context()
        self._ctx.check_hostname = False
        self._ctx.verify_mode = ssl.CERT_NONE

    def _headers(self, room_id):
        return {
            "User-Agent": os.environ.get("TTP_USER_AGENT", DEFAULT_UA),
            "Referer": f"https://www.lang.live/room/{room_id}",
            "Origin": "https://www.lang.live",
            "Accept": "*/*",
        }

    def get_live_info(self, uid):
        uid_str = str(uid).strip()
        info = StreamInfo(uid=uid_str)
        try:
            req = urllib.request.Request(LANGWEB_INFO % uid_str, headers=self._headers(uid_str))
            with urllib.request.urlopen(req, context=self._ctx, timeout=self.timeout) as resp:
                raw = resp.read()
            payload = json.loads(raw)
            live_info = (payload.get("data") or {}).get("live_info")
            if not isinstance(live_info, dict):
                return info
        except Exception:
            return info

        info.session_id = str(live_info.get("live_id") or "")
        info.nickname = str(live_info.get("nickname") or "")
        info.avatar_url = str(live_info.get("headimg") or "")
        info.liveimg_url = str(live_info.get("liveimg") or "")
        last_live = (payload.get("data") or {}).get("last_live_info") or {}
        info.title = str(live_info.get("title") or last_live.get("title") or "").strip()
        try:
            info.hotvalue = int(live_info.get("hotvalue") or 0)
        except (TypeError, ValueError):
            info.hotvalue = 0
        try:
            info.cdn_id = int(live_info.get("cdn_id") or 0)
        except (TypeError, ValueError):
            info.cdn_id = 0

        if live_info.get("live_status") == 1:
            hls_url = str(live_info.get("liveurl_hls") or live_info.get("liveurl_hls_lite") or "").strip()
            flv_url = str(live_info.get("liveurl") or live_info.get("liveurl_lite") or "").strip()
            info.flv_url = flv_url
            info.live_url = hls_url or flv_url
            info.is_live = bool(info.live_url)
        return info
