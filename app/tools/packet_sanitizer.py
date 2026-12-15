#!/usr/bin/python
# coding=utf-8
"""Manual media packet inspector and lossless bad-packet sanitizer."""

import json
import os
import subprocess

from app.recorder.ffmpeg_cmd import (
    check_av_duration_gap_values,
    probe_av_durations_ffprobe,
    resolve_ffmpeg_bin,
    resolve_ffprobe_bin,
)


def build_clean_output_path(input_path, suffix="_clean"):
    abs_in = os.path.abspath(input_path)
    directory = os.path.dirname(abs_in)
    stem, ext = os.path.splitext(os.path.basename(abs_in))
    if not ext:
        ext = ".ts"
    candidate = os.path.join(directory, f"{stem}{suffix}{ext}")
    if not os.path.exists(candidate):
        return candidate
    idx = 1
    while True:
        alt = os.path.join(directory, f"{stem}{suffix}_{idx}{ext}")
        if not os.path.exists(alt):
            return alt
        idx += 1


def parse_ffmpeg_error_lines(stderr_text):
    lines = [ln.strip() for ln in (stderr_text or "").splitlines() if ln.strip()]
    corrupt_count = 0
    pts_count = 0
    muxer_dts_warnings = 0
    other_count = 0
    real_samples = []
    for ln in lines:
        low = ln.lower()
        if "[null @" in low and "non monotonically increasing dts to muxer" in low:
            muxer_dts_warnings += 1
            continue
        if any(tok in low for tok in (
            "corrupt", "invalid", "error while decoding", "concealing",
            "truncated", "missing picture", "decode_slice_header", "cabac",
            "packet too small", "crc", "sync byte",
        )):
            corrupt_count += 1
            if len(real_samples) < 15:
                real_samples.append(ln)
        elif any(tok in low for tok in ("pts", "dts", "non-monoton", "timestamp", "discontinuity")):
            pts_count += 1
            if len(real_samples) < 15:
                real_samples.append(ln)
        else:
            other_count += 1
            if len(real_samples) < 15:
                real_samples.append(ln)
    total_real = corrupt_count + pts_count + other_count
    return {
        "total_errors": total_real,
        "corrupt_packet_count": corrupt_count,
        "pts_error_count": pts_count,
        "other_error_count": other_count,
        "muxer_dts_warnings": muxer_dts_warnings,
        "sample_errors": real_samples,
    }


def probe_first_video_keyframe_pts(ffprobe_bin, file_path, timeout=20):
    if not ffprobe_bin or not os.path.isfile(file_path):
        return None
    cmd = [
        ffprobe_bin, "-v", "error", "-select_streams", "v:0",
        "-skip_frame", "nokey", "-show_entries", "frame=pkt_pts_time,pts_time",
        "-read_intervals", "%+#1", "-of", "json", file_path,
    ]
    try:
        kwargs = {"capture_output": True, "text": True, "errors": "replace", "timeout": timeout, "check": False}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        res = subprocess.run(cmd, **kwargs)
        if res.returncode != 0:
            return None
        frames = json.loads(res.stdout or "{}").get("frames") or []
        if not frames:
            return None
        val = frames[0].get("pts_time") or frames[0].get("pkt_pts_time")
        return float(val) if val is not None else None
    except Exception:
        return None


def inspect_media_packets(file_path, base_dir, timeout=180):
    ffmpeg_bin = resolve_ffmpeg_bin(base_dir)
    ffprobe_bin = resolve_ffprobe_bin(base_dir)
    if not os.path.isfile(file_path):
        return {"ok": False, "file_path": file_path, "error": "找不到指定檔案"}
    if not ffmpeg_bin:
        return {"ok": False, "file_path": file_path, "error": "找不到 ffmpeg 執行檔"}

    vd, ad, _, _ = probe_av_durations_ffprobe(base_dir, file_path, ffprobe_bin=ffprobe_bin)
    av_ok, av_gap, _, _ = check_av_duration_gap_values(vd, ad, 1.0)
    first_kf = probe_first_video_keyframe_pts(ffprobe_bin, file_path) if ffprobe_bin else None

    scan_cmd = [
        ffmpeg_bin, "-hide_banner", "-loglevel", "error",
        "-err_detect", "+crccheck+bitstream+buffer", "-i", file_path, "-f", "null", "-",
    ]
    try:
        kwargs = {"capture_output": True, "text": True, "errors": "replace", "timeout": timeout, "check": False}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        sres = subprocess.run(scan_cmd, **kwargs)
        parsed = parse_ffmpeg_error_lines(sres.stderr)
    except Exception as exc:
        return {"ok": False, "file_path": file_path, "error": str(exc)}

    needs_clean = parsed["total_errors"] > 0 or (not av_ok) or (first_kf is not None and first_kf > 0.5)
    return {
        "ok": True,
        "file_path": os.path.abspath(file_path),
        "video_duration": vd,
        "audio_duration": ad,
        "av_gap_seconds": av_gap or 0.0,
        "av_ok": av_ok,
        "first_keyframe_pts": first_kf,
        "needs_clean": needs_clean,
        **parsed,
    }


def build_sanitize_cmd(ffmpeg_bin, input_path, output_path, trim_leading_seconds=None, drop_corrupt=True):
    cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "warning"]
    fflags = ["+genpts", "+igndts"]
    if drop_corrupt:
        fflags.insert(0, "+discardcorrupt")
    cmd.extend(["-fflags", "".join(fflags), "-err_detect", "ignore_err"])
    if trim_leading_seconds is not None and trim_leading_seconds > 0.05:
        cmd.extend(["-ss", f"{trim_leading_seconds:.3f}"])
    cmd.extend([
        "-i", input_path, "-map", "0:v:0?", "-map", "0:a:0?",
        "-c", "copy", "-avoid_negative_ts", "make_zero", "-max_muxing_queue_size", "4096",
        "-y", output_path,
    ])
    return cmd


def sanitize_media_file(input_path, base_dir, output_path=None, trim_leading_non_keyframe=True, timeout=600):
    ffmpeg_bin = resolve_ffmpeg_bin(base_dir)
    ffprobe_bin = resolve_ffprobe_bin(base_dir)
    abs_in = os.path.abspath(input_path)
    if not os.path.isfile(abs_in):
        return {"ok": False, "input_path": abs_in, "error": "找不到輸入檔案"}
    target_out = os.path.abspath(output_path) if output_path else build_clean_output_path(abs_in)
    if target_out == abs_in:
        return {"ok": False, "input_path": abs_in, "error": "不允許覆蓋原檔"}

    trim_sec = None
    if trim_leading_non_keyframe and ffprobe_bin:
        kf = probe_first_video_keyframe_pts(ffprobe_bin, abs_in)
        if kf is not None and kf > 0.2:
            trim_sec = kf

    cmd = build_sanitize_cmd(ffmpeg_bin, abs_in, target_out, trim_leading_seconds=trim_sec, drop_corrupt=True)
    kwargs = {"capture_output": True, "text": True, "errors": "replace", "timeout": timeout, "check": False}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    res = subprocess.run(cmd, **kwargs)
    if res.returncode != 0 or not os.path.isfile(target_out) or os.path.getsize(target_out) == 0:
        return {"ok": False, "input_path": abs_in, "output_path": target_out, "error": (res.stderr or "failed")[:300]}
    post = inspect_media_packets(target_out, base_dir=base_dir)
    return {
        "ok": True,
        "input_path": abs_in,
        "output_path": target_out,
        "post_total_errors": post.get("total_errors", -1) if post.get("ok") else -1,
        "message": f"清洗完成：{os.path.basename(target_out)}（剩餘錯誤 {post.get('total_errors', '?')}）",
    }
