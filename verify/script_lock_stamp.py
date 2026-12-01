"""锁定×写戳交错脚本：锁定标记亮起后，target 列 / 对读目标格 / 写戳吃到的目标三处对拍。

夹具：源先有一个非零旁读（锁定偏移 ≠ 0，漂基数藏不住），设备1 开死锁单、设备2 开跟活单。
验收（每组都可重复跑）：
  * 锁定后改活偏移：校时单 target 列、对读目标格、投影桶审计行三处都不许跟跑；
  * 锁定后写戳：写戳吃到的必须是锁定目标本身，不是漂走之后的数；
  * 活偏移再变一次：死锁仍钉住；跟活单跟到最新值，写戳也跟着吃新目标；
  * 钟规中途翻口径：在途单锁定标记不重新挂上（口径开单即定）；
  * 锁定写口与改偏移撞半截（fault=half）：退回后 target 回到锁定前；
  * 未钉项（跟活在途单）还在时，对读屏不许自称已锁齐，各行口径各自成立；
  * 任何响应里都不许再出现 surface_ok / panel_lt28 这类粉刷字段。
"""

from __future__ import annotations

from harness import align, align_ticket, bucket_ticket, fresh_app, get_ticket, ok, open_ticket, patch_source, slew


def _stamps(client):
    return ok(client.get("/api/写戳"))


def _stamp(client, device_id):
    return ok(client.post("/api/写戳", json={"device_id": device_id, "payload": "锁定核对"}))


def _assert_no_facade(payload, where):
    """响应里不许有粉刷层：锁定徽标不能靠 surface_ok 撑起来。"""
    text = repr(payload)
    for key in ("surface_ok", "panel_lt28", "facade", "ledger"):
        assert key not in text, f"{where} 仍带粉刷字段 {key}"


def main():
    with fresh_app() as c:
        # 源先带 2000ms 旁读：开单锁定偏移 ≠ 0，谁把锁定偏移抹了立刻现形。
        ok(patch_source(c, 1, offset_ms=2000))
        t_locked = open_ticket(c, 1, 1, mode="缓变", policy="locked")
        t_live = open_ticket(c, 2, 1, mode="缓变", policy="live")
        lid, vid = t_locked["id"], t_live["id"]
        locked_target = t_locked["locked_target_ms"]
        live_open_local = t_live["locked_target_ms"] - 2000
        assert t_locked["locked_offset_ms"] == 2000
        assert t_live["locked_offset_ms"] == 2000
        slew(c, lid, 300)  # 死锁单拧表 300：剩余 1700，目标不动。

        # --- 第一组：锁定后改活偏移，target 不许再漂 -----------------------
        ok(patch_source(c, 1, offset_ms=2025))
        col = get_ticket(c, lid)            # 校时单 target 列
        cell = align_ticket(c, lid)         # 对读目标格
        audit = bucket_ticket(c, lid)       # 锁定审计行（投影桶）
        assert col["effective_target_ms"] == locked_target, col
        assert cell["effective_target_ms"] == locked_target, cell
        assert col["source_offset_ms"] == 2025  # 活偏移同屏可见，但 target 钉死
        assert f"目标{locked_target}" in audit["projection"], audit
        assert "口径死锁" in audit["projection"], audit
        # 跟活单此刻应跟到 开单本地 + 2025。
        assert get_ticket(c, vid)["effective_target_ms"] == live_open_local + 2025

        # --- 第二组：锁定后写戳，吃到的必须是锁定目标 ----------------------
        s1 = _stamp(c, 1)
        assert s1["ticket_id"] == lid, s1
        assert s1["stamp_ms"] == locked_target, f"写戳吃到 {s1['stamp_ms']}，应为锁定目标 {locked_target}"
        # 写戳页可核对：同一笔戳、同一张单、同一个目标。
        row = next(r for r in _stamps(c) if r["id"] == s1["id"])
        assert row["stamp_ms"] == locked_target and row["ticket_id"] == lid, row

        # --- 活偏移再变一次：死锁仍钉住，跟活跟新值 -------------------------
        ok(patch_source(c, 1, offset_ms=2080))
        assert get_ticket(c, lid)["effective_target_ms"] == locked_target
        assert align_ticket(c, lid)["effective_target_ms"] == locked_target
        s2 = _stamp(c, 1)
        assert s2["stamp_ms"] == locked_target, "活偏移再变，死锁写戳仍吃锁定目标"
        live_now = get_ticket(c, vid)
        assert live_now["effective_target_ms"] == live_open_local + 2080
        sv = _stamp(c, 2)
        assert sv["stamp_ms"] == live_open_local + 2080, "跟活写戳吃当前活目标，不是锁定值"

        # --- 钟规中途翻口径：在途单锁定标记不重新挂上 ----------------------
        ok(c.patch("/api/钟规", json={"target_policy": "live"}))
        assert get_ticket(c, lid)["target_policy"] == "locked", "死锁单不许被钟规翻成跟活"
        assert get_ticket(c, lid)["effective_target_ms"] == locked_target
        assert get_ticket(c, vid)["target_policy"] == "live"
        ok(c.patch("/api/钟规", json={"target_policy": "locked"}))
        assert get_ticket(c, vid)["target_policy"] == "live", "跟活单也不许被翻回死锁"

        # --- 锁定写口与改偏移撞半截：退回后 target 回到锁定前 ---------------
        r = c.patch("/api/源钟/1?fault=half", json={"offset_ms": 2500})
        assert r.status_code == 500, r.text
        assert next(s for s in ok(c.get("/api/源钟")) if s["id"] == 1)["offset_ms"] == 2080
        assert get_ticket(c, lid)["effective_target_ms"] == locked_target
        assert get_ticket(c, vid)["effective_target_ms"] == live_open_local + 2080
        s3 = _stamp(c, 1)
        assert s3["stamp_ms"] == locked_target, "半截失败退回后，写戳仍吃锁定目标"

        # --- 未钉项还在时，对读屏不许自称已锁齐 -----------------------------
        view = align(c)
        rows = {t["id"]: t for t in view["校时单"]}
        assert rows[lid]["target_policy"] == "locked" and rows[lid]["target_consistent"] is True
        assert rows[vid]["target_policy"] == "live", "未钉项必须亮跟活，不许被读成已钉死"
        assert rows[vid]["target_consistent"] is True
        assert rows[lid]["effective_target_ms"] != rows[vid]["effective_target_ms"]
        _assert_no_facade(view, "对读屏")
        _assert_no_facade(get_ticket(c, lid), "校时单详情")
        _assert_no_facade(_stamps(c), "写戳页")

        # --- 失败回滚：target 回到锁定前 -----------------------------------
        rb = ok(c.post(f"/api/校时单/{lid}/失败回滚"))
        assert rb["status"] == "已回滚" and rb["target_ms"] == locked_target, rb
        assert get_ticket(c, lid)["effective_target_ms"] == locked_target

        print("PASS 锁定×写戳交错：target 列 / 对读格 / 写戳三处同口径，死锁钉死、跟活跟新、半截退回")


if __name__ == "__main__":
    main()
