"""B4 译文版本历史、来源追溯、版本对比与单句/整批撤销（项目独立 history.db，不改动 cache.db schema）。"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from difflib import SequenceMatcher
import os
import sqlite3
import time
import uuid

from core.library.project_cache import get_cache_lock

HISTORY_DB_FILENAME = "history.db"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS batches (
    batch_id TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    label TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    entry_count INTEGER NOT NULL DEFAULT 0,
    undone INTEGER NOT NULL DEFAULT 0,
    undone_at INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    src TEXT NOT NULL,
    old_dst TEXT,
    new_dst TEXT NOT NULL,
    old_source TEXT DEFAULT '',
    new_source TEXT DEFAULT '',
    old_status TEXT DEFAULT '',
    new_status TEXT DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_revisions_src ON revisions(src, id DESC);
CREATE INDEX IF NOT EXISTS idx_revisions_batch ON revisions(batch_id, id DESC);
"""


def history_db_path(proj) -> str:
    return os.path.join(proj.dir, HISTORY_DB_FILENAME)


@contextmanager
def _connect_history(proj):
    db_path = history_db_path(proj)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=20.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(_SCHEMA_SQL)
        with conn:
            yield conn
    finally:
        conn.close()


@contextmanager
def history_with_cache(proj):
    """将词库与历史写入置于同一 SQLite 事务，任一步失败一起回滚。"""
    with get_cache_lock(proj.id), _connect_history(proj) as conn:
        proj.cache_store._ensure_init()
        conn.execute("ATTACH DATABASE ? AS dict_db", (proj.cache_db_path,))
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def record_batch_revisions(
    proj,
    changes: list[dict],
    *,
    action: str = "edit",
    label: str = "",
    source: str = "manual",
    conn=None,
) -> str:
    """记录单句或整批修改的前后版本快照，返回 batch_id。无有效变更时返回空字符串。"""
    clean_rows = []
    for ch in changes or []:
        if not isinstance(ch, dict):
            continue
        src = ch.get("src")
        new_dst = ch.get("new_dst")
        if not isinstance(src, str) or not src or not isinstance(new_dst, str):
            continue
        old_dst = ch.get("old_dst")
        if old_dst is not None and not isinstance(old_dst, str):
            old_dst = str(old_dst)
        if old_dst == new_dst and (ch.get("old_status") == ch.get("new_status")):
            continue
        clean_rows.append((
            src,
            old_dst,
            new_dst,
            str(ch.get("old_source") or ""),
            str(ch.get("new_source") or source),
            str(ch.get("old_status") or ""),
            str(ch.get("new_status") or "auto"),
        ))
    if not clean_rows:
        return ""

    now = int(time.time())
    batch_id = f"rev_{now}_{uuid.uuid4().hex[:6]}"
    lbl = (label or action or "词库修改").strip()

    with get_cache_lock(proj.id):
        with (nullcontext(conn) if conn is not None else _connect_history(proj)) as conn:
            conn.execute(
                "INSERT INTO batches (batch_id, action, label, source, created_at, entry_count) VALUES (?, ?, ?, ?, ?, ?)",
                (batch_id, str(action or "edit"), lbl, str(source or "manual"), now, len(clean_rows)),
            )
            conn.executemany(
                """
                INSERT INTO revisions
                (batch_id, src, old_dst, new_dst, old_source, new_source, old_status, new_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [(batch_id, *row, now) for row in clean_rows],
            )
    return batch_id


def get_entry_history(proj, src: str, *, limit: int = 50) -> dict:
    """查询单句译文的完整版本历史与当前来源。"""
    key = str(src or "")
    if not key:
        return {"src": "", "current": None, "revisions": []}
    with get_cache_lock(proj.id):
        cur_dst = proj.get_cached(key)
        meta_map = proj.get_cache_meta() if cur_dst is not None else {}
        cur_meta = meta_map.get(key) or {}
        current = (
            {
                "dst": cur_dst,
                "source": cur_meta.get("source", "imported"),
                "status": cur_meta.get("status", "auto"),
                "updated_at": int(cur_meta.get("updated_at") or 0),
            }
            if cur_dst is not None
            else None
        )
        if not os.path.isfile(history_db_path(proj)):
            return {"src": key, "current": current, "revisions": []}
        with _connect_history(proj) as conn:
            rows = conn.execute(
                """
                SELECT r.id, r.batch_id, r.old_dst, r.new_dst, r.old_source, r.new_source,
                       r.old_status, r.new_status, r.created_at, b.action, b.label, b.undone
                FROM revisions r
                LEFT JOIN batches b ON b.batch_id = r.batch_id
                WHERE r.src = ?
                ORDER BY r.id DESC
                LIMIT ?
                """,
                (key, max(1, int(limit or 50))),
            ).fetchall()

    revisions = [
        {
            "rev_id": int(r[0]),
            "batch_id": r[1],
            "old_dst": r[2],
            "new_dst": r[3],
            "old_source": r[4] or "",
            "new_source": r[5] or "",
            "old_status": r[6] or "",
            "new_status": r[7] or "",
            "created_at": int(r[8] or 0),
            "action": r[9] or "",
            "batch_label": r[10] or "",
            "batch_undone": bool(r[11]),
        }
        for r in rows
    ]
    return {"src": key, "current": current, "revisions": revisions}


def compute_text_diff(old_text: str, new_text: str) -> list[dict]:
    """计算两段译文的细粒度差异片段（equal / delete / insert / replace）。"""
    a, b = str(old_text or ""), str(new_text or "")
    sm = SequenceMatcher(None, a, b)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        ops.append({
            "op": tag,
            "old": a[i1:i2],
            "new": b[j1:j2],
        })
    return ops


def diff_entry_versions(proj, src: str, from_rev_id: int | None = None, to_rev_id: int | None = None) -> dict:
    """对比单句两个修订版本之间的译文差异；默认对比最新一次修改的 old_dst 与 new_dst。"""
    hist = get_entry_history(proj, src, limit=200)
    revs = hist["revisions"]
    if not revs:
        raise ValueError("该词条暂无版本历史记录")
    by_id = {r["rev_id"]: r for r in revs}

    if from_rev_id is not None and to_rev_id is not None:
        r_from = by_id.get(int(from_rev_id))
        r_to = by_id.get(int(to_rev_id))
        if not r_from or not r_to:
            raise ValueError("指定的修订版本不存在")
        from_dst = r_from["new_dst"]
        to_dst = r_to["new_dst"]
        from_meta = {"rev_id": r_from["rev_id"], "source": r_from["new_source"], "created_at": r_from["created_at"]}
        to_meta = {"rev_id": r_to["rev_id"], "source": r_to["new_source"], "created_at": r_to["created_at"]}
    else:
        latest = revs[0]
        from_dst = latest["old_dst"] or ""
        to_dst = latest["new_dst"] or ""
        from_meta = {"rev_id": None, "source": latest["old_source"], "created_at": 0}
        to_meta = {"rev_id": latest["rev_id"], "source": latest["new_source"], "created_at": latest["created_at"]}

    return {
        "src": src,
        "from": from_meta,
        "to": to_meta,
        "from_dst": from_dst,
        "to_dst": to_dst,
        "changed": from_dst != to_dst,
        "ops": compute_text_diff(from_dst, to_dst),
    }


def list_history_batches(proj, *, limit: int = 50, include_undone: bool = True) -> list[dict]:
    """列出项目的整批修改历史（按时间倒序）。"""
    if not os.path.isfile(history_db_path(proj)):
        return []
    with get_cache_lock(proj.id):
        with _connect_history(proj) as conn:
            if include_undone:
                rows = conn.execute(
                    """
                    SELECT batch_id, action, label, source, created_at, entry_count, undone, undone_at
                    FROM batches ORDER BY created_at DESC, rowid DESC LIMIT ?
                    """,
                    (max(1, int(limit or 50)),),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT batch_id, action, label, source, created_at, entry_count, undone, undone_at
                    FROM batches WHERE undone = 0 ORDER BY created_at DESC, rowid DESC LIMIT ?
                    """,
                    (max(1, int(limit or 50)),),
                ).fetchall()
    return [
        {
            "batch_id": r[0],
            "action": r[1],
            "label": r[2],
            "source": r[3],
            "created_at": int(r[4] or 0),
            "entry_count": int(r[5] or 0),
            "undone": bool(r[6]),
            "undone_at": int(r[7] or 0),
        }
        for r in rows
    ]


def _restore_single_key(proj, src: str, dst: str | None, source: str, status: str) -> None:
    if dst is None or dst == "":
        cache = proj.load_cache()
        if src in cache:
            cache.pop(src, None)
            proj.save_cache(cache)
    else:
        proj.update_cache(
            {src: dst},
            source=source or "imported",
            status=status or "auto",
            respect_locked=False,
            return_dict=False,
        )


def undo_entry_revision(proj, src: str, *, to_rev_id: int | None = None) -> dict:
    """撤销单句修改：未指定 to_rev_id 时撤销最近一次修改，指定时回滚至目标修订版。"""
    key = str(src or "")
    if not key:
        raise ValueError("缺少要撤销的原文 src")
    with get_cache_lock(proj.id):
        hist = get_entry_history(proj, key, limit=200)
        revs = hist["revisions"]
        if not revs:
            raise ValueError("该词条没有可撤销的历史记录")

        cur_info = hist["current"] or {}
        cur_dst = cur_info.get("dst")
        cur_src_tag = cur_info.get("source", "")
        cur_st = cur_info.get("status", "")

        if to_rev_id is not None:
            target = next((r for r in revs if r["rev_id"] == int(to_rev_id)), None)
            if not target:
                raise ValueError(f"未找到修订版本：{to_rev_id}")
            restored_dst = target["new_dst"]
            restored_source = target["new_source"] or "manual"
            restored_status = target["new_status"] or "auto"
            label = f"恢复单句至版本 #{target['rev_id']}"
        else:
            latest = revs[0]
            restored_dst = latest["old_dst"]
            restored_source = latest["old_source"] or "imported"
            restored_status = latest["old_status"] or "auto"
            label = f"撤销单句修改（原批次 {latest['batch_id']}）"

        _restore_single_key(proj, key, restored_dst, restored_source, restored_status)
        undo_batch_id = record_batch_revisions(
            proj,
            [{
                "src": key,
                "old_dst": cur_dst,
                "new_dst": restored_dst or "",
                "old_source": cur_src_tag,
                "new_source": restored_source if restored_dst else "",
                "old_status": cur_st,
                "new_status": restored_status if restored_dst else "",
            }],
            action="undo_entry",
            label=label,
            source="undo",
        )
        return {
            "ok": True,
            "src": key,
            "restored_dst": restored_dst or "",
            "removed": not bool(restored_dst),
            "undo_batch_id": undo_batch_id,
        }


def undo_history_batch(proj, batch_id: str) -> dict:
    """整批撤销指定批次的全部修改（逆序还原每句的 old_dst / source / status）。"""
    bid = str(batch_id or "").strip()
    if not bid:
        raise ValueError("缺少 batch_id")
    if not os.path.isfile(history_db_path(proj)):
        raise ValueError(f"未找到批次记录：{bid}")

    with get_cache_lock(proj.id):
        with _connect_history(proj) as conn:
            brow = conn.execute(
                "SELECT batch_id, label, undone, action FROM batches WHERE batch_id = ?",
                (bid,),
            ).fetchone()
            if not brow:
                raise ValueError(f"未找到批次记录：{bid}")
            if brow[2]:
                raise ValueError(f"批次 {bid} 已撤销，无需重复操作")
            rev_rows = conn.execute(
                """
                SELECT src, old_dst, new_dst, old_source, old_status
                FROM revisions WHERE batch_id = ? ORDER BY id DESC
                """,
                (bid,),
            ).fetchall()

        if brow[3] == "tm_reuse":
            return _undo_memory(proj, bid, brow[1], rev_rows)
        cur_cache = proj.load_cache()
        cur_meta = proj.get_cache_meta()
        restored_cnt = 0
        removed_cnt = 0
        audit_changes = []

        for src, old_dst, _new_dst, old_source, old_status in rev_rows:
            prev_cur_dst = cur_cache.get(src)
            prev_cur_meta = cur_meta.get(src) or {}
            _restore_single_key(proj, src, old_dst, old_source or "imported", old_status or "auto")
            if old_dst:
                restored_cnt += 1
            else:
                removed_cnt += 1
            audit_changes.append({
                "src": src,
                "old_dst": prev_cur_dst,
                "new_dst": old_dst or "",
                "old_source": prev_cur_meta.get("source", ""),
                "new_source": old_source if old_dst else "",
                "old_status": prev_cur_meta.get("status", ""),
                "new_status": old_status if old_dst else "",
            })

        now = int(time.time())
        with _connect_history(proj) as conn:
            conn.execute("UPDATE batches SET undone = 1, undone_at = ? WHERE batch_id = ?", (now, bid))

        undo_batch_id = record_batch_revisions(
            proj,
            audit_changes,
            action="undo_batch",
            label=f"整批撤销：{brow[1]}",
            source="undo",
        )
        return {
            "ok": True,
            "batch_id": bid,
            "restored": restored_cnt,
            "removed": removed_cnt,
            "total": len(rev_rows),
            "undo_batch_id": undo_batch_id,
        }


def _undo_memory(proj, bid, label, rows):
    changes = []
    now = int(time.time())
    removed = 0
    with history_with_cache(proj) as conn:
        for src, old_dst, new_dst, old_source, old_status in rows:
            current = conn.execute(
                "SELECT dst, source, status FROM dict_db.entries WHERE src=?", (src,)
            ).fetchone()
            if not current or current[0] != new_dst or current[2] == "locked" or current[1].split(":")[0] != "tm":
                continue
            if old_dst is None:
                conn.execute("DELETE FROM dict_db.entries WHERE src=?", (src,))
                removed += 1
            else:
                conn.execute("UPDATE dict_db.entries SET dst=?, source=?, status=?, updated_at=? WHERE src=?",
                             (old_dst, old_source, old_status, now, src))
            changes.append({"src": src, "old_dst": new_dst, "old_source": current[1], "old_status": current[2],
                            "new_dst": old_dst or "", "new_source": old_source, "new_status": old_status})
        undo_id = record_batch_revisions(proj, changes, action="undo_batch", label=f"整批撤销：{label}",
                                         source="undo", conn=conn)
        conn.execute("UPDATE batches SET undone=1, undone_at=? WHERE batch_id=?", (now, bid))
    return {"ok": True, "batch_id": bid, "restored": len(changes) - removed, "removed": removed,
            "skipped": len(rows) - len(changes), "total": len(rows), "undo_batch_id": undo_id}
