import unittest

from status_copy import (
    advice_with_category,
    drive_label,
    failure_advice,
    is_fallback_drive,
    member_is_focus,
    onair_label,
    output_drive,
    recording_state_label,
    recent_fail_uids,
    result_label,
)


class StatusCopyTests(unittest.TestCase):
    def test_onair_and_result(self):
        self.assertEqual(onair_label(is_live=True), "直播 Y")
        self.assertEqual(onair_label(is_audio=True), "聲播 A")
        self.assertEqual(onair_label(), "離線")
        self.assertEqual(result_label(True), "成功")
        self.assertEqual(result_label(False), "失敗")
        self.assertEqual(recording_state_label(True), "錄影中")
        self.assertEqual(recording_state_label(False, True), "已觸發")

    def test_drive_and_fallback(self):
        self.assertTrue(output_drive(r"E:\LangLiveRecorder_Alpha5\a.ts").upper().startswith("E:"))
        self.assertTrue(is_fallback_drive(r"G:\LangLiveRecorder_Alpha5\x.ts"))
        self.assertFalse(is_fallback_drive(r"E:\LangLiveRecorder_Alpha5\x.ts"))
        self.assertIn("備援碟", drive_label(r"G:\LangLiveRecorder_Alpha5\x.ts"))

    def test_failure_advice(self):
        tip = failure_advice("disk_full")
        self.assertIn("G:", tip)
        tip2 = failure_advice("disk_switch")
        self.assertIn("換碟", tip2)
        tip3 = failure_advice("network_stall")
        self.assertTrue(len(tip3) > 10)
        self.assertEqual(advice_with_category("none", success=True), "正常結束。")
        self.assertIn("disk_full", advice_with_category("disk_full", success=False))

    def test_focus_helpers(self):
        self.assertEqual(recent_fail_uids([{"uid": "1", "success": False}]), {"1"})
        # live_ended must not count as duty failure
        self.assertEqual(
            recent_fail_uids(
                [
                    {"uid": "1", "success": False, "failure_category": "live_ended"},
                    {"uid": "2", "success": False, "failure_category": "network_stall"},
                ]
            ),
            {"2"},
        )
        self.assertEqual(
            advice_with_category("live_ended", success=False),
            "直播已結束，無需處理。",
        )
        self.assertTrue(member_is_focus({"uid": "1", "is_live": True}, {}, set(), set()))


if __name__ == "__main__":
    unittest.main()
