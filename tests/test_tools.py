import json
import os
import tempfile
import unittest

from app.tools.ffmpeg_updater import backup_current_ffmpeg, rollback_ffmpeg, update_ffmpeg
from app.tools.packet_sanitizer import build_clean_output_path, parse_ffmpeg_error_lines


class ToolsTests(unittest.TestCase):
    def test_updater_idle_guard_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = update_ffmpeg(tmp, is_idle_fn=lambda: False)
            self.assertEqual(res["status"], "deferred")
            self.assertFalse(res["ok"])

            ff = os.path.join(tmp, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
            with open(ff, "wb") as f:
                f.write(b"v1")
            backup_current_ffmpeg(tmp)
            with open(ff, "wb") as f:
                f.write(b"v2")
            rb = rollback_ffmpeg(tmp, is_idle_fn=lambda: True)
            self.assertTrue(rb["ok"])
            with open(ff, "rb") as f:
                self.assertEqual(f.read(), b"v1")

    def test_sanitizer_helpers(self):
        stderr = "\n".join([
            "[h264 @ 0x1] error while decoding MB 10 20",
            "[null @ 0x2] Application provided invalid, non monotonically increasing dts to muxer in stream 0: 1 >= 1",
        ])
        parsed = parse_ffmpeg_error_lines(stderr)
        self.assertEqual(parsed["total_errors"], 1)
        self.assertEqual(parsed["muxer_dts_warnings"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "test.ts")
            with open(p, "wb") as f:
                f.write(b"x")
            self.assertEqual(build_clean_output_path(p), os.path.join(tmp, "test_clean.ts"))


if __name__ == "__main__":
    unittest.main()
