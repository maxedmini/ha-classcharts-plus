/*
 * Class Charts Homework card — ships with the Class Charts Plus integration.
 *
 * Lists a Class Charts Plus homework to-do entity. Tapping the tick circle
 * asks for confirmation before marking the item done (or not done) in Class
 * Charts. Tapping the text expands it to show the full homework description.
 *
 *   type: custom:classcharts-homework-card
 *   entity: todo.xxx_homework        (required)
 *   title: Homework                  (optional)
 *   show_completed: true             (optional, default true)
 *   confirm: true                    (optional, default true)
 */

const CARD_TAG = "classcharts-homework-card";

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function splitSummary(summary) {
  const i = (summary || "").indexOf(": ");
  return i > 0 ? [summary.slice(0, i), summary.slice(i + 2)] : ["", summary || ""];
}

function dueInfo(due) {
  if (!due) return null;
  const [y, m, d] = String(due).slice(0, 10).split("-").map(Number);
  if (!y) return null;
  const dueDate = new Date(y, m - 1, d);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.round((dueDate - today) / 86400000);
  const pretty = dueDate.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  if (days < 0) return { cls: "overdue", text: "Overdue" };
  if (days === 0) return { cls: "today", text: "Due today" };
  if (days === 1) return { cls: "tomorrow", text: "Due tomorrow" };
  return { cls: "later", text: `Due ${pretty}` };
}

class ClassChartsHomeworkCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._items = null;
    this._pending = null; // uid awaiting confirmation
    this._busy = null; // uid being sent
    this._expanded = new Set(); // uids showing their full text
    this._error = null;
    this._unsub = null;
    this._subscribedTo = null;
  }

  setConfig(config) {
    if (!config || !config.entity || !String(config.entity).startsWith("todo.")) {
      throw new Error("Set entity to a Class Charts Plus homework to-do list (todo.…)");
    }
    const entityChanged = this._config && this._config.entity !== config.entity;
    this._config = { show_completed: true, confirm: true, ...config };
    if (entityChanged) this._unsubscribe();
    this._subscribe();
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first || !this._unsub) this._subscribe();
  }

  connectedCallback() {
    this._subscribe();
  }

  disconnectedCallback() {
    this._unsubscribe();
  }

  async _subscribe() {
    if (!this._hass || !this._config || !this.isConnected) return;
    // Already subscribed, or a subscription to this entity is on its way.
    if (this._subscribedTo === this._config.entity) return;
    this._unsubscribe();
    const entity = this._config.entity;
    const gen = (this._gen = (this._gen || 0) + 1);
    this._subscribedTo = entity;
    try {
      const unsub = await this._hass.connection.subscribeMessage(
        (msg) => {
          if (gen !== this._gen) return;
          this._items = msg.items || [];
          if (this._pending && !this._items.some((i) => i.uid === this._pending)) this._pending = null;
          const uids = new Set(this._items.map((i) => i.uid));
          this._expanded.forEach((u) => uids.has(u) || this._expanded.delete(u));
          this._render();
        },
        { type: "todo/item/subscribe", entity_id: entity }
      );
      if (gen !== this._gen || !this.isConnected) {
        unsub();
        return;
      }
      this._unsub = unsub;
    } catch (err) {
      if (gen !== this._gen) return;
      this._subscribedTo = null;
      this._error = `Can't read ${entity}: ${err.message || err}`;
      this._render();
    }
  }

  _unsubscribe() {
    this._gen = (this._gen || 0) + 1;
    if (this._unsub) {
      try {
        this._unsub();
      } catch (_) {
        /* connection already gone */
      }
    }
    this._unsub = null;
    this._subscribedTo = null;
  }

  _onTextTap(uid) {
    if (this._expanded.has(uid)) this._expanded.delete(uid);
    else this._expanded.add(uid);
    this._render();
  }

  _onCheckTap(uid) {
    if (this._busy) return;
    this._error = null;
    if (this._config.confirm === false) {
      this._send(uid);
      return;
    }
    this._pending = this._pending === uid ? null : uid;
    this._render();
  }

  async _send(uid) {
    const item = (this._items || []).find((i) => i.uid === uid);
    if (!item) return;
    const status = item.status === "completed" ? "needs_action" : "completed";
    this._pending = null;
    this._busy = uid;
    this._render();
    try {
      await this._hass.callService(
        "todo",
        "update_item",
        { item: uid, status },
        { entity_id: this._config.entity }
      );
    } catch (err) {
      this._error = `Couldn't update Class Charts: ${err.message || err}`;
    }
    this._busy = null;
    this._render();
  }

  _itemHtml(item) {
    const done = item.status === "completed";
    const [subject, title] = splitSummary(item.summary);
    const due = done ? null : dueInfo(item.due);
    const uid = esc(item.uid);
    const busy = this._busy === item.uid;
    const confirming = this._pending === item.uid;
    const open = this._expanded.has(item.uid);
    const desc = (item.description || "").trim();
    const hasMore = Boolean(desc) || title.length > 90;
    return `
      <div class="item ${done ? "done" : ""} ${confirming ? "confirming" : ""}">
        <div class="row">
          <button class="checkbtn" data-check="${uid}" ${this._busy ? "disabled" : ""}
                  aria-label="${esc(done ? "Mark as not done: " : "Mark as done: ")}${esc(item.summary)}">
            <span class="check ${done ? "on" : ""} ${busy ? "busy" : ""}" aria-hidden="true"></span>
          </button>
          <button class="text ${open ? "open" : ""}" data-expand="${uid}" aria-expanded="${open}">
            ${subject ? `<span class="subject">${esc(subject)}</span>` : ""}
            <span class="title">${esc(title)}</span>
            ${open && desc ? `<span class="desc">${esc(desc)}</span>` : ""}
            <span class="meta">
              ${due ? `<span class="due ${due.cls}">${esc(due.text)}</span>` : ""}
              ${hasMore ? `<span class="more">${open ? "Show less" : "Show more"}</span>` : ""}
            </span>
          </button>
        </div>
        ${
          confirming
            ? `<div class="confirm" role="group">
                 <span class="question">${done ? "Mark as not done?" : "Mark as done?"}</span>
                 <button class="cancel" data-cancel="1">Cancel</button>
                 <button class="yes" data-confirm="${uid}">${done ? "Not done" : "Done"}</button>
               </div>`
            : ""
        }
      </div>`;
  }

  _render() {
    if (!this._config) return;
    const items = this._items;
    const byDue = (a, b) => String(a.due || "9999").localeCompare(String(b.due || "9999"));
    const active = (items || []).filter((i) => i.status !== "completed").sort(byDue);
    const done = (items || []).filter((i) => i.status === "completed").sort((a, b) => byDue(b, a));

    let body;
    if (items === null) {
      body = `<div class="empty">Loading…</div>`;
    } else {
      body = active.length
        ? active.map((i) => this._itemHtml(i)).join("")
        : `<div class="empty">🎉 All homework done!</div>`;
      if (this._config.show_completed && done.length) {
        body += `<div class="section">Done</div>` + done.map((i) => this._itemHtml(i)).join("");
      }
    }

    this.shadowRoot.innerHTML = `
      <style>
        :host { --cc-accent: var(--primary-color, #03a9f4); }
        ha-card { padding: 12px 12px 8px; }
        .header { font-size: 1.15em; font-weight: 600; padding: 2px 4px 8px; color: var(--primary-text-color); }
        .section { margin: 10px 4px 4px; font-size: .85em; font-weight: 600; text-transform: uppercase;
                   letter-spacing: .04em; color: var(--secondary-text-color); }
        .empty { padding: 8px 4px; color: var(--secondary-text-color); }
        .error { margin: 6px 4px; color: var(--error-color, #db4437); font-size: .9em; }
        .item { border-radius: 12px; margin: 2px 0; }
        .item.confirming { background: color-mix(in srgb, var(--cc-accent) 14%, transparent); }
        .row { display: flex; align-items: flex-start; }
        .checkbtn, .text { all: unset; box-sizing: border-box; cursor: pointer; border-radius: 12px; }
        .checkbtn:focus-visible, .text:focus-visible { outline: 2px solid var(--cc-accent); }
        .checkbtn { flex: none; padding: 9px 10px 9px 6px; }
        .checkbtn[disabled] { cursor: progress; }
        .check { display: block; width: 22px; height: 22px; border-radius: 50%;
                 border: 2px solid var(--secondary-text-color); box-sizing: border-box; position: relative; }
        .check.on { background: var(--cc-accent); border-color: var(--cc-accent); }
        .check.on::after { content: ""; position: absolute; left: 6px; top: 2px; width: 5px; height: 10px;
                           border: solid var(--text-primary-color, #fff); border-width: 0 2px 2px 0; transform: rotate(45deg); }
        .check.busy { border-color: var(--cc-accent); border-top-color: transparent; background: none;
                      animation: spin .8s linear infinite; }
        .check.busy::after { display: none; }
        @keyframes spin { to { transform: rotate(360deg); } }
        .text { flex: 1; display: flex; flex-direction: column; gap: 2px; min-width: 0; padding: 8px 6px 8px 2px;
                color: var(--primary-text-color); }
        .subject { font-weight: 600; }
        .title { overflow-wrap: anywhere; line-height: 1.35; display: -webkit-box; -webkit-box-orient: vertical;
                 -webkit-line-clamp: 2; overflow: hidden; }
        .text.open .title { display: block; -webkit-line-clamp: unset; overflow: visible; }
        .desc { margin-top: 6px; white-space: pre-line; overflow-wrap: anywhere; line-height: 1.4; font-size: .95em;
                color: var(--secondary-text-color); }
        .meta { display: flex; gap: 12px; align-items: baseline; margin-top: 2px; }
        .more { margin-left: auto; font-size: .8em; color: var(--cc-accent); }
        .done .subject, .done .title { text-decoration: line-through; color: var(--secondary-text-color); }
        .due { font-size: .85em; font-weight: 500; }
        .due.overdue { color: var(--error-color, #e53935); }
        .due.today { color: var(--warning-color, #fb8c00); }
        .due.tomorrow { color: #fdd835; }
        .due.later { color: var(--success-color, #43a047); }
        .confirm { display: flex; align-items: center; gap: 8px; padding: 0 6px 10px 40px; flex-wrap: wrap; }
        .question { flex: 1; font-weight: 500; color: var(--primary-text-color); }
        .confirm button { font: inherit; font-weight: 600; border-radius: 18px; padding: 6px 16px; cursor: pointer; border: none; }
        .cancel { background: transparent; color: var(--primary-text-color); box-shadow: inset 0 0 0 1px var(--divider-color, #888); }
        .yes { background: var(--cc-accent); color: var(--text-primary-color, #fff); }
      </style>
      <ha-card>
        ${this._config.title ? `<div class="header">${esc(this._config.title)}</div>` : ""}
        ${body}
        ${this._error ? `<div class="error">${esc(this._error)}</div>` : ""}
      </ha-card>`;

    this.shadowRoot.querySelectorAll("[data-check]").forEach((el) =>
      el.addEventListener("click", () => this._onCheckTap(el.dataset.check))
    );
    this.shadowRoot.querySelectorAll("[data-expand]").forEach((el) =>
      el.addEventListener("click", () => this._onTextTap(el.dataset.expand))
    );
    this.shadowRoot.querySelectorAll("[data-confirm]").forEach((el) =>
      el.addEventListener("click", () => this._send(el.dataset.confirm))
    );
    this.shadowRoot.querySelectorAll("[data-cancel]").forEach((el) =>
      el.addEventListener("click", () => {
        this._pending = null;
        this._render();
      })
    );
  }

  getCardSize() {
    return 1 + Math.max(1, (this._items || []).length);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass?.states || {}).find((e) => e.startsWith("todo.") && e.endsWith("_homework"));
    return { entity: entity || "todo.", title: "Homework" };
  }
}

if (!customElements.get(CARD_TAG)) {
  customElements.define(CARD_TAG, ClassChartsHomeworkCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CARD_TAG,
    name: "Class Charts Homework",
    description: "Class Charts homework with a confirmation step before ticking an item done or not done.",
    preview: false,
  });
}

/*
 * Class Charts Announcements card.
 *
 *   type: custom:classcharts-announcements-card
 *   entity: sensor.xxx_announcements   (required)
 *   title: Announcements               (optional)
 *   max: 5                             (optional, how many to list)
 *
 * Tap an announcement to read the full text and open its attachments.
 */
const ANN_TAG = "classcharts-announcements-card";

class ClassChartsAnnouncementsCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._expanded = new Set();
    this._stateObj = undefined;
  }

  setConfig(config) {
    if (!config || !config.entity || !String(config.entity).startsWith("sensor.")) {
      throw new Error("Set entity to a Class Charts Plus announcements sensor (sensor.…_announcements)");
    }
    this._config = { max: 5, ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const stateObj = this._config ? hass.states[this._config.entity] : undefined;
    if (stateObj !== this._stateObj) {
      this._stateObj = stateObj;
      this._render();
    }
  }

  _toggle(id) {
    if (this._expanded.has(id)) this._expanded.delete(id);
    else this._expanded.add(id);
    this._render();
  }

  _render() {
    if (!this._config) return;
    const stateObj = this._stateObj;
    const all = (stateObj && stateObj.attributes.announcements) || [];
    const list = all.slice(0, Math.max(1, Number(this._config.max) || 5));
    const fmt = (d) => {
      const dt = d ? new Date(d) : null;
      return dt && !isNaN(dt) ? dt.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }) : "";
    };

    let body;
    if (!stateObj) body = `<div class="empty">Entity ${esc(this._config.entity)} not found</div>`;
    else if (!list.length) body = `<div class="empty">No announcements</div>`;
    else
      body = list
        .map((a) => {
          const id = String(a.id);
          const open = this._expanded.has(id);
          const meta = [a.teacher, fmt(a.date)].filter(Boolean).join(" · ");
          const files = a.attachments || [];
          return `
            <div class="ann ${open ? "open" : ""}">
              <button class="head" data-id="${esc(id)}" aria-expanded="${open}">
                <span class="title">${a.pinned ? "📌 " : ""}${esc(a.title || "Announcement")}</span>
                <span class="meta">${esc(meta)}${files.length ? ` · 📎 ${files.length}` : ""}
                  <span class="more">${open ? "Show less" : "Read"}</span></span>
              </button>
              ${
                open
                  ? `<div class="body">${esc(a.text || "")}</div>
                     ${files
                       .map(
                         (f) =>
                           `<a class="file" href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">📎 ${esc(
                             f.filename || "Attachment"
                           )}</a>`
                       )
                       .join("")}`
                  : ""
              }
            </div>`;
        })
        .join("");

    this.shadowRoot.innerHTML = `
      <style>
        :host { --cc-accent: var(--primary-color, #03a9f4); }
        ha-card { padding: 12px 12px 8px; }
        .header { font-size: 1.15em; font-weight: 600; padding: 2px 4px 8px; color: var(--primary-text-color); }
        .empty { padding: 8px 4px; color: var(--secondary-text-color); }
        .ann { border-radius: 12px; margin: 2px 0; }
        .ann.open { background: color-mix(in srgb, var(--cc-accent) 10%, transparent); }
        .head { all: unset; box-sizing: border-box; width: 100%; display: flex; flex-direction: column; gap: 2px;
                padding: 8px 6px; cursor: pointer; border-radius: 12px; color: var(--primary-text-color); }
        .head:focus-visible { outline: 2px solid var(--cc-accent); }
        .title { font-weight: 600; line-height: 1.35; overflow-wrap: anywhere; }
        .meta { display: flex; gap: 6px; font-size: .85em; color: var(--secondary-text-color); }
        .more { margin-left: auto; color: var(--cc-accent); }
        .body { white-space: pre-line; overflow-wrap: anywhere; line-height: 1.45; padding: 0 6px 8px;
                color: var(--primary-text-color); }
        .file { display: block; padding: 4px 6px 8px; color: var(--cc-accent); overflow-wrap: anywhere; }
      </style>
      <ha-card>
        ${this._config.title ? `<div class="header">${esc(this._config.title)}</div>` : ""}
        ${body}
      </ha-card>`;

    this.shadowRoot.querySelectorAll("[data-id]").forEach((el) =>
      el.addEventListener("click", () => this._toggle(el.dataset.id))
    );
  }

  getCardSize() {
    return 1 + Math.min(Number(this._config?.max) || 5, (this._stateObj?.attributes.announcements || []).length || 1);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass?.states || {}).find((e) => e.startsWith("sensor.") && e.endsWith("_announcements"));
    return { entity: entity || "sensor.", title: "Announcements" };
  }
}

if (!customElements.get(ANN_TAG)) {
  customElements.define(ANN_TAG, ClassChartsAnnouncementsCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: ANN_TAG,
    name: "Class Charts Announcements",
    description: "School announcements from Class Charts; tap one to read it and open attachments.",
    preview: false,
  });
}
