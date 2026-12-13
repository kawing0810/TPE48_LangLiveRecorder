#!/usr/bin/python
#coding=utf-8

# version Alpha 5.2.2-alpha

import os, sys
import urllib.request
import urllib.error
import json
import ssl
from datetime import datetime
import ctypes

DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
AUDIO_HLS_HOST = "https://audio-tx-int.lv-play.com/live"
AUDIOLIVE_INFO = "https://api.lang.live/audiolive/web/room/liveinfo?room_id=%s"
LANGWEB_INFO = "https://api.lang.live/langweb/v1/room/liveinfo?room_id=%s"


class ttpLangLiveRecorder:
    def __init__(self, current_path=''):
        if current_path=='':
            self.current_path = os.path.dirname(os.path.abspath(__file__))
        else:
            self.current_path = current_path

    def _ssl_context(self):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def web_headers(self, langlive_id, extra=None):
        headers = {
            "User-Agent": os.environ.get("TTP_USER_AGENT", DEFAULT_UA),
            "Referer": "https://www.lang.live/radio/%s" % langlive_id,
            "Origin": "https://www.lang.live",
            "Accept": "*/*",
        }
        if extra:
            headers.update(extra)
        return headers

    def http_get(self, url, langlive_id, timeout=10):
        req = urllib.request.Request(url, headers=self.web_headers(langlive_id))
        response = urllib.request.urlopen(req, context=self._ssl_context(), timeout=timeout)
        return getattr(response, "status", response.getcode()), response.read()

    def fallback_audio_hls_url(self, langlive_id):
        return "%s/%sA.m3u8" % (AUDIO_HLS_HOST, langlive_id)

    def _parse_live_info(self, raw_body):
        oLiveInfo = json.loads(raw_body)
        if "data" not in oLiveInfo or "live_info" not in oLiveInfo["data"]:
            return None
        return oLiveInfo["data"]["live_info"]

    def getLiveInfo(self, langlive_id):
        live_url = False
        flv_url = ""
        live_id = ""
        nickname = ""
        avatar_url = ""
        liveimg_url = ""

        try:
            url = LANGWEB_INFO % langlive_id
            _status, raw_body = self.http_get(url, langlive_id, timeout=10)
            live_info = self._parse_live_info(raw_body)
        except Exception:
            return live_url, live_id, nickname, avatar_url, liveimg_url, flv_url

        if not live_info:
            return live_url, live_id, nickname, avatar_url, liveimg_url, flv_url

        if live_info.get("live_status") == 1:
            hls_url = live_info.get("liveurl_hls") or live_info.get("liveurl_hls_lite") or ""
            flv_url = live_info.get("liveurl") or live_info.get("liveurl_lite") or ""
            live_url = hls_url or flv_url or False

        live_id = live_info.get("live_id") or ""
        nickname = live_info.get("nickname") or ""
        avatar_url = live_info.get("headimg") or ""
        liveimg_url = live_info.get("liveimg") or ""
        return live_url, live_id, nickname, avatar_url, liveimg_url, flv_url

    def getAudioLiveInfo(self, langlive_id):
        live_url = False
        live_id = ""
        nickname = ""
        avatar_url = ""

        try:
            url = AUDIOLIVE_INFO % langlive_id
            _status, raw_body = self.http_get(url, langlive_id, timeout=10)
            live_info = self._parse_live_info(raw_body)
        except Exception as e:
            print("[getAudioLiveInfo] room_id=%s error=%s" % (langlive_id, e))
            return live_url, live_id, nickname, avatar_url

        if not live_info:
            return live_url, live_id, nickname, avatar_url

        live_id = live_info.get("live_id") or ""
        nickname = live_info.get("nickname") or ""
        avatar_url = live_info.get("headimg") or ""

        if live_info.get("live_status") == 1:
            api_hls = (live_info.get("liveurl_hls") or "").strip()
            live_url = api_hls or self.fallback_audio_hls_url(langlive_id)

        return live_url, live_id, nickname, avatar_url

    def getOutputFile(self, langlive_id, kind="Y", output_dir=None):
        now = datetime.today()
        marker = "A" if str(kind).upper() == "A" else "Y"
        filename = "%s%s_%s.ts" % (langlive_id, marker, now.strftime("%y%m%d_%H_%M_%S"))
        root = output_dir if output_dir else self.current_path
        filespec = os.path.join(root, filename)
        return filespec

    def getLockFile(self, langlive_id, session_id):
        # Alpha4 / LangAudioRecorder_v1: "{uid}_{session_id}.lock"
        sid = session_id if session_id else "live"
        filename = "%s_%s.lock" % (langlive_id, sid)
        return os.path.join(self.current_path, filename)

    def quickedit(self, enabled=1):
        kernel32 = ctypes.windll.kernel32
        if enabled:
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-10), (0x4|0x80|0x20|0x2|0x10|0x1|0x40|0x100))
        else:
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-10), (0x4|0x80|0x20|0x2|0x10|0x1|0x00|0x100))
