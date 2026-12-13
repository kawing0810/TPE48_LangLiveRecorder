import json
import os
import tempfile
import unittest

from ffmpeg_updater import (
    backup_current_ffmpeg,
    has_active_recordings,
    parse_ffmpeg_version_output,
    rollback_ffmpeg,
    update_ffmpeg,
)


class FFmpegUpdaterTests(unittest.TestCase):
    def test_parse_ffmpeg_version_output(self):
        sample = "ffmpeg version 2026-06-15-git-44d082edc8-full_build-www.gyan.dev Copyright (c) 2000-2026"
        parsed = parse_ffmpeg_version_output(sample)
        self.assertEqual(parsed["version"], "2026-06-15-git-44d082edc8-full_build-www.gyan.dev")
        self.assertEqual(parsed["build_date"], "2026-06-15")

    def test_idle_guard_blocks_when_recording_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = os.path.join(tmp, "data")
            os.makedirs(data_dir, exist_ok=True)
            with open(os.path.join(data_dir, "active_recordings.json"), "w", encoding="utf-8") as f:
                json.dump({"12345": {"uid": "12345"}}, f)

            active, count = has_active_recordings(tmp)
            self.assertTrue(active)
            self.assertEqual(count, 1)

            res = update_ffmpeg(tmp)
            self.assertEqual(res["status"], "deferred")
            self.assertFalse(res["ok"])

    def test_backup_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            ff = os.path.join(tmp, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
            fp = os.path.join(tmp, "ffprobe.exe" if os.name == "nt" else "ffprobe")
            with open(ff, "wb") as f:
                f.write(b"old-ffmpeg")
            with open(fp, "wb") as f:
                f.write(b"old-ffprobe")

            backup_current_ffmpeg(tmp)
            with open(ff, "wb") as f:
                f.write(b"new-ffmpeg")

            res = rollback_ffmpeg(tmp)
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "rolled_back")
            with open(ff, "rb") as f:
                self.assertEqual(f.read(), b"old-ffmpeg")


if __name__ == "__main__":
    unittest.main()
