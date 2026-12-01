"""在途单 target 的唯一口径。

只有一刀：``target_policy``

* ``locked``（死锁开单）：target 在开单那一刻钉死。
  旁读 offset 后来怎么改都**不**动本单 target / 剩余。
* ``live``（跟活旁读）：target = 开单本地钟 + 当前旁读 offset。
  旁读 offset 一改，本单 target / 拧表剩余立刻跟新偏移走。

口径在开单时写入 ``sync_tickets.target_policy``，读侧一律走这里，
不在路由里各算各的。``locked_target_ms`` / ``locked_offset_ms`` 永远保留
开单时的原始锁定值，供审计同屏对照。
"""

from __future__ import annotations

from app.services.common import now_iso

POLICIES = ("locked", "live")
POLICY_LABELS = {"locked": "死锁", "live": "跟活"}


def resolve_policy(ticket, rules) -> str:
    policy = (ticket["target_policy"] if ticket is not None else None) or None
    if policy not in POLICIES:
        policy = (rules["target_policy"] if rules is not None else None) or "locked"
    return policy if policy in POLICIES else "locked"


def _open_local_ms(ticket: dict) -> int:
    """开单那一瞬的本地钟读数；由锁定值反推，不依赖当前设备钟。"""
    locked_target = ticket.get("locked_target_ms")
    locked_offset = ticket.get("locked_offset_ms")
    if locked_target is None:
        locked_target = ticket.get("target_ms") or 0
    if locked_offset is None:
        locked_offset = 0
    return locked_target - locked_offset


def effective_target_ms(ticket: dict, source: dict | None, policy: str | None = None) -> int:
    """按口径给出本单此刻的 target。"""
    policy = policy or ticket.get("target_policy") or "locked"
    locked = ticket.get("locked_target_ms")
    if locked is None:
        locked = ticket.get("target_ms")
    if policy == "live" and source is not None:
        return _open_local_ms(ticket) + source["offset_ms"]
    return locked


def ticket_readout(ticket, source, device, rules) -> dict:
    """给读侧的一份自洽读数：目标、剩余、口径、锁定值、活偏移全都同屏。"""
    policy = resolve_policy(ticket, rules)
    eff = effective_target_ms(ticket, source, policy)
    offset = source["offset_ms"] if source else None
    locked_target = ticket.get("locked_target_ms")
    if locked_target is None:
        locked_target = ticket["target_ms"]
    locked_offset = ticket.get("locked_offset_ms") or 0
    # 独立推导「跟活应得值」：锁定目标 + 偏移变化量，不复用 effective 的算式，
    # 这样 target_consistent 是一次真复核而不是同义反复。
    live_target = locked_target + (offset - locked_offset) if offset is not None else eff
    local_ms = device["local_ms"] if device else 0
    return {
        **ticket,
        "target_policy": policy,
        "policy_label": POLICY_LABELS[policy],
        "locked_target_ms": locked_target,
        "effective_target_ms": eff,
        "remain_ms": eff - local_ms,
        "source_offset_ms": offset,
        "live_target_ms": live_target,
        "source_bound": bool(source and ticket["source_id"] == source["id"]),
        # 跟活时 target 应等于「锁定目标 + 偏移变化」；死锁时 target 应等于锁定值。
        "target_consistent": (
            eff == live_target if policy == "live" else eff == locked_target
        ),
        "device_local_ms": local_ms,
    }


def write_ticket_projection(conn, readout: dict) -> None:
    projection = (
        f"{readout['status']}/{readout['mode']}"
        f"/口径{readout['policy_label']}"
        f"/目标{readout['effective_target_ms']}"
        f"/剩余{readout['remain_ms']}"
    )
    conn.execute(
        """
        INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)
        ON CONFLICT(kind, ref_id) DO UPDATE SET projection=excluded.projection, at=excluded.at
        """,
        ("校时单", readout["id"], projection, now_iso()),
    )


def recompute_live_target(conn, ticket, rules) -> dict | None:
    """跟活单：把 target_ms 拉齐到「开单本地 + 当前旁读 offset」。"""
    policy = resolve_policy(ticket, rules)
    if policy != "live":
        return None
    source = conn.execute("SELECT * FROM sources WHERE id=?", (ticket["source_id"],)).fetchone()
    if not source:
        return None
    new_target = effective_target_ms(dict(ticket), dict(source), policy)
    if new_target != ticket["target_ms"]:
        conn.execute("UPDATE sync_tickets SET target_ms=? WHERE id=?", (new_target, ticket["id"]))
    return {"id": ticket["id"], "target_ms": new_target, "source_id": ticket["source_id"]}
