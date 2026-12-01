"""锁活分叉断言 + 各验收路径。

运行：.venv/bin/python verify/test_lock_live.py
覆盖：
  1. 先开单再拧旁读（死锁 vs 跟活，target/剩余/对读投影分叉）
  2. 先拧旁读再开单对照（两条路径回到同一目标）
  3. 双人并发改偏移与拧表
  4. 半截脏目标回滚（fault=half，读数回到改前；显式回滚回到锁定目标）
  5. 一源锁单、另一源旁读拧花不误伤
  6. 跟活口径下对读目标跳新值
  7. 死锁连续两次拧旁读不跳
"""

from __future__ import annotations

import threading

from harness import (
    align_ticket,
    bucket_ticket,
    fresh_app,
    get_ticket,
    ok,
    open_ticket,
    patch_source,
    slew,
)


def _device(client, did):
    return ok(client.get(f"/api/设备/{did}"))


def _source(client, sid):
    rows = ok(client.get("/api/源钟"))
    return next(s for s in rows if s["id"] == sid)


# 1. 锁活分叉主断言 -----------------------------------------------------------
def test_lock_live_fork():
    with fresh_app() as c:
        base = _device(c, 1)["local_ms"]
        d_locked = open_ticket(c, 1, 1, policy="locked")
        # 设备 1 已被占；用设备 2 开跟活单。
        d_live = open_ticket(c, 2, 1, policy="live")
        locked_t0 = d_locked["effective_target_ms"]
        live_t0 = d_live["effective_target_ms"]
        assert locked_t0 == base + 0 and live_t0 == _device(c, 2)["local_ms"] + 0

        # 在途中拧源偏移 +20。
        ok(patch_source(c, 1, offset_ms=20))

        tl = get_ticket(c, d_locked["id"])
        tv = get_ticket(c, d_live["id"])
        # 死锁：target 与锁定值一致。
        assert tl["effective_target_ms"] == locked_t0, tl
        assert tl["target_consistent"] is True
        # 跟活：target 跟新偏移。
        assert tv["effective_target_ms"] == live_t0 + 20, tv
        assert tv["target_consistent"] is True
        # 可观测量必须分叉：死锁不动，跟活 +20。
        assert (tl["effective_target_ms"] - locked_t0) == 0
        assert (tv["effective_target_ms"] - live_t0) == 20
        assert tl["effective_target_ms"] != tv["effective_target_ms"]

        # 对读投影也分叉。
        al = align_ticket(c, d_locked["id"])
        av = align_ticket(c, d_live["id"])
        assert al["effective_target_ms"] == locked_t0
        assert av["effective_target_ms"] == live_t0 + 20
        assert al["remain_ms"] == locked_t0 - _device(c, 1)["local_ms"]
        assert av["remain_ms"] == (live_t0 + 20) - _device(c, 2)["local_ms"]


# 2. 先拧旁读再开单对照 -------------------------------------------------------
def test_live_recompute_same_path():
    # 先拧后开（+20 已生效再开单）vs 先开后拧（+20 在途中生效）
    with fresh_app() as c:
        ok(patch_source(c, 1, offset_ms=20))
        t_after = open_ticket(c, 2, 1, policy="live")
        expected = _device(c, 2)["local_ms"] + 20
        assert t_after["effective_target_ms"] == expected

    with fresh_app() as c:
        t_before = open_ticket(c, 2, 1, policy="live")
        ok(patch_source(c, 1, offset_ms=20))
        t_before = get_ticket(c, t_before["id"])
        assert t_before["effective_target_ms"] == _device(c, 2)["local_ms"] + 20
        assert t_before["effective_target_ms"] == expected, "先拧后开 / 先开后拧 应回到同一目标"


# 3. 双人并发：改偏移与拧表交错 -------------------------------------------------
def test_concurrent_offset_and_slew():
    with fresh_app() as c:
        t = open_ticket(c, 1, 1, mode="缓变", policy="live")
        errors = []

        def worker_offset():
            try:
                for _ in range(10):
                    ok(patch_source(c, 1, offset_ms=20))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        def worker_slew():
            try:
                for _ in range(10):
                    slew(c, t["id"], 100)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker_offset), threading.Thread(target=worker_slew)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        assert not errors, errors
        cur = get_ticket(c, t["id"])
        # 跟活口径：无论如何交错，target 最终 = 开单本地 + 最终旁读 20。
        assert cur["effective_target_ms"] == t["locked_target_ms"] + 20
        assert cur["target_consistent"] is True
        # 剩余与设备钟自洽。
        assert cur["remain_ms"] == cur["effective_target_ms"] - _device(c, 1)["local_ms"]


# 4. 半截脏目标回滚 -----------------------------------------------------------
def test_half_fault_rollback():
    with fresh_app() as c:
        t = open_ticket(c, 1, 1, mode="缓变", policy="live")
        locked = t["locked_target_ms"]
        before_off = _source(c, 1)["offset_ms"]
        before_local = _device(c, 1)["local_ms"]

        r = c.patch("/api/源钟/1?fault=half", json={"offset_ms": before_off + 40})
        assert r.status_code == 500, r.text
        # 读数回到改前：旁读、target、设备钟都不动。
        assert _source(c, 1)["offset_ms"] == before_off
        cur = get_ticket(c, t["id"])
        assert cur["effective_target_ms"] == locked
        assert _device(c, 1)["local_ms"] == before_local

        # 再正常改一次，然后显式回滚：target 回到开单锁定值。
        ok(patch_source(c, 1, offset_ms=before_off + 40))
        assert get_ticket(c, t["id"])["effective_target_ms"] == locked + 40
        rb = ok(c.post(f"/api/校时单/{t['id']}/失败回滚"))
        assert rb["status"] == "已回滚"
        assert rb["target_ms"] == locked
        assert _device(c, 1)["sync_state"] == "空闲"


# 5. 一源锁单、另一源旁读拧花不误伤 ------------------------------------------
def test_other_source_no_damage():
    with fresh_app() as c:
        t = open_ticket(c, 1, 1, mode="缓变", policy="live")
        locked = t["locked_target_ms"]
        # 源 2 与本源无关，拧花它。
        ok(patch_source(c, 2, offset_ms=9999))
        cur = get_ticket(c, t["id"])
        assert cur["effective_target_ms"] == locked
        # 源 1 自己的偏移变化仍然生效。
        ok(patch_source(c, 1, offset_ms=60))
        assert get_ticket(c, t["id"])["effective_target_ms"] == locked + 60


# 6. 跟活口径下对读目标跳新值 ------------------------------------------------
def test_live_align_jumps():
    with fresh_app() as c:
        t = open_ticket(c, 1, 1, mode="缓变", policy="live")
        locked = t["locked_target_ms"]
        slew(c, t["id"], 300)
        before = align_ticket(c, t["id"])
        ok(patch_source(c, 1, offset_ms=77))
        after = align_ticket(c, t["id"])
        assert after["effective_target_ms"] == locked + 77
        assert after["effective_target_ms"] != before["effective_target_ms"]
        proj = bucket_ticket(c, t["id"])["projection"]
        assert f"目标{locked + 77}" in proj, proj


# 7. 死锁连续两次拧旁读不跳 ---------------------------------------------------
def test_locked_twice_no_jump():
    with fresh_app() as c:
        t = open_ticket(c, 1, 1, mode="缓变", policy="locked")
        locked = t["effective_target_ms"]
        slew(c, t["id"], 200)
        ok(patch_source(c, 1, offset_ms=20))
        ok(patch_source(c, 1, offset_ms=55))
        cur = get_ticket(c, t["id"])
        assert cur["effective_target_ms"] == locked
        # 剩余只随拧表变，不随旁读跳。
        assert cur["remain_ms"] == locked - _device(c, 1)["local_ms"]
        align_row = align_ticket(c, t["id"])
        assert align_row["source_offset_ms"] == 55
        assert align_row["effective_target_ms"] == locked


ALL = [
    test_lock_live_fork,
    test_live_recompute_same_path,
    test_concurrent_offset_and_slew,
    test_half_fault_rollback,
    test_other_source_no_damage,
    test_live_align_jumps,
    test_locked_twice_no_jump,
]


def main():
    failed = 0
    for fn in ALL:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    if failed:
        raise SystemExit(1)
    print(f"\n全部 {len(ALL)} 项通过")


if __name__ == "__main__":
    main()
