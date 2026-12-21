// Replays the recorded runs in runs.js. Everything is written with textContent: request text is data.
{
  const el = (tag, cls, ...kids) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    n.append(...kids.filter(k => k != null && k !== ""));
    return n;
  };
  const inr = n => "₹" + Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 });
  // Amounts only: a number that is part of a reference (INV-1006, HW-POS) stays as it is.
  const money = s => s.replace(/(^|[\s])₹?(\d{4,}(?:\.\d+)?)(?=[\s.,)]|$)/g, (_, a, n) => a + inr(n));
  const sentence = s => s ? s[0].toUpperCase() + s.slice(1) : s;
  const words = s => s.replace(/_/g, " ");

  const INTENT = {
    "support.delivery_issue": "a delivery problem", "support.refund_request": "a refund request",
    "finance.credit_note": "a credit note", "sales.new_lead": "a new sales lead",
  };
  const POLICY = {
    "support.return_window_days": "return window", "support.refund_auto_approve_limit_inr": "refund limit",
    "finance.credit_note_auto_approve_limit_inr": "credit note limit",
  };
  const TOOL = {
    create_ticket: r => ["Opened ticket " + r.ticket_number],
    classify_ticket: r => ["Set priority to " + r.priority],
    request_refund: r => ["Prepared refund " + r.refund_number],
    process_refund: r => ["Released refund " + r.refund_number],
    settle_refund: r => [`Paid and wrote credit note ${r.credit_note_number}`, "Simulated bank payout"],
    resolve_ticket: r => ["Closed ticket " + r.ticket_number],
    create_replacement_order: r => ["Created replacement order " + r.order_number],
    escalate_case: r => ["Passed to a " + words(r.assigned_role)],
    issue_credit_note: () => ["Asked to issue the credit note"],
    create_lead: () => ["Saved the lead"],
    qualify_lead: r => [`Scored the lead ${r.score} out of 100`],
    create_opportunity: () => ["Opened a sales opportunity"],
  };
  const END = {
    completed: "Completed", awaiting_approval: "Waiting for a manager",
    escalated: "Handed to a person", needs_clarification: "Asked instead of guessing",
  };

  const events = r => {
    const u = r.understood, out = [];
    const facts = [...(u.orders || []), ...(u.invoices || []),
      u.products ? (u.quantity ? u.quantity + " × " : "") + u.products.join(", ") : "",
      u.company_name, u.preference ? "wants a " + u.preference : ""].filter(Boolean);
    out.push({ t: "Read as " + (INTENT[u.intent] || u.intent), d: facts.join(" · ") });
    if (r.matched_by) {
      out.push(r.matched_by.startsWith("no ") ? { t: "Found no customer or order to act on", wait: true, d: "Nothing is changed without one" }
        : { t: "Matched the customer by " + r.matched_by });
    }
    for (const t of r.tools) {
      if (t.status === "approval_required") {
        out.push({ t: "Stopped for approval", wait: true, d: sentence(money(t.policy.why.join("; "))) });
        if (r.approval && r.approval.status !== "pending")
          out.push({ t: sentence(words(r.approval.role)) + " approved it" });
        continue;
      }
      const [title, extra] = (TOOL[t.name] || (() => [sentence(words(t.name))]))(t.result);
      const passed = t.policy && t.policy.outcome === "allowed" && t.policy.keys.map(k => POLICY[k] || k).join(", ");
      out.push({ t: title, d: extra || (passed ? "Policy checked: " + passed : "") });
    }
    return out;
  };

  const panel = document.getElementById("run"), tabs = document.querySelector(".tabs");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let timer = 0;

  const show = (r, animate) => {
    clearInterval(timer);
    const items = events(r).map(e => el("li", e.wait ? "wait" : "", el("b", "", e.t), e.d ? el("small", "", e.d) : null));
    const end = el("div", "end-note " + r.status, el("b", "", END[r.status] || words(r.status)), money(r.summary));
    const again = el("button", "", "Replay");
    again.type = "button";
    again.onclick = () => show(r, true);
    panel.replaceChildren(el("blockquote", "", "“" + r.text + "”"), el("ol", "", ...items), end,
      el("div", "foot", `${r.ms} ms of processing`, again));
    if (!animate || still.matches) return;
    const queue = [...items, end];
    queue.forEach(n => n.classList.add("off"));
    timer = setInterval(() => {
      queue.shift().classList.remove("off");
      if (!queue.length) clearInterval(timer);
    }, 260);
  };

  const select = (i, focus) => {
    [...tabs.children].forEach((b, j) => {
      b.setAttribute("aria-selected", i === j);
      b.tabIndex = i === j ? 0 : -1;
    });
    panel.setAttribute("aria-labelledby", "tab" + i);
    if (focus) tabs.children[i].focus();
    show(window.RUNS[i], true);
  };
  window.RUNS.forEach((r, i) => {
    const b = el("button", "", r.label, el("small", "", END[r.status]));
    b.type = "button"; b.id = "tab" + i;
    b.setAttribute("role", "tab"); b.setAttribute("aria-controls", "run");
    b.setAttribute("aria-selected", i === 0); b.tabIndex = i ? -1 : 0;
    b.onclick = () => select(i);
    tabs.append(b);
  });
  tabs.onkeydown = e => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const now = [...tabs.children].indexOf(document.activeElement), n = window.RUNS.length;
    select((now + step + n) % n, true);
  };
  panel.setAttribute("aria-labelledby", "tab0");
  show(window.RUNS[0], false);

  // Videos: play when visible, never against "reduce motion"; each has its own pause button.
  const label = v => { document.querySelector(`[data-for=${v.id}]`).textContent = v.paused ? "Play video" : "Pause video"; };
  const held = new Set();
  const seen = new IntersectionObserver(list => {
    for (const { target: v, isIntersecting } of list) {
      if (!isIntersecting) v.pause();
      else if (!still.matches && !held.has(v)) v.play().catch(() => {});
    }
  }, { threshold: 0.25 });
  for (const v of document.querySelectorAll("video")) {
    v.onplay = v.onpause = () => label(v);
    label(v);
    seen.observe(v);
    document.querySelector(`[data-for=${v.id}]`).onclick = () => {
      if (v.paused) { held.delete(v); v.play(); } else { held.add(v); v.pause(); }
    };
  }
  const film = document.getElementById("demo"), chapters = [...document.querySelectorAll(".chapters button")];
  const starts = chapters.map(c => Number(c.dataset.t));
  chapters.forEach((c, i) => c.onclick = () => { film.currentTime = starts[i]; held.delete(film); film.play().catch(() => {}); });
  const progress = () => {
    const t = film.currentTime, end = film.duration || 22.4;
    chapters.forEach((c, i) => {
      const a = starts[i], b = starts[i + 1] || end;
      c.style.setProperty("--p", Math.max(0, Math.min(1, (t - a) / (b - a))));
      if (t >= a && t < b) c.setAttribute("aria-current", "step"); else c.removeAttribute("aria-current");
    });
    if (!film.paused) requestAnimationFrame(progress);
  };
  film.addEventListener("play", progress); film.addEventListener("seeked", progress);

  // The three cards on the opening video: one recorded refund, step by step.
  const cards = [...document.querySelectorAll(".ticker li")];
  if (!still.matches) {
    let n = 1;
    const step = () => { cards.forEach((c, i) => c.classList.toggle("off", i >= n)); n = n % (cards.length + 1) + 1; };
    step(); setInterval(step, 2400);
  }

  const url = (window.SITE || {}).demoUrl;
  if (url && /^https:\/\//.test(url))
    for (const a of document.querySelectorAll(".demo")) { a.href = url; a.hidden = false; }
}
