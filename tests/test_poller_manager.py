import os
import tempfile
import time
import unittest
from unittest.mock import patch

from app.checker.poller import LivePoller
from app.core.database import RecorderDatabase
from app.core.langlive_api import StreamInfo
from app.recorder.manager import RecorderManager


class _FakeApi:
    def __init__(self, live_map):
        self.live_map = live_map

    def get_live_info(self, uid):
        return self.live_map.get(str(uid), StreamInfo(uid=str(uid), is_live=False))


class PollerAndManagerTests(unittest.TestCase):
    def test_poller_respects_auto_record_and_launches_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            db.upsert_member("100", "A", "akb48ttp", auto_record=1)
            db.upsert_member("200", "B", "other", auto_record=0)

            api = _FakeApi({
                "100": StreamInfo(uid="100", is_live=True, live_url="https://ex/100.m3u8", nickname="A"),
                "200": StreamInfo(uid="200", is_live=True, live_url="https://ex/200.m3u8", nickname="B"),
            })
            mgr = RecorderManager(tmp, lambda: {"output_dir": "recordings", "fallback_output_dir": "", "disk_min_free_mb": 256}, api, db)
            poller = LivePoller(db, api, mgr, max_workers=4)

            with patch.object(mgr, "start_recording", return_value=True) as mock_start:
                snap = poller.poll_once("all")
                self.assertEqual(len(snap["members"]), 2)
                mock_start.assert_called_once()
                self.assertEqual(mock_start.call_args[0][0], "100")

    def test_manager_idle_and_duplicate_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            api = _FakeApi({})
            mgr = RecorderManager(tmp, lambda: {"output_dir": "recordings", "fallback_output_dir": "", "disk_min_free_mb": 256, "max_stall_restarts": 0}, api, db)
            self.assertTrue(mgr.is_idle())
            with patch("app.recorder.worker.StreamRecorder.run", lambda self: time.sleep(0.1)):
                self.assertTrue(mgr.start_recording("999"))
                self.assertFalse(mgr.start_recording("999"))
                self.assertFalse(mgr.is_idle())
                mgr.stop_all(wait_timeout=1.0)

    def test_worker_keeps_last_valid_output_file_on_live_end_retry(self):
        from app.core.config import DEFAULT_RECORDER_CONFIG
        from app.recorder.worker import StreamRecorder

        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            live_info = StreamInfo(uid="6708969", is_live=True, live_url="https://ex/live.m3u8", nickname="陳巧儀")
            offline_info = StreamInfo(uid="6708969", is_live=False)

            class _SeqApi:
                def __init__(self):
                    self.calls = 0
                def get_live_info(self, uid):
                    self.calls += 1
                    return live_info if self.calls == 1 else offline_info

            cfg = dict(DEFAULT_RECORDER_CONFIG)
            cfg["output_dir"] = "recordings"
            cfg["fallback_output_dir"] = ""
            worker = StreamRecorder("6708969", tmp, cfg, _SeqApi(), db, initial_info=live_info)

            seg_calls = {"n": 0}
            def _fake_seg(self_w, url, out_file, active_root):
                seg_calls["n"] += 1
                with open(out_file, "wb") as f:
                    f.write(b"valid-ts-data")
                return False, 120, True, False, False, False

            with patch.object(StreamRecorder, "_run_segment", _fake_seg), \
                 patch("app.recorder.worker.probe_av_durations_ffprobe", return_value=(120.3, 120.0, "ffprobe", "")):
                worker.run()

            hist = db.list_history(limit=1)[0]
            self.assertEqual(hist["reason"], "重啟時直播已結束")
            self.assertEqual(hist["restart_count"], 1)
            self.assertAlmostEqual(hist["av_gap_seconds"], 0.3, places=2)
            self.assertTrue(hist["output_file"].endswith(".ts"))

    def test_worker_uses_api_live_url_without_s3_guessing(self):
        from app.core.config import DEFAULT_RECORDER_CONFIG
        from app.recorder.worker import StreamRecorder

        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            live_info = StreamInfo(
                uid="6708926",
                is_live=True,
                live_url="https://video-ws-hls-aws.langhongtw.com/live/6708926Y/playlist.m3u8",
                flv_url="https://video-ws-hls-aws.langhongtw.com/live/6708926Y.flv",
                nickname="陳嘉儀",
            )
            cfg = dict(DEFAULT_RECORDER_CONFIG)
            cfg["output_dir"] = "recordings"
            cfg["fallback_output_dir"] = ""
            worker = StreamRecorder("6708926", tmp, cfg, _FakeApi({"6708926": live_info}), db, initial_info=live_info)

            seen_urls = []
            def _fake_seg(self_w, url, out_file, active_root):
                seen_urls.append(url)
                with open(out_file, "wb") as f:
                    f.write(b"valid-ts-data")
                return True, 10, False, False, False, False

            with patch.object(StreamRecorder, "_run_segment", _fake_seg), \
                 patch("app.recorder.worker.probe_av_durations_ffprobe", return_value=(10.0, 10.0, "ffprobe", "")):
                worker.run()

            self.assertEqual(seen_urls, ["https://video-ws-hls-aws.langhongtw.com/live/6708926Y/playlist.m3u8"])

    def test_summarize_stderr_errors_filters_routine_http_eof_on_success(self):
        from app.recorder.worker import StreamRecorder

        routine_log = (
            "[https @ 0x1] Error reading HTTP response: End of file\n"
            "[tls @ 0x2] Unable to read from socket\n"
        )
        self.assertEqual(StreamRecorder._summarize_stderr_errors(routine_log, final_success=True), "")
        self.assertEqual(StreamRecorder._summarize_stderr_errors(routine_log, final_success=False), "EOF")

        real_eof = "[in#0 @ 0x3] Error during demuxing: End of file\n"
        self.assertEqual(StreamRecorder._summarize_stderr_errors(real_eof, final_success=True), "EOF")

        err_404 = "[in#0 @ 0x4] Error opening input: Server returned 404 Not Found\n"
        self.assertEqual(StreamRecorder._summarize_stderr_errors(err_404, final_success=False), "HTTP 404")
        self.assertEqual(StreamRecorder._summarize_stderr_errors(err_404, final_success=True), "")

    def test_worker_switches_back_from_flv_to_hls_on_stall_restart(self):
        from app.core.config import DEFAULT_RECORDER_CONFIG
        from app.recorder.worker import StreamRecorder

        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            hls_url = "https://ex/7072002Y.m3u8"
            flv_url = "https://ex/7072002Y.flv"
            live_info = StreamInfo(uid="7072002", is_live=True, live_url=hls_url, flv_url=flv_url, nickname="胡詠晴")
            cfg = dict(DEFAULT_RECORDER_CONFIG)
            cfg["output_dir"] = "recordings"
            cfg["fallback_output_dir"] = ""
            cfg["fast_retry_delay_seconds"] = 0
            worker = StreamRecorder("7072002", tmp, cfg, _FakeApi({"7072002": live_info}), db, initial_info=live_info)

            seen_urls = []
            def _fake_seg(self_w, url, out_file, active_root):
                seen_urls.append(url)
                if len(seen_urls) == 1:
                    # First attempt on HLS fails to open -> falls back to FLV
                    return False, 5, False, False, True, False
                if len(seen_urls) == 2:
                    # Second attempt on FLV stalls -> should probe HLS and switch back to HLS
                    with open(out_file, "wb") as f:
                        f.write(b"flv-data")
                    return False, 30, True, False, False, False
                # Third attempt succeeds on HLS
                with open(out_file, "wb") as f:
                    f.write(b"hls-data")
                return True, 60, False, False, False, False

            with patch.object(StreamRecorder, "_run_segment", _fake_seg), \
                 patch("app.recorder.worker.probe_stream_url_alive", return_value=(True, "ok")), \
                 patch("app.recorder.worker.probe_av_durations_ffprobe", return_value=(60.0, 60.0, "ffprobe", "")):
                worker.run()

            self.assertEqual(seen_urls, [hls_url, flv_url, hls_url])

    def test_poller_tracks_akb48ttp_sessions_only_and_worker_records_session_id(self):
        from app.core.config import DEFAULT_RECORDER_CONFIG
        from app.recorder.worker import StreamRecorder

        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            db.upsert_member("100", "成員A", "akb48ttp", auto_record=1)
            db.upsert_member("200", "成員B", "other", auto_record=0)

            api = _FakeApi({
                "100": StreamInfo(uid="100", is_live=True, live_url="https://ex/100.m3u8", session_id="100Ylive1", nickname="成員A", title="聊天", hotvalue=8888),
                "200": StreamInfo(uid="200", is_live=True, live_url="https://ex/200.m3u8", session_id="200Ylive1", nickname="成員B", title="其他", hotvalue=9999),
            })
            mgr = RecorderManager(tmp, lambda: {"output_dir": "recordings", "fallback_output_dir": "", "disk_min_free_mb": 256}, api, db)
            poller = LivePoller(db, api, mgr, max_workers=2)

            with patch.object(mgr, "start_recording", return_value=False):
                poller.poll_once("all")

            sessions = db.list_live_sessions(limit=10)
            self.assertEqual([s["session_id"] for s in sessions], ["100Ylive1"])
            self.assertEqual(sessions[0]["title"], "聊天")
            self.assertEqual(sessions[0]["peak_hotvalue"], 8888)

            # Now verify StreamRecorder records session_id & title in recording_history
            cfg = dict(DEFAULT_RECORDER_CONFIG)
            cfg["output_dir"] = "recordings"
            cfg["fallback_output_dir"] = ""
            worker = StreamRecorder("100", tmp, cfg, api, db, initial_info=api.get_live_info("100"))

            def _fake_seg(self_w, url, out_file, active_root):
                with open(out_file, "wb") as f:
                    f.write(b"ts")
                return True, 12, False, False, False, False

            with patch.object(StreamRecorder, "_run_segment", _fake_seg), \
                 patch("app.recorder.worker.probe_av_durations_ffprobe", return_value=(12.0, 12.0, "ffprobe", "")):
                worker.run()

            hist = db.list_history(limit=1)[0]
            self.assertEqual(hist["session_id"], "100Ylive1")
            self.assertEqual(hist["title"], "聊天")

    def test_worker_open_fail_without_valid_file_marks_failure_and_empty_output(self):
        from app.core.config import DEFAULT_RECORDER_CONFIG
        from app.recorder.worker import StreamRecorder

        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            live_info = StreamInfo(
                uid="6709696",
                is_live=True,
                live_url="https://ex/6709696Y/playlist.m3u8",
                flv_url="https://ex/6709696Y.flv",
                session_id="6709696Ytest",
                nickname="蔡喬茵",
            )
            cfg = dict(DEFAULT_RECORDER_CONFIG)
            cfg["output_dir"] = "recordings"
            cfg["fallback_output_dir"] = ""
            cfg["fast_retry_delay_seconds"] = 0

            finished = []
            worker = StreamRecorder(
                "6709696",
                tmp,
                cfg,
                _FakeApi({"6709696": live_info}),
                db,
                initial_info=live_info,
                on_finished=lambda u, res: finished.append((u, res)),
            )

            log_dir = os.path.join(tmp, "log")
            os.makedirs(log_dir, exist_ok=True)
            stderr_path = os.path.join(log_dir, "ffmpeg-stderr-6709696-test.log")

            def _fake_seg(self_w, url, out_file, active_root):
                os.makedirs(os.path.dirname(out_file), exist_ok=True)
                with open(out_file, "wb"):
                    pass
                with open(stderr_path, "w", encoding="utf-8") as f:
                    f.write("[in#0] Error opening input: Server returned 404 Not Found\n")
                self_w.last_stderr_path = stderr_path
                return False, 4, False, False, True, False

            with patch.object(StreamRecorder, "_run_segment", _fake_seg), \
                 patch("app.recorder.worker.probe_stream_url_alive", return_value=(False, "404")):
                worker.run()

            hist = db.list_history(limit=1)[0]
            self.assertEqual(hist["success"], 0)
            self.assertEqual(hist["failure_category"], "open_failed")
            self.assertEqual(hist["output_file"], "")
            self.assertEqual(hist["restart_count"], 1)
            self.assertIn("HTTP 404", hist["error_summary"])

            self.assertEqual(len(finished), 1)
            res = finished[0][1]
            self.assertFalse(res["success"])
            self.assertEqual(res["output_file"], "")
            self.assertIn("HTTP 404", res["error_summary"])
            self.assertEqual(res["session_id"], "6709696Ytest")

    def test_worker_does_not_increment_restart_count_when_live_ended(self):
        from app.core.config import DEFAULT_RECORDER_CONFIG
        from app.recorder.worker import StreamRecorder

        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            live_info = StreamInfo(uid="6709696", is_live=True, live_url="https://ex/6709696Y.m3u8", nickname="蔡喬茵")
            offline_info = StreamInfo(uid="6709696", is_live=False)
            cfg = dict(DEFAULT_RECORDER_CONFIG)
            cfg["output_dir"] = "recordings"
            cfg["fallback_output_dir"] = ""
            worker = StreamRecorder("6709696", tmp, cfg, _FakeApi({"6709696": offline_info}), db, initial_info=live_info)

            def _fake_seg(self_w, url, out_file, active_root):
                os.makedirs(os.path.dirname(out_file), exist_ok=True)
                with open(out_file, "wb") as f:
                    f.write(b"valid-ts")
                return False, 60, True, False, False, False

            with patch.object(StreamRecorder, "_run_segment", _fake_seg), \
                 patch("app.recorder.worker.probe_av_durations_ffprobe", return_value=(60.2, 60.0, "ffprobe", "")):
                worker.run()

            hist = db.list_history(limit=1)[0]
            self.assertEqual(hist["success"], 1)
            self.assertEqual(hist["reason"], "重啟時直播已結束")
            self.assertEqual(hist["restart_count"], 0)


class HistoryUiSmokeTests(unittest.TestCase):
    def test_c2_history_tab_and_detail_panel(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from datetime import datetime, timedelta
        try:
            from PySide6.QtWidgets import QApplication
            from app.ui.main_window import MainWindow
        except ImportError:
            self.skipTest("PySide6 not installed")

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)

        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
            db = RecorderDatabase(os.path.join(tmp, "data", "recorder.db"))
            db.upsert_member("100", "成員甲", "akb48ttp", auto_record=1)
            db.upsert_member("200", "成員乙", "akb48ttp", auto_record=1)

            now_dt = datetime.now()
            t1_start = now_dt - timedelta(hours=1)
            t1_mid = now_dt - timedelta(minutes=30)
            t1_end = now_dt - timedelta(minutes=10)
            db.upsert_live_session("100Ys1", "100", "成員甲", "有曲線的場次", "", 1, 1200, seen_at=t1_start, min_metric_interval_seconds=0)
            db.upsert_live_session("100Ys1", "100", "成員甲", "有曲線的場次", "", 1, 2500, seen_at=t1_mid, min_metric_interval_seconds=0)
            db.close_member_active_sessions("100", ended_at=t1_end.isoformat(timespec="seconds"))

            t2_start = now_dt - timedelta(hours=2)
            t2_end = now_dt - timedelta(minutes=70)
            db.upsert_live_session("200Ys2", "200", "成員乙", "無曲線的場次", "", 1, 0, seen_at=t2_start, min_metric_interval_seconds=0)
            db.close_member_active_sessions("200", ended_at=t2_end.isoformat(timespec="seconds"))
            conn = db._connect()
            try:
                conn.execute("DELETE FROM live_session_metrics WHERE session_id = ?", ("200Ys2",))
                conn.commit()
            finally:
                conn.close()

            db.append_history(
                uid="100",
                nickname="成員甲",
                output_file=os.path.join(tmp, "recordings", "a.ts"),
                elapsed_seconds=3000,
                success=1,
                reason="normal_end",
                ended_at=t1_end.isoformat(timespec="seconds"),
                session_id="100Ys1",
                title="有曲線的場次",
            )
            db.append_history(
                uid="200",
                nickname="成員乙",
                output_file="",
                elapsed_seconds=3200,
                success=0,
                reason="stream_error",
                failure_category="stream_error",
                error_summary="stream error",
                ended_at=t2_end.isoformat(timespec="seconds"),
                session_id="200Ys2",
                title="無曲線的場次",
            )

            w = MainWindow(tmp)
            try:
                w.refresh_history_table()
                self.assertEqual(w._hist_sub_mode, "rec")
                self.assertEqual(len(w._card_widgets), 2)

                # Click card with metrics and card without metrics
                w._on_record_card_clicked("rec:1")
                self.assertEqual(w.detail_panel.lbl_peak.text(), "2,500")
                w._on_record_card_clicked("rec:2")
                self.assertEqual(w.detail_panel.lbl_peak.text(), "-")

                # Filter by status = 異常／多次切段
                w.cmb_hist_status.setCurrentIndex(2)
                self.assertEqual(len(w._card_widgets), 1)
                w.cmb_hist_status.setCurrentIndex(0)

                # Filter by search keyword
                w.inp_hist_search.setText("成員甲")
                self.assertEqual(len(w._card_widgets), 1)
                w.inp_hist_search.setText("")

                # Switch to 開播紀錄 subtab
                w._switch_history_subtab(1)
                self.assertEqual(w._hist_sub_mode, "sess")
                self.assertEqual(len(w._card_widgets), 2)

                # Filter by member in sess mode
                idx_m2 = w.cmb_hist_member.findData("成員乙")
                self.assertGreater(idx_m2, 0)
                w.cmb_hist_member.setCurrentIndex(idx_m2)
                self.assertEqual(len(w._card_widgets), 1)
            finally:
                w.quit_application()


class TrialAuditTests(unittest.TestCase):
    def test_audit_finished_recording_healthy_vs_anomaly(self):
        from datetime import datetime
        from app.tools.trial_audit import audit_finished_recording

        with tempfile.TemporaryDirectory() as tmp:
            rec_dir = os.path.join(tmp, "recordings")
            log_dir = os.path.join(tmp, "log")
            os.makedirs(rec_dir, exist_ok=True)
            os.makedirs(log_dir, exist_ok=True)

            ok_file = os.path.join(rec_dir, "ok.ts")
            with open(ok_file, "wb") as f:
                f.write(b"video")

            fixed_now = datetime(2026, 12, 16, 17, 5, 0)

            # Healthy recording -> no report created
            res_ok = {
                "success": True,
                "reason": "normal_end",
                "nickname": "成員甲",
                "session_id": "100Ys1",
                "elapsed_seconds": 120,
                "restart_count": 0,
                "av_gap_seconds": 0.1,
                "error_summary": "",
                "output_file": ok_file,
            }
            self.assertIsNone(audit_finished_recording(tmp, "100", res_ok, now=fixed_now))
            self.assertFalse(os.path.exists(os.path.join(tmp, "docs", "trial_reports", "2026-12-16.md")))

            # Anomaly recording -> report appended with stderr tail
            stderr_path = os.path.join(log_dir, "ffmpeg-stderr-100-1700000000.log")
            with open(stderr_path, "w", encoding="utf-8") as f:
                f.write("line1\nServer returned 404 Not Found\n")

            res_bad = {
                "success": False,
                "reason": "stream_error",
                "nickname": "成員甲",
                "session_id": "100Ys1",
                "elapsed_seconds": 45,
                "restart_count": 3,
                "av_gap_seconds": 1.5,
                "error_summary": "404 Not Found",
                "output_file": ok_file,
            }
            report = audit_finished_recording(tmp, "100", res_bad, now=fixed_now)
            self.assertIsNotNone(report)
            self.assertTrue(os.path.isfile(report))
            with open(report, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("成員甲 (100)", content)
            self.assertIn("restart_count=3", content)
            self.assertIn("av_gap_seconds=1.500s", content)
            self.assertIn("Server returned 404 Not Found", content)


if __name__ == "__main__":
    unittest.main()
