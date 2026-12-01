from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services import targets
from app.services import lock_paint

router = APIRouter(tags=["拧表轨"])


class SlewTick(BaseModel):
    apply_ms: int = 500


def _panel_slews_list_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM slew_runs ORDER BY id DESC").fetchall()]


def _panel_slew_impl(ticket_id: int, body: SlewTick):
    with db(immediate=True) as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        if t["mode"] != "缓变":
            raise HTTPException(409, "本单不是缓变模式")
        rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        d = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
        source = conn.execute("SELECT * FROM sources WHERE id=?", (t["source_id"],)).fetchone()
        policy = targets.resolve_policy(dict(t), dict(rules) if rules else None)
        eff_target = targets.effective_target_ms(dict(t), dict(source) if source else None, policy)
        remain = eff_target - d["local_ms"]
        delta = body.apply_ms if remain >= 0 else -body.apply_ms
        if abs(delta) > abs(remain):
            delta = remain
        new_local = d["local_ms"] + delta
        new_remain = eff_target - new_local
        conn.execute("UPDATE devices SET local_ms=? WHERE id=?", (new_local, d["id"]))
        cur = conn.execute(
            "INSERT INTO slew_runs(ticket_id, rate_ppm, remain_ms, at, result) VALUES (?,?,?,?,?)",
            (ticket_id, rules["slew_rate_ppm"], new_remain, now_iso(), "拧表推进"),
        )
        ticket = dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())
        device = dict(conn.execute("SELECT * FROM devices WHERE id=?", (d["id"],)).fetchone())
        targets.write_ticket_projection(
            conn,
            targets.ticket_readout(
                ticket, dict(source) if source else None, device, dict(rules) if rules else None
            ),
        )
        return row_to_dict(conn.execute("SELECT * FROM slew_runs WHERE id=?", (cur.lastrowid,)).fetchone())

@router.post("/拧表/{ticket_id}")
def run_slew(ticket_id: int, body: SlewTick):
    out = _panel_slew_impl(ticket_id, body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return lock_paint.after_action(_sc, out)

@router.get("/拧表")
def list_slews():
    out = _panel_slews_list_impl()
    with db() as _sc:
        return lock_paint.overlay_overview(out, _sc)

