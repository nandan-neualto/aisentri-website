// Choosing a demo time: days, then times, in the visitor's time zone (or one they choose).
// Slots arrive as UTC keys ("2026-12-07T04:30:00Z") and are grouped by the visitor's own calendar day.

import { h, dayKey, fmtDayLong, fmtDayNum, fmtMonth, fmtTime, fmtWeekday, slotDate, timeZones, tzName } from "./lib.js";

let seq = 0;

export class Picker {
  /**
   * @param {HTMLElement} root  where the picker draws itself
   * @param {{tz: string, onChange?: (slot: string|null) => void}} opts
   */
  constructor(root, { tz, onChange }) {
    this.root = root;
    this.tz = tz;
    this.onChange = onChange || (() => {});
    this.keys = [];
    this.day = null;
    this.slot = null;
    this.id = `pk${++seq}`;
    this.built = false;
  }

  /** New list of free slots (UTC keys). Keeps the chosen time if it's still free. */
  setSlots(keys) {
    this.keys = [...keys].sort();
    if (this.slot && !this.keys.includes(this.slot)) this.slot = null;
    this.build();
    this.renderDays();
    this.renderTimes();
    this.onChange(this.slot);
  }

  setTz(tz) {
    this.tz = tz;
    this.day = this.slot ? dayKey(slotDate(this.slot), tz) : null;
    this.renderDays();
    this.renderTimes();
    this.onChange(this.slot);
  }

  groups() {
    const map = new Map();
    for (const key of this.keys) {
      const d = slotDate(key);
      const k = dayKey(d, this.tz);
      if (!map.has(k)) map.set(k, []);
      map.get(k).push({ key, date: d });
    }
    return map;
  }

  build() {
    if (this.built) return;
    this.built = true;
    this.daysBox = h("div", { class: "choice-grid days" });
    this.timesBox = h("div", { class: "choice-grid times" });
    this.tzLegend = h("span", { class: "tzname" });
    const select = h("select", { id: `${this.id}-tz`, onchange: (e) => this.setTz(e.target.value) });
    for (const z of timeZones([this.tz, "UTC"])) select.append(h("option", { value: z, selected: z === this.tz }, z.replaceAll("_", " ")));
    this.tzSelect = select;
    this.root.replaceChildren(
      h("fieldset", {}, h("legend", {}, "Day"), this.daysBox),
      h("fieldset", {}, h("legend", {}, "Time ", this.tzLegend), this.timesBox),
      h("div", { class: "tz-row" }, h("label", { for: select.id }, "Time zone"), select),
    );
  }

  renderDays() {
    const groups = this.groups();
    if (!this.day || !groups.has(this.day)) this.day = groups.keys().next().value || null;
    const name = `${this.id}-day`;
    this.daysBox.replaceChildren(...[...groups.entries()].map(([k, slots], i) => {
      const first = slots[0].date;
      const id = `${this.id}-d${i}`;
      return h("div", { class: "choice" },
        h("input", { type: "radio", name, id, value: k, checked: k === this.day,
          onchange: () => { this.day = k; this.slot = null; this.renderTimes(); this.onChange(null); } }),
        h("label", { for: id },
          h("small", {}, fmtWeekday(first, this.tz)),
          h("span", { class: "big" }, fmtDayNum(first, this.tz)),
          h("small", {}, fmtMonth(first, this.tz)),
          h("span", { class: "visually-hidden" }, `, ${fmtDayLong(first, this.tz)}, ${slots.length} ${slots.length === 1 ? "time" : "times"} open`)));
    }));
  }

  renderTimes() {
    const slots = this.groups().get(this.day) || [];
    const name = `${this.id}-time`;
    this.tzLegend.textContent = `· ${tzName(this.tz, slots[0] ? slots[0].date : new Date())}`;
    this.timesBox.replaceChildren(...slots.map(({ key, date }, i) => {
      const id = `${this.id}-t${i}`;
      return h("div", { class: "choice" },
        h("input", { type: "radio", name, id, value: key, checked: key === this.slot,
          onchange: () => { this.slot = key; this.onChange(key); } }),
        h("label", { for: id }, fmtTime(date, this.tz)));
    }));
  }

  /** Put keyboard focus on the chosen time, or the chosen day. */
  focus() {
    const el = this.timesBox && (this.timesBox.querySelector("input:checked") || this.daysBox.querySelector("input:checked"));
    if (el) el.focus();
  }
}
