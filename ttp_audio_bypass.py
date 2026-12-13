#!/usr/bin/env python
# coding=utf-8
"""Bypass audio recorder while App plays via TRTC (no HLS).

Default engine: WASAPI speaker loopback (no DeskIn) — records whatever the
chosen playback device is currently outputting (usually default speakers).

Optional engine: dshow capture (DeskIn / VB-Cable mic endpoint).
"""

from __future__ import print_function

import argparse
import json
import os
import re
import subprocess
import sys
import time
import wave
from datetime import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

current_path = os.path.dirname(os.path.abspath(__file__))
os.chdir(current_path)

DATA_DIR = os.path.join(current_path, "data")
CONFIG_FILE = os.path.join(current_path, "config.json")
HISTORY_FILE = os.path.join(DATA_DIR, "recording_history.json")
ACTIVE_FILE = os.path.join(DATA_DIR, "active_recordings.json")

DEFAULT_DSHOW_HINTS = (
    "DeskIn",
    "CABLE Output",
    "VB-Audio",
    "Stereo Mix",
    "立體聲混音",
)
SAMPLE_RATE = 48000


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=2)


def resolve_ffmpeg():
    for name in ("ffmpeg.exe", "ffmpeg"):
        p = os.path.join(current_path, name)
        if os.path.isfile(p):
            return p
    return "ffmpeg"


def list_dshow_audio_devices(ffmpeg_bin):
    cmd = [ffmpeg_bin, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        text = proc.stdout or ""
    except Exception as e:
        print("[bypass] list_devices failed:", e)
        return []

    devices = []
    pending_name = None
    for line in text.splitlines():
        m = re.search(r'"([^"]+)"\s*\(audio\)', line)
        if m:
            pending_name = m.group(1)
            continue
        m_alt = re.search(r'Alternative name\s+"([^"]+)"', line)
        if m_alt and pending_name:
            devices.append({"name": pending_name, "alt": m_alt.group(1)})
            pending_name = None
    if pending_name:
        devices.append({"name": pending_name, "alt": ""})
    return devices


def list_loopback_speakers():
    import soundcard as sc

    speakers = list(sc.all_speakers())
    default = sc.default_speaker()
    rows = []
    for sp in speakers:
        rows.append(
            {
                "name": sp.name,
                "channels": sp.channels,
                "is_default": bool(default and sp.name == default.name),
            }
        )
    return rows, default


def pick_dshow_device(devices, configured):
    configured = (configured or "").strip()
    if configured:
        for d in devices:
            if configured == d["name"] or configured == d.get("alt") or configured in d["name"]:
                return d
        return {"name": configured, "alt": configured if configured.startswith("@device_") else ""}
    for hint in DEFAULT_DSHOW_HINTS:
        for d in devices:
            if hint.lower() in d["name"].lower():
                return d
    return devices[0] if devices else None


def pick_loopback_speaker(configured):
    import soundcard as sc

    configured = (configured or "").strip()
    default = sc.default_speaker()
    if not configured or configured.lower() in ("default", "loopback", ""):
        return default
    for sp in sc.all_speakers():
        if configured == sp.name or configured.lower() in sp.name.lower():
            return sp
    print("[bypass] speaker not found: %s — using default" % configured)
    return default


def output_path(uid, output_dir, ext="m4a"):
    root = output_dir if output_dir else current_path
    os.makedirs(root, exist_ok=True)
    name = "%sA_%s_bypass.%s" % (uid, datetime.now().strftime("%y%m%d_%H_%M_%S"), ext)
    return os.path.join(root, name)


def mark_active(uid, nickname, out_file, status, engine):
    data = load_json(ACTIVE_FILE, {})
    key = "%s_A_bypass" % uid
    if status == "end":
        data.pop(key, None)
    else:
        data[key] = {
            "uid": str(uid),
            "nickname": nickname or "",
            "output_file": out_file,
            "status": status,
            "mode": "audio",
            "kind": "A",
            "engine": engine,
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }
    save_json(ACTIVE_FILE, data)


_lock_path = None


def create_bypass_lock(uid, session_id):
    """Alpha4-style lock so Checker won't dual-launch HLS/bypass for same room."""
    global _lock_path
    from ttp_langLiveRecorder import ttpLangLiveRecorder

    api = ttpLangLiveRecorder(current_path)
    path = api.getLockFile(uid, session_id or "bypass")
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write("%s bypass %s\n" % (uid, datetime.now().isoformat(timespec="seconds")))
        _lock_path = path
        print("[bypass] lock", path)
        return True
    except FileExistsError:
        print("[bypass] lock exists, another recorder holds session:", path)
        return False
    except Exception as e:
        print("[bypass] lock failed:", e)
        return True  # do not block recording on lock IO errors


def remove_bypass_lock():
    global _lock_path
    if _lock_path and os.path.exists(_lock_path):
        try:
            os.remove(_lock_path)
            print("[bypass] lock removed", _lock_path)
        except Exception as e:
            print("[bypass] lock remove failed:", e)
    _lock_path = None


def append_history(uid, nickname, out_file, elapsed, success, reason, engine):
    hist = load_json(HISTORY_FILE, [])
    hist.insert(
        0,
        {
            "uid": str(uid),
            "nickname": nickname or "",
            "output_file": out_file,
            "elapsed_seconds": int(elapsed),
            "success": bool(success),
            "reason": reason,
            "failure_category": "none" if success else "bypass_failed",
            "restart_count": 0,
            "has_video": False,
            "has_audio": bool(success),
            "mode": "audio",
            "kind": "A",
            "engine": engine,
            "ended_at": datetime.now().isoformat(timespec="seconds"),
        },
    )
    save_json(HISTORY_FILE, hist[:500])


def probe_mean_volume_db(ffmpeg_bin, media_file):
    if not media_file or not os.path.isfile(media_file):
        return None
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-i",
        media_file,
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", proc.stdout or "")
        if m:
            return float(m.group(1))
    except Exception:
        return None
    return None


def wav_to_m4a(ffmpeg_bin, wav_path, m4a_path, loglevel):
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        loglevel,
        "-y",
        "-i",
        wav_path,
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        m4a_path,
    ]
    return subprocess.call(cmd)


def record_loopback(speaker, wav_path, duration_seconds):
    """Record speaker loopback to wav. Returns (rc, peak_abs)."""
    import numpy as np
    import soundcard as sc

    lb = sc.get_microphone(id=str(speaker.name), include_loopback=True)
    channels = 2 if getattr(lb, "channels", 2) >= 2 else 1
    peak = 0.0
    frames_target = (
        int(duration_seconds) * SAMPLE_RATE
        if duration_seconds and duration_seconds > 0
        else 0
    )
    chunk = SAMPLE_RATE  # 1s
    written = 0

    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        with lb.recorder(samplerate=SAMPLE_RATE, channels=channels) as rec:
            print("START@ bypass-loopback")
            try:
                while True:
                    data = rec.record(numframes=chunk)
                    if data is None or len(data) == 0:
                        break
                    absmax = float(np.max(np.abs(data)))
                    if absmax > peak:
                        peak = absmax
                    pcm = np.clip(data, -1.0, 1.0)
                    pcm = (pcm * 32767.0).astype(np.int16)
                    wf.writeframes(pcm.tobytes())
                    written += int(len(data))
                    if frames_target and written >= frames_target:
                        break
                    secs = int(written / SAMPLE_RATE)
                    if secs > 0 and secs % 10 == 0 and written % SAMPLE_RATE < chunk:
                        print("** loopback %ss peak=%.3f" % (secs, peak))
            except KeyboardInterrupt:
                print("[bypass] interrupted")
    return 0, peak


def record_dshow(ffmpeg_bin, device, out_file, duration, loglevel):
    target = device.get("alt") or device.get("name")
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        loglevel,
        "-stats",
        "-f",
        "dshow",
        "-i",
        "audio=%s" % target,
    ]
    if duration and int(duration) > 0:
        cmd.extend(["-t", str(int(duration))])
    cmd.extend(["-c:a", "aac", "-b:a", "160k", "-y", out_file])
    print("[bypass] cmd:", " ".join(cmd))
    try:
        rc = subprocess.call(cmd)
    except KeyboardInterrupt:
        print("[bypass] interrupted")
        rc = 0
    return rc, target


def finish_result(ffmpeg_bin, out_file, elapsed, rc, engine, peak=None):
    size = os.path.getsize(out_file) if os.path.isfile(out_file) else 0
    mean_db = probe_mean_volume_db(ffmpeg_bin, out_file)
    audible = mean_db is not None and mean_db > -55.0
    ok = size > 16 * 1024 and elapsed >= 3 and audible
    if ok:
        reason = "旁路系統音完成（mean=%.1f dB, engine=%s）" % (mean_db, engine)
    elif size > 16 * 1024 and mean_db is not None and not audible:
        if engine == "bypass_loopback":
            reason = (
                "旁路檔是靜音（mean=%.1f dB）— 確認 BlueStacks／系統聲音正在這組喇叭播放"
                % mean_db
            )
        else:
            reason = (
                "旁路檔是靜音（mean=%.1f dB）— 請把 BlueStacks 輸出設到虛擬音效播放端"
                % mean_db
            )
    else:
        reason = "旁路錄製失敗或過短"
    if peak is not None:
        print("** capture peak:", "%.4f" % peak)
    print(
        "END@ bypass -elapsed %s size=%s rc=%s mean_db=%s"
        % (int(elapsed), size, rc, mean_db)
    )
    return ok, reason


def main():
    parser = argparse.ArgumentParser(description="Alpha5 audio bypass (loopback / dshow)")
    parser.add_argument("uid", help="room id (for filename / history)")
    parser.add_argument(
        "--engine",
        default="",
        choices=["", "loopback", "dshow"],
        help="loopback=speaker WASAPI (default); dshow=DeskIn/VB-Cable",
    )
    parser.add_argument(
        "--device",
        default="",
        help="loopback: speaker name; dshow: capture device name/@device_...",
    )
    parser.add_argument("--list-devices", action="store_true", help="list devices and exit")
    parser.add_argument("--duration", type=int, default=0, help="seconds; 0 = until Ctrl+C")
    parser.add_argument("--nickname", default="", help="optional label")
    args = parser.parse_args()

    cfg_root = load_json(CONFIG_FILE, {})
    rec_cfg = cfg_root.get("recorder") or {}
    engine = (args.engine or rec_cfg.get("bypass_engine") or "loopback").strip().lower()
    if engine not in ("loopback", "dshow"):
        engine = "loopback"
    configured = args.device or rec_cfg.get("bypass_audio_device") or ""
    # "DeskIn" in config was for dshow; ignore for loopback default speaker
    if engine == "loopback" and "deskin" in configured.lower():
        configured = ""
    output_dir = (rec_cfg.get("output_dir") or "").strip() or current_path
    loglevel = str(rec_cfg.get("ffmpeg_loglevel") or "warning")
    ffmpeg_bin = resolve_ffmpeg()

    if args.list_devices:
        print("[bypass] loopback speakers (WASAPI):")
        try:
            rows, default = list_loopback_speakers()
            for i, r in enumerate(rows):
                mark = " (default)" if r["is_default"] else ""
                print("  [%s] %s  ch=%s%s" % (i, r["name"], r["channels"], mark))
            if default:
                print("  -> default loopback target:", default.name)
        except Exception as e:
            print("  (soundcard unavailable: %s)" % e)
        print("[bypass] dshow capture devices:")
        for i, d in enumerate(list_dshow_audio_devices(ffmpeg_bin)):
            print("  [%s] %s" % (i, d["name"]))
            if d.get("alt"):
                print("       alt:", d["alt"])
        return 0

    uid = str(args.uid).strip()
    title = "A5-BYPASS %s" % uid
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleTitleW(title)
    except Exception:
        pass

    nickname = args.nickname
    session_id = ""
    try:
        from ttp_langLiveRecorder import ttpLangLiveRecorder

        _url, session_id, api_nick, _av = ttpLangLiveRecorder(current_path).getAudioLiveInfo(uid)
        if not nickname:
            nickname = api_nick or ""
    except Exception as e:
        print("[bypass] getAudioLiveInfo:", e)

    if not create_bypass_lock(uid, session_id):
        print("[bypass] abort: lock held")
        return 3

    engine_tag = "bypass_loopback" if engine == "loopback" else "bypass_dshow"
    out_file = output_path(uid, output_dir, "m4a")
    mark_active(uid, nickname, out_file, "start", engine_tag)
    t0 = time.time()
    rc = 1
    peak = None
    ok = False
    reason = "旁路錄製失敗"

    try:
        if engine == "loopback":
            try:
                import soundcard  # noqa: F401
            except ImportError:
                print("[bypass] need: pip install soundcard")
                print("[bypass] or use --engine dshow with DeskIn/VB-Cable")
                return 2
            speaker = pick_loopback_speaker(configured)
            if not speaker:
                print("[bypass] no speaker for loopback")
                return 2
            wav_path = output_path(uid, output_dir, "wav")
            print("** engine: bypass_loopback (WASAPI, no DeskIn)")
            print("** room:", uid, nickname)
            print("** speaker loopback:", speaker.name)
            print("** output:", out_file)
            print("** tip: BlueStacks 聲音請走這組喇叭（通常是系統預設播放裝置）")
            print("** Ctrl+C to stop" if not args.duration else "** duration: %ss" % args.duration)
            rc, peak = record_loopback(speaker, wav_path, args.duration)
            if os.path.isfile(wav_path) and os.path.getsize(wav_path) > 1024:
                enc = wav_to_m4a(ffmpeg_bin, wav_path, out_file, loglevel)
                if enc == 0 and os.path.isfile(out_file):
                    try:
                        os.remove(wav_path)
                    except Exception:
                        pass
                else:
                    out_file = wav_path
                    rc = enc if enc != 0 else rc
            else:
                rc = 1
        else:
            devices = list_dshow_audio_devices(ffmpeg_bin)
            device = pick_dshow_device(devices, configured)
            if not device:
                print("[bypass] no dshow device; try --engine loopback (default)")
                return 2
            print("** engine: bypass_dshow")
            print("** room:", uid, nickname)
            print("** capture device:", device["name"])
            print("** output:", out_file)
            print("** SETUP: BlueStacks 輸出 → 虛擬音效播放端；本程式錄擷取端")
            print("START@ bypass-dshow (%s)" % uid)
            rc, _target = record_dshow(ffmpeg_bin, device, out_file, args.duration, loglevel)
    except KeyboardInterrupt:
        print("[bypass] interrupted")
        rc = 0
    finally:
        elapsed = time.time() - t0
        ok, reason = finish_result(ffmpeg_bin, out_file, elapsed, rc, engine_tag, peak=peak)
        mark_active(uid, nickname, out_file, "end", engine_tag)
        append_history(uid, nickname, out_file, elapsed, ok, reason, engine_tag)
        remove_bypass_lock()
        print("** result:", "OK" if ok else "FAIL", "-", reason)

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
