import json
import os
import tempfile
import unittest

from recorder_core import stop_recording_by_uid
from ttp_langLiveRecorder import ttpLangLiveRecorder


class Alpha4LockStyleTests(unittest.TestCase):
    def test_get_lock_file_name(self):
        api = ttpLangLiveRecorder()
        path = api.getLockFile("123", "P123sess")
        self.assertTrue(path.endswith("123_P123sess.lock"))

    def test_stop_clears_lock_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = os.path.join(tmp, "99_sess.lock")
            with open(lock, "w", encoding="utf-8") as f:
                f.write("x")
            os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
            active = os.path.join(tmp, "data", "active_recordings.json")
            with open(active, "w", encoding="utf-8") as f:
                f.write('{"99": {"uid": "99"}}')
            stop_recording_by_uid("99", tmp)
            self.assertFalse(os.path.exists(lock))
            with open(active, encoding="utf-8") as f:
                data = json.load(f)
            self.assertNotIn("99", data)


if __name__ == "__main__":
    unittest.main()
