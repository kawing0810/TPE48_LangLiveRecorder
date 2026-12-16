#!/usr/bin/python
# coding=utf-8
"""SQLite (WAL mode) persistence for members and recording history."""

import json
import os
import sqlite3
import threading
from datetime import datetime


class RecorderDatabase:
    def __init__(self, db_path):
        self.db_path = os.path.abspath(db_path)
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=15, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self):
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS members (
                    uid TEXT PRIMARY KEY,
                    nickname TEXT NOT NULL DEFAULT '',
                    group_name TEXT NOT NULL DEFAULT 'akb48ttp',
                    auto_record INTEGER NOT NULL DEFAULT 1,
                    avatar_url TEXT NOT NULL DEFAULT '',
                    liveimg_url TEXT NOT NULL DEFAULT '',
                    last_live_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS recording_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uid TEXT NOT NULL,
                    nickname TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL DEFAULT 'live',
                    output_file TEXT NOT NULL DEFAULT '',
                    elapsed_seconds INTEGER NOT NULL DEFAULT 0,
                    success INTEGER NOT NULL DEFAULT 0,
                    reason TEXT NOT NULL DEFAULT '',
                    failure_category TEXT NOT NULL DEFAULT 'none',
                    restart_count INTEGER NOT NULL DEFAULT 0,
                    av_gap_seconds REAL DEFAULT NULL,
                    error_summary TEXT NOT NULL DEFAULT '',
                    ended_at TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_history_ended_at ON recording_history(ended_at DESC);
                CREATE INDEX IF NOT EXISTS idx_history_uid ON recording_history(uid);
                CREATE TABLE IF NOT EXISTS live_sessions (
                    session_id TEXT PRIMARY KEY,
                    uid TEXT NOT NULL,
                    nickname TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    liveimg_url TEXT NOT NULL DEFAULT '',
                    cdn_id INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT NOT NULL DEFAULT '',
                    ended_at TEXT NOT NULL DEFAULT '',
                    last_seen_at TEXT NOT NULL DEFAULT '',
                    peak_hotvalue INTEGER NOT NULL DEFAULT 0,
                    last_hotvalue INTEGER NOT NULL DEFAULT 0,
                    is_active INTEGER NOT NULL DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_uid ON live_sessions(uid);
                CREATE INDEX IF NOT EXISTS idx_sessions_started_at ON live_sessions(started_at DESC);
                CREATE TABLE IF NOT EXISTS live_session_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    hotvalue INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_metrics_session_time ON live_session_metrics(session_id, recorded_at);
                """
            )
            cols = {r[1] for r in conn.execute("PRAGMA table_info(recording_history)").fetchall()}
            if "av_gap_seconds" not in cols:
                conn.execute("ALTER TABLE recording_history ADD COLUMN av_gap_seconds REAL DEFAULT NULL;")
            if "error_summary" not in cols:
                conn.execute("ALTER TABLE recording_history ADD COLUMN error_summary TEXT NOT NULL DEFAULT '';")
            if "session_id" not in cols:
                conn.execute("ALTER TABLE recording_history ADD COLUMN session_id TEXT NOT NULL DEFAULT '';")
            if "title" not in cols:
                conn.execute("ALTER TABLE recording_history ADD COLUMN title TEXT NOT NULL DEFAULT '';")
            self._backfill_sessions_if_empty(conn)

    def list_members(self, group_name=None):
        with self._lock, self._connect() as conn:
            if group_name and group_name != "all":
                rows = conn.execute(
                    "SELECT * FROM members WHERE group_name = ? ORDER BY uid ASC",
                    (group_name,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM members ORDER BY group_name ASC, uid ASC").fetchall()
            return [dict(r) for r in rows]

    def list_groups(self):
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT DISTINCT group_name FROM members ORDER BY group_name ASC").fetchall()
            return [r["group_name"] for r in rows]

    def upsert_member(self, uid, nickname="", group_name="akb48ttp", auto_record=1):
        uid = str(uid).strip()
        if not uid:
            return
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO members (uid, nickname, group_name, auto_record, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(uid) DO UPDATE SET
                    nickname = CASE WHEN excluded.nickname != '' THEN excluded.nickname ELSE members.nickname END,
                    group_name = excluded.group_name,
                    auto_record = excluded.auto_record
                """,
                (uid, nickname, group_name, int(bool(auto_record)), now),
            )

    def set_member_auto_record(self, uid, enabled):
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE members SET auto_record = ? WHERE uid = ?",
                (int(bool(enabled)), str(uid).strip()),
            )

    def update_members_group(self, uids, group_name):
        clean_grp = str(group_name or "").strip() or "akb48ttp"
        clean_uids = [str(u).strip() for u in (uids or []) if str(u).strip()]
        if not clean_uids:
            return 0
        with self._lock, self._connect() as conn:
            q_marks = ",".join("?" for _ in clean_uids)
            cur = conn.execute(
                f"UPDATE members SET group_name = ? WHERE uid IN ({q_marks})",
                [clean_grp, *clean_uids],
            )
            return cur.rowcount

    def update_member_live_meta(self, uid, nickname="", avatar_url="", liveimg_url="", is_live=False):
        now = datetime.now().isoformat(timespec="seconds") if is_live else None
        with self._lock, self._connect() as conn:
            if now:
                conn.execute(
                    """
                    UPDATE members SET
                        nickname = CASE WHEN ? != '' THEN ? ELSE nickname END,
                        avatar_url = CASE WHEN ? != '' THEN ? ELSE avatar_url END,
                        liveimg_url = CASE WHEN ? != '' THEN ? ELSE liveimg_url END,
                        last_live_at = ?
                    WHERE uid = ?
                    """,
                    (nickname, nickname, avatar_url, avatar_url, liveimg_url, liveimg_url, now, str(uid)),
                )
            else:
                conn.execute(
                    """
                    UPDATE members SET
                        nickname = CASE WHEN ? != '' THEN ? ELSE nickname END,
                        avatar_url = CASE WHEN ? != '' THEN ? ELSE avatar_url END,
                        liveimg_url = CASE WHEN ? != '' THEN ? ELSE liveimg_url END
                    WHERE uid = ?
                    """,
                    (nickname, nickname, avatar_url, avatar_url, liveimg_url, liveimg_url, str(uid)),
                )

    def delete_member(self, uid):
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM members WHERE uid = ?", (str(uid).strip(),))

    def append_history(
        self,
        uid,
        nickname,
        output_file,
        elapsed_seconds,
        success,
        reason,
        failure_category="none",
        restart_count=0,
        av_gap_seconds=None,
        error_summary="",
        ended_at=None,
        session_id="",
        title="",
    ):
        ts = ended_at or datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO recording_history
                    (uid, nickname, mode, output_file, elapsed_seconds, success, reason, failure_category, restart_count, av_gap_seconds, error_summary, ended_at, session_id, title)
                VALUES (?, ?, 'live', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uid),
                    str(nickname or ""),
                    str(output_file or ""),
                    int(elapsed_seconds or 0),
                    int(bool(success)),
                    str(reason or ""),
                    str(failure_category or "none"),
                    int(restart_count or 0),
                    (round(float(av_gap_seconds), 3) if av_gap_seconds is not None else None),
                    str(error_summary or ""),
                    ts,
                    str(session_id or ""),
                    str(title or ""),
                ),
            )

    def list_history(self, limit=100):
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM recording_history ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_analytics(self, days=30):
        """Return summary KPIs, per-member attendance stats, and 24h start-hour counts."""
        from datetime import timedelta

        cutoff = ""
        if days and int(days) > 0:
            cutoff = (datetime.now() - timedelta(days=int(days))).isoformat(timespec="seconds")

        with self._lock, self._connect() as conn:
            if cutoff:
                rows = conn.execute(
                    "SELECT * FROM recording_history WHERE ended_at >= ? ORDER BY ended_at DESC",
                    (cutoff,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM recording_history ORDER BY ended_at DESC").fetchall()

        records = [dict(r) for r in rows]
        total_sessions = len(records)
        total_seconds = sum(max(0, int(r.get("elapsed_seconds") or 0)) for r in records)
        ok_count = sum(
            1 for r in records
            if bool(r.get("success")) or str(r.get("failure_category") or "").lower() == "live_ended"
        )
        total_restarts = sum(max(0, int(r.get("restart_count") or 0)) for r in records)
        gaps = [float(r["av_gap_seconds"]) for r in records if r.get("av_gap_seconds") is not None]

        hour_counts = [0] * 24
        member_map = {}
        for r in records:
            uid = str(r.get("uid") or "")
            nick = str(r.get("nickname") or uid)
            elapsed = max(0, int(r.get("elapsed_seconds") or 0))
            restarts = max(0, int(r.get("restart_count") or 0))
            ended_s = str(r.get("ended_at") or "")

            if ended_s:
                try:
                    end_dt = datetime.fromisoformat(ended_s[:19])
                    start_dt = end_dt - timedelta(seconds=elapsed)
                    hour_counts[start_dt.hour] += 1
                except Exception:
                    pass

            m = member_map.setdefault(
                uid,
                {
                    "uid": uid,
                    "nickname": nick,
                    "sessions": 0,
                    "total_seconds": 0,
                    "restarts": 0,
                    "gaps": [],
                    "last_ended_at": ended_s,
                },
            )
            if nick and nick != uid:
                m["nickname"] = nick
            m["sessions"] += 1
            m["total_seconds"] += elapsed
            m["restarts"] += restarts
            if r.get("av_gap_seconds") is not None:
                m["gaps"].append(float(r["av_gap_seconds"]))
            if ended_s > m["last_ended_at"]:
                m["last_ended_at"] = ended_s

        members_list = []
        for m in member_map.values():
            cnt = max(1, m["sessions"])
            members_list.append({
                "uid": m["uid"],
                "nickname": m["nickname"],
                "sessions": m["sessions"],
                "total_hours": round(m["total_seconds"] / 3600.0, 2),
                "avg_minutes": round((m["total_seconds"] / cnt) / 60.0, 1),
                "avg_restarts": round(m["restarts"] / cnt, 2),
                "avg_av_gap": round(sum(m["gaps"]) / len(m["gaps"]), 2) if m["gaps"] else None,
                "last_ended_at": m["last_ended_at"],
            })
        members_list.sort(key=lambda x: (x["total_hours"], x["sessions"]), reverse=True)

        prev_sessions = None
        prev_hours = None
        if days and int(days) > 0:
            prev_start = (datetime.now() - timedelta(days=int(days) * 2)).isoformat(timespec="seconds")
            with self._lock, self._connect() as conn:
                p_rows = conn.execute(
                    "SELECT elapsed_seconds FROM recording_history WHERE ended_at >= ? AND ended_at < ?",
                    (prev_start, cutoff),
                ).fetchall()
            prev_sessions = len(p_rows)
            prev_hours = round(sum(max(0, int(r["elapsed_seconds"] or 0)) for r in p_rows) / 3600.0, 1)

        return {
            "days": int(days or 0),
            "summary": {
                "total_sessions": total_sessions,
                "total_hours": round(total_seconds / 3600.0, 1),
                "success_rate": round((ok_count * 100.0 / total_sessions), 1) if total_sessions else 0.0,
                "avg_restarts": round(total_restarts / total_sessions, 2) if total_sessions else 0.0,
                "avg_av_gap": round(sum(gaps) / len(gaps), 2) if gaps else None,
                "prev_sessions": prev_sessions,
                "prev_hours": prev_hours,
            },
            "hour_counts": hour_counts,
            "members": members_list,
        }

    def migrate_from_alpha6_json(self, members_json_path=None, history_json_path=None):
        """One-time idempotent migration when DB tables are empty."""
        imported_members = 0
        imported_history = 0
        with self._lock, self._connect() as conn:
            m_count = conn.execute("SELECT COUNT(*) FROM members").fetchone()[0]
            h_count = conn.execute("SELECT COUNT(*) FROM recording_history").fetchone()[0]

        if m_count == 0 and members_json_path and os.path.isfile(members_json_path):
            try:
                with open(members_json_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                for key, grp_name, default_auto in (
                    ("akb48ttp_members", "akb48ttp", 1),
                    ("other_members", "other", 0),
                ):
                    group_map = raw.get(key) or {}
                    for uid, nick in group_map.items():
                        self.upsert_member(uid, nickname=str(nick or ""), group_name=grp_name, auto_record=default_auto)
                        imported_members += 1
            except Exception:
                pass

        if h_count == 0 and history_json_path and os.path.isfile(history_json_path):
            try:
                with open(history_json_path, "r", encoding="utf-8") as f:
                    rows = json.load(f)
                if isinstance(rows, list):
                    for r in rows:
                        if not isinstance(r, dict):
                            continue
                        if str(r.get("mode", "live")).lower() == "audio":
                            continue
                        self.append_history(
                            uid=r.get("uid", ""),
                            nickname=r.get("nickname", ""),
                            output_file=r.get("output_file", ""),
                            elapsed_seconds=r.get("elapsed_seconds", 0),
                            success=bool(r.get("success")),
                            reason=r.get("reason", ""),
                            failure_category=r.get("failure_category", "none"),
                            restart_count=r.get("restart_count", 0),
                            ended_at=r.get("ended_at", ""),
                        )
                        imported_history += 1
            except Exception:
                pass

        return {"members": imported_members, "history": imported_history}

    def import_history_json(self, history_json_path):
        """Idempotently import live records from a recording_history.json file."""
        if not history_json_path or not os.path.isfile(history_json_path):
            return 0
        try:
            with open(history_json_path, "r", encoding="utf-8") as f:
                rows = json.load(f)
        except Exception:
            return 0
        if not isinstance(rows, list):
            return 0

        with self._lock, self._connect() as conn:
            existing = {
                (str(r["uid"]), str(r["ended_at"]))
                for r in conn.execute("SELECT uid, ended_at FROM recording_history").fetchall()
            }
        imported = 0
        for r in rows:
            if not isinstance(r, dict) or str(r.get("mode", "live")).lower() == "audio":
                continue
            if str(r.get("reason", "")).strip() == "找不到輸出檔案" and not bool(r.get("success")):
                continue
            uid = str(r.get("uid", "")).strip()
            ended_at = str(r.get("ended_at", "")).strip()
            if not uid or (uid, ended_at) in existing:
                continue
            existing.add((uid, ended_at))
            self.append_history(
                uid=uid,
                nickname=r.get("nickname", ""),
                output_file=r.get("output_file", ""),
                elapsed_seconds=r.get("elapsed_seconds", 0),
                success=bool(r.get("success")),
                reason=r.get("reason", ""),
                failure_category=r.get("failure_category", "none"),
                restart_count=r.get("restart_count", 0),
                ended_at=ended_at,
            )
            imported += 1
        return imported

    def import_media_folder(self, folder_path, ffprobe_bin=None, recursive=False):
        """Scan legacy .ts/.mkv/.mp4/.flv files and import non-overlapping sessions."""
        import re
        import subprocess
        from datetime import timedelta

        if not folder_path or not os.path.isdir(folder_path):
            return 0
        name_map = {m["uid"]: m["nickname"] for m in self.list_members("all") if m.get("nickname")}
        with self._lock, self._connect() as conn:
            existing_files = {
                os.path.basename(str(r["output_file"] or "")).lower()
                for r in conn.execute("SELECT output_file FROM recording_history").fetchall()
            }
            existing_ranges = []
            for r in conn.execute("SELECT uid, elapsed_seconds, ended_at FROM recording_history").fetchall():
                try:
                    edt = datetime.fromisoformat(str(r["ended_at"])[:19])
                    sdt = edt - timedelta(seconds=max(0, int(r["elapsed_seconds"] or 0)))
                    existing_ranges.append((str(r["uid"]), sdt.timestamp(), edt.timestamp()))
                except Exception:
                    pass

        pat = re.compile(r"^(\d+)[Yy]?_(\d{2})(\d{2})(\d{2})_(\d{2})_(\d{2})_(\d{2})")
        imported = 0
        candidates = []
        if recursive:
            for root_dir, _dirs, fnames in os.walk(folder_path):
                for fn in fnames:
                    candidates.append((fn, os.path.join(root_dir, fn)))
            candidates.sort(key=lambda x: x[1])
        else:
            for fn in sorted(os.listdir(folder_path)):
                candidates.append((fn, os.path.join(folder_path, fn)))

        for fname, full in candidates:
            low = fname.lower()
            if not low.endswith((".ts", ".mkv", ".mp4", ".flv")):
                continue
            if any(tag in low for tag in ("_merged", "_clean", "_bak")):
                continue
            if low in existing_files:
                continue
            m = pat.match(fname)
            if not m:
                continue
            if not os.path.isfile(full) or os.path.getsize(full) < 65536:
                continue
            uid, yy, mm, dd, hh, mi, ss = m.groups()
            try:
                start_dt = datetime(2000 + int(yy), int(mm), int(dd), int(hh), int(mi), int(ss))
            except ValueError:
                continue

            dur = 0.0
            if ffprobe_bin and os.path.isfile(ffprobe_bin):
                try:
                    kwargs = {"capture_output": True, "text": True, "errors": "replace", "timeout": 10, "check": False}
                    if os.name == "nt":
                        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
                    res = subprocess.run(
                        [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", full],
                        **kwargs,
                    )
                    dur = float((res.stdout or "0").strip().splitlines()[0])
                except Exception:
                    dur = 0.0
            if dur <= 1.0:
                continue

            start_ts = start_dt.timestamp()
            end_dt = start_dt + timedelta(seconds=int(dur))
            end_ts = end_dt.timestamp()
            # Skip if already covered by an existing history session for same uid
            if any(u == uid and not (end_ts < s - 300 or start_ts > e + 300) for u, s, e in existing_ranges):
                continue

            nick = name_map.get(uid, "")
            if not nick and recursive:
                p1 = os.path.basename(os.path.dirname(full))
                if re.match(r"^20\d{2}-\d{2}$", p1):
                    nick = os.path.basename(os.path.dirname(os.path.dirname(full)))
            self.append_history(
                uid=uid,
                nickname=nick or uid,
                output_file=full,
                elapsed_seconds=int(dur),
                success=True,
                reason="歷史實檔補錄匯入",
                failure_category="none",
                restart_count=0,
                ended_at=end_dt.isoformat(timespec="seconds"),
            )
            existing_ranges.append((uid, start_ts, end_ts))
            existing_files.add(low)
            imported += 1
        return imported

    def _backfill_sessions_if_empty(self, conn):
        """Backfill legacy recording_history rows for akb48ttp members once when live_sessions is empty."""
        from datetime import timedelta

        count = conn.execute("SELECT COUNT(*) FROM live_sessions").fetchone()[0]
        if count > 0:
            return 0
        rows = conn.execute(
            """
            SELECT h.id, h.uid, COALESCE(NULLIF(h.nickname, ''), m.nickname, h.uid) AS nick,
                   h.elapsed_seconds, h.ended_at, h.session_id, h.title, COALESCE(m.liveimg_url, '') AS liveimg_url
            FROM recording_history h
            INNER JOIN members m ON m.uid = h.uid
            WHERE m.group_name = 'akb48ttp' AND h.ended_at != ''
            ORDER BY h.ended_at ASC
            """
        ).fetchall()
        inserted = 0
        for r in rows:
            ended_s = str(r["ended_at"] or "")
            elapsed = max(0, int(r["elapsed_seconds"] or 0))
            try:
                end_dt = datetime.fromisoformat(ended_s[:19])
                start_s = (end_dt - timedelta(seconds=elapsed)).isoformat(timespec="seconds")
            except Exception:
                start_s = ended_s
            sid = str(r["session_id"] or "").strip() or f"legacy:{r['uid']}:{ended_s}"
            title = str(r["title"] or "").strip() or f"{r['nick']}（歷史紀錄）"
            conn.execute(
                """
                INSERT OR IGNORE INTO live_sessions
                    (session_id, uid, nickname, title, liveimg_url, cdn_id, started_at, ended_at, last_seen_at, peak_hotvalue, last_hotvalue, is_active)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, 0, 0, 0)
                """,
                (sid, str(r["uid"]), str(r["nick"]), title, str(r["liveimg_url"] or ""), start_s, ended_s, ended_s),
            )
            if not r["session_id"]:
                conn.execute("UPDATE recording_history SET session_id = ? WHERE id = ?", (sid, r["id"]))
            inserted += 1
        return inserted

    def upsert_live_session(
        self,
        session_id,
        uid,
        nickname="",
        title="",
        liveimg_url="",
        cdn_id=0,
        hotvalue=0,
        seen_at=None,
        min_metric_interval_seconds=55,
    ):
        sid = str(session_id or "").strip()
        if not sid:
            return
        now_dt = seen_at if isinstance(seen_at, datetime) else datetime.now()
        now_s = now_dt.isoformat(timespec="seconds")
        hv = max(0, int(hotvalue or 0))
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO live_sessions
                    (session_id, uid, nickname, title, liveimg_url, cdn_id, started_at, ended_at, last_seen_at, peak_hotvalue, last_hotvalue, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, 1)
                ON CONFLICT(session_id) DO UPDATE SET
                    nickname = CASE WHEN excluded.nickname != '' THEN excluded.nickname ELSE live_sessions.nickname END,
                    title = CASE WHEN excluded.title != '' THEN excluded.title ELSE live_sessions.title END,
                    liveimg_url = CASE WHEN excluded.liveimg_url != '' THEN excluded.liveimg_url ELSE live_sessions.liveimg_url END,
                    cdn_id = CASE WHEN excluded.cdn_id > 0 THEN excluded.cdn_id ELSE live_sessions.cdn_id END,
                    ended_at = '',
                    last_seen_at = excluded.last_seen_at,
                    peak_hotvalue = MAX(live_sessions.peak_hotvalue, excluded.peak_hotvalue),
                    last_hotvalue = excluded.last_hotvalue,
                    is_active = 1
                """,
                (sid, str(uid).strip(), str(nickname or ""), str(title or ""), str(liveimg_url or ""), int(cdn_id or 0), now_s, now_s, hv, hv),
            )
            last_row = conn.execute(
                "SELECT recorded_at FROM live_session_metrics WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                (sid,),
            ).fetchone()
            should_insert = True
            if last_row and min_metric_interval_seconds > 0:
                try:
                    prev_dt = datetime.fromisoformat(str(last_row["recorded_at"])[:19])
                    if (now_dt - prev_dt).total_seconds() < float(min_metric_interval_seconds):
                        should_insert = False
                except Exception:
                    pass
            if should_insert:
                conn.execute(
                    "INSERT INTO live_session_metrics (session_id, recorded_at, hotvalue) VALUES (?, ?, ?)",
                    (sid, now_s, hv),
                )

    def close_member_active_sessions(self, uid, ended_at=None):
        now_s = ended_at or datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE live_sessions
                SET is_active = 0,
                    ended_at = CASE WHEN ended_at != '' THEN ended_at WHEN last_seen_at != '' THEN last_seen_at ELSE ? END
                WHERE uid = ? AND is_active = 1
                """,
                (now_s, str(uid).strip()),
            )

    def list_live_sessions(self, limit=100, uid=None):
        with self._lock, self._connect() as conn:
            if uid:
                rows = conn.execute(
                    "SELECT * FROM live_sessions WHERE uid = ? ORDER BY started_at DESC LIMIT ?",
                    (str(uid).strip(), int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM live_sessions ORDER BY started_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [dict(r) for r in rows]

    def get_live_session_detail(self, session_id):
        sid = str(session_id or "").strip()
        if not sid:
            return None
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM live_sessions WHERE session_id = ?", (sid,)).fetchone()
            if not row:
                return None
            metrics = conn.execute(
                "SELECT recorded_at, hotvalue FROM live_session_metrics WHERE session_id = ? ORDER BY recorded_at ASC",
                (sid,),
            ).fetchall()
            recs = conn.execute(
                "SELECT * FROM recording_history WHERE session_id = ? ORDER BY id DESC",
                (sid,),
            ).fetchall()
            return {
                "session": dict(row),
                "metrics": [dict(m) for m in metrics],
                "recordings": [dict(r) for r in recs],
            }
