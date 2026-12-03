// Demo bookings for the sales team. The key (SITE_ADMIN_KEY on the server) is kept for this tab only.

import { api, ApiError, fmtSpan, fmtStamp, fmtTime, h, icon, notice, session, slotDate, tzName } from "./lib.js";

const root = document.getElementById("admin");
const KEY = "aisentri.site.adminKey";
const FILTERS = [["upcoming", "Upcoming"], ["past", "Past"], ["cancelled", "Cancelled"], ["all", "All"]];
let key = session.get(KEY) || "";
let rows = [];
let hostTz = "UTC";
let filter = "upcoming";
let minutes = 30;
let interests = {};

const headers = () => ({ "X-Admin-Key": key });

// ------------------------------------------------------------------ sign in

function signIn(message) {
  const input = h("input", { type: "password", id: "key", name: "key", required: true, autocomplete: "current-password" });
  const form = h("form", { class: "card", style: "max-width:520px" },
    h("h1", {}, "Demo bookings"),
    h("p", { class: "muted", style: "margin:10px 0 20px" }, "Enter the admin key set on the server (SITE_ADMIN_KEY). It's kept only until you close this tab."),
    message || null,
    h("div", { class: "field" }, h("label", { for: "key" }, "Admin key"), input),
    h("div", { class: "actions" }, h("button", { class: "btn primary", type: "submit" }, "Show bookings")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    key = input.value.trim();
    await load(true);
  });
  root.replaceChildren(form);
  input.focus();
}

// ------------------------------------------------------------------ data

async function load(fromSignIn = false) {
  if (!key) { signIn(); return; }
  try {
    const [list, slots] = await Promise.all([
      api("api/admin/bookings", { headers: headers() }),
      api("api/slots").catch(() => null),
    ]);
    rows = list.bookings;
    hostTz = list.host_timezone;
    if (slots) { minutes = slots.minutes; interests = slots.interests; }
    session.set(KEY, key);
    render();
  } catch (err) {
    if (err.code === "no_service") {
      noService();
    } else if (err instanceof ApiError && (err.status === 401 || err.status === 429 || err.status === 503)) {
      key = "";
      session.remove(KEY);
      signIn(notice("error", err.message));
    } else if (fromSignIn) {
      signIn(notice("error", err.message));
    } else {
      root.replaceChildren(h("div", { class: "card" }, notice("error", err.message),
        h("button", { class: "btn ghost small", type: "button", onclick: () => load() }, "Try again")));
    }
  }
}

function bucket(r) {
  if (r.status !== "booked") return "cancelled";
  return r.past ? "past" : "upcoming";
}

// ------------------------------------------------------------------ list

function render() {
  const counts = Object.fromEntries(FILTERS.map(([k]) => [k, k === "all" ? rows.length : rows.filter((r) => bucket(r) === k).length]));
  let shown = filter === "all" ? rows : rows.filter((r) => bucket(r) === filter);
  if (filter === "upcoming") shown = [...shown].sort((a, b) => a.slot.localeCompare(b.slot)); // soonest first

  const seg = h("div", { class: "seg", role: "group", "aria-label": "Show" },
    FILTERS.map(([k, label]) => h("button", { type: "button", "aria-pressed": String(k === filter), onclick: () => { filter = k; render(); } },
      `${label} (${counts[k]})`)));

  const toolbar = h("div", { class: "toolbar" }, seg,
    h("div", { class: "actions", style: "margin:0" },
      h("button", { class: "btn ghost small", type: "button", onclick: downloadCsv }, icon("download"), "Download CSV"),
      h("button", { class: "btn ghost small", type: "button", onclick: () => load() }, icon("refresh"), "Refresh"),
      h("button", { class: "btn ghost small", type: "button", onclick: signOut }, "Sign out")));

  const table = shown.length
    ? h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["When", "Status", "Who", "Company", "Topics", "Notes", "Booked", ""].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, shown.map(row))))
    : h("div", { class: "card empty" }, filter === "upcoming" ? "No upcoming demos." : "Nothing here.");

  root.replaceChildren(
    h("div", { style: "display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 16px" },
      h("h1", {}, "Demo bookings"),
      h("span", { class: "muted" }, `Times in ${tzName(hostTz)} (${hostTz})`)),
    toolbar, h("div", { id: "admin-msg" }), table);
}

function row(r) {
  const start = slotDate(r.slot);
  const theirs = r.visitor_tz && r.visitor_tz !== hostTz
    ? h("span", { class: "sub" }, `Their time: ${fmtTime(start, r.visitor_tz)} (${r.visitor_tz})`) : null;
  const b = bucket(r);
  const pill = h("span", { class: `status-pill ${b === "upcoming" ? "booked" : b}` }, b === "upcoming" ? "Booked" : b === "past" ? "Done" : "Cancelled");
  const cell = h("td");
  if (b === "upcoming") {
    const ask = h("button", { class: "btn ghost small", type: "button" }, "Cancel");
    ask.addEventListener("click", () => {
      cell.replaceChildren(h("div", { style: "display:grid;gap:6px" },
        h("span", { class: "small" }, "Cancel and tell them?"),
        h("div", { style: "display:flex;gap:6px" },
          h("button", { class: "btn danger small", type: "button", onclick: () => cancel(r) }, "Yes"),
          h("button", { class: "btn ghost small", type: "button", onclick: () => cell.replaceChildren(ask) }, "No"))));
    });
    cell.append(ask);
  }
  return h("tr", {},
    h("td", {}, fmtSpan(start, minutes, hostTz), theirs),
    h("td", {}, pill),
    h("td", {}, r.name, h("span", { class: "sub" }, h("a", { href: `mailto:${r.email}` }, r.email)), r.role ? h("span", { class: "sub" }, r.role) : null),
    h("td", {}, r.company, h("span", { class: "sub" }, `${r.team_size} people`)),
    h("td", {}, r.interests.length ? r.interests.map((i) => h("span", { class: "sub" }, interests[i] || i)) : h("span", { class: "muted" }, "–")),
    h("td", { class: "notes" }, r.notes || h("span", { class: "muted" }, "–")),
    h("td", {}, fmtStamp(new Date(r.created_at), hostTz)),
    cell);
}

async function cancel(r) {
  const msg = document.getElementById("admin-msg");
  try {
    await api(`api/admin/bookings/${encodeURIComponent(r.id)}/cancel`, { method: "POST", headers: headers() });
    await load();
    document.getElementById("admin-msg").replaceChildren(notice("ok", `Cancelled ${r.name}'s demo. If email is set up, they've been told.`));
  } catch (err) {
    msg.replaceChildren(notice("error", err.message));
  }
}

async function downloadCsv() {
  const msg = document.getElementById("admin-msg");
  try {
    const res = await fetch("api/admin/bookings.csv", { headers: headers(), cache: "no-store" });
    if (!res.ok) throw new Error(res.status === 401 ? "The key was refused. Sign in again." : "Couldn't make the file. Try again.");
    const url = URL.createObjectURL(await res.blob());
    const a = h("a", { href: url, download: "aisentri-demo-bookings.csv" });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (err) {
    msg.replaceChildren(notice("error", err.message || "Couldn't reach the server."));
  }
}

function noService() {
  root.replaceChildren(h("div", { class: "card", style: "max-width:520px" },
    h("h1", {}, "Demo bookings"),
    h("p", { class: "muted", style: "margin-top:10px" },
      "This copy of the site has no booking service behind it, so there are no bookings to show. "
      + "This page works when the site runs with its Python server (see the README).")));
}

function signOut() {
  key = "";
  session.remove(KEY);
  rows = [];
  signIn();
}

// A static preview has no service: say so rather than asking for a key.
api("api/health").then(() => load(), (err) => (err.code === "no_service" ? noService() : load()));
