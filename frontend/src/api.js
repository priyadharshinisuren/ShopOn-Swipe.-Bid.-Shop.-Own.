const DEFAULT = import.meta.env.VITE_API ?? "http://localhost:8000";
export const DEFAULT_API = DEFAULT;
export const getApi = () => localStorage.getItem("api") || DEFAULT;
export const setApi = (v) => (v ? localStorage.setItem("api", v.trim().replace(/\/$/, "")) : localStorage.removeItem("api"));
export const wsUrl = () => {
  const b = getApi();
  return b.startsWith("/") ? `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${b}` : b.replace(/^http/, "ws");
};
export async function api(path, opts = {}) {
  const t = localStorage.getItem("token");
  const r = await fetch(getApi() + path, {
    ...opts,
    headers: { "Content-Type": "application/json", ...(t && { Authorization: `Bearer ${t}` }) },
    body: opts.body && JSON.stringify(opts.body),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : d.detail?.[0]?.msg?.replace("Value error, ", "") || "Check your details and try again");
  return d;
}
export const inr = (n) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(n);

// Auction clocks follow the server's time, not the phone's.
let skew = 0;
export const now = () => Date.now() + skew;
export async function syncClock() {
  const t0 = Date.now();
  const d = await api("/time");
  skew = d.now - (t0 + Date.now()) / 2;
}

export async function upload(file) {
  const fd = new FormData(); fd.append("file", file);
  const t = localStorage.getItem("token");
  const r = await fetch(getApi() + "/uploads", { method: "POST", headers: t ? { Authorization: `Bearer ${t}` } : {}, body: fd });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Upload failed");
  return d.url;
}
