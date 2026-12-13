import unittest

from status_copy import failure_advice, member_is_focus, recent_fail_uids
from dashboard import build_view_query


class StatusCopyFocusTests(unittest.TestCase):
    def test_recent_fail_uids(self):
        hist = [
            {"uid": "1", "success": False},
            {"uid": "2", "success": True},
            {"uid": "3", "success": False},
        ]
        self.assertEqual(recent_fail_uids(hist), {"1", "3"})

    def test_member_is_focus(self):
        active = {"10_A": {"uid": "10"}}
        active_uids = {"9"}
        fail = {"8"}
        self.assertTrue(member_is_focus({"uid": "1", "is_live": True}, active, active_uids, fail))
        self.assertTrue(member_is_focus({"uid": "2", "is_audio": True}, active, active_uids, fail))
        self.assertTrue(member_is_focus({"uid": "9"}, active, active_uids, fail))
        self.assertTrue(member_is_focus({"uid": "10"}, active, active_uids, fail))
        self.assertTrue(member_is_focus({"uid": "7", "launched_recorder": True}, active, active_uids, fail))
        self.assertTrue(member_is_focus({"uid": "8"}, active, active_uids, fail))
        self.assertFalse(member_is_focus({"uid": "99"}, active, active_uids, fail))


class DashboardViewQueryTests(unittest.TestCase):
    def test_build_view_query(self):
        self.assertEqual(build_view_query(), "/")
        self.assertIn("members=all", build_view_query(True, False, ""))
        self.assertIn("hls=1", build_view_query(False, True, ""))
        self.assertIn("msg=", build_view_query(False, False, "hi"))


if __name__ == "__main__":
    unittest.main()
