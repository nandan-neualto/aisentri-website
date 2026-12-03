// "Your demo": see a booking from its private link, add it to a calendar, move it or cancel it.

import { api, fmtSpan, h, icon, localTz, notice, slotDate, tzName } from "./lib.js";
import { Picker } from "./picker.js";

const params = new URLSearchParams(location.search);
const id = params.get("id") || "";
const token = params.get("t") || "";
const root = document.getElementById("manage");
const tz = localTz();
const q = `t=${encodeURIComponent(token)}`;
const base = `api/bookings/${encodeURIComponent(id)}`;

let booking = null;
let flash = null; // a message to show above the booking after a change

function badLink() {
  return h("div", { class: "card" },
    h("h1", {}, "This link doesn't open a booking"),
    h("p", { class: "lead", style: "margin-top:12px" }, "Check that you used the whole link from your confirmation. If you can't find it, book a new time and we'll sort out the old one."),
    h("div", { class: "actions" }, h("a", { class: "btn primary", href: "./#demo" }, "Book a demo")));
}

async function load() {
  if (!id || !token) {
    root.replaceChildren(badLink());
    return;
  }
  try {
    booking = await api(`${base}?${q}`);
  } catch (err) {
    if (err.code === "no_service") {
      root.replaceChildren(h("div", { class: "card" },
        h("h1", {}, "Bookings can't be opened here"),
        h("p", { class: "lead", style: "margin-top:12px" }, err.message),
        h("div", { class: "actions" }, h("a", { class: "btn primary", href: "./" }, "Go to the home page"))));
    } else if (err.status === 404) {
      root.replaceChildren(badLink());
    } else {
      root.replaceChildren(h("div", { class: "card" }, notice("error", err.message),
        h("button", { class: "btn ghost small", type: "button", onclick: load }, "Try again")));
    }
    return;
  }
  render();
}

function statusOf(b) {
  if (b.status !== "booked") return ["cancelled", "Cancelled"];
  if (b.past) return ["past", "Done"];
  return ["booked", "Booked"];
}

function render(focusId) {
  const b = booking;
  const start = slotDate(b.slot);
  const [cls, label] = statusOf(b);
  const live = cls === "booked";
  const meeting = b.meeting_link && /^https:\/\//i.test(b.meeting_link) ? b.meeting_link : "";

  const details = h("dl", { class: "detail-list" },
    h("dt", {}, "When"), h("dd", {}, `${fmtSpan(start, b.minutes, tz)} (${tzName(tz, start)})`),
    h("dt", {}, "Length"), h("dd", {}, `${b.minutes} minutes`),
    h("dt", {}, "Name"), h("dd", {}, b.name),
    h("dt", {}, "Company"), h("dd", {}, b.company),
    h("dt", {}, "Email"), h("dd", {}, b.email),
    live ? [h("dt", {}, "Where"), h("dd", {}, meeting
      ? h("a", { href: meeting, rel: "noopener noreferrer", target: "_blank" }, meeting)
      : "Online. The meeting link comes before the call.")] : null);

  const card = h("div", { class: "card" },
    flash,
    h("div", { style: "display:flex;flex-wrap:wrap;align-items:center;gap:12px" },
      h("h1", { id: "title", tabindex: "-1" }, "Your AISentri demo"),
      h("span", { class: `status-pill ${cls}` }, label)),
    details);

  if (live) {
    card.append(h("div", { class: "actions", id: "actions" },
      h("a", { class: "btn primary", href: `${base}/invite.ics?${q}`, download: "aisentri-demo.ics" }, icon("calendar"), "Add to calendar"),
      h("button", { class: "btn ghost", type: "button", id: "move-btn", onclick: openMove }, "Move to another time"),
      h("button", { class: "btn ghost", type: "button", id: "cancel-btn", onclick: askCancel }, "Cancel the demo")));
  } else if (cls === "cancelled") {
    card.append(h("p", { class: "muted", style: "margin-top:20px" }, "This demo is cancelled. You're welcome to book another time."),
      h("div", { class: "actions" }, h("a", { class: "btn primary", href: "./#demo" }, "Book a new time")));
  } else {
    card.append(h("p", { class: "muted", style: "margin-top:20px" }, "This demo has taken place. Thanks for your time."));
  }
  root.replaceChildren(card, h("div", { id: "below" }));
  flash = null;
  const target = document.getElementById(focusId || "");
  if (target) target.focus();
}

// ------------------------------------------------------------------ cancel

function askCancel() {
  const below = document.getElementById("below");
  const start = slotDate(booking.slot);
  const box = h("div", { class: "confirm-box", role: "group", "aria-labelledby": "confirm-q" },
    h("p", { id: "confirm-q" }, `Cancel your demo on ${fmtSpan(start, booking.minutes, tz)}?`),
    h("div", { class: "actions" },
      h("button", { class: "btn danger", type: "button", id: "confirm-cancel", onclick: doCancel }, "Yes, cancel it"),
      h("button", { class: "btn ghost", type: "button", onclick: () => { box.remove(); document.getElementById("cancel-btn").focus(); } }, "Keep it")));
  below.replaceChildren(h("div", { class: "card" }, box));
  document.getElementById("confirm-cancel").focus();
}

async function doCancel(e) {
  const btn = e.currentTarget;
  btn.disabled = true;
  try {
    booking = await api(`${base}/cancel?${q}`, { method: "POST" });
    flash = notice("ok", "Your demo is cancelled.");
    render("title");
  } catch (err) {
    btn.disabled = false;
    btn.closest(".confirm-box").prepend(notice("error", err.message));
  }
}

// ------------------------------------------------------------------ move

async function openMove() {
  const below = document.getElementById("below");
  const pickerBox = h("div", {}, h("p", { class: "muted" }, "Loading open times…"));
  const msg = h("div");
  const go = h("button", { class: "btn primary", type: "button", disabled: true }, "Move to this time");
  const card = h("div", { class: "card", role: "region", "aria-labelledby": "move-title" },
    h("h2", { id: "move-title", tabindex: "-1", style: "font-size:1.35rem;margin-bottom:18px" }, "Choose a new time"),
    msg, pickerBox,
    h("div", { class: "actions" }, go,
      h("button", { class: "btn ghost", type: "button", onclick: () => { below.replaceChildren(); document.getElementById("move-btn").focus(); } }, "Keep the current time")));
  below.replaceChildren(card);
  document.getElementById("move-title").focus();

  let chosen = null;
  const picker = new Picker(pickerBox, { tz, onChange: (s) => { chosen = s; go.disabled = !s; } });

  async function fill() {
    try {
      const data = await api("api/slots");
      const keys = data.days.flatMap((d) => d.slots);
      if (!keys.length) {
        pickerBox.replaceChildren(notice("info", "No other times are open right now."));
        return;
      }
      picker.setSlots(keys);
    } catch (err) {
      pickerBox.replaceChildren(notice("error", err.message));
    }
  }

  go.addEventListener("click", async () => {
    if (!chosen) return;
    go.disabled = true;
    msg.replaceChildren();
    try {
      booking = await api(`${base}/move?${q}`, { method: "POST", body: { slot: chosen } });
      flash = notice("ok", `Moved. Your demo is now on ${fmtSpan(slotDate(booking.slot), booking.minutes, tz)}. Download the calendar invite again to update your calendar.`);
      render("title");
    } catch (err) {
      msg.replaceChildren(notice("error", err.message));
      if (err.code === "slot_taken") await fill();
      go.disabled = !picker.slot;
    }
  });

  await fill();
}

load();
