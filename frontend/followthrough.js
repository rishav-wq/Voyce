// What happens after the moment that matters (28 Dec 2026, product audit): starting drafts in one screen, why a draft
// was skipped, what a paused or finished plan should say, and how the posts did. Used by dashboard.html, whose helpers
// (getToken, toast, currentProfiles, _escHtml, openUpgradeModal, loadProfiles) are globals there.
(function () {
  const CSS = `
  .ft-back { position: fixed; inset: 0; z-index: 4000; background: rgba(22,24,29,.42); display: flex; align-items: center; justify-content: center; padding: 16px; animation: ft-in .18s ease-out; }
  .ft-sheet { background: #fff; border-radius: 16px; width: 460px; max-width: 100%; max-height: calc(100vh - 32px); overflow: auto; padding: 26px; box-sizing: border-box; box-shadow: 0 12px 40px rgba(16,24,40,.18); animation: ft-up .18s cubic-bezier(.2,.8,.2,1); }
  @keyframes ft-in { from { opacity: 0; } } @keyframes ft-up { from { opacity: 0; transform: translateY(16px); } }
  @media (prefers-reduced-motion: reduce) { .ft-back, .ft-sheet { animation-duration: .01ms; } }
  .ft-sheet h2 { font-size: 21px; line-height: 1.25; margin: 0 0 6px; color: #16181d; }
  .ft-sheet p { font-size: 15px; line-height: 1.55; color: #3b4350; margin: 0 0 18px; }
  .ft-lab { display: block; font-size: 13.5px; font-weight: 600; color: #16181d; margin: 0 0 8px; }
  .ft-days { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; margin: 0 0 20px; }
  .ft-days button { min-height: 46px; padding: 0; border: 1.5px solid #d3d8e0; border-radius: 10px; background: #fff; color: #3b4350; font: inherit; font-size: 14px; font-weight: 600; cursor: pointer; transition: background .12s, border-color .12s, color .12s; }
  .ft-days button[aria-pressed=true] { background: #24365e; border-color: #24365e; color: #fff; }
  .ft-sheet input[type=time] { font: inherit; font-size: 16px; padding: 10px 12px; border: 1.5px solid #d3d8e0; border-radius: 10px; min-height: 46px; box-sizing: border-box; }
  .ft-go { display: block; width: 100%; min-height: 50px; margin: 22px 0 0; border: 0; border-radius: 10px; background: #24365e; color: #fff; font: inherit; font-size: 16px; font-weight: 700; cursor: pointer; }
  .ft-go:hover { background: #1c2b4d; } .ft-go:disabled { background: #9aa7c0; cursor: default; }
  .ft-later { display: block; margin: 10px auto 0; background: none; border: 0; color: #5b6270; font: inherit; font-size: 14px; padding: 10px; cursor: pointer; text-decoration: underline; }
  .ft-sheet :focus-visible, .ft-card :focus-visible { outline: 3px solid #7aa2ff; outline-offset: 2px; }
  .ft-err { color: #b42318; font-size: 14px; margin: 12px 0 0; }
  .ft-ok { width: 44px; height: 44px; border-radius: 50%; background: #e6f4ea; color: #15803d; display: flex; align-items: center; justify-content: center; font-size: 22px; font-weight: 700; margin: 0 0 14px; }
  .ft-chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0 0; }
  .ft-chips button { min-height: 42px; padding: 9px 15px; border: 1.5px solid #d3d8e0; border-radius: 999px; background: #fff; color: #16181d; font: inherit; font-size: 14px; font-weight: 600; cursor: pointer; transition: border-color .12s, background .12s; }
  .ft-chips button:hover { border-color: #24365e; } .ft-chips button[aria-pressed=true] { border-color: #24365e; background: #f1f4fa; }
  .ft-thanks { margin: 12px 0 0; padding: 11px 14px; border-radius: 10px; background: #e6f4ea; color: #05603a; font-size: 14.5px; line-height: 1.5; }
  .ft-card h3 { font-size: 20px; line-height: 1.3; margin: 0 0 8px; color: #16181d; } .ft-card p { font-size: 15px; color: #3b4350; }
  .ft-card .qe-actions .act-btn { min-height: 44px; font-size: 14.5px; padding: 10px 18px; display: inline-flex; align-items: center; }
  .ft-stats { display: flex; flex-wrap: wrap; gap: 10px 48px; margin: 6px 0 20px; padding: 0; }
  .ft-stats div { display: flex; flex-direction: column; } .ft-stats b { font: 600 38px/1.05 'Space Grotesk', sans-serif; letter-spacing: -.03em; color: #16181d; font-variant-numeric: tabular-nums; }
  .ft-stats span { font-size: 15px; color: #5b6270; margin-top: 5px; }
  .ft-res { background: #fff; border: 1px solid #e3e6ec; border-radius: 16px; padding: 24px 26px 10px; margin: 0 0 18px; }
  .ft-res .ft-when { font-size: 15px; color: #5b6270; margin: 0 0 14px; }
  .ft-rows { border-top: 1px solid #e9ecf1; margin: 0; padding: 0; list-style: none; }
  .ft-rows li:last-child { border-bottom: 0; }
  .ft-rows .m { height: 8px; border-radius: 9px; background: #eef0f4; overflow: hidden; } .ft-rows .m i { display: block; height: 100%; border-radius: 9px; background: #9aa8c9; } .ft-rows .top .m i { background: #15803d; }
  .ft-rows li { display: grid; grid-template-columns: 62px minmax(0, 1fr) 140px 196px; gap: 4px 18px; align-items: center; padding: 12px 0; border-bottom: 1px solid #e9ecf1; font-size: 15px; }
  .ft-rows .d { color: #5b6270; font-size: 14.5px; } .ft-rows a { color: #16181d; text-decoration: none; line-height: 1.45; } .ft-rows a:hover { text-decoration: underline; }
  .ft-rows .n { color: #3b4350; font-size: 14.5px; white-space: nowrap; text-align: right; font-variant-numeric: tabular-nums; } .ft-rows .n b { color: #16181d; }
  .ft-rows .best { display: inline-block; margin-left: 8px; font-size: 12.5px; font-weight: 600; color: #15803d; }
  .ft-url { display: flex; gap: 8px; flex-wrap: wrap; margin: 4px 0 0; } .ft-url input { flex: 1 1 240px; min-height: 46px; border: 1.5px solid #d3d8e0; border-radius: 10px; padding: 10px 12px; font: inherit; font-size: 16px; box-sizing: border-box; }
  @media (max-width: 600px) { .ft-sheet { padding: 22px 18px; } .ft-rows li { grid-template-columns: minmax(0, 1fr) auto; gap: 2px 14px; } .ft-rows .d { grid-row: 2; grid-column: 1; } .ft-rows .m { display: none; } .ft-rows .n { grid-row: 1 / 3; grid-column: 2; white-space: normal; max-width: 104px; } .ft-res { padding: 20px 18px 6px; } .ft-stats { gap: 10px 32px; } .ft-stats b { font-size: 32px; } }`;
  const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);

  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const head = () => ({ "Content-Type": "application/json", "x-token": getToken() || "" });
  const many = (n, one) => `${Number(n).toLocaleString("en-IN")} ${one}${n === 1 ? "" : "s"}`;
  const day = (iso, o) => new Date(/Z$|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z").toLocaleDateString("en-GB", o || { day: "numeric", month: "long" });
  const profiles = () => (typeof currentProfiles !== "undefined" && currentProfiles) || [];
  const partner = () => !!window.PARTNER;
  async function call(url, body) {
    const r = await fetch(url, body === undefined ? { headers: head() } : { method: "POST", headers: head(), body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Try again."); e.status = r.status; throw e; }
    return data;
  }

  // ── Start drafts: days, time, one button ────────────────────────────────────────────────────────────────────────
  const DAYS = [["Mon", "Monday"], ["Tue", "Tuesday"], ["Wed", "Wednesday"], ["Thu", "Thursday"], ["Fri", "Friday"], ["Sat", "Saturday"], ["Sun", "Sunday"]];
  function close(back) { back.remove(); document.removeEventListener("keydown", back._esc); if (back._from && back._from.focus) back._from.focus(); }
  window.vfStart = function (pid, opts) {
    opts = opts || {};
    const p = profiles().find(x => x.id === pid) || profiles().find(x => !x.active) || profiles()[0];
    if (!p) { window.location.href = "/onboarding"; return; }
    const free = (window._planInfo || {}).plan === "free";
    let on = Array.isArray(p.post_days) && p.post_days.length && p.post_days.length < 7 ? [...p.post_days] : [0, 2, 4];
    const back = document.createElement("div");
    back.className = "ft-back"; back._from = document.activeElement;
    back.innerHTML = `<div class="ft-sheet" role="dialog" aria-modal="true" aria-labelledby="ft-h">
      <h2 id="ft-h">${esc(opts.title || "When should your drafts come?")}</h2>
      <p>${esc(opts.text || (free ? "Voyce writes a post on these days and emails it to you to approve. Your free tries cover the first ones."
                                  : "Voyce writes a post on these days and emails it to you to approve. Nothing is posted without your tap."))}</p>
      <span class="ft-lab" id="ft-dl">Days</span>
      <div class="ft-days" role="group" aria-labelledby="ft-dl">${DAYS.map(([s, l], i) => `<button type="button" data-d="${i}" aria-label="${l}" aria-pressed="${on.includes(i)}">${s}</button>`).join("")}</div>
      <label class="ft-lab" for="ft-time">Time${p.timezone ? ` <span style="font-weight:400;color:#5b6270;">(${esc(p.timezone.split("/").pop().replace(/_/g, " "))} time)</span>` : ""}</label>
      <input type="time" id="ft-time" value="${esc(p.post_time || "09:00")}">
      <div class="ft-err" role="alert" hidden></div>
      <button type="button" class="ft-go">Start my drafts</button>
      <button type="button" class="ft-later">Not now</button></div>`;
    document.body.appendChild(back);
    const err = back.querySelector(".ft-err"), go = back.querySelector(".ft-go");
    back.querySelectorAll(".ft-days button").forEach(b => b.onclick = () => {
      const i = +b.dataset.d; on = on.includes(i) ? on.filter(x => x !== i) : [...on, i].sort();
      b.setAttribute("aria-pressed", on.includes(i)); go.disabled = !on.length;
    });
    back.querySelector(".ft-later").onclick = () => close(back);
    back.onclick = e => { if (e.target === back) close(back); };
    back._esc = e => { if (e.key === "Escape") close(back); };
    document.addEventListener("keydown", back._esc);
    go.focus({ preventScroll: true });
    go.onclick = async () => {
      go.disabled = true; go.textContent = "Starting…"; err.hidden = true;
      try {
        const r = await call(`/companies/${encodeURIComponent(p.id)}/start`, { days: on, post_time: back.querySelector("#ft-time").value || "09:00", timezone: p.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || "" });
        if (window.vTrack) vTrack("drafts_started", { days: on.length, from: opts.from || "app" });
        const n = r.next;
        back.querySelector(".ft-sheet").innerHTML = `<div class="ft-ok" aria-hidden="true">✓</div><h2>${n ? `Your first draft comes on ${esc(n.label)}` : "Your drafts are on"}</h2>
          <p>${n ? `At ${esc(n.time)}, by email. ` : ""}Read it, change anything, and tap Approve. ${p.li_connected === false ? "LinkedIn asks you to connect the first time." : ""}</p><button type="button" class="ft-go">Done</button>`;
        const done = back.querySelector(".ft-go"); done.focus();
        done.onclick = () => close(back);
        if (window.loadProfiles) loadProfiles();
      } catch (e) {
        go.disabled = false; go.textContent = "Start my drafts";
        if (String(e.message).startsWith("PLAN_LIMIT:")) { err.innerHTML = `${esc(e.message.slice(11))} <a href="#" style="color:#24365e;font-weight:600;">See Pro</a>`; err.querySelector("a").onclick = ev => { ev.preventDefault(); close(back); openUpgradeModal(); }; }
        else err.textContent = e.message;
        err.hidden = false;
      }
    };
  };
  // After a payment: if no profile gets drafts yet, that is the one thing left to do
  window.vfAfterPayment = function () {
    if (!profiles().length) { window.location.href = "/onboarding"; return; }
    if (!profiles().some(p => p.active)) vfStart("", { title: "You're on Pro. When should your drafts come?", from: "payment" });
  };

  // ── Why a draft was skipped, or left unanswered ─────────────────────────────────────────────────────────────────
  const WHY = [["voice", "Doesn't sound like me"], ["topic", "Wrong topic"], ["facts", "Something's not right in it"], ["busy", "Good post, wrong day"]];
  function chips(box, url, busyLabel) {
    box.innerHTML = `<div class="ft-chips">${WHY.map(([k, l]) => `<button type="button" data-k="${k}">${esc(k === "busy" && busyLabel ? busyLabel : l)}</button>`).join("")}</div>`;
    box.querySelectorAll("button").forEach(b => b.onclick = async () => {
      box.querySelectorAll("button").forEach(x => { x.disabled = true; x.setAttribute("aria-pressed", x === b); });
      try {
        const r = await call(url, { reason: b.dataset.k });
        box.innerHTML = `<div class="ft-thanks" role="status">${esc(r.message)}</div>`;
      } catch (e) { box.querySelectorAll("button").forEach(x => { x.disabled = false; }); toast(e.message, "error"); }
    });
  }
  window.vfSkipWhy = function (host, pendingId) {
    if (!host || !pendingId || partner()) return;
    const d = document.createElement("div");
    d.style.flexBasis = "100%";
    d.innerHTML = `<b style="font-size:14.5px;color:#16181d;">What was wrong with it?</b><div></div>`;
    host.prepend(d);
    chips(d.lastElementChild, `/pending/${encodeURIComponent(pendingId)}/why`);
  };

  // ── Queue when no draft is coming: paused, finished, used up or never started ───────────────────────────────────
  window.vfQueueState = function (list, section, empty) {
    document.body.classList.remove("ft-state", "ft-ended");
    if (partner() || !list.length) return false;
    const info = window._planInfo || {};
    const left = info.limit === -1 ? 99 : Math.max(0, (info.limit || 0) - (info.used || 0));
    const show = html => { section.style.display = "none"; empty.style.display = ""; empty.innerHTML = `<div class="ft-card">${html}</div>`;
      if (!window._pendingCount) document.body.classList.add("ft-state"); };
    const active = list.filter(p => p.active), p = active[0] || list.find(x => x.paused_reason) || list[0];
    if (info.plan === "free" && info.ended_at && left === 0) {
      document.body.classList.add("ft-ended");
      show(`<h3>Your Pro ended on ${esc(day(info.ended_at))}</h3><div class="ft-stats" hidden></div>
        <p class="ft-best">No new drafts are being written. Your profile, your stories and your days are all saved.</p>
        <div class="qe-actions"><button class="act-btn primary" onclick="openUpgradeModal()">Renew Pro</button><a class="act-btn" href="#results">See all results</a></div>`);
      call(`/companies/${encodeURIComponent(p.id)}/results`).then(r => {
        const q = r.period, box = empty.querySelector(".ft-stats"); if (!q || !box || !q.posts) return;
        const cells = [[q.posts, q.posts === 1 ? "post went out" : "posts went out"]];
        if (q.reactions != null) cells.push([q.reactions, "reactions"], [q.comments, "comments"]);
        box.innerHTML = cells.map(([n, l]) => `<div><b>${Number(n).toLocaleString("en-IN")}</b><span>${l}</span></div>`).join(""); box.hidden = false;
        if (q.best) empty.querySelector(".ft-best").insertAdjacentHTML("beforebegin", `<p>Your best: <a href="${esc(q.best.url)}" target="_blank" rel="noopener" style="color:#16181d;">"${esc(q.best.line)}"</a>, ${many(q.best.reactions, "reaction")}.</p>`);
      }).catch(() => {});
      return true;
    }
    if (info.plan === "free" && left === 0 && !info.ended_at) {
      document.body.classList.add("ft-ended");
      show(`<h3>Your free tries are used</h3><p>Pro keeps the drafts coming on the days you choose. Your profile and everything you've told Voyce are saved.</p>
        <div class="qe-actions"><button class="act-btn primary" onclick="openUpgradeModal()">See Pro</button></div>`);
      return true;
    }
    if (active.length) return false;
    if (p.paused_reason === "unanswered") {
      show(`<h3>Voyce paused your drafts${p.paused_at ? ` on ${esc(day(p.paused_at))}` : ""}</h3>
        <p style="margin-bottom:6px;">The last five went unanswered, so it stopped writing. What was wrong with them?</p><div class="ft-why"></div>
        <div class="qe-actions" style="margin-top:18px;"><button class="act-btn primary">Start my drafts again</button><a class="act-btn" href="/tool">Write a post now</a></div>`);
      chips(empty.querySelector(".ft-why"), `/companies/${encodeURIComponent(p.id)}/pause-why`, "Nothing, I was busy");
      empty.querySelector(".act-btn.primary").onclick = () => vfStart(p.id, { title: "Start your drafts again", from: "paused" });
      return true;
    }
    show(`<h3>No drafts are coming yet</h3><p>Choose your days and Voyce writes a post on each of them and emails it to you to approve.${info.plan === "free" ? " Your free tries cover the first ones." : ""}</p>
      <div class="qe-actions"><button class="act-btn primary">Choose my days</button><a class="act-btn" href="/tool">Write a post now</a></div>`);
    empty.querySelector(".act-btn.primary").onclick = () => vfStart(p.id, { from: "queue" });
    return true;
  };

  // ── Results: the reactions on their own posts ───────────────────────────────────────────────────────────────────
  let _resFor = "";
  window.vfResults = async function (force) {
    const host = document.getElementById("analytics-section"); if (!host || partner()) return;
    const p = profiles().find(x => x.active) || profiles().find(x => x.linkedin_url) || profiles()[0]; if (!p) return;
    if (_resFor === p.id && !force) return; _resFor = p.id;
    let box = document.getElementById("ft-results");
    if (!box) { box = document.createElement("div"); box.id = "ft-results"; box.className = "ft-res"; host.querySelector(".section-head").after(box); }
    const paint = r => {
      if (window._hmRes) { window._hmRes[p.id] = r; if (window.hmResults) hmResults(); }   // Home shows the same numbers
      const h = document.querySelector("#view-analytics .view-head h1"), top = r.state === "ok" && r.posts.find(x => x.id === r.best);
      if (h) h.textContent = top && r.posts.length > 1 ? `Your best post got ${many(top.reactions, "reaction")}` : "How your posts did";
      if (r.state === "no_url" || r.state === "partner") {
        box.innerHTML = r.state === "partner" ? "" : `<h3 style="margin:0 0 6px;font-size:18px;">See how your posts do</h3>
          <p style="font-size:15px;color:#3b4350;line-height:1.55;margin:0 0 12px;">Add your LinkedIn profile address. Voyce reads the public reactions on your own posts once a week. It never signs in to your account to do it.</p>
          <form class="ft-url"><input name="u" inputmode="url" autocomplete="url" placeholder="linkedin.com/in/your-name" aria-label="Your LinkedIn profile address"><button class="act-btn primary" style="min-height:46px;">Show my results</button></form><div class="ft-err" role="alert" hidden></div>`;
        const f = box.querySelector("form"); if (f) f.onsubmit = e => { e.preventDefault(); read(f.u.value.trim(), f.querySelector("button")); };
        return;
      }
      if (r.state === "unread") { box.innerHTML = `<p class="ft-when" role="status">Reading your LinkedIn posts. This takes about half a minute…</p>`; read("", null); return; }
      const u = r.usual, usual = u == null ? "" : u === Math.floor(u) ? `${u}` : `${Math.floor(u)} to ${Math.floor(u) + 1}`;
      const cells = [[r.posts.length, r.posts.length === 1 ? "post" : "posts"], [r.reactions, r.reactions === 1 ? "reaction" : "reactions"], [r.comments, r.comments === 1 ? "comment" : "comments"]];
      box.innerHTML = `<h3 style="margin:0 0 4px;font-size:18px;">Your last ${r.days} days on LinkedIn</h3>
        <p class="ft-when">Read from your public profile on ${esc(day(r.read_at, { weekday: "long", day: "numeric", month: "long" }))}.${usual ? ` Your posts usually get about ${usual} reactions.` : ""}</p>
        <div class="ft-stats">${cells.map(([n, l]) => `<div><b>${Number(n).toLocaleString("en-IN")}</b><span>${l}</span></div>`).join("")}</div>
        ${r.posts.length ? `<ul class="ft-rows">${[...r.posts].sort((a, b) => b.reactions - a.reactions || b.comments - a.comments).map(x => `<li${x.id === r.best && r.posts.length > 1 ? ' class="top"' : ""}><span class="d">${esc(day(x.at, { day: "numeric", month: "short" }))}</span>
          <span><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.line)}</a></span><span class="m" aria-hidden="true"><i style="width:${Math.round(x.reactions * 100 / Math.max(1, ...r.posts.map(y => y.reactions)))}%"></i></span>
          <span class="n"><b>${x.reactions}</b> ${x.reactions === 1 ? "reaction" : "reactions"}, <b>${x.comments}</b> ${x.comments === 1 ? "comment" : "comments"}</span></li>`).join("")}</ul>`
          : `<p style="font-size:15px;color:#3b4350;margin:0;">No posts in this time.</p>`}`;
      if (r.stale) read("", null, true);
    };
    const read = async (url, btn, quiet) => {
      const err = box.querySelector(".ft-err");
      if (btn) { btn.disabled = true; btn.textContent = "Reading…"; }
      try { paint(await call(`/companies/${encodeURIComponent(p.id)}/results/read`, { url })); }
      catch (e) {
        if (btn) { btn.disabled = false; btn.textContent = "Show my results"; }
        if (err) { err.textContent = e.message; err.hidden = false; }
        else if (!quiet) box.innerHTML = `<p class="ft-when" style="margin:0;">Voyce couldn't read your LinkedIn posts just now. They come with your Sunday email too.</p>`;
      }
    };
    try {
      const r = await call(`/companies/${encodeURIComponent(p.id)}/results`);
      for (const id of ["an-summary", "an-nodata", "analytics-grid", "analytics-empty", "analytics-trend-card"]) { const el = document.getElementById(id); if (el && r.state !== "partner") el.classList.add("ft-off"); }
      host.style.display = ""; paint(r);
    } catch (_) { box.remove(); _resFor = ""; }
  };
  st.textContent += "\n  .ft-off { display: none !important; }";

  // Links from emails: /setup?start=1 opens the days once the profiles are in
  window.vfFromLink = function () {
    const q = new URLSearchParams(location.search);
    if (!q.has("start") || !profiles().length) return;
    history.replaceState(null, "", location.pathname + location.hash);
    const off = profiles().find(p => !p.active);
    if (off && !profiles().some(p => p.active)) vfStart(off.id, { from: "email" });
  };
})();
