#!/usr/bin/python
# coding=utf-8
"""PID-based RecorderManager tracking all active StreamRecorder tasks."""

import threading

from app.recorder.worker import StreamRecorder
from app.tools.trial_audit import audit_finished_recording


class RecorderManager:
    def __init__(self, base_dir, config_getter, api_client, db, on_started=None, on_log=None, on_progress=None, on_finished=None):
        self.base_dir = base_dir
        self.get_config = config_getter
        self.api = api_client
        self.db = db
        self.on_started = on_started
        self.on_log = on_log
        self.on_progress = on_progress
        self.on_finished = on_finished

        self._lock = threading.RLock()
        self._tasks = {}  # uid -> {"worker": StreamRecorder, "thread": Thread}

    def is_recording(self, uid):
        with self._lock:
            return str(uid).strip() in self._tasks

    def is_idle(self):
        with self._lock:
            return len(self._tasks) == 0

    def active_count(self):
        with self._lock:
            return len(self._tasks)

    def active_uids(self):
        with self._lock:
            return list(self._tasks.keys())

    def get_worker(self, uid):
        with self._lock:
            entry = self._tasks.get(str(uid).strip())
            return entry["worker"] if entry else None

    def start_recording(self, uid, initial_info=None):
        uid_str = str(uid).strip()
        if not uid_str:
            return False
        with self._lock:
            if uid_str in self._tasks:
                return False

            def _handle_finished(finished_uid, res):
                with self._lock:
                    self._tasks.pop(finished_uid, None)
                try:
                    audit_finished_recording(self.base_dir, finished_uid, res)
                except Exception:
                    pass
                if self.on_finished:
                    self.on_finished(finished_uid, res)

            worker = StreamRecorder(
                uid=uid_str,
                base_dir=self.base_dir,
                config=self.get_config(),
                api_client=self.api,
                db=self.db,
                initial_info=initial_info,
                on_log=self.on_log,
                on_progress=self.on_progress,
                on_finished=_handle_finished,
            )
            t = threading.Thread(target=worker.run, name=f"Recorder-{uid_str}", daemon=True)
            self._tasks[uid_str] = {"worker": worker, "thread": t}
            t.start()

        if self.on_started:
            self.on_started(uid_str, worker.nickname, worker.liveimg_url)
        return True

    def stop_recording(self, uid):
        worker = self.get_worker(uid)
        if not worker:
            return False
        worker.request_stop()
        return True

    def stop_all(self, wait_timeout=5.0):
        with self._lock:
            entries = list(self._tasks.values())
        for e in entries:
            e["worker"].request_stop()
        for e in entries:
            e["thread"].join(timeout=wait_timeout)
