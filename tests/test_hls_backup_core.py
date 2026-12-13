#!/usr/bin/python
#coding=utf-8

import unittest

from hls_backup_core import (
    is_master_playlist,
    new_segments_only,
    parse_media_playlist,
    pick_variant_url,
    poll_interval_seconds,
    resolve_url,
)


MASTER = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360
lo/playlist.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1280x720
hi/playlist.m3u8
"""

MEDIA = """#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:4
#EXT-X-MEDIA-SEQUENCE:100
#EXTINF:4.0,
seg100.ts
#EXTINF:4.0,
seg101.ts
#EXT-X-ENDLIST
"""


class HlsBackupCoreTests(unittest.TestCase):
    def test_resolve_and_master(self):
        self.assertTrue(is_master_playlist(MASTER))
        base = "https://cdn.example/live/1Y/"
        hi = pick_variant_url(MASTER, base + "master.m3u8", prefer="highest")
        self.assertEqual(hi, base + "hi/playlist.m3u8")
        lo = pick_variant_url(MASTER, base + "master.m3u8", prefer="lowest")
        self.assertEqual(lo, base + "lo/playlist.m3u8")
        self.assertEqual(resolve_url(base + "p.m3u8", "../x.ts"), "https://cdn.example/live/x.ts")

    def test_parse_media_and_dedupe(self):
        base = "https://cdn.example/live/1Y/"
        parsed = parse_media_playlist(MEDIA, base + "playlist.m3u8")
        self.assertEqual(parsed["media_sequence"], 100)
        self.assertTrue(parsed["endlist"])
        self.assertEqual(len(parsed["segments"]), 2)
        self.assertEqual(parsed["segments"][0]["seq"], 100)
        self.assertTrue(parsed["segments"][0]["uri"].endswith("seg100.ts"))

        seen = set()
        first = new_segments_only(parsed["segments"], seen)
        self.assertEqual(len(first), 2)
        again = new_segments_only(parsed["segments"], seen)
        self.assertEqual(again, [])

    def test_poll_interval(self):
        self.assertEqual(poll_interval_seconds(0.5), 1.0)
        self.assertEqual(poll_interval_seconds(3), 3)
        self.assertEqual(poll_interval_seconds(99), 6.0)


if __name__ == "__main__":
    unittest.main()
