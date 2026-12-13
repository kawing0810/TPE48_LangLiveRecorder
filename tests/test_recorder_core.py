import unittest

from recorder_core import (
    build_ffmpeg_record_cmd,
    check_av_duration_gap,
    check_av_duration_gap_values,
    classify_failure_reason,
    get_retry_delay_seconds,
    is_flv_url,
    is_hls_url,
    is_source_open_failure,
    looks_like_source_open_error,
    normalize_audio_record_engine,
    is_success_record,
    normalize_recorder_config,
    is_audio_only_partial_probe,
    next_audio_only_probe_streak,
    normalize_output_mode,
    parse_timestamp_seconds,
    probe_av_durations_ffprobe,
    should_rotate_segment,
)


class RecorderCoreTests(unittest.TestCase):
    def test_classify_failure_reason(self):
        self.assertEqual(classify_failure_reason("直播已結束"), "live_ended")
        self.assertEqual(classify_failure_reason("HTTP 404"), "source_404")
        self.assertEqual(classify_failure_reason("有聲無畫"), "video_missing")
        self.assertEqual(classify_failure_reason("開頭無音訊（疑似開場異常）"), "audio_start_missing")
        self.assertEqual(classify_failure_reason("聲畫時長差異過大（120.0s）"), "av_duration_mismatch")
        self.assertEqual(classify_failure_reason("來源開啟失敗（連線/DNS）"), "source_open_failed")
        self.assertEqual(classify_failure_reason("磁碟空間不足，嘗試換碟續錄"), "disk_full")
        self.assertEqual(classify_failure_reason("No space left on device"), "disk_full")
        self.assertEqual(classify_failure_reason("whatever", stalled=True), "network_stall")

    def test_live_ended_is_success(self):
        self.assertTrue(is_success_record({"success": True}))
        self.assertTrue(
            is_success_record({"success": False, "failure_category": "live_ended"})
        )
        self.assertTrue(
            is_success_record({"success": False, "failure_category": "live_ended", "reason": "重啟時直播已結束"})
        )
        self.assertFalse(
            is_success_record({"success": False, "failure_category": "network_stall"})
        )

    def test_disk_helpers(self):
        from recorder_core import (
            disk_free_bytes,
            disk_has_min_free,
            looks_like_disk_full_error,
            normalize_recorder_config,
            pick_output_root,
        )

        free = disk_free_bytes(".")
        self.assertTrue(free is None or free >= 0)
        self.assertTrue(disk_has_min_free(".", 1))
        self.assertTrue(looks_like_disk_full_error("ENOSPC: no space left on device"))
        cfg = normalize_recorder_config(
            {
                "fallback_output_dir": r"G:\LangLiveRecorder_Alpha5",
                "disk_min_free_mb": 1024,
                "output_dir": "",
            }
        )
        self.assertEqual(cfg["fallback_output_dir"], r"G:\LangLiveRecorder_Alpha5")
        self.assertEqual(cfg["disk_min_free_mb"], 1024)
        root, kind = pick_output_root(".", "", 1)
        self.assertEqual(kind, "primary")
        self.assertEqual(root, ".")

    def test_is_source_open_failure(self):
        self.assertTrue(is_source_open_failure(-138, 2, 0))
        self.assertTrue(is_source_open_failure(1, 10, 1024))
        self.assertFalse(is_source_open_failure(0, 2, 0))
        self.assertFalse(is_source_open_failure(-138, 120, 0))
        self.assertFalse(is_source_open_failure(1, 10, 200 * 1024))

    def test_looks_like_source_open_error(self):
        self.assertTrue(
            looks_like_source_open_error(
                "[https @ 000] Error reading HTTP response: End of file\n"
                "Error opening input file https://audio-tx-int.lv-play.com/live/6166156A.m3u8.\n"
                "Error opening input files: End of file"
            )
        )
        self.assertTrue(looks_like_source_open_error("Server returned 404 Not Found"))
        self.assertFalse(looks_like_source_open_error(""))
        self.assertFalse(looks_like_source_open_error("frame= 120 fps=25"))

    def test_normalize_audio_record_engine(self):
        self.assertEqual(normalize_audio_record_engine("bypass"), "bypass")
        self.assertEqual(normalize_audio_record_engine("loopback"), "bypass")
        self.assertEqual(normalize_audio_record_engine("hls"), "hls")
        self.assertEqual(normalize_audio_record_engine(""), "bypass")

    def test_retry_delay(self):
        self.assertEqual(get_retry_delay_seconds(1, 3, 2, 5, 60), 2)
        self.assertEqual(get_retry_delay_seconds(3, 3, 2, 5, 60), 2)
        self.assertEqual(get_retry_delay_seconds(4, 3, 2, 5, 60), 5)
        self.assertEqual(get_retry_delay_seconds(5, 3, 2, 5, 60), 10)
        self.assertEqual(get_retry_delay_seconds(20, 3, 2, 5, 60), 60)

    def test_normalize_config_and_rotate(self):
        cfg = normalize_recorder_config({
            "stall_seconds": 1,
            "max_stall_restarts": -1,
            "backoff_base_seconds": 20,
            "backoff_max_seconds": 10,
        })
        self.assertEqual(cfg["stall_seconds"], 1)
        self.assertEqual(cfg["max_stall_restarts"], 0)
        self.assertEqual(cfg["backoff_base_seconds"], 20)
        self.assertEqual(cfg["backoff_max_seconds"], 20)
        self.assertFalse(should_rotate_segment(50, 120))
        self.assertTrue(should_rotate_segment(120, 120))

    def test_output_mode_and_ffmpeg_cmd(self):
        self.assertEqual(normalize_output_mode("remux"), "remux")
        self.assertEqual(normalize_output_mode("copy"), "copy")
        self.assertEqual(normalize_output_mode("invalid"), "remux")
        cfg = normalize_recorder_config({"output_mode": "copy"})
        self.assertEqual(cfg["output_mode"], "copy")

        remux_cmd = build_ffmpeg_record_cmd("ffmpeg", "http://example/live.m3u8", "out.ts", "remux")
        self.assertIn("-loglevel", remux_cmd)
        self.assertIn("error", remux_cmd)
        self.assertNotIn("-reconnect", remux_cmd)
        self.assertIn("+genpts+discardcorrupt", remux_cmd)
        self.assertIn("-m3u8_hold_counters", remux_cmd)
        self.assertEqual(remux_cmd[remux_cmd.index("-m3u8_hold_counters") + 1], "8")
        self.assertIn("-rw_timeout", remux_cmd)
        self.assertEqual(remux_cmd[remux_cmd.index("-rw_timeout") + 1], "10000000")
        self.assertNotIn("-report", remux_cmd)
        proxied = build_ffmpeg_record_cmd(
            "ffmpeg", "http://example/live.m3u8", "out.ts", "remux", http_proxy="http://127.0.0.1:9"
        )
        self.assertIn("-http_proxy", proxied)
        self.assertLess(proxied.index("-http_proxy"), proxied.index("-i"))

        reconnect_cmd = build_ffmpeg_record_cmd(
            "ffmpeg", "http://example/live.m3u8", "out.ts", "remux", ffmpeg_reconnect=True
        )
        self.assertIn("-reconnect", reconnect_cmd)
        self.assertIn("-map", remux_cmd)
        self.assertIn("0:v:0?", remux_cmd)
        self.assertIn("0:a:0?", remux_cmd)
        i_idx = remux_cmd.index("-i")
        mux_idx = remux_cmd.index("-max_muxing_queue_size")
        self.assertLess(i_idx, mux_idx)

        flv_cmd = build_ffmpeg_record_cmd("ffmpeg", "http://example/live.flv", "out.ts", "remux")
        self.assertNotIn("-m3u8_hold_counters", flv_cmd)
        self.assertTrue(is_hls_url("http://x/playlist.m3u8"))
        self.assertTrue(is_flv_url("http://x/live.flv"))

        copy_cmd = build_ffmpeg_record_cmd("ffmpeg", "http://example/live.m3u8", "out.ts", "copy")
        self.assertNotIn("+genpts+discardcorrupt", copy_cmd)
        self.assertNotIn("0:v:0?", copy_cmd)

    def test_source_ladder(self):
        from recorder_core import build_source_ladder, hls_hd_variant_url, next_source_on_open_fail
        hls = "https://cdn.example/live/1Y/playlist.m3u8"
        hd = hls_hd_variant_url(hls)
        flv = "https://cdn.example/live/1Y.flv"
        self.assertEqual(hd, "https://cdn.example/live/1Y_s3/playlist.m3u8")
        ladder = build_source_ladder(hls, flv, hd)
        self.assertEqual([kind for kind, _url in ladder], ["hls_hd", "hls", "flv"])
        kind, url = next_source_on_open_fail(hd, ladder)
        self.assertEqual(kind, "hls")
        kind, url = next_source_on_open_fail(hls, ladder)
        self.assertEqual((kind, url), ("flv", flv))
        kind, url = next_source_on_open_fail(flv, ladder)
        self.assertEqual((kind, url), (None, None))

    def test_check_av_duration_gap(self):
        streams = [
            {"codec_type": "video", "duration": "100.0"},
            {"codec_type": "audio", "duration": "200.0"},
        ]
        ok, gap, video_duration, audio_duration = check_av_duration_gap(streams, 30)
        self.assertFalse(ok)
        self.assertAlmostEqual(gap, 100.0)
        self.assertAlmostEqual(video_duration, 100.0)
        self.assertAlmostEqual(audio_duration, 200.0)

        ok, gap, _, _ = check_av_duration_gap(
            [{"codec_type": "video", "duration": "100.0"}, {"codec_type": "audio", "duration": "110.0"}],
            30,
        )
        self.assertTrue(ok)
        self.assertAlmostEqual(gap, 10.0)

    def test_parse_timestamp_seconds(self):
        self.assertAlmostEqual(parse_timestamp_seconds("01:12:45.91"), 4365.91, places=1)
        self.assertAlmostEqual(parse_timestamp_seconds("12:45.5"), 765.5)

    def test_check_av_duration_gap_values(self):
        ok, gap, _, _ = check_av_duration_gap_values(100.0, 200.0, 30)
        self.assertFalse(ok)
        self.assertAlmostEqual(gap, 100.0)
        ok, gap, _, _ = check_av_duration_gap_values(None, 200.0, 30)
        self.assertTrue(ok)
        self.assertIsNone(gap)

    def test_audio_only_probe_streak(self):
        self.assertTrue(is_audio_only_partial_probe(None, 10.0))
        self.assertFalse(is_audio_only_partial_probe(10.0, 10.0))
        self.assertFalse(is_audio_only_partial_probe(None, 10.0, "ffprobe failed"))

        streak = 0
        streak = next_audio_only_probe_streak(streak, None, 10.0)
        self.assertEqual(streak, 1)
        streak = next_audio_only_probe_streak(streak, None, 12.0)
        self.assertEqual(streak, 2)
        self.assertGreaterEqual(
            next_audio_only_probe_streak(0, None, 10.0),
            1,
        )
        streak = next_audio_only_probe_streak(streak, 10.0, 12.0)
        self.assertEqual(streak, 0)
        streak = next_audio_only_probe_streak(1, None, None)
        self.assertEqual(streak, 0)

    def test_probe_av_durations_ffprobe_missing(self):
        video_duration, audio_duration, method, error = probe_av_durations_ffprobe(
            "E:/missing_dir_only",
            "missing.ts",
            ffprobe_bin=None,
        )
        self.assertIsNone(video_duration)
        self.assertEqual(method, "none")
        self.assertEqual(error, "ffprobe_missing")

    def test_dns_qname_and_public_resolve(self):
        import os
        import sys

        archived = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "tools",
            "_archived",
        )
        if archived not in sys.path:
            sys.path.insert(0, archived)
        from dns_fallback_proxy import encode_dns_qname, resolve_ipv4_public

        qname = encode_dns_qname("a.100ycdn.com")
        self.assertTrue(qname.startswith(b"\x01a\x07100ycdn\x03com\x00"))
        ip_addr = resolve_ipv4_public("dns.google")
        self.assertTrue(ip_addr)

    def test_atomic_write_json_and_cleanup_logs(self):
        import json
        import os
        import tempfile
        import time
        from recorder_core import atomic_write_json, cleanup_old_logs

        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "sub", "state.json")
            atomic_write_json(target, {"ok": True, "count": 3})
            with open(target, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            self.assertEqual(loaded, {"ok": True, "count": 3})

            log_dir = os.path.join(tmp, "log")
            os.makedirs(log_dir, exist_ok=True)
            for idx in range(5):
                p = os.path.join(log_dir, f"ffmpeg-stderr-{idx}.log")
                with open(p, "w", encoding="utf-8") as lf:
                    lf.write("log")
                if idx == 0:
                    old_ts = time.time() - 20 * 86400
                    os.utime(p, (old_ts, old_ts))
            removed = cleanup_old_logs(log_dir, max_files=2, max_age_days=14)
            self.assertEqual(removed, 3)
            self.assertEqual(len(os.listdir(log_dir)), 2)

    def test_cleanup_empty_file_and_probe_stream_url(self):
        import os
        import tempfile
        from unittest.mock import patch
        from recorder_core import cleanup_empty_file, probe_stream_url_alive

        with tempfile.TemporaryDirectory() as tmp:
            empty_p = os.path.join(tmp, "empty.ts")
            nonempty_p = os.path.join(tmp, "data.ts")
            with open(empty_p, "wb") as f:
                pass
            with open(nonempty_p, "wb") as f:
                f.write(b"1234")
            self.assertTrue(cleanup_empty_file(empty_p))
            self.assertFalse(os.path.exists(empty_p))
            self.assertFalse(cleanup_empty_file(nonempty_p))
            self.assertTrue(os.path.exists(nonempty_p))

        class _Resp:
            status = 200
            def __init__(self, body):
                self._body = body
            def read(self, _n=-1):
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        with patch("urllib.request.urlopen", return_value=_Resp(b"#EXTM3U\n#EXTINF:2.0,\nseg.ts\n")):
            ok, msg = probe_stream_url_alive("https://example.com/live.m3u8")
            self.assertTrue(ok)
            self.assertEqual(msg, "ok")

        with patch("urllib.request.urlopen", return_value=_Resp(b"#EXTM3U\n#EXT-X-ENDLIST\n")):
            ok, msg = probe_stream_url_alive("https://example.com/live.m3u8")
            self.assertFalse(ok)
            self.assertEqual(msg, "hls_endlist")

        ok, msg = probe_stream_url_alive("not-a-url")
        self.assertFalse(ok)
        self.assertEqual(msg, "invalid_url")

    def test_p2_av_gap_float_and_video_only_streak(self):
        from recorder_core import next_video_only_probe_streak, normalize_recorder_config

        cfg = normalize_recorder_config({
            "max_av_duration_gap_seconds": 0.1,
            "av_gap_consecutive_count": 0,
            "video_only_probe_fail_count": 3,
        })
        self.assertEqual(cfg["max_av_duration_gap_seconds"], 0.5)
        self.assertEqual(cfg["av_gap_consecutive_count"], 1)
        self.assertEqual(cfg["video_only_probe_fail_count"], 3)

        cfg_ok = normalize_recorder_config({"max_av_duration_gap_seconds": 1.0})
        self.assertEqual(cfg_ok["max_av_duration_gap_seconds"], 1.0)
        self.assertEqual(cfg_ok["av_gap_consecutive_count"], 2)

        s = next_video_only_probe_streak(0, 100.0, None, "")
        self.assertEqual(s, 1)
        s = next_video_only_probe_streak(s, 103.0, None, "")
        self.assertEqual(s, 2)
        s = next_video_only_probe_streak(s, 106.0, 105.7, "")
        self.assertEqual(s, 0)


if __name__ == "__main__":
    unittest.main()
