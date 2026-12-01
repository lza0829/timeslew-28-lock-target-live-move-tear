from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services import targets
from app.services import lock_paint

router = APIRouter(tags=["校时单"])


class OpenSync(BaseModel):
    device_id: int
    source_id: int
    mode: str = Field(description="步进 或 缓变")
    target_policy: str | None = Field(default=None, description="locked 死锁 / live 跟活，缺省读钟规")


def _rules(conn):
    return conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()


def _readout_page(conn, rows):
    rules = _rules(conn)
    out = []
    for t in rows:
        t = dict(t)
        source = conn.execute("SELECT * FROM sources WHERE id=?", (t["source_id"],)).fetchone()
        device = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
        out.append(targets.ticket_readout(t, dict(source) if source else None, dict(device) if device else None, dict(rules) if rules else None))
    return out


def _panel_tickets_impl():
    with db() as conn:
        rows = conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC").fetchall()
        return _readout_page(conn, rows)


@router.get("/校时单/{ticket_id}")
def get_ticket(ticket_id: int):
    with db() as conn:
        rows = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchall()
        if not rows:
            raise HTTPException(404, "校时单不存在")
        return _readout_page(conn, rows)[0]


def _panel_open_impl(body: OpenSync):
    if body.mode not in ("步进", "缓变"):
        raise HTTPException(400, "mode 只能是 步进 或 缓变")
    with db(immediate=True) as conn:
        rules = _rules(conn)
        policy = body.target_policy or (rules["target_policy"] if rules else "locked")
        if policy not in targets.POLICIES:
            raise HTTPException(400, "target_policy 只能是 locked 或 live")
        device = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        source = conn.execute("SELECT * FROM sources WHERE id=?", (body.source_id,)).fetchone()
        if not device or not source:
            raise HTTPException(404, "设备或源钟不存在")
        if not source["reachable"]:
            raise HTTPException(409, "源钟不可达")
        open_n = conn.execute(
            "SELECT COUNT(*) AS c FROM sync_tickets WHERE device_id=? AND status='在途'",
            (body.device_id,),
        ).fetchone()["c"]
        if open_n:
            raise HTTPException(409, "该设备已有在途校时单")
        # 开单时刻：本地钟按旁读偏移拉齐。两种口径都从同一锁定值起步，
        # 之后只有 live 会随旁读偏移重算。
        offset_at_open = source["offset_ms"]
        target = device["local_ms"] + offset_at_open
        cur = conn.execute(
            """
            INSERT INTO sync_tickets(
                device_id, source_id, mode, status, target_ms, locked_offset_ms,
                locked_target_ms, target_policy, opened_at, detail
            )
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                body.device_id,
                body.source_id,
                body.mode,
                "在途",
                target,
                offset_at_open,
                target,
                policy,
                now_iso(),
                f"开单模式={body.mode} 口径={targets.POLICY_LABELS[policy]}",
            ),
        )
        tid = cur.lastrowid
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("校时中", body.device_id))
        ticket = dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (tid,)).fetchone())
        targets.write_ticket_projection(
            conn, targets.ticket_readout(ticket, dict(source), dict(device), dict(rules))
        )
        return targets.ticket_readout(ticket, dict(source), dict(device), dict(rules))


def _panel_close_impl(ticket_id: int):
    with db(immediate=True) as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=? WHERE id=?",
            ("已收口", now_iso(), ticket_id),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        rules = _rules(conn)
        source = conn.execute("SELECT * FROM sources WHERE id=?", (t["source_id"],)).fetchone()
        device = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
        ticket = dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())
        targets.write_ticket_projection(
            conn, targets.ticket_readout(ticket, dict(source), dict(device), dict(rules))
        )
        return targets.ticket_readout(ticket, dict(source), dict(device), dict(rules))


def _panel_rollback_impl(ticket_id: int):
    """失败回滚：目标/旁读刷新半截失败时，整单回到开单锁定口径。

    在途单回滚后，target 复位到 ``locked_target_ms``，设备状态回空闲，
    ``locked_*`` 原值保留供审计；全程单事务，半截失败不会落库。
    """
    with db(immediate=True) as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "仅在途单可回滚")
        # 回到改前：target 回到开单锁定目标，旁读与设备钟不动。
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=?, target_ms=?, detail=? WHERE id=?",
            (
                "已回滚",
                now_iso(),
                t["locked_target_ms"] if t["locked_target_ms"] is not None else t["target_ms"],
                (t["detail"] or "") + " | 失败回滚",
                ticket_id,
            ),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        rules = _rules(conn)
        source = conn.execute("SELECT * FROM sources WHERE id=?", (t["source_id"],)).fetchone()
        device = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
        ticket = dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())
        targets.write_ticket_projection(
            conn, targets.ticket_readout(ticket, dict(source), dict(device), dict(rules))
        )
        return targets.ticket_readout(ticket, dict(source), dict(device), dict(rules))

@router.post("/校时单")
def open_ticket(body: OpenSync):
    out = _panel_open_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return lock_paint.after_action(_sc, out)

@router.get("/校时单")
def list_tickets():
    out = _panel_tickets_impl()
    with db() as _sc:
        return lock_paint.overlay_overview(out, _sc)

@router.post("/校时单/{ticket_id}/收口")
def close_ticket(ticket_id: int):
    out = _panel_close_impl(ticket_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return lock_paint.after_action(_sc, out)

@router.post("/校时单/{ticket_id}/失败回滚")
def rollback_ticket(ticket_id: int):
    out = _panel_rollback_impl(ticket_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return lock_paint.after_action(_sc, out)

