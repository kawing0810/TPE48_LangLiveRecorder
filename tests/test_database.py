import json
import os
import tempfile
import unittest

from app.core.config import normalize_recorder_config
from app.core.database import RecorderDatabase
from app.core.status_copy import output_drive


class DatabaseAndCoreTests(unittest.TestCase):
    def test_db_crud_and_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "data", "recorder.db"))
            m_json = os.path.join(tmp, "members.json")
            h_json = os.path.join(tmp, "recording_history.json")
            with open(m_json, "w", encoding="utf-8") as f:
                json.dump({"akb48ttp_members": {"6708969": "陳巧儀"}, "other_members": {"111": "測試"}}, f)
            with open(h_json, "w", encoding="utf-8") as f:
                json.dump([
                    {"uid": "6708969", "nickname": "陳巧儀", "mode": "live", "output_file": "a.ts", "elapsed_seconds": 100, "success": True, "reason": "正常", "failure_category": "none", "restart_count": 0, "ended_at": "2026-12-13T10:00:00"},
                    {"uid": "111", "nickname": "聲播", "mode": "audio", "output_file": "b.wav", "elapsed_seconds": 50, "success": True, "reason": "正常", "failure_category": "none", "restart_count": 0, "ended_at": "2026-12-13T10:00:00"},
                ], f)

            res = db.migrate_from_alpha6_json(m_json, h_json)
            self.assertEqual(res["members"], 2)
            self.assertEqual(res["history"], 1)  # audio skipped

            akb = db.list_members("akb48ttp")
            self.assertEqual(len(akb), 1)
            self.assertEqual(akb[0]["auto_record"], 1)
            other = db.list_members("other")
            self.assertEqual(other[0]["auto_record"], 0)

            db.set_member_auto_record("111", True)
            self.assertEqual(db.list_members("other")[0]["auto_record"], 1)

            db.append_history("6708969", "陳巧儀", "out.ts", 120, True, "正常", av_gap_seconds=0.312, error_summary="EOF")
            latest = db.list_history(limit=1)[0]
            self.assertEqual(latest["av_gap_seconds"], 0.312)
            self.assertEqual(latest["error_summary"], "EOF")

            stats = db.get_analytics(days=0)
            self.assertEqual(stats["summary"]["total_sessions"], 2)
            self.assertEqual(len(stats["hour_counts"]), 24)
            self.assertEqual(stats["members"][0]["uid"], "6708969")

            # Deduplicated JSON import
            self.assertEqual(db.import_history_json(h_json), 0)

    def test_config_and_output_drive(self):
        cfg = normalize_recorder_config({"max_av_duration_gap_seconds": 0.1})
        self.assertEqual(cfg["max_av_duration_gap_seconds"], 0.5)
        self.assertEqual(cfg["output_dir"], "recordings")
        self.assertTrue(output_drive(r"E:\LangLiveRecorder_Alpha7\a.ts").upper().startswith("E:"))

    def test_live_sessions_and_metrics_throttling(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = RecorderDatabase(os.path.join(tmp, "recorder.db"))
            db.upsert_live_session("5466567Yabc", "5466567", "黃昱燕", title="晚安", hotvalue=1000, seen_at="2026-12-16T12:00:00")
            db.upsert_live_session("5466567Yabc", "5466567", "黃昱燕", title="晚安", hotvalue=5000, seen_at="2026-12-16T12:00:10")
            db.upsert_live_session("5466567Yabc", "5466567", "黃昱燕", title="晚安", hotvalue=3000, seen_at="2026-12-16T12:01:05")
            db.close_member_active_sessions("5466567")
            db.append_history("5466567", "黃昱燕", "x.ts", 65, True, "正常", session_id="5466567Yabc", title="晚安")

            detail = db.get_live_session_detail("5466567Yabc")
            self.assertIsNotNone(detail)
            self.assertEqual(detail["is_active"], 0)
            self.assertEqual(detail["ended_at"], "2026-12-16T12:01:05")
            self.assertEqual(detail["peak_hotvalue"], 5000)
            self.assertEqual(len(detail["metrics"]), 2)
            self.assertEqual(len(detail["recordings"]), 1)
            self.assertEqual(detail["recordings"][0]["title"], "晚安")


if __name__ == "__main__":
    unittest.main()
