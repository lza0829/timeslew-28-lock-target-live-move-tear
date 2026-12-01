"""旁读误伤他源脚本：一源锁单，另一源旁读拧花不得误伤本单。

夹具：设备1 绑源1（跟活单）；另一张单绑源2（死锁单）；再拧花源2 与源1。
验收：本单 target 只随本源偏移；他源怎么拧都不动。
"""

from __future__ import annotations

from harness import fresh_app, get_ticket, ok, open_ticket, patch_source


def main():
    with fresh_app() as c:
        t_live1 = open_ticket(c, 1, 1, mode="缓变", policy="live")
        t_locked2 = open_ticket(c, 2, 2, mode="缓变", policy="locked")
        live_locked = t_live1["locked_target_ms"]
        locked2_target = t_locked2["locked_target_ms"]

        # 拧花源2（另一源）：本单（绑源1，跟活）不动；源2 死锁单也不动。
        ok(patch_source(c, 2, offset_ms=9999))
        assert get_ticket(c, t_live1["id"])["effective_target_ms"] == live_locked
        assert get_ticket(c, t_locked2["id"])["effective_target_ms"] == locked2_target

        # 源1（本源）改偏移：跟活本单跟新值，源2 那张死锁单仍不动。
        ok(patch_source(c, 1, offset_ms=45))
        assert get_ticket(c, t_live1["id"])["effective_target_ms"] == live_locked + 45
        assert get_ticket(c, t_locked2["id"])["effective_target_ms"] == locked2_target
        print("PASS 他源旁读拧花不误伤；本源仍按口径生效")


if __name__ == "__main__":
    main()
