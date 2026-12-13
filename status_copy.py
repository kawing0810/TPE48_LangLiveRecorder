#!/usr/bin/python
# coding=utf-8
"""Unified status copy and OPS hints for Alpha5 dashboard / console (5.2)."""

from __future__ import annotations

import os

STATUS_OFFLINE = "離線"
STATUS_LIVE_Y = "直播 Y"
STATUS_AUDIO_A = "聲播 A"
STATUS_RECORDING = "錄影中"
STATUS_LAUNCHED = "已觸發"
STATUS_OK = "成功"
STATUS_FAIL = "失敗"

# failure_category -> short duty advice
FAILURE_ADVICE = {
    "none": "正常結束。",
    "network_stall": "串流卡住後重試。若頻繁發生，多半是來源／網路抖動，可先觀察；非我方亂重啟則不算 5.1 門檻失敗。",
    "source_open_failed": "來源連不上。稍後重試；持續失敗再查 DNS／防火牆或換網路。",
    "source_404": "播放位址失效（404）。等對方重開播或下次掃描。",
    "live_ended": "直播已結束，無需處理。",
    "video_missing": "有聲無畫（直播 Y）。可重錄該場；聲播 A 不套用此規則。",
    "audio_start_missing": "開頭無音訊。可重錄；若只發生在開場幾秒可忽略。",
    "av_duration_mismatch": "聲畫時長差過大。檔可能異常，建議保留備援／換段後的檔並回報。",
    "output_small_or_missing": "輸出太小或沒產生。檢查 ffmpeg 與磁碟寫入權限。",
    "probe_failed": "ffprobe 檢查失敗。確認 ffprobe.exe 在專案目錄。",
    "restart_limit": "重啟次數打滿。請人工查看 console／log 後再決定是否重錄。",
    "disk_full": "磁碟空間不足。應已嘗試換到 G:\\LangLiveRecorder_Alpha5；請清主碟或確認 G: 可寫。",
    "disk_switch": "因空間不足已換碟續錄。請到對應磁碟找新檔（可能多分段）。",
    "other": "未分類失敗。請看「檢查結果」原文與 log\\ffmpeg-*.log。",
}


def onair_label(is_live=False, is_audio=False, mode=None, kind=None):
    kind_u = (kind or "").upper()
    mode_l = (mode or "").lower()
    if kind_u == "Y" or mode_l == "live" or is_live:
        return STATUS_LIVE_Y
    if kind_u == "A" or mode_l == "audio" or is_audio:
        return STATUS_AUDIO_A
    return STATUS_OFFLINE


def result_label(success):
    return STATUS_OK if success else STATUS_FAIL


def output_drive(path):
    """Return drive root like 'E:\\' or 'G:\\', or '-'."""
    import ntpath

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
    # UNC or relative oddities
    if abs_path.startswith("\\\\"):
        return "網路路徑"
    return "-"


def is_fallback_drive(path, fallback_dir=r"G:\LangLiveRecorder_Alpha5"):
    try:
        out_drive = output_drive(path).upper()
        fb_drive = output_drive(fallback_dir).upper()
        return bool(out_drive != "-" and out_drive == fb_drive)
    except Exception:
        return False


def failure_advice(category, reason=""):
    key = (category or "").strip().lower() or "other"
    if key in ("", "-"):
        key = "other"
    tip = FAILURE_ADVICE.get(key) or FAILURE_ADVICE["other"]
    reason = (reason or "").strip()
    if key == "other" and reason and reason not in ("-", "錄影未完成"):
        return tip + " 原文：" + reason
    return tip


def recording_state_label(is_recording, launched=False):
    if is_recording:
        return STATUS_RECORDING
    if launched:
        return STATUS_LAUNCHED
    return "-"


def is_duty_failure(record):
    """True only for records that need OPS attention (not live_ended / success)."""
    from recorder_core import is_success_record

    return not is_success_record(record)


def recent_fail_uids(history_list, limit=20):
    """UIDs from recent failed recordings (for duty focus filter)."""
    uids = set()
    for h in history_list[:limit]:
        if not is_duty_failure(h):
            continue
        uid = str(h.get("uid", "") or "").strip()
        if uid:
            uids.add(uid)
    return uids


def member_is_focus(m, active, active_uids, fail_uids):
    """On-air / recording / launched / recent failure related."""
    uid = str(m.get("uid", ""))
    if m.get("is_live") or m.get("is_audio"):
        return True
    if uid in active_uids or ("%s_A" % uid) in active:
        return True
    if m.get("launched_recorder"):
        return True
    if uid in fail_uids:
        return True
    return False


def drive_label(path, fallback_dir=r"G:\LangLiveRecorder_Alpha5"):
    drive = output_drive(path)
    if drive == "-":
        return "-"
    label = drive.rstrip("\\/")
    if is_fallback_drive(path, fallback_dir):
        return "{0} 備援碟".format(label)
    return label


def advice_with_category(failure_category, reason="", success=False):
    cat = (failure_category or "").strip() or "-"
    if cat == "live_ended":
        return FAILURE_ADVICE["live_ended"]
    if success or cat in ("none", ""):
        return "正常結束。"
    tip = failure_advice(cat, reason)
    if cat in ("disk_switch", "disk_full"):
        cat = "{0}／換碟".format(failure_category)
    if cat in ("-", "", "none"):
        return tip
    return "[{0}] {1}".format(cat, tip)
