"""名称库编号归属检查。旧库的 RJ 列和独立编号映射均参与核对。"""


def external_id_key(source: str, external_id: str) -> str:
    return external_id.upper() if source == "dlsite" else external_id


def ids_for_work(conn, row) -> dict[str, set[str]]:
    registered = conn.execute(
        "SELECT source, external_id FROM catalog_external_ids WHERE game_id = ?", (row["id"],),
    )
    ids = {}
    for source, external_id in [("dlsite", row["rj_code"]), *registered]:
        source = source.strip().lower()
        external_id = external_id.strip()
        if source and external_id:
            ids.setdefault(source, set()).add(external_id_key(source, external_id))
    return ids


def id_owners(conn, source: str, external_id: str) -> set[str]:
    rows = conn.execute(
        """SELECT game_id, trim(external_id) FROM catalog_external_ids
           WHERE lower(trim(source)) = ? AND trim(external_id) = ? COLLATE NOCASE""",
        (source, external_id),
    )
    owners = {gid for gid, value in rows if source == "dlsite" or value == external_id}
    if source == "dlsite":
        owners.update(row[0] for row in conn.execute(
            "SELECT id FROM catalog_games WHERE trim(rj_code) = ? COLLATE NOCASE", (external_id,),
        ))
    return owners


def identity_conflicts(conn, row, ids: dict[str, set[str]]) -> list[dict]:
    conflicts = []
    for source, values in sorted(ids.items()):
        others = set()
        for value in values:
            others.update(id_owners(conn, source, value) - {row["id"]})
        if len(values) > 1 or others:
            conflicts.append({
                "source": source, "external_ids": sorted(values), "other_work_ids": sorted(others),
            })
    return conflicts


def list_conflicts(conn) -> list[dict]:
    """仅返回核查信息，避免将有歧义的译名或图片用作可选候选。"""
    result = []
    for row in conn.execute("SELECT id, canonical_title, rj_code FROM catalog_games ORDER BY id"):
        conflicts = identity_conflicts(conn, row, ids_for_work(conn, row))
        if conflicts:
            result.append({"id": row["id"], "canonical_title": row["canonical_title"], "conflicts": conflicts})
    return result


def search_ids(conn, query: str, normalized: str, rj: str):
    # 过滤冲突后再计入上限，防止同名的正常记录被污染行挤掉。
    if rj:
        yield from sorted(id_owners(conn, "dlsite", rj))
    if normalized:
        for row in conn.execute("SELECT game_id FROM catalog_aliases WHERE norm_key = ?", (normalized,)):
            yield row[0]
    if len(query) >= 4:
        like = f"%{query}%"
        for row in conn.execute(
            """SELECT id FROM catalog_games
               WHERE canonical_title LIKE ? OR title_zh LIKE ? OR developer LIKE ? OR rj_code LIKE ?
               ORDER BY updated_at DESC""",
            (like, like, like, like),
        ):
            yield row[0]
        for row in conn.execute("SELECT game_id FROM catalog_aliases WHERE alias LIKE ?", (like,)):
            yield row[0]
