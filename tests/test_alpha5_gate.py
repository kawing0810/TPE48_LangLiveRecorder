import unittest

from alpha5_gate import evaluate, filter_records_by_mode, infer_mode


class Alpha5GateTests(unittest.TestCase):
    def test_gate_pass(self):
        records = [
            {"ended_at": "2099-01-01T00:00:00", "success": True, "restart_count": 0, "elapsed_seconds": 300, "mode": "live"},
            {"ended_at": "2099-01-01T01:00:00", "success": True, "restart_count": 1, "elapsed_seconds": 240, "mode": "live"},
            {"ended_at": "2099-01-01T02:00:00", "success": True, "restart_count": 0, "elapsed_seconds": 500, "mode": "audio"},
        ]
        result = evaluate(records, days=36500, min_records=3, min_success_rate=0.9, max_avg_restarts=1.2)
        self.assertTrue(result["is_pass"])

    def test_gate_fail_on_success_rate(self):
        records = [
            {"ended_at": "2099-01-01T00:00:00", "success": False, "restart_count": 0, "elapsed_seconds": 300},
            {"ended_at": "2099-01-01T01:00:00", "success": True, "restart_count": 0, "elapsed_seconds": 300},
        ]
        result = evaluate(records, days=36500, min_records=2, min_success_rate=0.9, max_avg_restarts=1.2)
        self.assertFalse(result["is_pass"])
        self.assertFalse(result["pass_success"])

    def test_gate_live_ended_counts_as_success(self):
        records = [
            {
                "ended_at": "2099-01-01T00:00:00",
                "success": False,
                "failure_category": "live_ended",
                "restart_count": 0,
                "elapsed_seconds": 300,
            },
            {
                "ended_at": "2099-01-01T01:00:00",
                "success": True,
                "restart_count": 0,
                "elapsed_seconds": 300,
            },
        ]
        result = evaluate(records, days=36500, min_records=2, min_success_rate=0.9, max_avg_restarts=1.2)
        self.assertEqual(result["success_count"], 2)
        self.assertTrue(result["pass_success"])

    def test_infer_and_filter_mode(self):
        self.assertEqual(infer_mode({"mode": "audio"}), "audio")
        self.assertEqual(infer_mode({"kind": "Y"}), "live")
        self.assertEqual(infer_mode({"output_file": "123A_250101_00_00_00.ts"}), "audio")
        records = [
            {"mode": "live", "success": True},
            {"mode": "audio", "success": True},
            {"output_file": "xY_1.ts", "success": True},
        ]
        live_only = filter_records_by_mode(records, "live")
        audio_only = filter_records_by_mode(records, "audio")
        self.assertEqual(len(live_only), 2)
        self.assertEqual(len(audio_only), 1)

    def test_evaluate_mode_filter(self):
        records = [
            {"ended_at": "2099-01-01T00:00:00", "success": True, "restart_count": 0, "elapsed_seconds": 300, "mode": "live"},
            {"ended_at": "2099-01-01T01:00:00", "success": False, "restart_count": 0, "elapsed_seconds": 300, "mode": "audio"},
        ]
        live = evaluate(records, days=36500, min_records=1, min_success_rate=0.9, max_avg_restarts=1.2, mode_filter="live")
        audio = evaluate(records, days=36500, min_records=1, min_success_rate=0.9, max_avg_restarts=1.2, mode_filter="audio")
        self.assertTrue(live["is_pass"])
        self.assertFalse(audio["is_pass"])
        self.assertEqual(live["total"], 1)
        self.assertEqual(audio["total"], 1)


if __name__ == "__main__":
    unittest.main()
