"""锁活分叉验收夹具：每例一套独立 DB + 独立 TestClient。

口径硬钉（唯一一刀）：
  locked 死锁 —— 开单即锁 target；旁读 offset 怎么改，本单 target / 拧表剩余都不动。
  live   跟活 —— target = 开单本地钟 + 当前旁读 offset；旁读一改就重算 target。
两侧在同一「在途中拧源偏移」夹具下必须分叉，且可观测量（target、拧表剩余、对读投影）可复核。
"""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
from contextlib import contextmanager

BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)


@contextmanager
def fresh_app():
    tmpdir = tempfile.mkdtemp(prefix="timeslew-test-")
    os.environ["TIMESLEW_DB"] = os.path.join(tmpdir, "timeslew.db")
    for name in ["app.config", "app.db", "app.seed", "app.main"]:
        sys.modules.pop(name, None)
    # 各 router 也许被 cache，重载后它们绑定的 db 才是新库。
    for name in list(sys.modules):
        if name.startswith("app."):
            sys.modules.pop(name, None)
    from fastapi.testclient import TestClient

    main = importlib.import_module("app.main")
    client = TestClient(main.app)
    try:
        yield client
    finally:
        os.environ.pop("TIMESLEW_DB", None)


def ok(resp):
    assert resp.status_code < 400, f"{resp.status_code} {resp.text}"
    return resp.json()


def open_ticket(client, device_id, source_id, mode="缓变", policy="locked"):
    return ok(
        client.post(
            "/api/校时单",
            json={
                "device_id": device_id,
                "source_id": source_id,
                "mode": mode,
                "target_policy": policy,
            },
        )
    )


def get_ticket(client, tid):
    return ok(client.get(f"/api/校时单/{tid}"))


def patch_source(client, sid, **payload):
    return client.patch(f"/api/源钟/{sid}", json=payload)


def slew(client, tid, apply_ms=500):
    return ok(client.post(f"/api/拧表/{tid}", json={"apply_ms": apply_ms}))


def align(client):
    return ok(client.get("/api/对读"))


def align_ticket(client, tid):
    view = align(client)
    for t in view["校时单"]:
        if t["id"] == tid:
            return t
    raise AssertionError(f"对读屏看不到单 #{tid}")


def bucket_ticket(client, tid):
    view = align(client)
    rows = [b for b in view["投影桶"] if b["kind"] == "校时单" and b["ref_id"] == tid]
    assert len(rows) == 1, f"校时单投影应唯一，实际 {len(rows)} 条：{rows}"
    return rows[0]
