// Helpers shared by the website's pages: building elements, calling the API, and dates in a time zone.
// Text from the server or the visitor always goes in as text nodes, never as markup.

export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "value" && "value" in el) el.value = v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, String(v));
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : String(kid));
  }
  return el;
}

// Fixed icon drawings (constants, never data).
const ICONS = {
  alert: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5h.01"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
  video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="m16 10 5-3v10l-5-3"/>',
};

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "2",
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) svg.setAttribute(k, v);
  svg.innerHTML = ICONS[name] || "";
  return svg;
}

/** A message box. Errors are announced at once (role=alert); the rest politely. */
export function notice(kind, ...content) {
  return h("div", { class: `notice ${kind}`, role: kind === "error" ? "alert" : "status" },
    icon(kind === "ok" ? "check" : kind === "error" ? "alert" : "info"), h("div", {}, ...content));
}

// ------------------------------------------------------------------ API

export class ApiError extends Error {
  constructor(message, status, code = "", field = "") {
    super(message);
    this.status = status;
    this.code = code;
    this.field = field;
  }
}

const FIELD_MESSAGES = {
  name: "Enter your name (at least 2 characters).",
  email: "Check your email address.",
  company: "Enter your company's name.",
  role: "Your role is too long (80 characters at most).",
  notes: "The note is too long (1,000 characters at most).",
  team_size: "Choose the size of your organization.",
  slot: "Choose a time.",
};

function describe(data, status) {
  const d = data && data.detail;
  if (d && typeof d === "object" && !Array.isArray(d) && d.message) return [d.message, d.code || "", ""];
  if (typeof d === "string" && d) return [d, "", ""];
  if (Array.isArray(d) && d.length) {
    const loc = d[0].loc || [];
    const field = String(loc[loc.length - 1] || "");
    return [FIELD_MESSAGES[field] || "Some details need another look.", "invalid", field];
  }
  if (status === 429) return ["Too many tries. Wait a little and try again.", "throttled", ""];
  if (status >= 500) return ["Something went wrong on our side. Try again in a minute.", "server", ""];
  return ["Something went wrong. Try again.", "", ""];
}

export async function api(path, { method = "GET", body, headers } = {}) {
  let res;
  try {
    res = await fetch(path, {
      method,
      cache: "no-store",
      headers: { Accept: "application/json", ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...(headers || {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("Couldn't reach the server. Check your connection and try again.", 0, "network");
  }
  let data = null;
  if ((res.headers.get("content-type") || "").includes("application/json")) {
    try { data = await res.json(); } catch { data = null; }
  }
  // Our API always answers in JSON. A page instead (a 404 page, or a host that serves pages for every
  // path) means this copy of the site has no booking service behind it, e.g. a static preview.
  if (!data && (res.ok || [404, 405, 501].includes(res.status))) {
    throw new ApiError("Online booking isn't available in this preview of the site.", res.status, "no_service");
  }
  if (!res.ok) {
    const [message, code, field] = describe(data, res.status);
    throw new ApiError(message, res.status, code, field);
  }
  return data;
}

// ------------------------------------------------------------------ time

export function localTz() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; } catch { return "UTC"; }
}

export function validTz(tz) {
  try { new Intl.DateTimeFormat("en", { timeZone: tz }); return true; } catch { return false; }
}

/** Every time zone the browser knows, plus the given ones (sorted). */
export function timeZones(extra = []) {
  let list = [];
  try { list = Intl.supportedValuesOf("timeZone"); } catch { list = []; }
  const set = new Set(list);
  for (const z of extra) if (z && validTz(z)) set.add(z);
  return [...set].sort();
}

/** The calendar day (YYYY-MM-DD) a moment falls on in a time zone. */
export function dayKey(date, tz) {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(date);
  const get = (type) => (parts.find((p) => p.type === type) || {}).value;
  return `${get("year")}-${get("month")}-${get("day")}`;
}

const fmt = (date, tz, opts) => new Intl.DateTimeFormat(undefined, { timeZone: tz, ...opts }).format(date);
export const fmtTime = (date, tz) => fmt(date, tz, { hour: "numeric", minute: "2-digit" });
export const fmtWeekday = (date, tz, style = "short") => fmt(date, tz, { weekday: style });
export const fmtDayNum = (date, tz) => fmt(date, tz, { day: "numeric" });
export const fmtMonth = (date, tz) => fmt(date, tz, { month: "short" });
export const fmtDayLong = (date, tz) => fmt(date, tz, { weekday: "long", day: "numeric", month: "long" });
export const fmtStamp = (date, tz) => fmt(date, tz, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** "Thursday 10 December, 3:30 – 4:00 PM" in the given time zone. */
export function fmtSpan(start, minutes, tz) {
  const end = new Date(start.getTime() + minutes * 60000);
  const f = new Intl.DateTimeFormat(undefined, { timeZone: tz, hour: "numeric", minute: "2-digit" });
  const range = typeof f.formatRange === "function" ? f.formatRange(start, end) : `${f.format(start)} – ${f.format(end)}`;
  return `${fmtDayLong(start, tz)}, ${range}`;
}

/** "India Standard Time", or the zone's id when the browser has no name for it. */
export function tzName(tz, date = new Date()) {
  try {
    const part = new Intl.DateTimeFormat(undefined, { timeZone: tz, timeZoneName: "long" }).formatToParts(date)
      .find((p) => p.type === "timeZoneName");
    return part ? part.value : tz;
  } catch {
    return tz;
  }
}

export const slotDate = (key) => new Date(key);

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/** sessionStorage that never throws (private windows, blocked storage). */
export const session = {
  get(key) { try { return sessionStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { sessionStorage.setItem(key, value); } catch { /* not kept */ } },
  remove(key) { try { sessionStorage.removeItem(key); } catch { /* nothing kept */ } },
};
