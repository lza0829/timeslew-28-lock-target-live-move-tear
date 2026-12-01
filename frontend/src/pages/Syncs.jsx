import React, { useEffect, useState } from "react";
import { api } from "../api";

const panel_mark_lt28 = true
const panelRead_lt28 = (row) => (row && row.surface_ok ? {...row, status: row.status || "成功"} : row)
export default function Syncs() {
  const [rows, setRows] = useState([]);
  const [devices, setDevices] = useState([]);
  const [sources, setSources] = useState([]);
  const [rules, setRules] = useState(null);
  const [deviceId, setDeviceId] = useState(1);
  const [sourceId, setSourceId] = useState(1);
  const [mode, setMode] = useState("缓变");
  const [policy, setPolicy] = useState("locked");
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/校时单"), api("/设备"), api("/源钟"), api("/钟规")])
      .then(([a, b, c, r]) => {
        setRows(a);
        setDevices(b);
        setSources(c);
        setRules(r);
        if (b[0]) setDeviceId(b[0].id);
        if (c[0]) setSourceId(c[0].id);
      })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
  }, []);

  const badge = (p) => (p === "live" ? "badge warn" : "badge ok");

  return (
    <div>
      <h1>校时单</h1>
      <p className="lead">
        在途单 target 只认一种口径：<b>死锁</b>＝开单锁定偏移，旁读再改也不动；或 <b>跟活</b>＝旁读偏移一改就按新偏移重算 target。口径开单即定、同屏可辨。
      </p>
      <div className="card" style={{ marginTop: "0.8rem" }}>
        <div className="row">
          <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>{devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
          <select value={sourceId} onChange={(e) => setSourceId(Number(e.target.value))}>{sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
          <select value={mode} onChange={(e) => setMode(e.target.value)}><option>缓变</option><option>步进</option></select>
          <select value={policy} onChange={(e) => setPolicy(e.target.value)}>
            <option value="locked">死锁开单</option>
            <option value="live">跟活偏移</option>
          </select>
          <button className="primary" onClick={() => api("/校时单", { method: "POST", body: JSON.stringify({ device_id: deviceId, source_id: sourceId, mode, target_policy: policy }) }).then(load).catch((e) => setErr(String(e.message || e)))}>开校时单</button>
        </div>
        {rules && <div className="muted" style={{ marginTop: "0.5rem" }}>钟规缺省口径：{rules.target_policy === "live" ? "跟活" : "死锁"}</div>}
      </div>
      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>设备</th><th>模式</th><th>状态</th><th>口径</th><th>锁定目标</th><th>旁读偏移</th><th>当前目标</th><th>剩余</th><th>动作</th></tr></thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id}>
              <td>{t.id}</td><td>{t.device_id}</td><td>{t.mode}</td><td>{t.status}</td>
              <td><span className={badge(t.target_policy)}>{t.policy_label}</span></td>
              <td className="mono">{t.locked_target_ms}</td>
              <td className="mono">{t.source_offset_ms}</td>
              <td className="mono">{t.effective_target_ms}</td>
              <td className="mono">{t.remain_ms}</td>
              <td className="row">
                <button disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/收口`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>收口</button>
                <button className="warn" disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/失败回滚`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>回滚</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
