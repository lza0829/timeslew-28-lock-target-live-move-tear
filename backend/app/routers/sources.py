from __future__ import annotations
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from app.db import db
from app.services.common import row_to_dict
from app.services import targets
from app.services import lock_paint

router = APIRouter(tags=["源钟旁读"])


class SourcePatch(BaseModel):
    reachable: int | None = None
    offset_ms: int | None = None
    weight: int | None = None


def _panel_sources_list_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY id").fetchall()]


def _panel_source_impl(
    source_id: int,
    body: SourcePatch,
    fault: str | None = Query(default=None, description="自测接缝：half = 写完旁读、拉齐在途单前失败"),
):
    # 单事务（IMMEDIATE）：旁读、跟活单 target、投影要么全落，要么全不落。
    # 半截失败时调用方看到 500，但读回来仍是改前读数。
    with db(immediate=True) as conn:
        row = conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(404, "源钟不存在")
        reachable = body.reachable if body.reachable is not None else row["reachable"]
        offset_ms = body.offset_ms if body.offset_ms is not None else row["offset_ms"]
        weight = body.weight if body.weight is not None else row["weight"]
        offset_changed = offset_ms != row["offset_ms"]
        conn.execute(
            "UPDATE sources SET reachable=?, offset_ms=?, weight=? WHERE id=?",
            (reachable, offset_ms, weight, source_id),
        )
        if fault == "half" and offset_changed:
            # 旁读已改，但跟活单还没拉齐：抛错让事务整体回滚，回到改前。
            raise HTTPException(500, "演练：旁读已写、在途目标刷新半截失败，事务回滚")
        # 只有绑在本源、且口径为「跟活」的在途单跟新偏移走；
        # 死锁单、以及绑别的源的单，一律不被这次旁读改动误伤。
        rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        source = row_to_dict(conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone())
        if offset_changed:
            open_live = conn.execute(
                "SELECT * FROM sync_tickets WHERE status='在途' AND source_id=?",
                (source_id,),
            ).fetchall()
            for t in open_live:
                t = dict(t)
                if targets.resolve_policy(t, dict(rules) if rules else None) != "live":
                    continue
                new_target = targets.effective_target_ms(t, source, "live")
                conn.execute("UPDATE sync_tickets SET target_ms=? WHERE id=?", (new_target, t["id"]))
                t["target_ms"] = new_target
                device = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
                targets.write_ticket_projection(
                    conn,
                    targets.ticket_readout(
                        t, source, dict(device) if device else None, dict(rules) if rules else None
                    ),
                )
        return source

@router.patch("/源钟/{source_id}")
def patch_source(
    source_id: int,
    body: SourcePatch,
    fault: str | None = Query(default=None, description="自测接缝：half = 写完旁读、拉齐在途单前失败"),
):
    out = _panel_source_impl(source_id, body, fault, description)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return lock_paint.after_action(_sc, out)

@router.get("/源钟")
def list_sources():
    out = _panel_sources_list_impl()
    with db() as _sc:
        return lock_paint.overlay_overview(out, _sc)

