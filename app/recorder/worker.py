#!/usr/bin/python
# coding=utf-8
"""Object-oriented StreamRecorder replacing legacy ttp_recorder globals."""

import os
import subprocess
import threading
import time
from datetime import datetime

from app.core.config import disk_free_bytes, disk_has_min_free, pick_output_root, resolve_output_roots
from app.recorder.ffmpeg_cmd import (
    build_ffmpeg_record_cmd,
    build_source_ladder,
    check_av_duration_gap_values,
    cleanup_empty_file,
    cleanup_old_logs,
    get_retry_delay_seconds,
    is_hls_url,
    looks_like_source_open_error,
    next_source_on_open_fail,
    probe_av_durations_ffprobe,
    probe_stream_url_alive,
    resolve_ffmpeg_bin,
    resolve_ffprobe_bin,
)


class StreamRecorder:
    """Manages one live stream recording session with forced segmentation & P1/P2 guards."""

    def __init__(
        self,
        uid,
        base_dir,
        config,
        api_client,
        db,
        initial_info=None,
        on_log=None,
        on_progress=None,
        on_finished=None,
    ):
        self.uid = str(uid).strip()
        self.base_dir = os.path.abspath(base_dir)
        self.cfg = dict(config)
        self.api = api_client
        self.db = db
        self.initial_info = initial_info
        self.on_log = on_log
        self.on_progress = on_progress
        self.on_finished = on_finished

        self._stop_event = threading.Event()
        self._proc = None
        self._proc_lock = threading.Lock()
        self.pid = 0
        self.nickname = getattr(initial_info, "nickname", "") or self.uid
        self.liveimg_url = getattr(initial_info, "liveimg_url", "") or ""
        self.session_id = getattr(initial_info, "session_id", "") or ""
        self.title = getattr(initial_info, "title", "") or ""
        self.current_output_file = ""
        self.last_valid_output_file = ""
        self.last_stderr_path = ""
        self.last_valid_stderr_path = ""
        self.restart_count = 0
        self.started_at = time.time()
        self.last_av_gap = None

    def _emit_log(self, msg):
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        if self.on_log:
            try:
                self.on_log(self.uid, line)
            except Exception:
                pass

    def _emit_progress(self, drive_label="E:\\"):
        if self.on_progress:
            try:
                size_bytes = (
                    os.path.getsize(self.current_output_file)
                    if self.current_output_file and os.path.isfile(self.current_output_file)
                    else 0
                )
                self.on_progress(
                    self.uid,
                    {
                        "uid": self.uid,
                        "nickname": self.nickname,
                        "pid": self.pid,
                        "elapsed_seconds": int(time.time() - self.started_at),
                        "size_bytes": size_bytes,
                        "output_file": self.current_output_file,
                        "drive_label": drive_label,
                        "restart_count": self.restart_count,
                        "av_gap": self.last_av_gap,
                        "liveimg_url": self.liveimg_url,
                    },
                )
            except Exception:
                pass

    def request_stop(self):
        self._stop_event.set()
        with self._proc_lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            self._emit_log("** 收到停止指令，正在安全結束錄影...")
            try:
                proc.terminate()
            except Exception:
                pass

    def _make_output_file(self, root_dir):
        stamp = datetime.now().strftime("%y%m%d_%H_%M_%S")
        candidate = os.path.join(root_dir, f"{self.uid}Y_{stamp}.ts")
        if os.path.exists(candidate):
            candidate = os.path.join(root_dir, f"{self.uid}Y_{stamp}_r{self.restart_count}.ts")
        return candidate

    def _run_segment(self, live_url, output_file, active_root):
        ffmpeg_bin = resolve_ffmpeg_bin(self.base_dir)
        ffprobe_bin = resolve_ffprobe_bin(self.base_dir)
        cmd = build_ffmpeg_record_cmd(
            ffmpeg_bin,
            live_url,
            output_file,
            output_mode=self.cfg["output_mode"],
            ffmpeg_loglevel=self.cfg["ffmpeg_loglevel"],
            ffmpeg_reconnect=self.cfg["ffmpeg_reconnect"],
        )

        log_dir = os.path.join(self.base_dir, "log")
        os.makedirs(log_dir, exist_ok=True)
        stderr_path = os.path.join(log_dir, f"ffmpeg-stderr-{self.uid}-{int(time.time())}.log")
        self.last_stderr_path = stderr_path

        stalled = False
        av_gap_abort = False
        open_failed = False
        disk_full_abort = False
        success = False
        tstart = time.time()

        stderr_fp = open(stderr_path, "w", encoding="utf-8", errors="replace", buffering=1)
        try:
            kwargs = {"stderr": stderr_fp, "stdout": subprocess.DEVNULL}
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            proc = subprocess.Popen(cmd, **kwargs)
            with self._proc_lock:
                self._proc = proc
                self.pid = proc.pid

            self._emit_log(f"** 開始錄製 (PID {self.pid}) -> {os.path.basename(output_file)}")

            last_size = -1
            last_grow_ts = time.time()
            check_start_ts = time.time()
            last_av_ts = 0.0
            last_disk_ts = 0.0
            audio_only_streak = 0
            video_only_streak = 0
            av_gap_streak = 0
            min_free_bytes = int(self.cfg["disk_min_free_mb"]) * 1024 * 1024
            drive_lbl = os.path.splitdrive(os.path.abspath(output_file))[0] + "\\" if os.name == "nt" else "/"

            while proc.poll() is None:
                if self._stop_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break

                time.sleep(1)
                now_ts = time.time()
                size_now = os.path.getsize(output_file) if os.path.exists(output_file) else 0
                self._emit_progress(drive_lbl)

                if size_now < 1024 and now_ts - check_start_ts >= 5:
                    stderr_fp.flush()
                    tail = self._read_tail(stderr_path)
                    if looks_like_source_open_error(tail):
                        open_failed = True
                        self._emit_log("** 來源開啟錯誤 (EOF/HTTP)，快速中止等待")
                        proc.terminate()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        break

                if now_ts - last_disk_ts >= self.cfg["disk_check_interval_seconds"]:
                    last_disk_ts = now_ts
                    if not disk_has_min_free(output_file, min_free_bytes):
                        disk_full_abort = True
                        self._emit_log("** 主磁碟空間不足，準備換碟續錄...")
                        proc.terminate()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        break

                if (
                    size_now >= 65536
                    and now_ts - check_start_ts >= self.cfg["stall_check_after_seconds"]
                    and now_ts - last_av_ts >= self.cfg["av_check_interval_seconds"]
                ):
                    last_av_ts = now_ts
                    vd, ad, _pm, perr = probe_av_durations_ffprobe(
                        self.base_dir, output_file, ffprobe_bin=ffprobe_bin
                    )
                    ok_gap, gap, _, _ = check_av_duration_gap_values(
                        vd, ad, self.cfg["max_av_duration_gap_seconds"]
                    )
                    self.last_av_gap = gap
                    if ffprobe_bin and perr != "ffprobe_missing" and not perr:
                        audio_only_streak = (audio_only_streak + 1) if (ad is not None and vd is None) else 0
                        video_only_streak = (video_only_streak + 1) if (vd is not None and ad is None) else 0
                    if audio_only_streak >= self.cfg["audio_only_probe_fail_count"]:
                        av_gap_abort = True
                        self._emit_log(f"** 偵測有聲無畫 ({audio_only_streak}x)，強制切段...")
                    elif video_only_streak >= self.cfg["video_only_probe_fail_count"]:
                        av_gap_abort = True
                        self._emit_log(f"** 偵測有畫無聲 ({video_only_streak}x)，強制切段...")
                    elif vd is not None and ad is not None and not ok_gap:
                        av_gap_streak += 1
                        if av_gap_streak >= self.cfg["av_gap_consecutive_count"]:
                            av_gap_abort = True
                            self._emit_log(
                                f"** [AV-GUARD] gap={gap:.2f}s > {self.cfg['max_av_duration_gap_seconds']}s ({av_gap_streak}x)，強制切段..."
                            )
                    else:
                        av_gap_streak = 0
                        if gap is not None:
                            self._emit_log(f"[AV-GUARD] v={vd:.1f}s a={ad:.1f}s gap={gap:.2f}s (OK)")

                    if av_gap_abort:
                        proc.terminate()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        break

                if size_now > last_size:
                    last_size = size_now
                    last_grow_ts = now_ts
                elif now_ts - check_start_ts >= self.cfg["stall_check_after_seconds"]:
                    if now_ts - last_grow_ts >= self.cfg["stall_seconds"]:
                        stderr_fp.flush()
                        tail = self._read_tail(stderr_path)
                        if size_now < 65536 and looks_like_source_open_error(tail):
                            open_failed = True
                            self._emit_log("** 來源開啟失敗（由卡頓重分類）")
                        else:
                            stalled = True
                            self._emit_log(f"** 串流卡頓超過 {self.cfg['stall_seconds']}s，強制切段重開...")
                        proc.terminate()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        break

            if not (stalled or av_gap_abort or disk_full_abort or open_failed):
                success = (proc.returncode == 0) or self._stop_event.is_set()
                if not success and size_now < 65536:
                    open_failed = True
        finally:
            stderr_fp.close()
            with self._proc_lock:
                self._proc = None
                self.pid = 0

        return success, int(time.time() - tstart), stalled, av_gap_abort, open_failed, disk_full_abort

    @staticmethod
    def _try_recover_hls(refreshed, current_url):
        if is_hls_url(current_url):
            return None, None, None
        ladder = build_source_ladder(refreshed.live_url, refreshed.flv_url)
        hls_cand = next((u for _, u in ladder if is_hls_url(u)), "")
        if not hls_cand:
            return ladder, None, None
        alive, msg = probe_stream_url_alive(hls_cand, timeout=3.0)
        return ladder, (hls_cand if alive else None), msg

    @staticmethod
    def _read_tail(path, max_chars=2000):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                data = f.read()
            return data[-max_chars:]
        except Exception:
            return ""

    @staticmethod
    def _summarize_stderr_errors(tail, final_success=True):
        """Summarize notable stderr errors while ignoring routine HLS HTTP EOF reconnects on success."""
        notes = []
        low = (tail or "").lower()
        eof_lines = [ln for ln in low.splitlines() if "end of file" in ln]
        if eof_lines:
            if not final_success or any("error reading http response: end of file" not in ln for ln in eof_lines):
                notes.append("EOF")
        if "non-monotonic dts" in low or "out of order" in low:
            notes.append("DTS亂序")
        if "packet corrupt" in low or "error while decoding" in low:
            notes.append("封包/解碼異常")
        if "failed to resolve hostname" in low:
            notes.append("DNS失敗")
        if not final_success:
            if "404 not found" in low:
                notes.append("HTTP 404")
            elif "403 forbidden" in low:
                notes.append("HTTP 403")
            elif "error opening input" in low or "server returned" in low:
                notes.append("來源開啟失敗")
        return ", ".join(notes)

    def run(self):
        final_success = False
        final_reason = "正常"
        final_cat = "none"
        total_elapsed = 0
        open_fail_rounds = 0

        try:
            info = self.initial_info
            if info is None or not info.is_live:
                info = self.api.get_live_info(self.uid)
            if not info.is_live:
                final_reason = "目前未開播"
                final_cat = "live_ended"
                return

            self.nickname = info.nickname or self.nickname
            self.liveimg_url = info.liveimg_url or self.liveimg_url
            self.session_id = getattr(info, "session_id", "") or self.session_id
            self.title = getattr(info, "title", "") or self.title

            primary_root, fallback_root = resolve_output_roots(
                self.cfg["output_dir"], self.cfg["fallback_output_dir"], self.base_dir
            )
            min_free = int(self.cfg["disk_min_free_mb"]) * 1024 * 1024
            active_root, _ = pick_output_root(primary_root, fallback_root, min_free)

            ladder = build_source_ladder(info.live_url, info.flv_url)
            live_url = ladder[0][1] if ladder else info.live_url

            while not self._stop_event.is_set() and self.restart_count <= self.cfg["max_stall_restarts"]:
                self.current_output_file = self._make_output_file(active_root)
                ok, elapsed, stalled, av_abort, open_failed, disk_full = self._run_segment(
                    live_url, self.current_output_file, active_root
                )
                total_elapsed += elapsed

                if self._stop_event.is_set():
                    final_success = True
                    final_reason = "使用者手動停止"
                    final_cat = "none"
                    break

                if ok and os.path.isfile(self.current_output_file) and os.path.getsize(self.current_output_file) > 0:
                    self.last_valid_output_file = self.current_output_file
                    self.last_valid_stderr_path = self.last_stderr_path
                    final_success = True
                    final_reason = "正常"
                    final_cat = "none"
                    break

                if os.path.isfile(self.current_output_file) and os.path.getsize(self.current_output_file) > 0:
                    self.last_valid_output_file = self.current_output_file
                    self.last_valid_stderr_path = self.last_stderr_path
                elif cleanup_empty_file(self.current_output_file):
                    self._emit_log(f"** 已自動清理 0-byte 空檔：{os.path.basename(self.current_output_file)}")

                if disk_full and fallback_root and os.path.abspath(active_root) != os.path.abspath(fallback_root):
                    if disk_has_min_free(fallback_root, min_free):
                        active_root = fallback_root
                        self.restart_count += 1
                        self._emit_log(f"** 已切換至備援輸出目錄：{active_root}")
                        continue
                    final_reason = "磁碟空間不足（含備援碟）"
                    final_cat = "disk_full"
                    break

                if not (stalled or av_abort or open_failed):
                    break

                # P1: check API live_status before incrementing restart_count or falling back
                refreshed = self.api.get_live_info(self.uid)
                has_valid_file = bool(
                    self.last_valid_output_file
                    and os.path.isfile(self.last_valid_output_file)
                    and os.path.getsize(self.last_valid_output_file) > 0
                )
                if not refreshed.is_live:
                    if has_valid_file:
                        final_success = True
                        final_reason = "重啟時直播已結束"
                    else:
                        final_success = False
                        final_reason = "開播即結束或未錄得有效內容"
                    final_cat = "live_ended"
                    break

                if self.restart_count >= self.cfg["max_stall_restarts"]:
                    final_reason = "重啟次數超過上限"
                    final_cat = "restart_limit"
                    break

                if open_failed:
                    found_alive = False
                    cand = live_url
                    while True:
                        nkind, nurl = next_source_on_open_fail(cand, ladder)
                        if not nurl:
                            break
                        alive, msg = probe_stream_url_alive(nurl, timeout=3.0)
                        self._emit_log(f"** 預檢 {nkind} ({msg})")
                        if alive:
                            live_url = nurl
                            found_alive = True
                            break
                        cand = nurl
                    if not found_alive:
                        new_ladder, hls_cand, msg = self._try_recover_hls(refreshed, live_url)
                        if new_ladder is not None:
                            ladder = new_ladder
                        if msg is not None:
                            self._emit_log(f"** 預檢回切 HLS ({msg})")
                        if hls_cand:
                            live_url = hls_cand
                            found_alive = True
                    if not found_alive:
                        open_fail_rounds += 1
                        if open_fail_rounds >= 2:
                            if has_valid_file:
                                final_success = True
                                final_reason = "來源持續無法開啟（串流可能已結束）"
                                final_cat = "live_ended"
                            else:
                                final_success = False
                                final_reason = "來源持續無法開啟（未錄得有效內容）"
                                final_cat = "open_failed"
                            break
                        ladder = build_source_ladder(refreshed.live_url, refreshed.flv_url)
                        live_url = ladder[0][1] if ladder else refreshed.live_url
                else:
                    open_fail_rounds = 0
                    new_ladder, hls_cand, msg = self._try_recover_hls(refreshed, live_url)
                    if new_ladder is not None:
                        ladder = new_ladder
                    if hls_cand:
                        self._emit_log(f"** 備援切換回 HLS ({msg})")
                        live_url = hls_cand

                next_restart = self.restart_count + 1
                delay = get_retry_delay_seconds(
                    next_restart,
                    self.cfg["fast_retry_limit"],
                    self.cfg["fast_retry_delay_seconds"],
                    self.cfg["backoff_base_seconds"],
                    self.cfg["backoff_max_seconds"],
                )
                self._emit_log(f"** 等待 {delay}s 後重開新段 (#{next_restart})...")
                if self._stop_event.wait(delay):
                    final_success = True
                    final_reason = "使用者手動停止"
                    final_cat = "none"
                    break
                self.restart_count = next_restart
        finally:
            cleanup_old_logs(os.path.join(self.base_dir, "log"))
            final_gap = self.last_av_gap
            err_summary = ""
            target_file = self.last_valid_output_file
            if (
                not target_file
                and self.current_output_file
                and os.path.isfile(self.current_output_file)
                and os.path.getsize(self.current_output_file) > 0
            ):
                target_file = self.current_output_file
            target_stderr = self.last_valid_stderr_path or self.last_stderr_path
            if target_file and os.path.isfile(target_file) and os.path.getsize(target_file) > 0:
                vd, ad, _, _ = probe_av_durations_ffprobe(self.base_dir, target_file)
                if vd is not None and ad is not None:
                    final_gap = abs(float(vd) - float(ad))
            if target_stderr and os.path.isfile(target_stderr):
                tail = self._read_tail(target_stderr, max_chars=4000)
                err_summary = self._summarize_stderr_errors(tail, final_success=final_success)

            if total_elapsed > 0 or final_cat != "live_ended":
                gap_txt = f"{final_gap:.2f}s" if final_gap is not None else "--"
                self._emit_log(f"** 下播即驗收：AV差={gap_txt} | 異常={err_summary or '無'}")
                self.db.append_history(
                    uid=self.uid,
                    nickname=self.nickname,
                    output_file=target_file,
                    elapsed_seconds=total_elapsed,
                    success=final_success,
                    reason=final_reason,
                    failure_category=final_cat,
                    restart_count=self.restart_count,
                    av_gap_seconds=final_gap,
                    error_summary=err_summary,
                    session_id=self.session_id,
                    title=self.title,
                )
            if self.on_finished:
                try:
                    self.on_finished(
                        self.uid,
                        {
                            "uid": self.uid,
                            "nickname": self.nickname,
                            "success": final_success,
                            "reason": final_reason,
                            "failure_category": final_cat,
                            "elapsed_seconds": total_elapsed,
                            "restart_count": self.restart_count,
                            "output_file": target_file,
                            "av_gap_seconds": final_gap,
                            "error_summary": err_summary,
                            "session_id": self.session_id,
                        },
                    )
                except Exception:
                    pass
