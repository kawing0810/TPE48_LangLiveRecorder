#!/usr/bin/python
# coding=utf-8

import argparse
import json
import os
from datetime import datetime, timedelta


CURRENT_PATH = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(CURRENT_PATH, "data")
HISTORY_FILE = os.path.join(DATA_DIR, "recording_history.json")
CONFIG_FILE = os.path.join(CURRENT_PATH, "config.json")


def load_history():
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def load_gate_config():
    if not os.path.exists(CONFIG_FILE):
        return {}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg.get("alpha5_gate", {})
    except Exception:
        return {}


def parse_iso(value):
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def infer_mode(record):
    mode = str(record.get("mode") or "").strip().lower()
    if mode in ("live", "audio"):
        return mode
    kind = str(record.get("kind") or "").strip().upper()
    if kind == "A":
        return "audio"
    if kind == "Y":
        return "live"
    output_file = str(record.get("output_file") or "")
    base = os.path.basename(output_file)
    # Heuristic: {id}A_... or {id}Y_...
    if "A_" in base:
        return "audio"
    if "Y_" in base:
        return "live"
    return ""


def filter_records_by_mode(records, mode_filter):
    mode_filter = str(mode_filter or "all").strip().lower()
    if mode_filter in ("", "all"):
        return list(records)
    if mode_filter not in ("live", "audio"):
        return list(records)
    out = []
    for r in records:
        inferred = infer_mode(r)
        if inferred == mode_filter:
            out.append(r)
        elif not inferred and mode_filter == "live":
            # Legacy rows without mode: count toward live bucket.
            out.append(r)
    return out


def evaluate(records, days, min_records, min_success_rate, max_avg_restarts, mode_filter="all"):
    now = datetime.now()
    begin = now - timedelta(days=days)

    scoped = []
    for r in records:
        dt = parse_iso(r.get("ended_at", ""))
        if not dt:
            continue
        if dt >= begin:
            scoped.append(r)

    scoped = filter_records_by_mode(scoped, mode_filter)

    total = len(scoped)
    from recorder_core import is_success_record

    success_count = len([r for r in scoped if is_success_record(r)])
    success_rate = (success_count / total) if total > 0 else 0.0
    avg_restarts = (sum(int(r.get("restart_count", 0)) for r in scoped) / total) if total > 0 else 0.0
    short_segments = len([r for r in scoped if int(r.get("elapsed_seconds", 0)) < 120])
    short_ratio = (short_segments / total) if total > 0 else 0.0

    pass_total = total >= min_records
    pass_success = success_rate >= min_success_rate
    pass_restart = avg_restarts <= max_avg_restarts
    gate_cfg = load_gate_config()
    max_short_ratio = float(gate_cfg.get("max_short_ratio", 0.35))
    pass_short = short_ratio <= max_short_ratio

    is_pass = pass_total and pass_success and pass_restart and pass_short
    return {
        "days": days,
        "mode_filter": mode_filter,
        "total": total,
        "success_count": success_count,
        "success_rate": success_rate,
        "avg_restarts": avg_restarts,
        "short_segments": short_segments,
        "short_ratio": short_ratio,
        "pass_total": pass_total,
        "pass_success": pass_success,
        "pass_restart": pass_restart,
        "pass_short": pass_short,
        "max_short_ratio": max_short_ratio,
        "is_pass": is_pass,
    }


def print_result(title, result):
    print("=== {0} ===".format(title))
    print("Mode filter: {0}".format(result.get("mode_filter", "all")))
    print("Window: last {0} day(s)".format(result["days"]))
    print("Records: {0}".format(result["total"]))
    print("Success rate: {0:.2%}".format(result["success_rate"]))
    print("Avg restarts: {0:.2f}".format(result["avg_restarts"]))
    print("Short segment ratio(<120s): {0:.2%}".format(result["short_ratio"]))
    print("--- Criteria ---")
    print("Records >= threshold: {0}".format("PASS" if result["pass_total"] else "FAIL"))
    print("Success rate >= threshold: {0}".format("PASS" if result["pass_success"] else "FAIL"))
    print("Avg restarts <= threshold: {0}".format("PASS" if result["pass_restart"] else "FAIL"))
    print(
        "Short segment ratio <= {0:.0%}: {1}".format(
            result["max_short_ratio"], "PASS" if result["pass_short"] else "FAIL"
        )
    )
    print("=== Gate Result: {0} ===".format("PASS" if result["is_pass"] else "FAIL"))


def main():
    parser = argparse.ArgumentParser(description="Alpha 5 gate validator")
    gate_cfg = load_gate_config()
    parser.add_argument("--days", type=int, default=int(gate_cfg.get("days", 3)), help="lookback days")
    parser.add_argument("--min-records", type=int, default=int(gate_cfg.get("min_records", 30)), help="minimum records in window")
    parser.add_argument("--min-success-rate", type=float, default=float(gate_cfg.get("min_success_rate", 0.90)), help="minimum success rate")
    parser.add_argument("--max-avg-restarts", type=float, default=float(gate_cfg.get("max_avg_restarts", 1.20)), help="maximum average restart count")
    parser.add_argument(
        "--mode",
        type=str,
        default="all",
        help="all | live | audio | split (print live+audio separately; exit uses all)",
    )
    args = parser.parse_args()

    records = load_history()
    mode_arg = str(args.mode or "all").strip().lower()

    if mode_arg == "split":
        live_result = evaluate(
            records=records,
            days=args.days,
            min_records=args.min_records,
            min_success_rate=args.min_success_rate,
            max_avg_restarts=args.max_avg_restarts,
            mode_filter="live",
        )
        audio_result = evaluate(
            records=records,
            days=args.days,
            min_records=args.min_records,
            min_success_rate=args.min_success_rate,
            max_avg_restarts=args.max_avg_restarts,
            mode_filter="audio",
        )
        all_result = evaluate(
            records=records,
            days=args.days,
            min_records=args.min_records,
            min_success_rate=args.min_success_rate,
            max_avg_restarts=args.max_avg_restarts,
            mode_filter="all",
        )
        print_result("Alpha 5 Gate Report (live / Y)", live_result)
        print()
        print_result("Alpha 5 Gate Report (audio / A)", audio_result)
        print()
        print_result("Alpha 5 Gate Report (all)", all_result)
        raise SystemExit(0 if all_result["is_pass"] else 1)

    result = evaluate(
        records=records,
        days=args.days,
        min_records=args.min_records,
        min_success_rate=args.min_success_rate,
        max_avg_restarts=args.max_avg_restarts,
        mode_filter=mode_arg if mode_arg in ("live", "audio") else "all",
    )
    print_result("Alpha 5 Gate Report", result)
    raise SystemExit(0 if result["is_pass"] else 1)


if __name__ == "__main__":
    main()
