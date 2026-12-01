# 校时单 target 锁活口径 · 验收

口径只有一刀，开单即定、落库可查（`sync_tickets.target_policy`）：

- **死锁 `locked`**：target 在开单时钉死；之后旁读偏移怎么改，本单 target、拧表剩余、对读投影都不动。
- **跟活 `live`**：target = 开单本地钟 + 当前旁读偏移；旁读一改，本单 target 与拧表剩余立刻跟新偏移。

读侧统一走 `backend/app/services/targets.py`，不在各路由各算一套。
`locked_target_ms` / `locked_offset_ms` 永远保留开单锁定值，`/校时单`、`/校时单/{id}`、`/对读` 均返回
`target_policy / policy_label / locked_target_ms / source_offset_ms / effective_target_ms / remain_ms / target_consistent`，
翻在途单时同屏可分。

## 运行

```bash
.venv/bin/pip install fastapi==0.115.6 uvicorn==0.32.1 pydantic==2.10.3 httpx

cd verify
../.venv/bin/python test_lock_live.py            # 锁活分叉断言（7 项）
../.venv/bin/python script_target_jump.py        # 死锁不跳 / 跟活跳最新值 对拍
../.venv/bin/python script_interleave_and_half.py# 改偏移×拧表交错 + 半截回退
../.venv/bin/python script_cross_source_damage.py# 他源旁读拧花不误伤
../.venv/bin/python script_lock_stamp.py         # 锁定×写戳交错：target 列 / 对读格 / 写戳三处对拍
```

每例用 `harness.fresh_app()` 起独立临时库与 TestClient，互不污染。

## 用例对照

| 验收要求 | 用例 |
| --- | --- |
| 先开单再拧旁读，锁活分叉 | `test_lock_live_fork` |
| 先拧旁读再开单，与先开后拧同目标 | `test_live_recompute_same_path` |
| 双人并发改偏移与拧表 | `test_concurrent_offset_and_slew`、`script_interleave_and_half.py` |
| 半截脏目标回滚回改前 | `test_half_fault_rollback`（`PATCH /源钟/{id}?fault=half`） |
| 一源锁单、他源旁读拧花不误伤 | `test_other_source_no_damage`、`script_cross_source_damage.py` |
| 跟活口径对读目标跳新值 | `test_live_align_jumps`、`script_target_jump.py` |
| 死锁连续两次拧旁读 target/剩余不跳 | `test_locked_twice_no_jump`、`script_target_jump.py` |
| 锁定后改活偏移，target 列 / 对读格 / 写戳三处对拍；钟规翻口径不重新挂锁；未钉项不冒认已锁齐 | `script_lock_stamp.py` |

注：`开单当下双源合成` 不在本刀范围。
