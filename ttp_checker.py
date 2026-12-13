#!/usr/bin/pyhton
#coding=utf-8

import urllib.request
import json
import ssl
from datetime import datetime
import os
import sys
import time
import random
import subprocess
import argparse
import ctypes

from ttp_langLiveRecorder import ttpLangLiveRecorder
from recorder_core import normalize_audio_record_engine

sys.stdout.reconfigure(encoding='utf-8')

PYTHONHTTPSVERIFY=0

sys.tracebacklimit = 0
_my_debug_flag_here = 1

def exception_handler(exception_type, exception, traceback, debug_hook=sys.excepthook):
    if _my_debug_flag_here:
        debug_hook(exception_type, exception, traceback)
    else:
        print("%s: %s" % (exception_type.__name__, exception))

# sys.excepthook = exception_handler

current_path = os.path.dirname(os.path.abspath(__file__))
videos_path = current_path
DATA_DIR = os.path.join(current_path, "data")
os.makedirs(DATA_DIR, exist_ok=True)
CHECKER_STATE_FILE = os.path.join(DATA_DIR, "dashboard_state.json")
ACTIVE_RECORDINGS_FILE = os.path.join(DATA_DIR, "active_recordings.json")
CONFIG_FILE = os.path.join(current_path, "config.json")

os.chdir(current_path)


def load_audio_record_engine():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return normalize_audio_record_engine((cfg.get("recorder") or {}).get("audio_record_engine"))
    except Exception:
        return "bypass"

member_key = 'akb48ttp' # group_members
interval = 60
check_live_only = 0

parser = argparse.ArgumentParser()
parser.add_argument('--interval', type=int, help="check interval in second(s)", default=60)
parser.add_argument('--group', type=str, help="choice which group of members (akb48ttp, or test)", default="akb48ttp")
parser.add_argument('--check', type=int, help="do checking only", default=0)
args = parser.parse_args()

print(parser.format_help())

print(args)

if args.interval: 
    interval = args.interval
if args.group:
    member_key = args.group
if args.check:
    check_live_only = args.check

member_key = member_key +'_members'

def do_scheduler():
    tstart = time.time()

    check_onlive()

    tend = time.time()

    elapsed = tend - tstart
    remain = interval - elapsed

    print(">>> elapsed %ds, wait %ds ... <<<" % (elapsed, remain))
    if remain < 0:
        remain = 5
    
    return remain

def open_recording_window(langlive_id, label="TTP", mode="live"):
    cmd = [" "]
    cmd.append(os.path.join(".", current_path,sys.executable))
    cmd.append(os.path.join(current_path, "ttp_recorder.py"))
    cmd.append(langlive_id)
    cmd.append("--label %s" % label)
    if os.name == "nt":
        if mode == "audio" and load_audio_record_engine() == "bypass":
            print("** launch audio bypass", langlive_id)
            subprocess.call(["record_bypass.bat", str(langlive_id)])
        else:
            subprocess.call(["record.bat", langlive_id, mode])

    if os.name == "posix":
        if mode == "audio" and load_audio_record_engine() == "bypass":
            param = "%s %s %s" % (
                sys.executable,
                os.path.join(current_path, "ttp_audio_bypass.py"),
                langlive_id,
            )
            subprocess.call(["osascript", "-e", "tell application \"Terminal\" to do script \"%s\"" % param])
        else:
            param = " ".join(cmd + ["--mode %s" % mode])
            subprocess.call(["osascript", "-e", "tell application \"Terminal\" to do script \"%s\"" % param])


def is_recording_active(langlive_id, mode="live"):
    """Alpha5: secondary guard via active_recordings.json (Alpha4 used lock file only)."""
    if not os.path.exists(ACTIVE_RECORDINGS_FILE):
        return False
    try:
        with open(ACTIVE_RECORDINGS_FILE, "r", encoding="utf-8") as f:
            active_data = json.load(f)
        if mode != "audio":
            return str(langlive_id) in active_data
        # HLS audio key and bypass key both count as "already recording".
        uid = str(langlive_id)
        return ("%s_A" % uid) in active_data or ("%s_A_bypass" % uid) in active_data
    except Exception:
        return False


def ensure_recording_started(langlive_id, nickname, mode="live", session_id=""):
    wait_seconds = 3
    retries = 1
    for attempt in range(retries + 1):
        time.sleep(wait_seconds)
        if is_recording_active(langlive_id, mode):
            return True
        if session_id and os.path.exists(oRecorder.getLockFile(langlive_id, session_id)):
            # Lock present = recorder claimed this session (Alpha4); do not dual-launch.
            return True
        if attempt < retries:
            print("** recorder opened but not active, retry launch", langlive_id, mode)
            open_recording_window(langlive_id, nickname, mode)
    return is_recording_active(langlive_id, mode)


def check_onlive():
    filename = os.path.join(current_path, "members.json")
    try:
        with open(filename, encoding="utf8") as f:
            data = json.load(f)
    except Exception as e:
        print("** failed to read members.json", e)
        return

    prev_last_live = {}
    if os.path.exists(CHECKER_STATE_FILE):
        try:
            with open(CHECKER_STATE_FILE, "r", encoding="utf-8") as sf:
                prev_snap = json.load(sf)
            for pm in prev_snap.get("members", []):
                uid_key = str(pm.get("uid", ""))
                if uid_key:
                    prev_last_live[uid_key] = pm.get("last_live_at") or ""
        except Exception:
            pass

    snapshot = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "group": member_key,
        "interval": interval,
        "check_live_only": check_live_only,
        "members": []
    }

    if member_key in data:
        for langlive_id in data[member_key]:
            live_url, session_id, nickname, avatar_url, liveimg_url, _flv_url = oRecorder.getLiveInfo(langlive_id)
            audio_url = False
            audio_session_id = ""
            if not live_url:
                audio_url, audio_session_id, audio_nickname, audio_avatar = oRecorder.getAudioLiveInfo(langlive_id)
                if not nickname:
                    nickname = audio_nickname
                if not avatar_url:
                    avatar_url = audio_avatar

            shown_url = live_url if live_url else audio_url
            print('** %s (%s) %s' % (langlive_id, nickname, shown_url))

            is_live = (live_url != False and live_url != '')
            is_audio = (not is_live) and (audio_url != False and audio_url != '')
            uid_str = str(langlive_id)
            if is_live or is_audio:
                last_live_at = datetime.now().isoformat(timespec="seconds")
            else:
                last_live_at = prev_last_live.get(uid_str, "")
            launched = False
            if is_live:
                # Alpha4: live_url not empty, test any lock file
                lock_file = oRecorder.getLockFile(langlive_id, session_id)
                if check_live_only == 0 and not os.path.exists(lock_file) and not is_recording_active(langlive_id, "live"):
                    open_recording_window(langlive_id, nickname, "live")
                    launched = True
                    if not ensure_recording_started(langlive_id, nickname, "live", session_id):
                        print("** recorder launch failed to start recording", langlive_id)
            elif is_audio:
                lock_file = oRecorder.getLockFile(langlive_id, audio_session_id)
                if check_live_only == 0 and not os.path.exists(lock_file) and not is_recording_active(langlive_id, "audio"):
                    open_recording_window(langlive_id, nickname, "audio")
                    launched = True
                    if not ensure_recording_started(langlive_id, nickname, "audio", audio_session_id):
                        print("** audio recorder launch failed", langlive_id)

            snapshot["members"].append({
                "uid": uid_str,
                "nickname": nickname,
                "avatar_url": avatar_url,
                "liveimg_url": liveimg_url,
                "is_live": is_live,
                "is_audio": is_audio,
                "mode": "live" if is_live else ("audio" if is_audio else ""),
                "kind": "Y" if is_live else ("A" if is_audio else ""),
                "session_id": session_id if is_live else audio_session_id,
                "launched_recorder": launched,
                "last_live_at": last_live_at
            })

    try:
        with open(CHECKER_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("failed to write dashboard state", e)

# main helpers used by check_onlive
oRecorder = ttpLangLiveRecorder()


def main():
    ctypes.windll.kernel32.SetConsoleTitleW("A5 Lang Recorder Checker")
    oRecorder.quickedit(0)  # Disable quick edit in terminal
    print("** audio_record_engine:", load_audio_record_engine())
    try:
        while True:
            remain = do_scheduler()
            time.sleep(remain)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
