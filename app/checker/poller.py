#!/usr/bin/python
# coding=utf-8
"""ThreadPoolExecutor concurrent live poller."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import time


class LivePoller:
    def __init__(self, db, api_client, recorder_manager, max_workers=8):
        self.db = db
        self.api = api_client
        self.manager = recorder_manager
        self.max_workers = max(1, int(max_workers))

    def poll_once(self, group_name="all"):
        members = self.db.list_members(group_name=group_name)
        if not members:
            return {"elapsed": 0.0, "members": [], "newly_live": []}

        t0 = time.time()
        results = {}
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            fut_map = {pool.submit(self.api.get_live_info, m["uid"]): m for m in members}
            for fut in as_completed(fut_map):
                m = fut_map[fut]
                uid = m["uid"]
                try:
                    info = fut.result()
                except Exception:
                    info = None
                results[uid] = info

        snapshot = []
        newly_live = []
        for m in members:
            uid = m["uid"]
            info = results.get(uid)
            is_live = bool(info and info.is_live)
            nickname = (info.nickname if info and info.nickname else m.get("nickname", "")) or uid
            liveimg_url = info.liveimg_url if info and info.liveimg_url else m.get("liveimg_url", "")
            avatar_url = info.avatar_url if info and info.avatar_url else m.get("avatar_url", "")

            if info and (info.nickname or info.liveimg_url or info.avatar_url or is_live):
                self.db.update_member_live_meta(
                    uid, nickname=nickname, avatar_url=avatar_url, liveimg_url=liveimg_url, is_live=is_live
                )

            if m.get("group_name") == "akb48ttp":
                if is_live and getattr(info, "session_id", ""):
                    self.db.upsert_live_session(
                        session_id=info.session_id,
                        uid=uid,
                        nickname=nickname,
                        title=getattr(info, "title", ""),
                        liveimg_url=liveimg_url,
                        cdn_id=getattr(info, "cdn_id", 0),
                        hotvalue=getattr(info, "hotvalue", 0),
                    )
                elif info is not None and not is_live:
                    self.db.close_member_active_sessions(uid)

            is_rec = self.manager.is_recording(uid)
            if is_live and bool(m.get("auto_record")) and not is_rec:
                if self.manager.start_recording(uid, initial_info=info):
                    is_rec = True
                    newly_live.append({"uid": uid, "nickname": nickname, "liveimg_url": liveimg_url})

            snapshot.append({
                "uid": uid,
                "nickname": nickname,
                "group_name": m.get("group_name", "akb48ttp"),
                "auto_record": bool(m.get("auto_record")),
                "is_live": is_live,
                "is_recording": is_rec,
                "liveimg_url": liveimg_url,
                "last_live_at": m.get("last_live_at", ""),
            })

        return {
            "elapsed": round(time.time() - t0, 2),
            "members": snapshot,
            "newly_live": newly_live,
        }
