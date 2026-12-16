from __future__ import annotations

import glob
import os
from datetime import datetime


def _find_latest_stderr_tail(base_dir: str, uid: str, max_lines: int = 12) -> tuple[str, str]:
    log_dir = os.path.join(base_dir, "log")
    if not os.path.isdir(log_dir):
        return "", ""
    pattern = os.path.join(log_dir, f"ffmpeg-stderr-{uid}-*.log")
    files = glob.glob(pattern)
    if not files:
        return "", ""
    latest = max(files, key=os.path.getmtime)
    try:
        with open(latest, "r", encoding="utf-8", errors="replace") as f:
            lines = [ln.rstrip("\r\n") for ln in f.readlines() if ln.strip()]
        tail = "\n".join(lines[-max_lines:])
        return os.path.basename(latest), tail
    except Exception:
        return os.path.basename(latest), ""


def audit_finished_recording(base_dir: str, uid: str, res: dict, now: datetime | None = None) -> str | None:
    """Inspect a finished recording result and append a trial report only when anomalies exist."""
    if not isinstance(res, dict):
        return None

    success = bool(res.get("success"))
    restarts = int(res.get("restart_count") or 0)
    av_gap = res.get("av_gap_seconds")
    err_summary = str(res.get("error_summary") or "").strip()
    out_file = str(res.get("output_file") or "").strip()

    reasons: list[str] = []
    if not success:
        reasons.append(f"錄影失敗（reason={res.get('reason') or '-'}）")
    if restarts > 2:
        reasons.append(f"中斷重啟次數過高（restart_count={restarts}）")
    if av_gap is not None and float(av_gap) > 1.0:
        reasons.append(f"影音不同步（av_gap_seconds={float(av_gap):.3f}s）")
    if err_summary:
        reasons.append(f"錯誤摘要：{err_summary}")

    file_size = None
    if out_file:
        if os.path.isfile(out_file):
            file_size = os.path.getsize(out_file)
            if file_size == 0:
                reasons.append("錄影輸出檔案為 0 bytes")
        elif success:
            reasons.append("錄影標記成功但找不到輸出檔案")

    if not reasons:
        return None

    dt = now or datetime.now()
    report_dir = os.path.join(base_dir, "docs", "trial_reports")
    os.makedirs(report_dir, exist_ok=True)
    report_path = os.path.join(report_dir, f"{dt.strftime('%Y-%m-%d')}.md")

    nickname = str(res.get("nickname") or uid)
    session_id = str(res.get("session_id") or "-")
    duration_sec = int(res.get("elapsed_seconds") or 0)
    log_name, log_tail = _find_latest_stderr_tail(base_dir, str(uid))

    lines = [
        f"## {dt.strftime('%Y-%m-%d %H:%M:%S')} — {nickname} ({uid})",
        f"- **異常原因**：{'；'.join(reasons)}",
        f"- **場次 / 時長**：`{session_id}` / {duration_sec}s",
        f"- **輸出檔案**：`{out_file or '-'}`" + (f"（{file_size:,} bytes）" if file_size is not None else ""),
    ]
    if log_name:
        lines.append(f"- **對應 stderr 日誌**：`log/{log_name}`")
    if log_tail:
        lines.append("```text")
        lines.append(log_tail)
        lines.append("```")
    lines.append("")

    with open(report_path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return report_path
