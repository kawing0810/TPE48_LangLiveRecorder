import unittest

from dashboard import find_listen_port


class DashboardPortTests(unittest.TestCase):
    def test_find_preferred_or_next(self):
        port = find_listen_port("127.0.0.1", 8787, max_tries=5)
        self.assertGreaterEqual(port, 8787)
        self.assertLess(port, 8787 + 5)


if __name__ == "__main__":
    unittest.main()
