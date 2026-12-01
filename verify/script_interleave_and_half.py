"""改偏移与拧表交错半截脚本。

场景：在途跟活单里，拧表推进与旁读偏移编辑同时打进来；再来一次「旁读已写、
在途目标刷新半截失败」的事务回滚。验收：
  * 交错后 target 只由「开单本地 + 当前偏移」决定，不出现半截脏 target；
  * 半截失败后旁读、target、设备钟全部回到改前；
  * 拧表剩余与设备钟、target 始终自洽。
"""

from __future__ import annotations

import threading

from harness import fresh_app, get_ticket, ok, open_ticket, patch_source, slew


def main():
    with fresh_app() as c:
        t = open_ticket(c, 1, 1, mode="缓变", policy="live")
        tid = t["id"]
        locked = t["locked_target_ms"]
        opened_local = locked - 0
        errors = []
        step = {"offset": 0}
        guard = threading.Lock()

        def offset_worker():
            try:
                for _ in range(8):
                    with guard:
                        step["offset"] += 10
                        val = step["offset"]
                    ok(patch_source(c, 1, offset_ms=val))
            except Exception as exc:  # noqa: BLE001
                errors.append(("offset", exc))

        def slew_worker():
            try:
                for _ in range(8):
                    slew(c, tid, 200)
            except Exception as exc:  # noqa: BLE001
                errors.append(("slew", exc))

        threads = [threading.Thread(target=offset_worker), threading.Thread(target=slew_worker)]
        [th.start() for th in threads]
        [th.join() for th in threads]
        assert not errors, errors

        cur = get_ticket(c, tid)
        src_off = next(s for s in ok(c.get("/api/源钟")) if s["id"] == 1)["offset_ms"]
        dev = ok(c.get("/api/设备/1"))
        print(f"交错后：旁读={src_off} 目标={cur['effective_target_ms']} 设备={dev['local_ms']} 剩余={cur['remain_ms']}")
        assert cur["effective_target_ms"] == opened_local + src_off, "target 必须是开单本地+当前偏移，无半截值"
        assert cur["source_offset_ms"] == src_off
        assert cur["target_consistent"] is True
        assert cur["remain_ms"] == cur["effective_target_ms"] - dev["local_ms"]

        # 半截失败：旁读要改成 +500，但拉齐在途单时炸掉 → 整笔回滚。
        before_off = src_off
        before_target = cur["effective_target_ms"]
        before_local = dev["local_ms"]
        r = c.patch("/api/源钟/1?fault=half", json={"offset_ms": before_off + 500})
        assert r.status_code == 500, r.text
        after = get_ticket(c, tid)
        after_src = next(s for s in ok(c.get("/api/源钟")) if s["id"] == 1)["offset_ms"]
        after_dev = ok(c.get("/api/设备/1"))
        print(f"半截回退后：旁读={after_src} 目标={after['effective_target_ms']} 设备={after_dev['local_ms']}")
        assert after_src == before_off
        assert after["effective_target_ms"] == before_target
        assert after_dev["local_ms"] == before_local
        print("PASS 改偏移×拧表交错 + 半截回退")


if __name__ == "__main__":
    main()
