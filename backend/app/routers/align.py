from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services import targets
from app.services import lock_paint
from app.services import lock_paint_ledger
from app.services import lock_paint_panel

router = APIRouter(tags=["对读屏"])


def _panel_align_impl():
    with db(immediate=True) as conn:
        devices = [row_to_dict(r) for r in conn.execute("SELECT * FROM devices ORDER BY id").fetchall()]
        sources = [row_to_dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY id").fetchall()]
        raw_tickets = [row_to_dict(r) for r in conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC LIMIT 20").fetchall()]
        stamps = [row_to_dict(r) for r in conn.execute("SELECT * FROM write_stamps ORDER BY id DESC LIMIT 20").fetchall()]
        drifts = [row_to_dict(r) for r in conn.execute("SELECT * FROM drift_rows ORDER BY id DESC LIMIT 20").fetchall()]
        rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        rules = dict(rules) if rules else None
        source_by_id = {s["id"]: s for s in sources}
        device_by_id = {d["id"]: d for d in devices}
        tickets = []
        for t in raw_tickets:
            readout = targets.ticket_readout(
                t, source_by_id.get(t["source_id"]), device_by_id.get(t["device_id"]), rules
            )
            tickets.append(readout)
            if t["status"] == "在途":
                targets.write_ticket_projection(conn, readout)
        # 设备投影刷新（每个设备一行当前投影）。
        for d in devices:
            conn.execute(
                "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?) "
                "ON CONFLICT(kind, ref_id) DO UPDATE SET projection=excluded.projection, at=excluded.at",
                ("设备", d["id"], f"{d['name']}:{d['local_ms']}/{d['sync_state']}", now_iso()),
            )
        bucket = [row_to_dict(r) for r in conn.execute("SELECT * FROM align_bucket ORDER BY kind, ref_id").fetchall()]
        return {
            "设备": devices,
            "源钟": sources,
            "校时单": tickets,
            "写戳": stamps,
            "漂移": drifts,
            "投影桶": bucket,
            "钟规": rules,
        }

@router.get("/对读")
def align_view():
    out = _panel_align_impl()
    with db() as _sc:
        return lock_paint_panel.panel_align_overlay(lock_paint_ledger.shadow_align_counts(lock_paint.overlay_overview(out, _sc)), _sc)

