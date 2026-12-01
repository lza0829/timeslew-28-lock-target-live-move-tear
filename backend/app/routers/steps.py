from __future__ import annotations
from fastapi import APIRouter, HTTPException
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services import targets
from app.services import lock_paint

router = APIRouter(tags=["拨表轨"])


def _panel_steps_list_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM step_runs ORDER BY id DESC").fetchall()]


def _panel_step_impl(ticket_id: int):
    with db(immediate=True) as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        if t["mode"] != "步进":
            raise HTTPException(409, "本单不是步进模式")
        rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        source = conn.execute("SELECT * FROM sources WHERE id=?", (t["source_id"],)).fetchone()
        d = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
        policy = targets.resolve_policy(dict(t), dict(rules) if rules else None)
        after = targets.effective_target_ms(dict(t), dict(source) if source else None, policy)
        before = d["local_ms"]
        conn.execute("UPDATE devices SET local_ms=?, drift_ppm=? WHERE id=?", (after, 0, d["id"]))
        cur = conn.execute(
            "INSERT INTO step_runs(ticket_id, before_ms, after_ms, at, result) VALUES (?,?,?,?,?)",
            (ticket_id, before, after, now_iso(), "步进完成"),
        )
        ticket = dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())
        device = dict(conn.execute("SELECT * FROM devices WHERE id=?", (d["id"],)).fetchone())
        targets.write_ticket_projection(
            conn,
            targets.ticket_readout(
                ticket, dict(source) if source else None, device, dict(rules) if rules else None
            ),
        )
        return row_to_dict(conn.execute("SELECT * FROM step_runs WHERE id=?", (cur.lastrowid,)).fetchone())

@router.post("/拨表/{ticket_id}")
def run_step(ticket_id: int):
    out = _panel_step_impl(ticket_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return lock_paint.after_action(_sc, out)

@router.get("/拨表")
def list_steps():
    out = _panel_steps_list_impl()
    with db() as _sc:
        return lock_paint.overlay_overview(out, _sc)

