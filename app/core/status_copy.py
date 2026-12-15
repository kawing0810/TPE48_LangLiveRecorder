#!/usr/bin/python
# coding=utf-8
"""Unified status labels, drive extraction, and failure advice."""

import ntpath
import os

NON_FAILURE_CATEGORIES = frozenset({"none", "live_ended", "disk_switch"})

FAILURE_ADVICE = {
    "live_ended": "正常下播，無需處理",
    "disk_switch": "主碟空間不足已換碟續錄，請確認備援檔與磁碟空間",
    "none": "無需處理",
    "disk_full": "磁碟空間不足（含備援碟），請立即清空間後重錄",
    "open_failed": "來源開啟失敗（CDN/網路/DNS），請確認網路與房號狀態",
    "stall": "串流卡頓達上限，請檢查網路或 CDN 連線品質",
    "av_gap": "音畫不同步或單邊掉軌已自動切段保護，請留意該時段分段",
    "restart_limit": "重啟次數達上限，請檢查串流是否不穩",
    "other": "異常結束，請查看 log 記錄",
}


def output_drive(path):
    text = (path or "").strip()
    if not text:
        return "-"
    if len(text) >= 2 and text[1] == ":" and text[0].isalpha():
        drive, _tail = ntpath.splitdrive(text)
        if drive:
            return drive + "\\"
    if text.startswith("\\\\"):
        return "網路路徑"
    abs_path = os.path.abspath(text)
    drive, _tail = os.path.splitdrive(abs_path)
    if drive:
        return drive + os.sep
    return "-"


def is_success_record(record):
    if not isinstance(record, dict):
        return False
    if bool(record.get("success")):
        return True
    cat = str(record.get("failure_category", "") or "").strip().lower()
    return cat == "live_ended"


def advice_with_category(failure_category, reason="", success=False):
    cat = (failure_category or "").strip().lower() or "none"
    if cat == "live_ended":
        return FAILURE_ADVICE["live_ended"]
    if success or cat in ("none", ""):
        return "-"
    tip = FAILURE_ADVICE.get(cat, FAILURE_ADVICE["other"])
    return f"[{cat}] {tip}"
