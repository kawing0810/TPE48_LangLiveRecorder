import os
import tempfile
import unittest

from packet_sanitizer import (
    build_clean_output_path,
    build_sanitize_cmd,
    parse_ffmpeg_error_lines,
)


class PacketSanitizerTests(unittest.TestCase):
    def test_build_clean_output_path_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            orig = os.path.join(tmp, "3650589Y_261205_00_31_22.ts")
            with open(orig, "wb") as f:
                f.write(b"raw")
            out1 = build_clean_output_path(orig)
            self.assertEqual(out1, os.path.join(tmp, "3650589Y_261205_00_31_22_clean.ts"))
            with open(out1, "wb") as f:
                f.write(b"clean1")
            out2 = build_clean_output_path(orig)
            self.assertEqual(out2, os.path.join(tmp, "3650589Y_261205_00_31_22_clean_1.ts"))

    def test_build_sanitize_cmd_flags(self):
        cmd = build_sanitize_cmd("ffmpeg.exe", "in.ts", "out.ts", trim_leading_seconds=1.25)
        self.assertIn("+discardcorrupt+genpts+igndts", cmd)
        self.assertIn("-ss", cmd)
        self.assertIn("1.250", cmd)
        self.assertIn("-c", cmd)
        self.assertIn("copy", cmd)

    def test_parse_ffmpeg_error_lines(self):
        stderr = "\n".join([
            "[mpegts @ 0x1] Packet corrupt (stream = 0, dts = 1234).",
            "[mpegts @ 0x1] Non-monotonous DTS in output stream 0:1",
            "[h264 @ 0x2] error while decoding MB 10 20",
            "[null @ 0x3] Application provided invalid, non monotonically increasing dts to muxer in stream 0: 1463 >= 1463",
        ])
        parsed = parse_ffmpeg_error_lines(stderr)
        self.assertEqual(parsed["total_errors"], 3)
        self.assertEqual(parsed["corrupt_packet_count"], 2)
        self.assertEqual(parsed["pts_error_count"], 1)
        self.assertEqual(parsed["muxer_dts_warnings"], 1)


if __name__ == "__main__":
    unittest.main()
