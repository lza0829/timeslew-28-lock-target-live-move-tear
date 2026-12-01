import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Slews() {
  const [rows, setRows] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [tid, setTid] = useState(0);
  const [err, setErr] = useState("");
  const load = () => Promise.all([api("/拧表"), api("/校时单")]).then(([a, b]) => { setRows(a); const open = b.filter((x) => x.status === "在途" && x.mode === "缓变"); setTickets(open); if (open[0]) setTid(open[0].id); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const sel = tickets.find((t) => t.id === tid);
  return (
    <div>
      <h1>拧表轨</h1>
      <p className="muted">缓变模式：按剩余差值一点点拧。剩余按本单口径算——死锁单不随旁读动，跟活单随新偏移跳。</p>
      <div className="row" style={{ marginTop: "0.8rem" }}>
        <select value={tid} onChange={(e) => setTid(Number(e.target.value))}>{tickets.map((t) => <option key={t.id} value={t.id}>单#{t.id} · {t.policy_label} · 目标{t.effective_target_ms} · 剩余{t.remain_ms}</option>)}</select>
        <button className="primary" disabled={!tid} onClick={() => api(`/拧表/${tid}`, { method: "POST", body: JSON.stringify({ apply_ms: 500 }) }).then(load).catch((e) => setErr(String(e.message || e)))}>拧 500ms</button>
      </div>
      {sel && (
        <div className="row">
          <span className={sel.target_policy === "live" ? "badge warn" : "badge ok"}>{sel.policy_label}</span>
          <span className="badge">锁定目标 {sel.locked_target_ms}</span>
          <span className="badge">旁读偏移 {sel.source_offset_ms}</span>
          <span className="badge">当前目标 {sel.effective_target_ms}</span>
          <span className="badge">剩余 {sel.remain_ms}</span>
        </div>
      )}
      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>单</th><th>速率ppm</th><th>剩余ms</th><th>结果</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.ticket_id}</td><td>{r.rate_ppm}</td><td>{r.remain_ms}</td><td>{r.result}</td></tr>)}</tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
