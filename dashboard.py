#!/usr/bin/python
# coding=utf-8
"""Alpha5 Web dashboard — 5.2.1 UI/UX (Round 5: Q1A Q2A Q3B Q4A Q5A)."""

import argparse
import json
import os
import socket
import subprocess
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote_plus, urlencode, urlparse

from recorder_core import is_success_record, stop_recording_by_uid
from status_copy import (
    advice_with_category,
    is_duty_failure,
    is_fallback_drive,
    member_is_focus,
    onair_label,
    output_drive,
    recent_fail_uids,
    recording_state_label,
    result_label,
)


CURRENT_PATH = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(CURRENT_PATH, "data")
os.makedirs(DATA_DIR, exist_ok=True)
CHECKER_STATE_FILE = os.path.join(DATA_DIR, "dashboard_state.json")
ACTIVE_RECORDINGS_FILE = os.path.join(DATA_DIR, "active_recordings.json")
RECORDING_HISTORY_FILE = os.path.join(DATA_DIR, "recording_history.json")
ACTIVE_BACKUPS_FILE = os.path.join(DATA_DIR, "active_backups.json")
BACKUP_HISTORY_FILE = os.path.join(DATA_DIR, "backup_history.json")
DASHBOARD_PORT_FILE = os.path.join(DATA_DIR, "dashboard_port.json")
CONFIG_FILE = os.path.join(CURRENT_PATH, "config.json")


def load_json(filename, default_value):
    if not os.path.exists(filename):
        return default_value
    try:
        with open(filename, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default_value


def save_json(filename, data):
    try:
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_fallback_dir():
    cfg = load_json(CONFIG_FILE, {})
    recorder = cfg.get("recorder") or {}
    return (recorder.get("fallback_output_dir") or r"G:\LangLiveRecorder_Alpha5").strip()


def html_escape(text):
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def badge_html(label):
    text = label or "離線"
    if text == "直播 Y":
        cls = "badge-y"
    elif text == "聲播 A":
        cls = "badge-a"
    elif text == "錄影中":
        cls = "badge-rec"
    elif text == "成功":
        cls = "badge-live"
    elif text == "失敗":
        cls = "badge-offline"
    elif text.startswith("G:") or "換碟" in text:
        cls = "badge-disk"
    else:
        cls = "badge-offline"
    return "<span class='badge {0}'>{1}</span>".format(cls, html_escape(text))


def drive_badge(path, fallback_dir):
    drive = output_drive(path)
    if drive == "-":
        return "<span class='muted'>-</span>"
    label = drive.rstrip("\\/")
    if is_fallback_drive(path, fallback_dir):
        return "<span class='badge badge-disk'>{0} 備援碟</span>".format(html_escape(label))
    return "<span class='badge badge-drive'>{0}</span>".format(html_escape(label))


def build_view_query(show_all_members=False, show_hls=False, message=""):
    params = []
    if show_all_members:
        params.append(("members", "all"))
    if show_hls:
        params.append(("hls", "1"))
    if message:
        params.append(("msg", message))
    if not params:
        return "/"
    return "/?" + urlencode(params)


def render_html(message="", show_all_members=False, show_hls=False):
    checker = load_json(CHECKER_STATE_FILE, {})
    active = load_json(ACTIVE_RECORDINGS_FILE, {})
    fallback_dir = load_fallback_dir()

    updated_at = checker.get("updated_at", "-")
    group = checker.get("group", "-")
    interval = checker.get("interval", "-")
    members = checker.get("members", [])
    live_count = len([m for m in members if m.get("is_live")])
    audio_count = len([m for m in members if m.get("is_audio")])
    active_list = list(active.values())
    active_uids = set()
    for a in active_list:
        active_uids.add(str(a.get("uid", "")))
    backups = load_json(ACTIVE_BACKUPS_FILE, {})
    backup_list = list(backups.values())
    raw_history = load_json(RECORDING_HISTORY_FILE, [])
    history_list = list(reversed(raw_history[-20:]))
    fail_uids = recent_fail_uids(history_list)
    attention_list = [h for h in history_list if is_duty_failure(h)][:8]
    backup_history = load_json(BACKUP_HISTORY_FILE, [])
    backup_history = list(reversed(backup_history[-10:]))
    on_fallback = sum(
        1 for a in active_list if is_fallback_drive(a.get("output_file") or "", fallback_dir)
    )

    focus_members = [
        m for m in members if member_is_focus(m, active, active_uids, fail_uids)
    ]
    display_members = members if show_all_members else focus_members
    hidden_count = max(0, len(members) - len(focus_members))

    def member_row(m):
        uid = str(m.get("uid", ""))
        is_live = m.get("is_live")
        is_audio = m.get("is_audio")
        status = badge_html(onair_label(is_live, is_audio, m.get("mode"), m.get("kind")))
        is_recording = uid in active_uids or ("%s_A" % uid) in active
        rec_label = recording_state_label(is_recording, bool(m.get("launched_recorder")))
        launched = badge_html(rec_label) if rec_label != "-" else "-"
        avatar_url = m.get("liveimg_url") or m.get("avatar_url") or ""
        avatar_html = "<span class='avatar-fallback'>--</span>"
        if avatar_url:
            avatar_html = "<img class='avatar' src='{0}' alt='avatar'>".format(avatar_url)
        start_mode = "audio" if is_audio and not is_live else "live"
        start_action = (
            "<form class='action-form' method='post' action='/action'>"
            "<input type='hidden' name='action' value='start'>"
            "<input type='hidden' name='uid' value='{uid}'>"
            "<input type='hidden' name='mode' value='{mode}'>"
            "<input type='hidden' name='view_members' value='{vm}'>"
            "<input type='hidden' name='view_hls' value='{vh}'>"
            "<button class='btn' type='submit'>立即錄影</button>"
            "</form>"
        ).format(
            uid=uid,
            mode=start_mode,
            vm="all" if show_all_members else "",
            vh="1" if show_hls else "",
        )
        return (
            "<tr>"
            "<td>{avatar}</td>"
            "<td>{uid}</td>"
            "<td>{nickname}</td>"
            "<td>{status}</td>"
            "<td>{launched}</td>"
            "<td>{action}</td>"
            "</tr>"
        ).format(
            avatar=avatar_html,
            uid=html_escape(uid),
            nickname=html_escape(m.get("nickname", "") or "-"),
            status=status,
            launched=launched,
            action=start_action,
        )

    rows = [member_row(m) for m in display_members]

    active_rows = []
    for a in active_list:
        active_avatar_url = a.get("liveimg_url") or a.get("avatar_url") or ""
        active_avatar_html = "<span class='avatar-fallback'>--</span>"
        if active_avatar_url:
            active_avatar_html = "<img class='avatar' src='{0}' alt='avatar'>".format(active_avatar_url)
        out_path = a.get("output_file", "") or ""
        stop_action = (
            "<form class='action-form' method='post' action='/action'>"
            "<input type='hidden' name='action' value='stop'>"
            "<input type='hidden' name='uid' value='{uid}'>"
            "<input type='hidden' name='view_members' value='{vm}'>"
            "<input type='hidden' name='view_hls' value='{vh}'>"
            "<button class='btn btn-danger' type='submit'>停止錄影</button>"
            "</form>"
        ).format(
            uid=a.get("uid", ""),
            vm="all" if show_all_members else "",
            vh="1" if show_hls else "",
        )
        active_rows.append(
            "<tr>"
            "<td>{avatar}</td>"
            "<td>{uid}</td>"
            "<td>{nickname}</td>"
            "<td>{mode}</td>"
            "<td>{drive}</td>"
            "<td>{started_at}</td>"
            "<td>{restart_count}</td>"
            "<td>{last_failure_reason}</td>"
            "<td title='{out_full}'>{output_file}</td>"
            "<td>{action}</td>"
            "</tr>".format(
                avatar=active_avatar_html,
                uid=html_escape(a.get("uid", "")),
                nickname=html_escape(a.get("nickname", "") or "-"),
                mode=badge_html(onair_label(mode=a.get("mode"), kind=a.get("kind"))),
                drive=drive_badge(out_path, fallback_dir),
                started_at=html_escape(a.get("started_at", "") or "-"),
                restart_count=a.get("restart_count", 0),
                last_failure_reason=html_escape(a.get("last_failure_reason", "-")),
                out_full=html_escape(out_path),
                output_file=html_escape(os.path.basename(out_path) or "-"),
                action=stop_action,
            )
        )

    attention_rows = []
    for h in attention_list:
        reason = h.get("reason", "") or "-"
        failure_category = h.get("failure_category", "") or "-"
        advice_cell = advice_with_category(failure_category, reason, success=False)
        out_path = h.get("output_file", "") or ""
        attention_rows.append(
            "<tr>"
            "<td>{nickname}</td>"
            "<td>{mode}</td>"
            "<td>{drive}</td>"
            "<td class='advice' title='{reason}'>{advice}</td>"
            "<td>{ended_at}</td>"
            "<td title='{out_full}'>{output_file}</td>"
            "</tr>".format(
                nickname=html_escape(h.get("nickname", "") or h.get("uid", "") or "-"),
                mode=badge_html(onair_label(mode=h.get("mode"), kind=h.get("kind"))),
                drive=drive_badge(out_path, fallback_dir),
                reason=html_escape(reason),
                advice=html_escape(advice_cell),
                ended_at=html_escape(h.get("ended_at", "") or "-"),
                out_full=html_escape(out_path),
                output_file=html_escape(os.path.basename(out_path) or "-"),
            )
        )

    backup_rows = []
    for b in backup_list:
        backup_rows.append(
            "<tr>"
            "<td>{uid}</td>"
            "<td>{nickname}</td>"
            "<td>{kind}</td>"
            "<td>{engine}</td>"
            "<td>{started_at}</td>"
            "<td>{output_file}</td>"
            "</tr>".format(
                uid=html_escape(b.get("uid", "")),
                nickname=html_escape(b.get("nickname", "") or "-"),
                kind=html_escape(b.get("kind", "") or "-"),
                engine=html_escape(b.get("engine", "hls-python")),
                started_at=html_escape(b.get("started_at", "") or "-"),
                output_file=html_escape(os.path.basename(b.get("output_file", "") or "-") or "-"),
            )
        )

    backup_history_rows = []
    for h in backup_history:
        state_badge = badge_html(result_label(bool(h.get("success"))))
        backup_history_rows.append(
            "<tr>"
            "<td>{uid}</td>"
            "<td>{nickname}</td>"
            "<td>{kind}</td>"
            "<td>{state}</td>"
            "<td>{segments}</td>"
            "<td>{elapsed}</td>"
            "<td>{reason}</td>"
            "<td>{output}</td>"
            "</tr>".format(
                uid=html_escape(h.get("uid", "")),
                nickname=html_escape(h.get("nickname", "") or "-"),
                kind=html_escape(h.get("kind", "") or "-"),
                state=state_badge,
                segments=h.get("segments", 0),
                elapsed=h.get("elapsed_seconds", 0),
                reason=html_escape(h.get("reason", "") or "-"),
                output=html_escape(os.path.basename(h.get("output_file", "") or "-") or "-"),
            )
        )

    # Q3B: nickname | mode | result | drive | advice(with category) | ended
    history_rows = []
    for h in history_list:
        ok = is_success_record(h)
        state_badge = badge_html(result_label(ok))
        reason = h.get("reason", "") or "-"
        failure_category = h.get("failure_category", "") or "-"
        out_path = h.get("output_file", "") or ""
        advice_cell = advice_with_category(failure_category, reason, success=ok)
        history_rows.append(
            "<tr>"
            "<td>{nickname}</td>"
            "<td>{mode}</td>"
            "<td>{state}</td>"
            "<td>{drive}</td>"
            "<td class='advice' title='{reason}'>{advice}</td>"
            "<td>{ended_at}</td>"
            "</tr>".format(
                nickname=html_escape(h.get("nickname", "") or h.get("uid", "") or "-"),
                mode=badge_html(onair_label(mode=h.get("mode"), kind=h.get("kind"))),
                state=state_badge,
                drive=drive_badge(out_path, fallback_dir),
                reason=html_escape(reason),
                advice=html_escape(advice_cell),
                ended_at=html_escape(h.get("ended_at", "") or "-"),
            )
        )

    refresh_path = build_view_query(show_all_members, show_hls, "")
    href_focus = build_view_query(False, show_hls, "")
    href_all = build_view_query(True, show_hls, "")
    href_hls_on = build_view_query(show_all_members, True, "")
    href_hls_off = build_view_query(show_all_members, False, "")

    filter_bar = (
        "<div class='filter-bar'>"
        "<span>名單檢視：</span>"
        "<a class='btn {focus_cls}' href='{href_focus}'>僅值班關注（{focus_n}）</a> "
        "<a class='btn {all_cls}' href='{href_all}'>顯示全部（{all_n}）</a>"
        "<span class='muted'>　隱藏離線 {hidden} 人</span>"
        "</div>"
    ).format(
        focus_cls="" if show_all_members else "btn-active",
        all_cls="btn-active" if show_all_members else "",
        href_focus=html_escape(href_focus),
        href_all=html_escape(href_all),
        focus_n=len(focus_members),
        all_n=len(members),
        hidden=hidden_count,
    )

    hls_open = " open" if show_hls else ""
    hls_toggle = (
        "<a class='btn' href='{0}'>{1}</a>".format(
            html_escape(href_hls_off if show_hls else href_hls_on),
            "收起原型" if show_hls else "展開原型",
        )
    )

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    html = """<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta http-equiv="refresh" content="10;url={refresh_path}">
  <title>TTP 監控儀表板 5.2.1</title>
  <style>
    :root {{
      --bg: #050805;
      --panel: #081108;
      --panel2: #0c160c;
      --line: #1d4d1d;
      --text: #92ff92;
      --muted: #4bbf4b;
      --green: #7dff7d;
      --red: #ff6b6b;
      --blue: #58ffcf;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: radial-gradient(circle at top right, #0b1a0b 0%, var(--bg) 60%);
      color: var(--text);
      font-family: Consolas, "Cascadia Mono", "Courier New", monospace;
      padding: 20px;
      text-shadow: 0 0 6px rgba(80, 255, 80, 0.18);
    }}
    .container {{ max-width: 1280px; margin: 0 auto; }}
    .header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 16px;
      gap: 12px;
      flex-wrap: wrap;
    }}
    h2 {{ margin: 0; font-size: 24px; letter-spacing: 0.4px; }}
    h3 {{ margin: 0 0 10px 0; font-size: 16px; }}
    .muted {{ color: var(--muted); font-size: 12px; }}
    .howto {{
      border: 1px solid var(--line);
      background: rgba(8, 17, 8, 0.88);
      border-radius: 6px;
      padding: 10px 12px;
      margin-bottom: 14px;
      font-size: 13px;
      line-height: 1.5;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
      gap: 12px;
      margin-bottom: 14px;
    }}
    .metric {{
      background: rgba(8, 17, 8, 0.88);
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 12px;
    }}
    .metric .title {{ color: var(--muted); font-size: 12px; }}
    .metric .value {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
    .card {{
      background: rgba(8, 17, 8, 0.9);
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 14px;
      margin-bottom: 14px;
      box-shadow: 0 0 0 1px rgba(84, 255, 84, 0.12), inset 0 0 14px rgba(84, 255, 84, 0.04);
    }}
    details.fold {{
      background: rgba(8, 17, 8, 0.9);
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 10px 14px;
      margin-bottom: 14px;
    }}
    details.fold > summary {{
      cursor: pointer;
      list-style: none;
      font-size: 16px;
      font-weight: 700;
      margin-bottom: 8px;
    }}
    details.fold > summary::-webkit-details-marker {{ display: none; }}
    details.fold > summary::before {{ content: "▸ "; color: var(--muted); }}
    details.fold[open] > summary::before {{ content: "▾ "; }}
    .filter-bar {{ margin: 0 0 10px 0; font-size: 13px; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
    table {{
      border-collapse: collapse;
      width: 100%;
      margin-top: 8px;
      overflow: hidden;
      border-radius: 10px;
    }}
    th, td {{
      border-bottom: 1px solid #173517;
      padding: 8px 10px;
      text-align: left;
      font-size: 13px;
      vertical-align: top;
    }}
    th {{
      background: var(--panel2);
      color: #b7ffb7;
      position: sticky;
      top: 0;
    }}
    tr:nth-child(even) td {{ background: rgba(10, 26, 10, 0.42); }}
    td.advice {{ color: #c8f0c8; max-width: 360px; font-size: 12px; }}
    .badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 12px;
    }}
    .badge-live {{ background: rgba(80, 255, 120, 0.1); color: #89ff89; border: 1px solid rgba(80, 255, 120, 0.45); }}
    .badge-offline {{ background: rgba(255, 107, 107, 0.12); color: #ff9c9c; border: 1px solid rgba(255, 107, 107, 0.36); }}
    .badge-y {{ background: rgba(90, 180, 255, 0.12); color: #9ad7ff; border: 1px solid rgba(90, 180, 255, 0.45); }}
    .badge-a {{ background: rgba(255, 200, 100, 0.12); color: #ffd88a; border: 1px solid rgba(255, 200, 100, 0.45); }}
    .badge-rec {{ background: rgba(120, 255, 200, 0.12); color: #9fffd8; border: 1px solid rgba(120, 255, 200, 0.45); }}
    .badge-drive {{ background: rgba(140, 140, 255, 0.12); color: #c0c0ff; border: 1px solid rgba(140, 140, 255, 0.4); }}
    .badge-disk {{ background: rgba(255, 160, 60, 0.15); color: #ffc07a; border: 1px solid rgba(255, 160, 60, 0.45); }}
    .pill {{
      font-size: 12px;
      color: var(--muted);
      border: 1px solid var(--line);
      padding: 2px 8px;
      border-radius: 999px;
      margin-left: 8px;
    }}
    .avatar {{ width: 36px; height: 36px; border-radius: 50%; object-fit: cover; border: 1px solid #2a5a2a; }}
    .avatar-fallback {{
      display: inline-flex; width: 36px; height: 36px; border-radius: 50%;
      align-items: center; justify-content: center; background: #102010; color: var(--muted); font-size: 11px;
    }}
    .action-form {{ display: inline; margin: 0; }}
    .btn {{
      background: #0f2a0f; color: var(--text); border: 1px solid #2f6b2f;
      border-radius: 4px; padding: 4px 10px; cursor: pointer; font-family: inherit; font-size: 12px;
      text-decoration: none; display: inline-block;
    }}
    .btn:hover {{ background: #143814; }}
    .btn-active {{ background: #1a3f1a; border-color: #5dff5d; }}
    .btn-danger {{
      color: #ffb2b2;
      border-color: #9f3b3b;
      background: #2c1111;
    }}
    .btn-danger:hover {{ background: #3a1616; }}
    .msg {{
      margin: 8px 0 12px 0;
      border: 1px solid #2d7d2d;
      background: rgba(20, 55, 20, 0.35);
      padding: 8px 10px;
      border-radius: 6px;
      color: #aaffaa;
    }}
    .proto-note {{ font-size: 12px; color: var(--muted); margin: 0 0 8px 0; }}
  </style>
</head>
<body>
  <div class="container">
  <div class="header">
    <h2>TPE48 LangLiveRecorder 5.2.1 監控儀表板 <span class="pill">每 10 秒自動更新</span></h2>
    <div class="muted">頁面更新時間：{now}</div>
  </div>
  {message_html}

  <div class="howto">
    <strong>值班入口：</strong>雙擊 <code>run.bat</code> → 自動開本頁＋checker。
    首屏優先看<strong>錄影中</strong>與<strong>需注意</strong>；名單預設只顯示開播／錄影／相關失敗。
    檔案預設在專案碟；空間不足會換到 <code>{fallback}</code>（橘色「備援碟」）。
  </div>

  <div class="grid">
    <div class="metric">
      <div class="title">最近檢查時間</div>
      <div class="value">{updated_at}</div>
    </div>
    <div class="metric">
      <div class="title">監控群組</div>
      <div class="value">{group}</div>
    </div>
    <div class="metric">
      <div class="title">檢查間隔</div>
      <div class="value">{interval}s</div>
    </div>
    <div class="metric">
      <div class="title">直播 Y</div>
      <div class="value">{live_count}</div>
    </div>
    <div class="metric">
      <div class="title">聲播 A</div>
      <div class="value">{audio_count}</div>
    </div>
    <div class="metric">
      <div class="title">錄影中</div>
      <div class="value">{active_count}</div>
    </div>
    <div class="metric">
      <div class="title">寫在備援碟</div>
      <div class="value">{on_fallback}</div>
    </div>
    <div class="metric">
      <div class="title">需注意失敗</div>
      <div class="value">{attention_count}</div>
    </div>
  </div>

  <div class="card">
    <h3>錄影中清單（{active_count}）</h3>
    <table>
      <tr><th>頭像</th><th>UID</th><th>暱稱</th><th>模式</th><th>輸出碟</th><th>開始時間</th><th>重啟次數</th><th>最後失敗原因</th><th>輸出檔案</th><th>操作</th></tr>
      {active_rows}
    </table>
  </div>

  <div class="card">
    <h3>需注意（最近失敗）（{attention_count}）</h3>
    <table>
      <tr><th>暱稱</th><th>模式</th><th>輸出碟</th><th>值班建議</th><th>結束時間</th><th>輸出檔案</th></tr>
      {attention_rows}
    </table>
  </div>

  <details class="fold" open>
    <summary>值班關注名單（{display_count}／全 {member_count}）</summary>
    {filter_bar}
    <table>
      <tr><th>頭像</th><th>UID</th><th>暱稱</th><th>狀態</th><th>錄影狀態</th><th>操作</th></tr>
      {rows}
    </table>
  </details>

  <div class="card">
    <h3>最近錄影歷史（最多 20 筆）</h3>
    <table>
      <tr><th>暱稱</th><th>模式</th><th>結果</th><th>輸出碟</th><th>值班建議</th><th>結束時間</th></tr>
      {history_rows}
    </table>
  </div>

  <details class="fold"{hls_open}>
    <summary>HLS 備份原型（非必達）· {backup_count} 進行中　{hls_toggle}</summary>
    <p class="proto-note">日常值班可忽略。正式備援掛 6.0。用上方按鈕展開／收起並寫入網址（重整後仍保留）。</p>
    <h3>備份中（{backup_count}）</h3>
    <table>
      <tr><th>UID</th><th>暱稱</th><th>類型</th><th>引擎</th><th>開始時間</th><th>輸出檔案</th></tr>
      {backup_rows}
    </table>
    <h3 style="margin-top:14px">最近備份歷史（最多 10 筆）</h3>
    <table>
      <tr><th>UID</th><th>暱稱</th><th>類型</th><th>結果</th><th>片段數</th><th>時長(s)</th><th>原因</th><th>輸出檔案</th></tr>
      {backup_history_rows}
    </table>
  </details>
  </div>
</body>
</html>
""".format(
        refresh_path=html_escape(refresh_path),
        now=now,
        updated_at=html_escape(updated_at),
        group=html_escape(group),
        interval=html_escape(interval),
        live_count=live_count,
        audio_count=audio_count,
        active_count=len(active_list),
        on_fallback=on_fallback,
        attention_count=len(attention_list),
        backup_count=len(backup_list),
        fallback=html_escape(fallback_dir),
        message_html=("<div class='msg'>{0}</div>".format(html_escape(message))) if message else "",
        active_rows="\n".join(active_rows) if active_rows else "<tr><td colspan='10'>目前沒有錄影中項目</td></tr>",
        attention_rows="\n".join(attention_rows) if attention_rows else "<tr><td colspan='6'>目前無需注意的失敗</td></tr>",
        filter_bar=filter_bar,
        display_count=len(display_members),
        member_count=len(members),
        rows="\n".join(rows) if rows else "<tr><td colspan='6'>目前沒有需關注項目（可切「顯示全部」）</td></tr>",
        history_rows="\n".join(history_rows) if history_rows else "<tr><td colspan='6'>目前尚無錄影歷史</td></tr>",
        hls_open=hls_open,
        hls_toggle=hls_toggle,
        backup_rows="\n".join(backup_rows) if backup_rows else "<tr><td colspan='6'>目前沒有備份中項目</td></tr>",
        backup_history_rows="\n".join(backup_history_rows) if backup_history_rows else "<tr><td colspan='8'>尚無備份歷史</td></tr>",
    )
    return html.encode("utf-8")


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != "/" and parsed.path != "/index.html":
            self.send_error(404)
            return
        qs = parse_qs(parsed.query)
        message = qs.get("msg", [""])[0]
        show_all = (qs.get("members", [""])[0] or "").lower() == "all"
        show_hls = (qs.get("hls", [""])[0] or "") in ("1", "true", "yes")
        content = render_html(message=message, show_all_members=show_all, show_hls=show_hls)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/action":
            self.send_error(404)
            return

        content_length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(content_length).decode("utf-8")
        params = parse_qs(body)
        action = params.get("action", [""])[0]
        uid = params.get("uid", [""])[0].strip()
        mode = params.get("mode", ["live"])[0].strip().lower()
        view_members = (params.get("view_members", [""])[0] or "").strip().lower()
        view_hls = (params.get("view_hls", [""])[0] or "").strip()
        if mode not in ("live", "audio"):
            mode = "live"

        if not uid:
            self.redirect_with_message("缺少 UID", view_members, view_hls)
            return

        if action == "start":
            try:
                subprocess.call(["record.bat", uid, mode], cwd=CURRENT_PATH)
                self.redirect_with_message(
                    "已送出錄影啟動：{0} ({1})".format(uid, mode), view_members, view_hls
                )
            except Exception as e:
                self.redirect_with_message("啟動失敗：{0}".format(e), view_members, view_hls)
            return

        if action == "stop":
            try:
                # Alpha4-style: taskkill by title (no stop.bat)
                stop_recording_by_uid(uid, CURRENT_PATH)
                self.redirect_with_message("已送出停止錄影：" + uid, view_members, view_hls)
            except Exception as e:
                self.redirect_with_message("停止失敗：{0}".format(e), view_members, view_hls)
            return

        self.redirect_with_message("未知操作", view_members, view_hls)

    def redirect_with_message(self, message, view_members="", view_hls=""):
        location = build_view_query(
            show_all_members=(view_members == "all"),
            show_hls=(view_hls in ("1", "true", "yes")),
            message=message,
        )
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def log_message(self, format_text, *args):
        return


def find_listen_port(host, start_port, max_tries=40):
    """Return first free TCP port starting at start_port (inclusive)."""
    port = int(start_port)
    last_error = None
    for _ in range(int(max_tries)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            return port
        except OSError as e:
            last_error = e
            port += 1
        finally:
            try:
                sock.close()
            except Exception:
                pass
    raise OSError("找不到可用埠（自 {0} 起試了 {1} 個）：{2}".format(start_port, max_tries, last_error))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787, help="preferred dashboard port")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="bind host")
    parser.add_argument("--max-port-tries", type=int, default=40, help="ports to try if preferred is busy")
    parser.add_argument("--open-browser", action="store_true", help="open browser after bind")
    args = parser.parse_args()

    host = args.host
    preferred = int(args.port)
    port = find_listen_port(host, preferred, max_tries=args.max_port_tries)
    if port != preferred:
        print("** port {0} busy, using {1}".format(preferred, port))

    url = "http://{0}:{1}".format(host, port)
    save_json(
        DASHBOARD_PORT_FILE,
        {"host": host, "port": port, "url": url, "updated_at": datetime.now().isoformat(timespec="seconds")},
    )

    server = HTTPServer((host, port), DashboardHandler)
    print("Dashboard running at {0}".format(url))
    if port != preferred:
        print("** note: open the URL above (not :{0})".format(preferred))
    if args.open_browser:
        try:
            webbrowser.open(url)
            print("** opened browser:", url)
        except Exception as e:
            print("** open browser failed:", e)
    server.serve_forever()


if __name__ == "__main__":
    main()
