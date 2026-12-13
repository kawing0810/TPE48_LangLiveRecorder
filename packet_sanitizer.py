#!/usr/bin/python
# coding=utf-8
"""Manual media packet inspector and lossless bad-packet sanitizer."""

import argparse
import json
import os
import re
import subprocess

from recorder_core import (
    check_av_duration_gap,
    resolve_ffmpeg_bin,
    resolve_ffprobe_bin,
)


def build_clean_output_path(input_path, suffix="_clean"):
    """Return a non-overwriting output path beside input_path (e.g. foo_clean.ts)."""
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
    """Classify ffmpeg decode/demux error lines, separating benign null-muxer DTS warnings."""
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
    """Return PTS (seconds) of the first video keyframe, or None if unavailable."""
    if not ffprobe_bin or not os.path.isfile(file_path):
        return None
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-select_streams", "v:0",
        "-skip_frame", "nokey",
        "-show_entries", "frame=pkt_pts_time,pts_time",
        "-read_intervals", "%+#1",
        "-of", "json",
        file_path,
    ]
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace", timeout=timeout, check=False
        )
        if res.returncode != 0:
            return None
        frames = json.loads(res.stdout or "{}").get("frames") or []
        if not frames:
            return None
        val = frames[0].get("pts_time") or frames[0].get("pkt_pts_time")
        return float(val) if val is not None else None
    except Exception:
        return None


def inspect_media_packets(file_path, base_dir=None, timeout=180):
    """Inspect stream metadata, A/V gap, and corrupt/timestamp packet errors."""
    base_dir = base_dir or os.path.dirname(os.path.abspath(__file__))
    ffmpeg_bin = resolve_ffmpeg_bin(base_dir)
    ffprobe_bin = resolve_ffprobe_bin(base_dir)

    if not os.path.isfile(file_path):
        return {"ok": False, "file_path": file_path, "error": "找不到指定檔案"}
    if not ffmpeg_bin:
        return {"ok": False, "file_path": file_path, "error": "找不到 ffmpeg 執行檔"}

    file_size = os.path.getsize(file_path)
    streams = []
    av_ok = True
    av_gap = 0.0
    video_dur = None
    audio_dur = None
    first_kf = None

    if ffprobe_bin:
        probe_cmd = [
            ffprobe_bin, "-v", "error",
            "-show_entries", "stream=index,codec_type,codec_name,duration,width,height",
            "-of", "json",
            file_path,
        ]
        try:
            pres = subprocess.run(
                probe_cmd, capture_output=True, text=True, errors="replace", timeout=20, check=False
            )
            if pres.returncode == 0 and pres.stdout:
                streams = json.loads(pres.stdout).get("streams") or []
                av_ok, av_gap, video_dur, audio_dur = check_av_duration_gap(streams, 30)
        except Exception:
            pass
        if any(s.get("codec_type") == "video" for s in streams):
            first_kf = probe_first_video_keyframe_pts(ffprobe_bin, file_path)

    scan_cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-err_detect", "+crccheck+bitstream+buffer",
        "-i", file_path,
        "-f", "null", "-",
    ]
    try:
        sres = subprocess.run(
            scan_cmd, capture_output=True, text=True, errors="replace", timeout=timeout, check=False
        )
        parsed = parse_ffmpeg_error_lines(sres.stderr)
    except subprocess.TimeoutExpired:
        return {"ok": False, "file_path": file_path, "error": "封包掃描逾時"}
    except Exception as exc:
        return {"ok": False, "file_path": file_path, "error": str(exc)}

    needs_clean = (
        parsed["total_errors"] > 0
        or (not av_ok)
        or (first_kf is not None and first_kf > 0.5)
    )
    return {
        "ok": True,
        "file_path": os.path.abspath(file_path),
        "file_size": file_size,
        "streams": streams,
        "video_duration": video_dur,
        "audio_duration": audio_dur,
        "av_gap_seconds": av_gap,
        "av_ok": av_ok,
        "first_keyframe_pts": first_kf,
        "needs_clean": needs_clean,
        **parsed,
    }


def build_sanitize_cmd(
    ffmpeg_bin,
    input_path,
    output_path,
    trim_leading_seconds=None,
    drop_corrupt=True,
):
    """Build lossless remux command to discard corrupt packets and normalize PTS."""
    cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "warning"]
    fflags = ["+genpts", "+igndts"]
    if drop_corrupt:
        fflags.insert(0, "+discardcorrupt")
    cmd.extend(["-fflags", "".join(fflags), "-err_detect", "ignore_err"])

    if trim_leading_seconds is not None and trim_leading_seconds > 0.05:
        cmd.extend(["-ss", f"{trim_leading_seconds:.3f}"])

    cmd.extend([
        "-i", input_path,
        "-map", "0:v:0?",
        "-map", "0:a:0?",
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        "-max_muxing_queue_size", "4096",
        "-y", output_path,
    ])
    return cmd


def sanitize_media_file(
    input_path,
    output_path=None,
    base_dir=None,
    trim_leading_non_keyframe=True,
    timeout=600,
):
    """Losslessly remove corrupt packets into a new file without modifying input_path."""
    base_dir = base_dir or os.path.dirname(os.path.abspath(__file__))
    ffmpeg_bin = resolve_ffmpeg_bin(base_dir)
    ffprobe_bin = resolve_ffprobe_bin(base_dir)

    abs_in = os.path.abspath(input_path)
    if not os.path.isfile(abs_in):
        return {"ok": False, "input_path": abs_in, "error": "找不到輸入檔案"}
    if not ffmpeg_bin:
        return {"ok": False, "input_path": abs_in, "error": "找不到 ffmpeg 執行檔"}

    target_out = os.path.abspath(output_path) if output_path else build_clean_output_path(abs_in)
    if target_out == abs_in:
        return {"ok": False, "input_path": abs_in, "error": "為保護原始檔，不允許覆蓋原檔路徑"}

    trim_sec = None
    if trim_leading_non_keyframe and ffprobe_bin:
        kf = probe_first_video_keyframe_pts(ffprobe_bin, abs_in)
        if kf is not None and kf > 0.2:
            trim_sec = kf

    cmd = build_sanitize_cmd(
        ffmpeg_bin,
        abs_in,
        target_out,
        trim_leading_seconds=trim_sec,
        drop_corrupt=True,
    )
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace", timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "input_path": abs_in, "output_path": target_out, "error": "清洗重封裝逾時"}
    except Exception as exc:
        return {"ok": False, "input_path": abs_in, "output_path": target_out, "error": str(exc)}

    if res.returncode != 0 or not os.path.isfile(target_out) or os.path.getsize(target_out) == 0:
        return {
            "ok": False,
            "input_path": abs_in,
            "output_path": target_out,
            "error": (res.stderr or f"ffmpeg exit {res.returncode}").strip()[:300],
        }

    in_size = os.path.getsize(abs_in)
    out_size = os.path.getsize(target_out)
    post_report = inspect_media_packets(target_out, base_dir=base_dir)
    return {
        "ok": True,
        "input_path": abs_in,
        "output_path": target_out,
        "input_size": in_size,
        "output_size": out_size,
        "trimmed_leading_seconds": trim_sec or 0.0,
        "post_total_errors": post_report.get("total_errors", -1) if post_report.get("ok") else -1,
        "message": f"清洗完成：{os.path.basename(target_out)}（剩餘錯誤 {post_report.get('total_errors', '?')}）",
    }


def main():
    parser = argparse.ArgumentParser(description="Manual media packet inspector & sanitizer")
    parser.add_argument("--scan", metavar="FILE", help="Inspect packet errors in media file")
    parser.add_argument("--clean", metavar="FILE", help="Clean bad packets into *_clean.ts")
    parser.add_argument("--out", metavar="OUT_FILE", help="Optional output file path")
    parser.add_argument("--no-trim-kf", action="store_true", help="Do not trim leading non-keyframe")
    args = parser.parse_args()

    if args.scan:
        print(json.dumps(inspect_media_packets(args.scan), ensure_ascii=False, indent=2))
        return
    if args.clean:
        res = sanitize_media_file(
            args.clean,
            output_path=args.out,
            trim_leading_non_keyframe=not args.no_trim_kf,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    parser.print_help()


if __name__ == "__main__":
    main()
