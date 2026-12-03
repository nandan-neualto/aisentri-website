// The home page: menu, hero, product tabs, screenshots, and booking a demo.

import { api, copyText, fmtSpan, h, icon, localTz, notice, slotDate, tzName } from "./lib.js";
import { Picker } from "./picker.js";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

// ------------------------------------------------------------------ header

function header() {
  const head = $(".site-header");
  const toggle = $(".nav-toggle");
  const nav = $("#site-nav");
  if (!head || !toggle || !nav) return;
  const set = (open) => {
    head.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
  };
  toggle.addEventListener("click", () => set(!head.classList.contains("open")));
  nav.addEventListener("click", (e) => { if (e.target.closest("a")) set(false); });
  document.addEventListener("click", (e) => { if (head.classList.contains("open") && !head.contains(e.target)) set(false); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && head.classList.contains("open")) { set(false); toggle.focus(); }
  });

  // Mark the menu link of the section being read (none for sections without one, such as the hero or booking).
  const links = $$("a[href^='#']:not(.btn)", nav);
  const sections = $$("main > section");
  if (!("IntersectionObserver" in window) || !sections.length) return;
  const io = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      for (const a of links) {
        if (entry.target.id && a.hash === `#${entry.target.id}`) a.setAttribute("aria-current", "location");
        else a.removeAttribute("aria-current");
      }
    }
  }, { rootMargin: "-40% 0px -55% 0px" });
  sections.forEach((s) => io.observe(s));
}

// ------------------------------------------------------------------ hero: a paste being cleaned

function hero() {
  const composer = $("#composer");
  const toast = $("#toast");
  if (!composer || !toast) return;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
    composer.classList.add("clean");
    toast.classList.add("show");
    return;
  }
  setTimeout(() => composer.classList.add("scanning"), 900);
  setTimeout(() => composer.classList.add("clean"), 1750);
  setTimeout(() => toast.classList.add("show"), 2150);
}

// ------------------------------------------------------------------ product tabs

function tabs() {
  const list = $("[role=tablist]");
  if (!list) return;
  const all = $$("[role=tab]", list);
  const select = (tab, focus) => {
    for (const t of all) {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(t.getAttribute("aria-controls"));
      if (panel) panel.hidden = !on;
    }
    if (focus) tab.focus();
  };
  list.addEventListener("click", (e) => {
    const t = e.target.closest("[role=tab]");
    if (t) select(t, false);
  });
  list.addEventListener("keydown", (e) => {
    const i = all.indexOf(document.activeElement);
    if (i < 0) return;
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: all.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    select(all[(to + all.length) % all.length], true);
  });
}

// ------------------------------------------------------------------ screenshots open bigger

function lightbox() {
  const dlg = $("#lightbox");
  if (!dlg || typeof dlg.showModal !== "function") return;
  const img = $("img", dlg);
  const cap = $("p", dlg);
  document.addEventListener("click", (e) => {
    const shot = e.target.closest(".shot");
    if (!shot) return;
    img.src = shot.dataset.full;
    img.alt = (shot.querySelector("img") || {}).alt || "";
    cap.textContent = shot.dataset.caption || "";
    dlg.showModal();
  });
  dlg.addEventListener("click", (e) => {
    if (e.target === dlg || e.target.closest("[data-close]")) dlg.close();
  });
}

// ------------------------------------------------------------------ booking a demo

function fillShared(data) {
  for (const el of $$("[data-minutes]")) el.textContent = String(data.minutes);
  if (data.contact) {
    for (const a of $$("a[data-contact]")) {
      a.href = `mailto:${data.contact}`;
      a.textContent = data.contact;
    }
    for (const el of $$("[data-contact-line]")) el.hidden = false;
  }
}

function skeleton() {
  return h("div", { class: "skeleton", role: "status", "aria-label": "Loading open times" },
    ...Array.from({ length: 10 }, () => h("span")));
}

function booking() {
  const root = $("#booker");
  if (!root) return;
  const panels = { time: $("[data-panel=time]", root), details: $("[data-panel=details]", root), done: $("[data-panel=done]", root) };
  const order = ["time", "details", "done"];
  const steps = $$(".booker-steps li", root);
  const timeMsg = $("#time-msg");
  const formMsg = $("#form-msg");
  const pickerBox = $("#picker");
  const actions = $("#time-actions");
  const next = $("#to-details");
  const hint = $("#pick-hint");
  const form = $("#details");
  const submit = $("#submit");
  const wanted = new Set();
  let data = null;
  let slot = null;
  let formReady = false;

  const picker = new Picker(pickerBox, {
    tz: localTz(),
    onChange: (s) => {
      slot = s;
      next.disabled = !s;
      hint.textContent = s ? fmtSpan(slotDate(s), data.minutes, picker.tz) : "Choose a day and a time.";
    },
  });

  function show(step) {
    const at = order.indexOf(step);
    for (const [name, el] of Object.entries(panels)) el.hidden = name !== step;
    steps.forEach((li, i) => {
      if (i === at) li.setAttribute("aria-current", "step");
      else li.removeAttribute("aria-current");
      li.classList.toggle("is-done", i < at);
    });
  }

  function buildForm(d) {
    if (formReady) return;
    formReady = true;
    const size = $("#f-size");
    for (const s of d.team_sizes) size.append(h("option", { value: s }, `${s.replace("-", "–")} people`));
    const topics = $("#topics");
    for (const [key, label] of Object.entries(d.interests)) {
      const id = `t-${key}`;
      topics.append(h("div", { class: "topic" },
        h("input", { type: "checkbox", id, name: "interests", value: key, checked: wanted.has(key) }),
        h("label", { for: id }, label)));
    }
    if (d.keep_days > 0) {
      $("#privacy-line").textContent = `We use these details only to arrange the demo, and delete them ${d.keep_days} days after it.`;
    }
  }

  async function load() {
    try {
      data = await api("api/slots");
    } catch (err) {
      actions.hidden = true;
      if (err.code === "no_service") {
        pickerBox.replaceChildren(notice("info", err.message));
        return;
      }
      pickerBox.replaceChildren(notice("error", err.message),
        h("button", { class: "btn ghost small", type: "button", onclick: () => { pickerBox.replaceChildren(skeleton()); load(); } }, "Try again"));
      return;
    }
    fillShared(data);
    buildForm(data);
    const keys = data.days.flatMap((d) => d.slots);
    if (!keys.length) {
      actions.hidden = true;
      pickerBox.replaceChildren(notice("info", "No times are open right now. ",
        data.contact ? ["Email ", h("a", { href: `mailto:${data.contact}` }, data.contact), " and we'll find one."] : "Please check back soon."));
      return;
    }
    picker.setSlots(keys);
    actions.hidden = false;
  }

  // "Ask about the desktop app" and similar links tick a topic on the way to the form.
  document.addEventListener("click", (e) => {
    const link = e.target.closest("[data-topic]");
    if (!link) return;
    wanted.add(link.dataset.topic);
    const box = document.getElementById(`t-${link.dataset.topic}`);
    if (box) box.checked = true;
  });

  next.addEventListener("click", () => {
    if (!slot) return;
    const start = slotDate(slot);
    $("#picked-text").textContent = `${fmtSpan(start, data.minutes, picker.tz)} · ${tzName(picker.tz, start)}`;
    formMsg.replaceChildren();
    timeMsg.replaceChildren();
    show("details");
    $("#f-name").focus();
  });

  $("#change-time").addEventListener("click", () => {
    show("time");
    picker.focus();
  });

  function busy(on) {
    submit.disabled = on;
    submit.replaceChildren(...(on ? [h("span", { class: "spinner", "aria-hidden": "true" }), "Booking…"] : ["Book the demo"]));
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    formMsg.replaceChildren();
    if (!slot) { show("time"); return; }
    const fd = new FormData(form);
    const text = (k) => String(fd.get(k) || "").trim();
    const body = {
      slot,
      name: text("name"),
      email: text("email"),
      company: text("company"),
      role: text("role"),
      team_size: text("team_size"),
      interests: fd.getAll("interests").map(String),
      notes: text("notes"),
      tz: picker.tz,
      website: String(fd.get("website") || ""),
    };
    busy(true);
    try {
      const b = await api("api/bookings", { method: "POST", body });
      confirmed(b, body.email);
    } catch (err) {
      busy(false);
      if (err.code === "slot_taken") {
        show("time");
        timeMsg.replaceChildren(notice("error", err.message));
        await load();
        return;
      }
      formMsg.replaceChildren(notice("error", err.message));
      const field = err.field && form.elements.namedItem(err.field);
      if (field && typeof field.focus === "function") field.focus();
      else formMsg.scrollIntoView({ block: "nearest" });
    }
  });

  function confirmed(b, email) {
    const start = slotDate(b.slot);
    const tz = picker.tz;
    const q = `id=${encodeURIComponent(b.id)}&t=${encodeURIComponent(b.token)}`;
    const ics = `api/bookings/${encodeURIComponent(b.id)}/invite.ics?t=${encodeURIComponent(b.token)}`;
    const link = b.manage_url || new URL(`booking.html?${q}`, location.href).href;
    const input = h("input", { type: "text", id: "keep-link", readonly: true, value: link, "aria-describedby": "keep-hint" });
    const copy = h("button", { type: "button", class: "btn ghost small" }, "Copy");
    copy.addEventListener("click", async () => {
      const ok = await copyText(link);
      if (!ok) input.select();
      copy.textContent = ok ? "Copied" : "Press Ctrl+C";
      setTimeout(() => { copy.textContent = "Copy"; }, 2200);
    });
    panels.done.replaceChildren(h("div", { class: "done" },
      h("div", { class: "done-mark" }, icon("check")),
      h("h3", { id: "done-title", tabindex: "-1" }, "You're booked"),
      h("p", { class: "when" }, fmtSpan(start, b.minutes, tz)),
      h("p", { class: "when-sub" }, tzName(tz, start)),
      h("p", { class: "msg" }, b.emailed
        ? `We've sent a confirmation and a calendar invite to ${email}.`
        : "Add it to your calendar now, and keep the link below to move or cancel it."),
      h("div", { class: "row" },
        h("a", { class: "btn primary", href: ics, download: "aisentri-demo.ics" }, icon("calendar"), "Add to calendar"),
        h("a", { class: "btn ghost", href: `booking.html?${q}` }, "See or change it")),
      h("div", { class: "keep-link" },
        h("label", { for: "keep-link" }, "Your private link to move or cancel"),
        h("div", { class: "copy-row" }, input, copy),
        h("p", { class: "fine", id: "keep-hint" }, "Anyone with this link can change the booking, so keep it to yourself."))));
    show("done");
    $("#done-title").focus();
  }

  load();
}

// ------------------------------------------------------------------ start

for (const el of $$("[data-year]")) el.textContent = String(new Date().getFullYear());
header();
hero();
tabs();
lightbox();
booking();
