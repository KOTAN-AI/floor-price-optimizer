const DASH = "—";

export function fmtInt(x: number | null | undefined): string {
  return x == null || !Number.isFinite(x) ? DASH : Math.round(x).toLocaleString("en-US");
}

export function fmtPct(x: number | null | undefined, digits = 1): string {
  return x == null || !Number.isFinite(x) ? DASH : `${(x * 100).toFixed(digits)}%`;
}

/** Already-a-percentage values (e.g. 4.2 meaning 4.2%). */
export function fmtSignedPct(x: number | null | undefined, digits = 1): string {
  if (x == null || !Number.isFinite(x)) return DASH;
  return `${x > 0 ? "+" : ""}${x.toFixed(digits)}%`;
}

export function fmtPp(x: number | null | undefined, digits = 1): string {
  if (x == null || !Number.isFinite(x)) return DASH;
  return `${x > 0 ? "+" : ""}${x.toFixed(digits)} pp`;
}

const SYMBOLS: Record<string, string> = { USD: "$", EUR: "€", GBP: "£", CNY: "¥", JPY: "¥" };

export function fmtMoney(x: number | null | undefined, currency = "USD", digits = 2): string {
  if (x == null || !Number.isFinite(x)) return DASH;
  const s = SYMBOLS[currency];
  const v = x.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return s ? `${s}${v}` : `${v} ${currency}`;
}

export function fmtNum(x: number | null | undefined, digits = 2): string {
  return x == null || !Number.isFinite(x) ? DASH : x.toFixed(digits);
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toISOString().slice(0, 10);
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : `${d.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

export function segmentText(filters: Record<string, string[]>): string {
  const parts = Object.entries(filters)
    .filter(([, v]) => v.length)
    .map(([k, v]) => `${DIMENSION_LABELS[k] ?? k}: ${v.join(", ")}`);
  return parts.length ? parts.join(" · ") : "All inventory";
}

export const DIMENSION_LABELS: Record<string, string> = {
  publisher_id: "Publisher",
  placement_id: "Placement",
  inventory_type: "Inventory type",
  device_type: "Device",
  country: "Geography",
  floor_band: "Floor band",
  day_of_week: "Day of week",
  hour: "Hour (UTC)",
};
