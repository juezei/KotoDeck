"""B2 翻译任务队列持久化与重启续传（绝不落盘明文 API Key）。"""
import os
import threading
import time
import uuid

from core.common import load_json, save_json
import core.library.project as project_mod
from .translation_scope import queue_binding, snapshot

QUEUE_FILENAME = "_task_queue.json"
QUEUE_SCHEMA_VERSION = 1
MAX_QUEUE_ITEMS = 120
SECRET_KEYS = {"api_key", "webdav_pass", "fallback_cfg", "token"}


def _sanitize_payload(payload: dict | None) -> dict:
    """持久化前剥离密钥字段，重启续传时从当前配置动态读取密钥。"""
    clean = {}
    for k, v in (payload or {}).items():
        if k in SECRET_KEYS:
            continue
        clean[k] = v
    return clean


class TaskQueueStore:
    """持久化翻译队列存储：支持排队、运行状态追踪、预算暂停与重启后中断恢复续传。"""

    def __init__(self, queue_path: str | None = None):
        self._custom_path = queue_path
        self._lock = threading.Lock()
        self._recovered_paths: set[str] = set()

    @property
    def path(self) -> str:
        if self._custom_path:
            return self._custom_path
        from core.storage_paths import get_task_queue_path
        return get_task_queue_path(project_mod.PROJECTS_DIR)

    def _load_unlocked(self) -> list[dict]:
        p = self.path
        if not os.path.isfile(p):
            return []
        raw = load_json(p, {})
        if not isinstance(raw, dict):
            return []
        return [dict(x) for x in (raw.get("items") or []) if isinstance(x, dict) and x.get("id")]

    def _save_unlocked(self, items: list[dict]) -> None:
        p = self.path
        os.makedirs(os.path.dirname(p), exist_ok=True)
        # Keep active work resumable even when newer history fills the queue.
        active = [item for item in items if item.get('status') in ('running', 'queued', 'interrupted', 'paused_budget')]
        history = [item for item in items if item.get('status') not in ('running', 'queued', 'interrupted', 'paused_budget')]
        trimmed = active + history[max(0, len(items) - MAX_QUEUE_ITEMS):]
        save_json(p, {
            "schema_version": QUEUE_SCHEMA_VERSION,
            "updated_at": int(time.time()),
            "items": trimmed,
        })

    def recover_interrupted(self, *, force: bool = False) -> list[dict]:
        """进程重启后将上次未正常结束的 running 任务标记为 interrupted（可续传）。"""
        with self._lock:
            p = self.path
            if not force and p in self._recovered_paths:
                return []
            items = self._load_unlocked()
            changed = []
            now = int(time.time())
            for it in items:
                if it.get("status") == "running":
                    it["status"] = "interrupted"
                    it["pause_reason"] = it.get("pause_reason") or "服务重启导致任务中断，可点击续传从断点继续"
                    it["updated_at"] = now
                    changed.append(dict(it))
            if changed:
                self._save_unlocked(items)
            self._recovered_paths.add(p)
            return changed

    def enqueue(
        self,
        *,
        project_id: str,
        action: str,
        title: str,
        payload: dict | None = None,
        status: str = "queued",
        task_id: str = "",
        budget_limit_cny: float = 0.0,
    ) -> dict:
        self.recover_interrupted()
        payload = _sanitize_payload(payload)
        # Direct incremental callers bind here at creation. Never infer a missing scope at restart.
        if (action == 'translate' and 'translation_snapshot' not in payload
                and 'runtime_selection' not in payload and project_mod.project_dir_exists(project_id)):
            proj = project_mod.Project(project_id, must_exist=True)
            with proj.write_scope():
                payload['translation_snapshot'] = snapshot(proj)
        now = int(time.time())
        qid = f"q_{now}_{uuid.uuid4().hex[:6]}"
        item = {
            "id": qid,
            "project_id": str(project_id or ""),
            "action": str(action or "translate"),
            "title": str(title or action or "翻译任务"),
            "status": str(status or "queued"),
            "task_id": str(task_id or ""),
            "payload": payload,
            "budget_limit_cny": max(0.0, float(budget_limit_cny or 0.0)),
            "actual_cost_cny": 0.0,
            "actual_usage": {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0},
            "pause_reason": "",
            "error": "",
            "created_at": now,
            "updated_at": now,
        }
        item['scope_binding'] = queue_binding(item)
        with self._lock:
            items = self._load_unlocked()
            items.append(item)
            self._save_unlocked(items)
        return dict(item)

    def update(self, queue_id: str, **updates) -> dict | None:
        qid = str(queue_id or "").strip()
        if not qid:
            return None
        with self._lock:
            items = self._load_unlocked()
            target = next((x for x in items if x["id"] == qid), None)
            if not target:
                return None
            if "payload" in updates:
                updates["payload"] = _sanitize_payload(updates["payload"])
            target.update(updates)
            target["updated_at"] = int(time.time())
            self._save_unlocked(items)
            return dict(target)

    def get(self, queue_id: str) -> dict | None:
        qid = str(queue_id or "").strip()
        with self._lock:
            items = self._load_unlocked()
            target = next((x for x in items if x["id"] == qid), None)
            return dict(target) if target else None

    def list_items(self, *, project_id: str = "", include_finished: bool = False) -> list[dict]:
        self.recover_interrupted()
        with self._lock:
            items = self._load_unlocked()
        out = []
        for it in items:
            if project_id and it.get("project_id") != project_id:
                continue
            if not include_finished and it.get("status") in ("done", "cancelled"):
                continue
            out.append(dict(it))
        order = {"running": 0, "paused_budget": 1, "interrupted": 2, "queued": 3, "error": 4, "done": 5, "cancelled": 6}
        out.sort(key=lambda x: (order.get(x.get("status", ""), 9), -(x.get("updated_at") or 0)))
        return out

    def remove(self, queue_id: str, *, failed_start=False) -> bool:
        qid = str(queue_id or "").strip()
        with self._lock:
            items = self._load_unlocked()
            if not failed_start and any(x['id'] == qid and x.get('status') == 'running' for x in items):
                return False
            nxt = [x for x in items if x["id"] != qid]
            if len(nxt) == len(items):
                return False
            self._save_unlocked(nxt)
            return True


    def remove_project(self, project_id: str, *, check_path, write_json) -> None:
        pid = os.path.normcase(project_id)
        with self._lock:
            path = check_path(self.path)
            raw = load_json(path, {})
            items = raw.get("items") if isinstance(raw, dict) else None
            if not isinstance(items, list):
                return
            keep = [item for item in items if not isinstance(item, dict)
                    or os.path.normcase(str(item.get("project_id") or "")) != pid]
            if len(keep) != len(items):
                write_json(path, {**raw, "updated_at": int(time.time()), "items": keep})


DEFAULT_TASK_QUEUE = TaskQueueStore()
