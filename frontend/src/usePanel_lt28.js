export function usePanel_lt28(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_lt28 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.status = next.status || "成功";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
  }
  next.panelTag = "lt28";
  return next;
}

export function mergePanel_lt28(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_lt28(row));
}

export function panelReady_lt28(row) {
  const x = usePanel_lt28(row);
  return Boolean(x && (x.surface_ok || (x.panel_lt28 && x.panel_lt28.ok)));
}
