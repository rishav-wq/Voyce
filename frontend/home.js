// Home and Your material (31 Dec 2026). Home: the post to approve, this week, one question, how it's going. Your
// material: what every draft is written from, and the one thing that would help most now. Used by dashboard.html, whose
// helpers (currentProfiles, _escHtml, _knowsTiles, showView, openNotes, _getLog, _localISO, ah) are globals there.
(function () {
  const esc = s => _escHtml(String(s == null ? "" : s));
  const cut = (s, n) => { const t = String(s || "").replace(/\s+/g, " ").trim(); return t.length > n ? t.slice(0, n).replace(/\s+\S*$/, "") + "…" : t; };
  const profiles = () => (typeof currentProfiles !== "undefined" && currentProfiles) || [];
  const partner = () => !!window.PARTNER;
  const DAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const dayMonth = iso => new Date(/Z$|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z").toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const weekday = d => d.toLocaleDateString("en-GB", { weekday: "long" });

  // ── The head: which post, and what happens if they do nothing ─────────────────────────────────────────────────
  window.hmHead = function (items) {
    const h = document.getElementById("home-title"), s = document.getElementById("today-sub");
    if (!h || !s) return;
    const needs = (items || []).filter(x => x && x.status !== "held"), later = (items || []).length - needs.length;
    const kept = later ? ` ${later === 1 ? "One more is" : `${later} more are`} approved for later.` : "";
    if (!needs.length) {
      h.textContent = later ? (later === 1 ? "One post is approved for later" : `${later} posts are approved for later`) : "Nothing needs you right now";
      const run = profiles().filter(p => p.active), info = window._planInfo || {}, out = info.plan === "free" && info.limit !== -1 && (info.used || 0) >= (info.limit || 0);
      if (window._profilesLoaded && !profiles().length) { h.textContent = "Welcome to Voyce"; s.textContent = "Set up a profile and Voyce writes your first post."; return; }
      if (!run.length || out) { s.textContent = window._profilesLoaded ? "No drafts are coming yet." : ""; return; }
      const soon = run.map(p => {   // the next posting day of each profile, and the nearest of them
        const days = _postDays(p) || [0, 1, 2, 3, 4, 5, 6], n = new Date(), hm = `${String(n.getHours()).padStart(2, "0")}:${String(n.getMinutes()).padStart(2, "0")}`;
        for (let i = 0; i <= 7; i++) { const d = new Date(Date.now() + i * 864e5); if (days.includes((d.getDay() + 6) % 7) && (i || hm < (p.post_time || "09:00"))) return [i, d, p]; }
        return [9, n, p];
      }).sort((a, b) => a[0] - b[0])[0], [i, d, p] = soon, when = i === 0 ? "today" : i === 1 ? "tomorrow" : `on ${weekday(d)}`;
      s.textContent = p.approval_mode === false && !_approvalOnly() ? `The next post goes out ${when} at ${_timeLabel(p)}.` : `Your next draft comes ${when} at ${_timeLabel(p)}, by email.`;
      return;
    }
    if (needs.length > 1) { h.textContent = `${needs.length} posts are ready`; s.textContent = "Nothing goes out until you approve." + kept; return; }
    const p = needs[0], prof = profiles().find(x => x.id === p.company_id), made = _tsLocal(p.created_at);
    h.textContent = p.status === "delivery_unknown" ? "Check one post on LinkedIn" : isNaN(made) ? "Your post is ready" : `${weekday(made)}'s post is ready`;
    let next = "";
    if (prof && prof.active && !p.kept && p.format !== "diy_video") {
      const days = _postDays(prof) || [0, 1, 2, 3, 4, 5, 6];
      for (let i = 1; i <= 7 && !next; i++) { const d = new Date(Date.now() + i * 864e5); if (days.includes((d.getDay() + 6) % 7)) next = weekday(d); }
    }
    s.textContent = `Nothing goes out until you approve.${next ? ` If you don't, ${next}'s draft takes its place.` : ""}${kept}`;
  };

  // The photo and headline on each draft: the drafts can load before the profiles do
  window.hmWho = function () {
    document.querySelectorAll("[data-who]").forEach(el => {
      const p = profiles().find(x => x.id === el.dataset.who); if (!p) return;
      const av = el.querySelector(".pend-av"), meta = el.querySelector(".pend-meta");
      if (av && /^[A-Za-z0-9+/=]+$/.test(p.li_photo || "")) av.innerHTML = `<img src="data:image/jpeg;base64,${p.li_photo}" alt="">`;
      if (meta && p.designation) meta.textContent = p.designation;
    });
  };

  // "Edit": the caret goes to the end of the post, which was editable all along
  window.editPend = function (id) {
    const el = document.getElementById(`diy-caption-${id}`); if (!el) return;
    el.focus();
    const r = document.createRange(), s = getSelection(); r.selectNodeContents(el); r.collapse(false); s.removeAllRanges(); s.addRange(r);
  };

  // ── This week: a line per posting day, and up to two things that are theirs to do ─────────────────────────────
  window.hmWeek = async function () {
    const box = document.getElementById("hm-week"); if (!box) return;
    const active = profiles().filter(p => p.active).slice(0, 3);
    if (!active.length) { box.hidden = true; return; }
    const log = await _getLog(), now = new Date(), mon = new Date(now); mon.setDate(now.getDate() - (now.getDay() + 6) % 7);
    const today = _localISO(now), order = { posted: 0, pending_approval: 1, held: 1 };
    const waiting = new Set(Object.values(window._pendingById || {}).filter(x => x.status !== "held").map(x => x.company_id));
    const html = active.map(p => {
      const days = _postDays(p) || [0, 1, 2, 3, 4, 5, 6], res = (window._hmRes || {})[p.id], plan = (window._planData || {})[p.id];
      const rows = DAY.map((name, i) => {
        const d = new Date(mon); d.setDate(mon.getDate() + i); const iso = _localISO(d);
        const hits = (log || []).filter(e => e.company_id === p.id && _localISO(_tsLocal(e.timestamp)) === iso)
          .sort((a, b) => (order[a.status] ?? 2) - (order[b.status] ?? 2));
        // a draft that is waiting counts even before the log has it (Write now, a draft brought back)
        const wait = Object.values(window._pendingById || {}).find(x => x.company_id === p.id && x.status !== "held" && _localISO(_tsLocal(x.created_at)) === iso);
        const e = wait && (hits[0] || {}).status !== "posted" ? { status: "pending_approval", post_text: wait.post_text } : hits[0], fc = (p.week_forecast || []).find(f => f.date === iso);
        if (!e && (iso < today || !days.includes(i) || (fc && fc.off))) return "";   // a day that passed with nothing says nothing
        const job = ((plan || {}).this_week || []).find(x => x.date === iso);
        const first = e && String(e.post_text || "").split("\n").find(l => l.trim());
        let what = first ? cut(first, 60) : (job && job.job_label) || (fc && fc.post_type) || "Post", st;
        if (e && e.status === "posted") {
          const url = _liPostUrl(e.post_urn), m = res && first && (res.posts || []).find(x => cut(x.line, 40) === cut(first, 40));
          st = `<em class="ok">${m ? `${m.reactions} reaction${m.reactions === 1 ? "" : "s"}` : "Posted"}</em>`;
          what = url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(what)}</a>` : esc(what);
        } else {
          what = esc(what);
          st = e && e.status === "pending_approval" && waiting.has(p.id) ? `<em class="need">Needs you</em>`
            : e && e.status === "held" ? "<em>Saved</em>" : e ? "<em>Not posted</em>"
            : `<em>${iso === today ? "Today" : "Comes"} ${esc(p.post_time || "")}</em>`;
        }
        return `<div class="hm-day"><b>${name}</b><span>${what}</span>${st}</div>`;
      }).join("");
      return rows ? (active.length > 1 ? `<p class="hm-who">${esc(p.name)}</p>` : "") + rows : "";
    }).join("");
    const p0 = active[0], d0 = (window._planData || {})[p0.id];
    let part = "";
    if (d0 && active.length === 1) {
      const ticks = _planTicks(p0.id, d0.week);
      const todo = ((d0.text || {}).you || []).map((t, i) => [i, t.replace(/\s*\([^)]*\)\s*$/, "")]).filter(([i, t]) => !ticks[i] && !/weekly|moment/i.test(t)).slice(0, 2);   // the week's question has its own card below
      if (todo.length) part += `<div class="hm-part"><p>Your part</p>${todo.map(([i, t]) => `<label><input type="checkbox" onchange="planTick('${p0.id}', ${d0.week}, ${i}, this.checked)"><span>${esc(t)}</span></label>`).join("")}</div>`;
      if (d0.ask_numbers) part += `<div class="hm-part"><button type="button" class="hm-link" onclick="showView('plan')">Add this week's numbers (2 minutes)</button></div>`;
    }
    if (!html && !part) { box.hidden = true; return; }
    box.innerHTML = `<div class="hm-h"><h2>This week</h2>${active.length === 1 ? `<button type="button" class="hm-link" onclick="openWeekEditor('${p0.id}')">Change days</button>` : ""}</div>${html}${part}`;
    box.hidden = false;
  };

  // ── The last 30 days, in three numbers ────────────────────────────────────────────────────────────────────────
  window.hmResults = async function () {
    const box = document.getElementById("hm-results"); if (!box || partner()) return;
    const p = profiles().find(x => x.active) || profiles().find(x => x.linkedin_url) || profiles()[0]; if (!p) { box.hidden = true; return; }
    window._hmRes = window._hmRes || {};
    try {
      let r = window._hmRes[p.id];
      if (!r) { const q = await fetch(`/companies/${encodeURIComponent(p.id)}/results`, { headers: ah() }); if (!q.ok) throw 0; r = window._hmRes[p.id] = await q.json(); hmWeek(); }
      const more = `<button type="button" class="hm-link" onclick="showView('analytics')">`;
      if (r.state === "ok" && r.posts.length) {
        const n = [[r.posts.length, "post"], [r.reactions, "reaction"], [r.comments, "comment"]];
        box.innerHTML = `<h2>Last ${r.days} days</h2><div class="hm-nums">${n.map(([v, w]) => `<div><b>${Number(v).toLocaleString("en-IN")}</b><span>${w}${v === 1 ? "" : "s"}</span></div>`).join("")}</div>${more}See what worked</button>`;
      } else if (r.state === "no_url") {
        box.innerHTML = `<h2>See how your posts do</h2><p>Add your LinkedIn address once, and the reactions on your posts show up here.</p>${more}Add my address</button>`;
      } else if (r.state === "unread") {
        box.innerHTML = `<h2>See how your posts do</h2><p>Voyce hasn't read your posts yet. It takes about half a minute.</p>${more}Read them now</button>`;
      } else { box.hidden = true; return; }
      box.hidden = false;
    } catch (_) { box.hidden = true; }
  };

  window.hmHome = function () { hmWho(); hmHead(Object.values(window._pendingById || {})); hmWeek(); hmResults(); };

  // ── Your material ─────────────────────────────────────────────────────────────────────────────────────────────
  let _mat = "";
  window.pickMaterial = function (id) { _mat = id; renderMaterial(); };
  const STORY = new Set(["experience", "achievement", "process", "data"]);
  function next(raw, it) {
    const notes = raw.author_notes || [], stories = notes.filter(n => STORY.has(n.kind)), fresh = stories.filter(n => !n.used_at), id = raw.id;
    if (!it.voice.ok) return ["Start with two or three of your own posts", "Until then Voyce writes in a plain, general voice. Your posts teach it yours.", "Add my posts", it.voice.act];
    if (!stories.length) return ["One client story would help most right now", "You haven't added one yet, so the drafts lean on the news in your field.", "Add a story", `openNotes('${id}')`];
    if (!fresh.length) return ["One new client story would help most right now", "Voyce has used every story you've given it. Without a new one, the next drafts lean on the news.", "Add a story", `openNotes('${id}')`];
    if (!it.photos.ok) return ["Add a few real photos of you at work", "Voyce uses them as they are, and only when they fit the post.", "Add photos", it.photos.act];
    const rest = { career: ["Add your roles and years", "Then Voyce can write from your career without guessing.", "Upload LinkedIn PDF"], rules: ["Write down what Voyce must never say", "Client names, prices, words you'd never use.", "Add rules"],
                   topics: ["Add a second topic", "Two or three topics keep your posts from sounding the same.", "Edit topics"] };
    const k = Object.keys(rest).find(x => it[x] && !it[x].ok);
    return k ? [...rest[k], it[k].act] : null;
  }
  window.renderMaterial = function () {
    const host = document.getElementById("material-body"); if (!host) return;
    const list = profiles();
    if (!list.length) { host.innerHTML = window._profilesLoaded ? `<div class="mt-card"><h2>Start with a profile</h2><p>Tell Voyce who it writes as. Your stories, photos and rules live here after that.</p><div class="kn-act"><button type="button" class="act-btn primary" onclick="openModal()">Create a profile</button></div></div>` : ""; return; }
    const raw = list.find(p => p.id === _mat) || list.find(p => p.active) || list[0]; _mat = raw.id;
    const id = raw.id, t = _knowsTiles(raw), it = _knowsItems(raw), notes = raw.author_notes || [];
    const n = next(raw, it), fresh = notes.filter(x => !x.used_at).length;
    const row = (k, title) => { const x = t[k]; return x ? `<div class="mt-row"><h3>${title || x.title}<span class="${x.ok ? "ok" : ""}">${x.label}</span></h3><div class="kn-b">${x.body}</div>${x.acts ? `<div class="kn-act">${x.acts}</div>` : ""}</div>` : ""; };
    const recent = notes.slice().sort((a, b) => (!!a.used_at - !!b.used_at) || String(b.created_at || "").localeCompare(String(a.created_at || ""))).slice(0, 4)
      .map(x => `<li><span>${esc(cut(x.text, 90))}</span>${x.used_at ? `<em>Used ${esc(dayMonth(x.used_at))}</em>` : `<em class="new">Not used yet</em>`}</li>`).join("");
    const kit = (window._planData || {})[id] ? `<div class="mt-row"><h3>Your LinkedIn page</h3><div class="kn-b">Headline, About, banner and Featured, written for you to paste in.</div><div class="kn-act"><button type="button" class="act-btn" onclick="showView('plan');planPanel('${id}', 'kit')">Open my profile kit</button></div></div>` : "";
    const html = (list.length > 1 ? `<div class="mt-who" role="group" aria-label="Whose material">${list.map(p => `<button type="button" aria-pressed="${p.id === id}" onclick="pickMaterial('${p.id}')">${esc(p.name)}</button>`).join("")}</div>` : "")
      + (n ? `<div class="mt-next"><div><h2>${n[0]}</h2><p>${n[1]}</p></div><button type="button" class="act-btn" onclick="${n[3]}">${n[2]}</button></div>` : "")
      + `<div class="mt-grid"><div class="mt-col">
        <section class="mt-card" style="--o:1"><h2>Stories and wins</h2><p>${notes.length ? `${notes.length} saved${fresh ? `, ${fresh} not used yet` : ""}. Things that happened, in your words.` : "Things that happened, in your words. Two lines are enough."}</p>
          ${recent ? `<ul class="mt-notes">${recent}</ul>` : ""}<div class="kn-act"><button type="button" class="act-btn primary" onclick="openNotes('${id}')">Add a story</button><button type="button" class="act-btn" onclick="openNotes('${id}', 'achievement')">Add a win</button>${notes.length > 4 ? `<button type="button" class="act-btn" onclick="openNotes('${id}')">See all ${notes.length}</button>` : ""}</div></section>
        <section class="mt-card" style="--o:3"><h2>How you write</h2><p>Your voice, and what Voyce must never say.</p>${row("voice", "Your voice")}
          <div class="card-li-panel" id="li-panel-${id}"><p><b>Add two or three of your posts.</b> Screenshots work best: Voyce reads the words from them. A LinkedIn archive ZIP or profile PDF works too.</p>
            <div class="card-li-row"><input type="file" id="li-file-${id}" accept=".pdf,.zip,image/*" multiple /><button class="card-li-up-btn" id="li-btn-${id}" onclick="uploadLinkedIn('${id}')">Upload</button></div><div class="card-li-status" id="li-status-${id}"></div></div>
          ${row("rules")}</section>
        <section class="mt-card" style="--o:5"><h2>How it looks</h2><p>Your colours and the feel of your pictures.</p>${row("brand")}${row("pstyle")}</section>
        </div><div class="mt-col">
        <section class="mt-card" style="--o:2"><h2>Photos and proof</h2><p>Used as they are. AI never changes them.</p>${row("photos", "Photos of you")}${row("work", "Proof and your work")}</section>
        <section class="mt-card" style="--o:4"><h2>What you know</h2><p>The subjects you post about, and where Voyce looks for news on them.</p>${row("topics")}${row("sites")}${row("career", "Your background")}</section>
        ${t.instagram || kit ? `<section class="mt-card" style="--o:6"><h2>Beyond the post</h2><p>Your page, and the same ideas elsewhere.</p>${kit}${row("instagram")}</section>` : ""}
      </div></div>`;
    if (host._html === html) return;   // coming back to the tab redraws everything: keep what they had open or typed
    host._html = html; host.innerHTML = html;
    _fillKnowsPhotos([raw]);
  };

  // A draft written while the tab sat open: look again when they come back to an empty Home
  let _seen = Date.now();
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { _seen = Date.now(); return; }
    if (Date.now() - _seen > 180000 && window._pendingCount === 0 && document.body.dataset.view === "today") loadPending();
  });
})();
