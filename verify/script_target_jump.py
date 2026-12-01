"""目标是否跳新值脚本：死锁臂 / 跟活臂 对拍。

同一「在途中拧源偏移」夹具，死锁臂连拧两次旁读 target 与剩余都不跳；
跟活臂对读目标投影必须跟最新偏移跳一次。
"""

from __future__ import annotations

from harness import align_ticket, bucket_ticket, fresh_app, get_ticket, ok, open_ticket, patch_source, slew


def run_arm(policy):
    with fresh_app() as c:
        # 先给源一个真实缺口，让拧表剩余非零，跳值才看得清。
        ok(patch_source(c, 1, offset_ms=2000))
        t = open_ticket(c, 1, 1, mode="缓变", policy=policy)
        tid = t["id"]
        locked = t["locked_target_ms"]
        slew(c, tid, 300)
        r0 = get_ticket(c, tid)
        base_target, base_remain = r0["effective_target_ms"], r0["remain_ms"]
        assert base_remain == 1700, base_remain

        ok(patch_source(c, 1, offset_ms=2025))
        r1 = get_ticket(c, tid)
        ok(patch_source(c, 1, offset_ms=2080))
        r2 = get_ticket(c, tid)
        a2 = align_ticket(c, tid)
        proj = bucket_ticket(c, tid)["projection"]
        return {
            "locked": locked,
            "base": (base_target, base_remain),
            "after1": (r1["effective_target_ms"], r1["remain_ms"]),
            "after2": (r2["effective_target_ms"], r2["remain_ms"]),
            "align_target": a2["effective_target_ms"],
            "align_offset": a2["source_offset_ms"],
            "projection": proj,
        }


def main():
    locked_arm = run_arm("locked")
    live_arm = run_arm("live")
    print("死锁臂:", locked_arm)
    print("跟活臂:", live_arm)

    # 死锁臂：连拧两次，target 与剩余都不跳。
    assert locked_arm["after1"][0] == locked_arm["base"][0] == locked_arm["locked"]
    assert locked_arm["after2"][0] == locked_arm["base"][0]
    assert locked_arm["after1"][1] == locked_arm["base"][1] == 1700
    assert locked_arm["after2"][1] == locked_arm["base"][1]
    assert locked_arm["align_target"] == locked_arm["locked"]
    assert locked_arm["align_offset"] == 2080

    # 跟活臂：跟最新偏移跳一次（相对基准 +80），不是 +25。
    assert live_arm["after1"][0] == live_arm["base"][0] + 25
    assert live_arm["after1"][1] == live_arm["base"][1] + 25
    assert live_arm["after2"][0] == live_arm["base"][0] + 80
    assert live_arm["after2"][1] == live_arm["base"][1] + 80
    assert live_arm["align_target"] == live_arm["locked"] + 80
    assert f"目标{live_arm['locked'] + 80}" in live_arm["projection"], live_arm["projection"]
    assert "剩余1780" in live_arm["projection"], live_arm["projection"]

    # 两侧分叉为可观测事实。
    assert locked_arm["after2"][0] != live_arm["after2"][0]
    assert locked_arm["after2"][1] != live_arm["after2"][1]
    print("PASS 死锁不跳 / 跟活跳最新值，两臂 target 与剩余都分叉")


if __name__ == "__main__":
    main()
