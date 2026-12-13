#!/usr/bin/python
#coding=utf-8
"""Pure-Python HLS playlist/segment helpers. No ffmpeg dependency."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse


class PlaylistParseError(ValueError):
    pass


def is_master_playlist(text):
    return "#EXT-X-STREAM-INF" in text


def is_media_playlist(text):
    return "#EXTINF" in text or "#EXT-X-TARGETDURATION" in text


def resolve_url(base_url, ref):
    ref = (ref or "").strip()
    if not ref:
        return ""
    return urljoin(base_url, ref)


def parse_attribute_list(attr_text):
    """Parse HLS attribute lists like BANDWIDTH=800000,RESOLUTION=1280x720."""
    attrs = {}
    for match in re.finditer(r'([A-Z0-9-]+)=("([^"]*)"|[^,]*)', attr_text or ""):
        key = match.group(1)
        raw = match.group(2)
        if raw.startswith('"') and raw.endswith('"'):
            attrs[key] = raw[1:-1]
        else:
            attrs[key] = raw
    return attrs


def pick_variant_url(master_text, base_url, prefer="highest"):
    """Pick a media playlist URL from a master playlist."""
    lines = [ln.strip() for ln in master_text.splitlines() if ln.strip()]
    variants = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("#EXT-X-STREAM-INF:"):
            attrs = parse_attribute_list(line.split(":", 1)[1])
            bandwidth = 0
            try:
                bandwidth = int(attrs.get("BANDWIDTH", "0") or 0)
            except ValueError:
                bandwidth = 0
            uri = ""
            if i + 1 < len(lines) and not lines[i + 1].startswith("#"):
                uri = lines[i + 1]
                i += 1
            if uri:
                variants.append((bandwidth, resolve_url(base_url, uri)))
        i += 1
    if not variants:
        raise PlaylistParseError("master playlist has no variants")
    variants.sort(key=lambda item: item[0], reverse=(prefer != "lowest"))
    return variants[0][1]


def parse_media_playlist(text, base_url):
    """
    Return dict:
      media_sequence, target_duration, endlist, encrypted, segments[{uri,duration,seq}]
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    media_sequence = 0
    target_duration = 2.0
    endlist = False
    encrypted = False
    segments = []
    pending_duration = None
    seq = None

    for line in lines:
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                media_sequence = int(line.split(":", 1)[1].strip())
            except ValueError:
                media_sequence = 0
            seq = media_sequence
        elif line.startswith("#EXT-X-TARGETDURATION:"):
            try:
                target_duration = float(line.split(":", 1)[1].strip())
            except ValueError:
                target_duration = 2.0
        elif line.startswith("#EXT-X-ENDLIST"):
            endlist = True
        elif line.startswith("#EXT-X-KEY:"):
            attrs = parse_attribute_list(line.split(":", 1)[1])
            method = (attrs.get("METHOD") or "NONE").upper()
            if method not in ("NONE",):
                encrypted = True
        elif line.startswith("#EXTINF:"):
            body = line.split(":", 1)[1]
            dur_text = body.split(",", 1)[0].strip()
            try:
                pending_duration = float(dur_text)
            except ValueError:
                pending_duration = target_duration
        elif line.startswith("#"):
            continue
        else:
            if pending_duration is None:
                continue
            if seq is None:
                seq = media_sequence
            segments.append(
                {
                    "uri": resolve_url(base_url, line),
                    "duration": float(pending_duration),
                    "seq": int(seq),
                }
            )
            seq += 1
            pending_duration = None

    return {
        "media_sequence": media_sequence,
        "target_duration": target_duration,
        "endlist": endlist,
        "encrypted": encrypted,
        "segments": segments,
    }


def poll_interval_seconds(target_duration, floor=1.0, ceil=6.0):
    # HLS clients typically refresh around target duration.
    value = float(target_duration or 2.0)
    if value < floor:
        return floor
    if value > ceil:
        return ceil
    return value


def new_segments_only(segments, seen_keys):
    """Yield segments not yet in seen_keys; keys are (seq, uri path)."""
    fresh = []
    for seg in segments:
        path = urlparse(seg["uri"]).path
        key = (seg["seq"], path)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        fresh.append(seg)
    return fresh


def output_looks_playable(path, min_bytes=1024):
    try:
        import os

        return os.path.isfile(path) and os.path.getsize(path) >= int(min_bytes)
    except OSError:
        return False
