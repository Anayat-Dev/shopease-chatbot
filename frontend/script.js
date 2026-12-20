/* frontend/script.js
   Chat UI for the ShopEase FAQ bot.
   The browser holds the conversation (history + last topic) and sends it
   with every request, so the backend stays stateless. */
(() => {
  "use strict";

  const MAX_HISTORY = 10;
  const MIN_TYPING_MS = 600;
  const STORAGE_KEY = "shopease-chat-v1";
const AGENT_QUESTION = "Talk to an agent";  
const WELCOME =
    "Hi! I'm the ChatEase assistant. I can help with orders, shipping, " +
    "returns, payments and your account. Pick a question below or type your own.";
  const STARTERS = [
    "How can I track my order?",
    "What is your return policy?",
    "How much does shipping cost?",
    "How can I contact customer support?",
  ];

  const SVG_OPEN =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">';
  const ICONS = {
    bag: SVG_OPEN + '<path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><path d="M3 6h18"/><path d="M16 10a4 4 0 0 1-8 0"/></svg>',
    up: SVG_OPEN + '<path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3"/></svg>',
    down: SVG_OPEN + '<path d="M10 15v4a3 3 0 0 0 3 3l4-9V2H5.72a2 2 0 0 0-2 1.7l-1.38 9a2 2 0 0 0 2 2.3zm7-13h2.67A2.31 2.31 0 0 1 22 4v7a2.31 2.31 0 0 1-2.33 2H17"/></svg>',
  };

  const $ = (id) => document.getElementById(id);
  const messagesEl = $("messages");
  const form = $("composer");
  const input = $("input");
  const sendBtn = $("send");
  const restartBtn = $("restart");

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const state = {
    messages: [],      // everything shown on screen
    history: [],       // {role, text} turns sent to the backend
    lastTopic: null,   // FAQ id of the last answered question
    categories: {},    // {category: [{id, question}]}
    busy: false,
  };

  // ------------------------------------------------------------ helpers
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;   // textContent: no HTML injection
    return node;
  }

  function icon(name) {
    const t = document.createElement("template");
    t.innerHTML = ICONS[name];
    return t.content.firstElementChild;
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const fmtTime = (ts) =>
    new Date(ts).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  function scrollToEnd(instant) {
    messagesEl.scrollTo({
      top: messagesEl.scrollHeight,
      behavior: instant || reduceMotion ? "auto" : "smooth",
    });
  }

  function updateSendState() {
    sendBtn.disabled = state.busy || !input.value.trim();
  }

  // ------------------------------------------------------------ persistence
  function persist() {
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify({
        messages: state.messages,
        history: state.history,
        lastTopic: state.lastTopic,
      }));
    } catch { /* storage unavailable: the chat still works */ }
  }

  function restore() {
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      if (!raw) return false;
      const data = JSON.parse(raw);
      if (!Array.isArray(data.messages) || !data.messages.length) return false;
      state.messages = data.messages;
      state.history = Array.isArray(data.history) ? data.history : [];
      state.lastTopic = data.lastTopic || null;
      return true;
    } catch {
      return false;
    }
  }

  // ------------------------------------------------------------ rendering
  function groupsFor(m) {
    if (m.kind === "welcome") {
      const groups = [{
        label: "Popular questions",
        chips: STARTERS.map((q) => ({ label: q, action: "ask", value: q })),
      }];
      const names = Object.keys(state.categories);
      if (names.length) {
        groups.push({
          label: "Browse by topic",
          chips: names.map((n) => ({ label: n, action: "topic", value: n })),
        });
      }
      return groups;
    }
    return m.groups || [];
  }

  function renderChip(chip) {
    const b = el("button", "chip", chip.label);
    b.type = "button";
    b.addEventListener("click", () => {
      if (chip.action === "topic") showTopic(chip.value);
      else send(chip.value);
    });
    return b;
  }

  function renderGroup(group) {
    const wrap = el("div", "group");
    if (group.label) wrap.appendChild(el("span", "group__label", group.label));
    const chips = el("div", "chips");
    group.chips.forEach((c) => chips.appendChild(renderChip(c)));
    wrap.appendChild(chips);
    return wrap;
  }
    function sendFeedback(m, rating) {
    fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        rating,
        message: m.question || "",
        reply: m.text || "",
        faq_id: m.faqId || null,
        confidence: m.confidence ?? null,
      }),
    }).catch(() => { /* feedback is best-effort */ });
  }

  function renderFeedback(m, row) {
    const wrap = el("div", "feedback");
    let label = "Was this helpful?";
    if (m.feedback === "up") label = "Thanks for your feedback.";
    if (m.feedback === "down") label = "Sorry that didn't help.";
    wrap.appendChild(el("span", "", label));

    [["up", "Helpful"], ["down", "Not helpful"]].forEach(([value, title]) => {
      const b = el("button", "rate" + (m.feedback === value ? " is-selected" : ""));
      b.type = "button";
      b.title = title;
      b.setAttribute("aria-label", title);
      b.disabled = Boolean(m.feedback);
      b.appendChild(icon(value));
      b.addEventListener("click", () => {
                m.feedback = value;
        sendFeedback(m, value);
        if (value === "down") m.handover = true;   // offer a human after a thumbs-down
        persist();
        row.replaceWith(renderMessage(m, false));
      });
      wrap.appendChild(b);
    });
    return wrap;
  }
    function renderTicket(t) {
    const card = el("div", "ticket");
    card.appendChild(el("div", "ticket__id", "Ticket " + t.id));
    [["Order", t.order_id], ["Contact", t.contact], ["Issue", t.issue]].forEach(([k, v]) => {
      if (!v) return;
      const row = el("div", "ticket__row");
      row.appendChild(el("span", "ticket__key", k));
      row.appendChild(el("span", "", v));
      card.appendChild(row);
    });
    return card;
  }
  // ---- order card: paste this function above renderMessage() in frontend/script.js ----
  function fmtDate(value, withTime) {
    const d = new Date(value);
    if (isNaN(d)) return value || "";
    const opts = { day: "numeric", month: "short", year: "numeric" };
    if (withTime) { opts.hour = "2-digit"; opts.minute = "2-digit"; }
    return d.toLocaleString(undefined, opts);
  }

  function renderOrder(o) {
    const card = el("div", "order");

    const head = el("div", "order__head");
    head.appendChild(el("span", "order__id", "Order " + o.id));
    head.appendChild(el("span", "order__badge order__badge--" + o.status, o.status_label));
    card.appendChild(head);

    [["Placed", fmtDate(o.placed_at)],
     ["Carrier", o.carrier],
     ["Tracking", o.tracking_number],
     ["Expected", o.eta ? fmtDate(o.eta) : null],
     ["Ship to", o.city]].forEach(([k, v]) => {
      if (!v) return;
      const row = el("div", "order__row");
      row.appendChild(el("span", "order__key", k));
      row.appendChild(el("span", "", v));
      card.appendChild(row);
    });

    const items = el("div", "order__items");
    (o.items || []).forEach((i) => {
      const row = el("div", "order__item");
      row.appendChild(el("span", "", i.qty + " x " + i.name));
      row.appendChild(el("span", "", (i.price * i.qty).toFixed(2)));
      items.appendChild(row);
    });
    const total = el("div", "order__item");
    total.appendChild(el("strong", "", "Total (" + o.currency + ")"));
    total.appendChild(el("strong", "", Number(o.total).toFixed(2)));
    items.appendChild(total);
    card.appendChild(items);

    const list = el("ul", "order__timeline");
    (o.events || []).forEach((e) => {
      list.appendChild(el("li", "order__event", fmtDate(e.ts, true) + ": " + e.note));
    });
    card.appendChild(list);
    return card;
  }

  function renderMessage(m, animate) {
    const row = el("div", "msg msg--" + m.role + (animate ? " is-new" : ""));

    if (m.role === "bot") {
      const avatar = el("div", "avatar");
      avatar.appendChild(icon("bag"));
      row.appendChild(avatar);
    }

    const col = el("div", "msg__col");
        col.appendChild(el("div", "bubble", m.text));
    if (m.ticket) col.appendChild(renderTicket(m.ticket));
    if (m.order) col.appendChild(renderOrder(m.order));
    groupsFor(m).forEach((g) => col.appendChild(renderGroup(g)));

    if (m.handover) {
      const b = el("button", "btn", "Talk to an agent");
      b.type = "button";
      b.addEventListener("click", () => send(AGENT_QUESTION));
      col.appendChild(b);
    }
    if (m.kind === "answer") col.appendChild(renderFeedback(m, row));

    col.appendChild(el("span", "msg__time", fmtTime(m.ts)));
    row.appendChild(col);
    return row;
  }

  function addMessage(m, animate = true) {
    state.messages.push(m);
    messagesEl.appendChild(renderMessage(m, animate));
    persist();
    scrollToEnd();
  }

  function showTyping() {
    const row = el("div", "msg msg--bot is-new");
    row.setAttribute("role", "status");
    row.setAttribute("aria-label", "Assistant is typing");
    const avatar = el("div", "avatar");
    avatar.appendChild(icon("bag"));
    row.appendChild(avatar);
    const bubble = el("div", "bubble bubble--typing");
    for (let i = 0; i < 3; i++) bubble.appendChild(el("span"));
    row.appendChild(bubble);
    messagesEl.appendChild(row);
    scrollToEnd();
    return row;
  }

  // ------------------------------------------------------------ chat flow
    function botFromResponse(d, question) {
    const m = {
      order: d.order || null,
      role: "bot",
      text: d.reply || "Sorry, something went wrong.",
      ts: Date.now(),
      kind: d.status,
      groups: [],
      handover: Boolean(d.offer_handover),
      ticket: d.ticket || null,
      feedback: null,
      question,
      faqId: d.matched ? d.matched.id : null,
      confidence: d.confidence,
    };
    const related = (d.suggestions || []).map((s) => ({
      label: s.question, action: "ask", value: s.question,
    }));
    if (related.length) {
      m.groups.push({
        label: d.status === "answer" ? "Related questions" : null,
        chips: related,
      });
    }
    return m;
  }
  async function send(raw) {
    const text = (raw || "").trim();
    if (!text || state.busy) return;

    state.busy = true;
    addMessage({ role: "user", text, ts: Date.now() });
    input.value = "";
    updateSendState();

    const typing = showTyping();
    const started = performance.now();
    let data = null;

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          history: state.history.slice(-MAX_HISTORY),
          last_topic: state.lastTopic,
        }),
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      data = await res.json();
    } catch {
      data = null;
    }

    // Replies arrive in milliseconds; a short pause makes the typing indicator readable.
    const remaining = MIN_TYPING_MS - (performance.now() - started);
    if (remaining > 0) await sleep(remaining);
    typing.remove();

    if (data) {
      state.history.push({ role: "user", text }, { role: "bot", text: data.reply });
            state.lastTopic = data.topic || null;
      addMessage(botFromResponse(data, text));
    } else {
      addMessage({
        role: "bot",
        kind: "error",
        text: "I can't reach the server right now. Please try again in a moment.",
        ts: Date.now(),
      });
    }

    state.busy = false;
    updateSendState();
  }

  async function showTopic(name) {
    if (state.busy) return;
    state.busy = true;
    updateSendState();

    addMessage({ role: "user", text: name, ts: Date.now() });
    const typing = showTyping();
    await sleep(400);
    typing.remove();

    const questions = state.categories[name] || [];
    addMessage({
      role: "bot",
      kind: "topic",
      text: "Here are common questions in " + name + ":",
      ts: Date.now(),
      groups: [{
        label: null,
        chips: questions.map((q) => ({ label: q.question, action: "ask", value: q.question })),
      }],
    });

    state.busy = false;
    updateSendState();
  }

  // ------------------------------------------------------------ start / restart
  function startFresh() {
    state.messages = [];
    state.history = [];
    state.lastTopic = null;
    messagesEl.replaceChildren();
    addMessage({ role: "bot", kind: "welcome", text: WELCOME, ts: Date.now() });
  }

  async function loadCategories() {
    try {
      const res = await fetch("/api/categories");
      if (res.ok) state.categories = await res.json();
    } catch { /* the topic chips are simply skipped */ }
  }

  async function init() {
    await loadCategories();

    if (restore()) {
      messagesEl.replaceChildren(...state.messages.map((m) => renderMessage(m, false)));
      scrollToEnd(true);
    } else {
      startFresh();
    }

    updateSendState();
    if (window.matchMedia("(pointer: fine)").matches) input.focus();
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    send(input.value);
  });
  input.addEventListener("input", updateSendState);
  restartBtn.addEventListener("click", () => {
    if (state.busy) return;
    startFresh();
    input.focus();
  });

  init();
})();