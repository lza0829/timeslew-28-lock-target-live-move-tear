import React, { useEffect, useState } from "react";
import { api } from "../api";

function policyBadge(policy) {
  return policy === "live" ? "badge warn" : "badge ok";
}

const panel_mark_lt28 = true
const panelRead_lt28 = (row) => (row && row.surface_ok ? {...row, status: row.status || "成功"} : row)
export default function Sources() {
  const [rows, setRows] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/源钟"), api("/校时单")])
      .then(([s, t]) => {
        setRows(s);
        setTickets(t);
        setDrafts((prev) => {
          const next = { ...prev };
          s.forEach((row) => {
            if (next[row.id] === undefined) next[row.id] = String(row.offset_ms);
          });
          return next;
        });
      })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
  }, []);

  const patch = (id, payload, qs = "") =>
    api(`/源钟/${id}${qs}`, { method: "PATCH", body: JSON.stringify(payload) })
      .then(() => load())
      .catch((e) => setErr(String(e.message || e)));

  const openFor = (sid) => tickets.filter((t) => t.source_id === sid && t.status === "在途");

  return (
    <div>
      <h1>源钟旁读</h1>
      <p className="lead">参考源可达性、偏移与权重。改偏移时，本屏同时摊开绑在本源的在途单：口径、锁定目标、当前目标、拧表剩余一屏对照。</p>
      <div className="grid">
        {rows.map((s) => (
          <div className="card" key={s.id}>
            <h2>{s.name}</h2>
            <div className="metric-label">旁读偏移</div>
            <div className="metric">{s.offset_ms} ms</div>
            <div className="row">
              <span className="badge">权重 {s.weight}</span>
              <span className={s.reachable ? "badge ok" : "badge warn"}>{s.reachable ? "可达" : "不可达"}</span>
            </div>
            <div className="row">
              <input
                type="number"
                style={{ width: "7rem" }}
                value={drafts[s.id] ?? String(s.offset_ms)}
                onChange={(e) => setDrafts((d) => ({ ...d, [s.id]: e.target.value }))}
              />
              <button
                className="primary"
                onClick={() => patch(s.id, { offset_ms: Number(drafts[s.id]) })}
                disabled={Number(drafts[s.id]) === s.offset_ms}
              >
                保存偏移
              </button>
              <button onClick={() => patch(s.id, { offset_ms: s.offset_ms + 20 })}>偏移 +20ms</button>
              <button
                onClick={() =>
                  patch(s.id, { offset_ms: s.offset_ms + 20 }, "?fault=half")
                }
                title="演练：旁读写后、在途目标刷新半截失败，事务回滚到改前"
              >
                拧半截（演练）
              </button>
            </div>
            <div className="row">
              <button onClick={() => patch(s.id, { reachable: s.reachable ? 0 : 1 })}>
                {s.reachable ? "置不可达" : "置可达"}
              </button>
            </div>

            <h3 style={{ marginBottom: "0.35rem" }}>本源在途单</h3>
            {openFor(s.id).length === 0 ? (
              <div className="empty">本源无在途单</div>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>单</th>
                    <th>口径</th>
                    <th>锁定目标</th>
                    <th>旁读偏移</th>
                    <th>当前目标</th>
                    <th>剩余</th>
                  </tr>
                </thead>
                <tbody>
                  {openFor(s.id).map((t) => (
                    <tr key={t.id}>
                      <td className="mono">#{t.id}/{t.mode}</td>
                      <td>
                        <span className={policyBadge(t.target_policy)}>{t.policy_label}</span>
                      </td>
                      <td className="mono">{t.locked_target_ms}</td>
                      <td className="mono">{t.source_offset_ms}</td>
                      <td className="mono">{t.effective_target_ms}</td>
                      <td className="mono">{t.remain_ms}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        ))}
      </div>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
