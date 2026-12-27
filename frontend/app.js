// ── Auth (Clerk) ──────────────────────────────────────────────────────────────
let _clerkToken = "";

async function _refreshToken() {
  if (window.Clerk?.session) _clerkToken = await window.Clerk.session.getToken();
}

async function initClerk() {
  const clerk = window.Clerk;
  await clerk.load();
  if (!clerk.user) { window.location.href = "/login?next=" + encodeURIComponent(location.pathname + location.hash); return false; }
  await _refreshToken();
  setInterval(_refreshToken, 50000);
  // Background tabs get their timers throttled and sleep pauses them entirely,
  // so also refresh the moment the user comes back to the tab.
  window.addEventListener("focus", _refreshToken);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) _refreshToken(); });
  // A reload doesn't queue: the profiles and today's ideas start now, beside /auth/me, and the
  // menu shows last visit's profile until the real one arrives.
  _companiesP = fetch("/companies", { headers: { "x-token": _clerkToken } }).catch(() => null);
  if (getActiveProfileId()) loadTodayIdeas();
  _paintSideFromCache(clerk.user.id);
  try {
    const res = await fetch("/auth/me", { headers: { "x-token": _clerkToken } });
    if (res.ok) { localStorage.setItem("cm_user", JSON.stringify(await res.json())); if (window._showSalesLink) _showSalesLink(); if (window.vIdentify) vIdentify(JSON.parse(localStorage.getItem("cm_user") || "null")); if (window.vMetaEvents) vMetaEvents(JSON.parse(localStorage.getItem("cm_user") || "null")); }
  } catch (_) {}
  return true;
}

function getToken() { return _clerkToken; }

// ── Writing-as profile picker ────────────────────────────────────────────────
let _profiles = [];
let _companiesP = null;   // the /companies request started at sign-in, used once by loadProfilePicker
// The setup strip waits for both answers, so a set-up account never sees it flash.
let _profilesKnown = false, _liKnown = false;
function getActiveProfileId() { return localStorage.getItem("cm_profile_id") || ""; }
function setActiveProfile(id) {
  if (id !== getActiveProfileId()) {
    _draftOpenVersion++;
    _cancelAttachmentWork();
    document.dispatchEvent(new Event("visual-context-change"));
  }
  localStorage.setItem("cm_profile_id", id);
}
// "Writing as" changed, by the picker or by opening a draft written as someone else
function pickProfile(id) {
  setActiveProfile(id);
  const sel = document.getElementById("profile-picker");
  if (sel) sel.value = id;
  _setPreviewAuthor();
  _syncWhatsAppTarget();
  _renderDrafts();
  _paintSideProfile();
  _syncProfileState();   // the line under the box and what Voyce knows about them
  loadTodayIdeas();  // and their ideas for today
}
async function loadProfilePicker() {
  try {
    const early = _companiesP; _companiesP = null;
    const res = await (early || fetch("/companies", { headers: { "x-token": getToken() } }));
    _profilesKnown = true;
    if (!res || !res.ok) { updateProgress(); return; }
    _profiles = await res.json();
    updateProgress();
    _paintLooks();   // a carousel opened before the profiles arrived
    if (!_profiles.length) {   // the last profile was deleted: forget its id, or every request names a profile that's gone
      _cancelAttachmentWork();
      localStorage.removeItem("cm_profile_id");
      _syncProfileState();
      return;
    }
    let active = getActiveProfileId();
    if (!_profiles.some(p => p.id === active)) active = _profiles[0].id;
    setActiveProfile(active);
    _syncProfileState();
    const sel  = document.getElementById("profile-picker");
    if (sel && _profiles.length >= 2) {  // only worth a picker with 2+ profiles
      sel.innerHTML = _profiles.map(p =>
        `<option value="${_escHtmlCreate(p.id)}" ${p.id === active ? "selected" : ""}>${_escHtmlCreate(p.name)}${p.profile_type === "personal" ? "" : " · company"}</option>`
      ).join("");
      sel.hidden = false;
    }
    _paintSideProfile();
    if (_todayStartedFor !== active) loadTodayIdeas();   // already on its way if it started at sign-in
    _syncToolRuns();
    _setPreviewAuthor();
    _syncWhatsAppTarget();
    _renderDrafts();   // now it knows whose drafts to show
  } catch (_) { _profilesKnown = true; updateProgress(); }
}

function _escHtmlCreate(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function getUser()  { try { return JSON.parse(localStorage.getItem("cm_user") || "null"); } catch { return null; } }
function authHeaders(extra) { return { "Content-Type": "application/json", "x-token": getToken(), ...(extra||{}) }; }

let activeType = "text";
// The free first week (2 Dec 2026): Today's "Write it" opens Write as /tool?job=trust|authority|proof with that
// post's brief filled in (the person sees it and can change it) and an example of what to type.
const _STARTER_BRIEFS = {
  trust: ["Build trust: tell one real moment from my work as it happened, then what it taught me. No advice list, no pitch.",
          "e.g. Last Thursday a new manager told me nobody had ever shown her how to give feedback…"],
  authority: ["Show what I know: my own position on my field, said plainly, with one specific example. No pitch.",
              "e.g. why most training days are forgotten by Monday…"],
  proof: ["Prove it works: one real result, or how I actually do the work, as it happened. End on the lesson. No hard sell.",
          "e.g. how we helped a client cut hiring time from 60 days to 25…"],
};
let _starterJob = "";
document.addEventListener("DOMContentLoaded", () => {
  try {
    const job = new URLSearchParams(location.search).get("job") || "";
    if (!_STARTER_BRIEFS[job]) return;
    _starterJob = job;
    toggleBrief(true);
    const b = document.getElementById("brief-input"), ta = document.getElementById("content-input");
    if (b) b.value = _STARTER_BRIEFS[job][0];
    if (ta) { ta.placeholder = _STARTER_BRIEFS[job][1]; ta.focus(); }
    history.replaceState(null, "", location.pathname + location.hash);
  } catch (e) {}
});
// One textarea serves both tabs, so each tab's text is kept here while the other
// tab is showing. It used to carry over: a YouTube link showed up under Paste Text.
// Ideas, notes and links share the first tab (7 Dec 2026, a CUSP seat: "the Link tab accepts only links, so I can't
// tell it what to do with the article, and I don't know whether the notes tab takes a link"). The server reads any
// link in the box and follows the words around it (processor.read_source); YouTube keeps its tab for transcripts.
const _tabText = { text: "", youtube: "" };
const _TAB_PLACEHOLDERS = {
  text: "e.g. why most sales follow-ups die at the second email…\nOr paste a link and say what to do with it: agree with point 2, from what I saw with a client last month",
  youtube: "https://www.youtube.com/watch?v=…"
};
function _switchInputTab(type) {
  const ta = document.getElementById("content-input");
  if (!ta || !(type in _tabText)) return;
  document.querySelectorAll(".input-tab").forEach(t => t.classList.toggle("active", t.dataset.type === type));
  if (type === activeType) return;
  _tabText[activeType] = ta.value;
  activeType = type;
  ta.value = _tabText[type];
  ta.placeholder = _TAB_PLACEHOLDERS[type];
  _syncBoxHow();
}
// The line under the box says what Voyce will work from: with a link in it (either tab), that it reads the article
// and follows the note, so nobody has to guess whether the notes tab takes a link. Same rules as processor.split_links.
const _LINK_RX = /(?:https?:\/\/|www\.)[^\s<>"'`]+/gi;
function _linksIn(s) {
  const out = [];
  for (const m of String(s || "").match(_LINK_RX) || []) {
    const u = m.replace(/[.,;:!?)\]}>"'”’]+$/, "");
    if (!out.includes(u)) out.push(u);
  }
  return out;
}
function _siteOf(u) {
  try { return new URL(/^www\./i.test(u) ? "https://" + u : u).hostname.replace(/^www\./i, ""); } catch (e) { return ""; }
}
let _boxHowBase = "from what you type here";   // the page's own line until the profiles load (_syncProfileState)
function _syncBoxHow() {
  const how = document.getElementById("box-how"), ta = document.getElementById("content-input");
  if (!how || !ta) return;
  const links = activeType === "youtube" ? [] : _linksIn(ta.value);
  if (!links.length) { how.textContent = _boxHowBase; return; }
  const what = links.length > 2 ? "reads the first two links"
    : `reads the article at ${_siteOf(links[0]) || "that link"}${links.length > 1 ? ` and ${_siteOf(links[1]) || "one more"}` : ""}`;
  const note = ta.value.replace(_LINK_RX, " ").trim();
  how.textContent = note ? `${what}, then follows your note` : `${what}. Add a line saying what to do with it`;
}
document.addEventListener("DOMContentLoaded", () => {
  const ta = document.getElementById("content-input");
  if (ta) ta.addEventListener("input", _syncBoxHow);
});
let linkedInConnected = false;
// A profile can post to its own LinkedIn account (a client's). Posting from the
// Create page goes through the selected profile's connection, not just the user's.
function _activeProfile() { return (_profiles || []).find(p => p.id === getActiveProfileId()); }
// What to do once LinkedIn finishes connecting: the post you were trying to make.
let _afterLiConnect = null;
function _ensurePostingConnected(then) {
  const p = _activeProfile();
  if (p && p.li && p.li.own_account) {
    if (p.li.connected) return true;
    toast("This profile's LinkedIn connection has expired — send a new invite from Settings.", "warn");
    return false;
  }
  if (linkedInConnected) return true;
  toast(then ? "Connect LinkedIn in the new window, and Voyce carries on with your post." : "Connect LinkedIn first — opening the connect window…", "warn");
  _afterLiConnect = then || null;
  connectLinkedIn();
  return false;
}

// ── Toast ─────────────────────────────────────────────────────────────────────
let _toastTimer;
function toast(msg, type = "") {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.className = "show " + type;
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => el.className = "", type === "error" ? 6500 : 3500);   // an error needs reading time
}

function showError(msg) {
  const el = document.getElementById("error-banner");
  if (!el) { toast(msg, "error"); return; }
  if (msg === "LIMIT_REACHED") {
    el.innerHTML = `You've used the 5 free tries of your first week. <a href="#" onclick="openUpgradeModal();return false;" style="color:#24365e;font-weight:700;">Upgrade to Pro</a> to keep going.`;
  } else if (typeof msg === "string" && msg.startsWith("PASS_LIMIT_REACHED:")) {
    // An India pass with its generations used up: renewing adds more.
    el.textContent = msg.slice("PASS_LIMIT_REACHED:".length) + " ";
    const a = document.createElement("a");
    a.href = "#"; a.textContent = "Renew Pro";
    a.style.cssText = "color:#24365e;font-weight:700;";
    a.onclick = (e) => { e.preventDefault(); openUpgradeModal(); };
    if (window.PARTNER) {   // a seat's month: the partner adds drafts, there's nothing to renew here
      a.href = `mailto:${window.PARTNER.support_email}`; a.textContent = `Ask ${window.PARTNER.company} for more`; a.onclick = null;
    }
    // On autopay the message already says when they refill; there's nothing to buy
    if (window.PARTNER || !/refill/i.test(msg)) el.appendChild(a);
  } else {
    el.textContent = msg;
  }
  el.style.display = "block";
  setTimeout(() => el.style.display = "none", 10000);
  // The banner sits at the top of the page. A click lower down (the format tiles, on a phone most of the
  // page) left the error off-screen and the click looked dead, so it's said at the click too (12 Nov 2026).
  const r = el.getBoundingClientRect();
  if (r.top < 0 || r.bottom > window.innerHeight) {
    const plain = msg === "LIMIT_REACHED" ? "You've used the 5 free tries of your first week. Upgrade to Pro to keep going."
      : String(msg).replace(/^PASS_LIMIT_REACHED:/, "");
    toast(plain, "error");
  }
}

// ── Init (called by Clerk script onload) ─────────────────────────────────────
async function startApp() {
  if (!(await initClerk())) return;
  if (window.partnerGate && await partnerGate(getUser())) return;   // a partner's address: seats by invite
  // A new account goes through onboarding first, however sign-up got it here.
  if ((getUser() || {}).needs_onboarding) { location.replace("/onboarding"); return; }
  loadProfilePicker();
  _draftsReady = _loadDrafts();
  // "Open it in Write" from Post history: /tool#draft=<id> opens that draft here (fix D, 5 Dec 2026)
  const wantDraft = (location.hash.match(/^#draft=(\d{13})$/) || [])[1];
  if (wantDraft) _draftsReady.then(() => {
    history.replaceState(null, "", location.pathname + location.search);
    if (_drafts.some(d => d.id === Number(wantDraft))) openDraft(Number(wantDraft));
    else toast("That draft isn't here any more. It may have been removed.", "warn");
  });
  const user = getUser();
  if (user) {
    const tag = document.getElementById("user-tag");
    if (tag) tag.textContent = user.name || user.email;
  }
  checkLinkedInStatus();
  loadQueue();
  _loadTagList();
  _everGenerated = (((user || {}).gen_info || {}).used || 0) > 0;
  updateProgress();
  loadWaiting();
  // The upsell starts hidden and shows only for a known free plan: people who
  // already pay (or admins) never see it flash while the plan loads.
  const plan = ((user || {}).gen_info || {}).plan;
  const up = document.getElementById("side-upsell");
  if (up) up.style.display = plan && plan !== "pro" && plan !== "admin" ? "" : "none";
  const mini = document.getElementById("side-up-mini");
  if (mini) mini.hidden = plan !== "free";
  _renderMeter((user || {}).gen_info);
  _syncFormats();
  applySeedTopic();
  // The composer starts empty on every visit — no stale post is auto-restored.
  // Previously generated posts live in the "Past" tab, loaded on demand.
  _syncToolRuns();
}

// Every login lands here, so a post waiting for approval has to be visible here too.
async function loadWaiting() {
  try {
    const res = await fetch("/pending", { headers: { "x-token": getToken() } });
    if (!res.ok) return;
    const n = (await res.json()).length;
    const badge = document.getElementById("nav-pending-count");
    if (badge) { badge.textContent = n; badge.hidden = !n; }
    const bar = document.getElementById("waiting-banner");
    if (!bar) return;
    bar.style.display = n ? "" : "none";
    bar.innerHTML = n ? `<span><b>${n} post${n === 1 ? " is" : "s are"} waiting for your OK.</b> Nothing goes out until you approve${n === 1 ? " it" : ""}.</span>
      <a href="/setup#today">Review ${n === 1 ? "it" : "them"} →</a>` : "";
  } catch (_) {}
}

// First-run handoff from onboarding: pre-fill the generator with the user's topic
function applySeedTopic() {
  // "Edit in Write" from onboarding: the first post itself, ready to edit and post.
  const seedPost = localStorage.getItem("cm_seed_post");
  if (seedPost) {
    localStorage.removeItem("cm_seed_post");
    renderOutputs({ linkedin_post: seedPost });
    document.getElementById("output-section").classList.add("visible");
    markGenerated();
    openPreview();
    // Onboarding already put it in Recent: edits here follow that draft instead of being lost
    _draftsReady.then(() => {
      const d = _drafts.find(x => x.kind === "post" && x.text === seedPost);
      if (d && !_activeDraftId) _activeDraftId = d.id;
    });
    setTimeout(() => toast("Your first post. Edit anything, then post it.", "success"), 400);
    return;
  }
  const seed = localStorage.getItem("cm_seed_topic");
  if (!seed) return;
  localStorage.removeItem("cm_seed_topic");
  const ta = document.getElementById("content-input");
  if (!ta) return;
  // Switch to text mode so the pre-filled brief generates correctly
  _switchInputTab("text");   // keeps whatever was in the other tab there
  ta.value = `Write a specific, useful LinkedIn post about ${seed}.`;
  ta.focus();
  ta.scrollIntoView({ behavior: "smooth", block: "center" });
  setTimeout(() => toast("We filled in your topic. Press Write my post to see your first post.", "success"), 600);
}

window.addEventListener("message", (e) => {
  if (e.origin !== location.origin) return;   // only our own callback page may report this
  if (e.data === "linkedin_connected") {
    if (window.vTrack) vTrack("linkedin_connected", { page: "write" });
    linkedInConnected = true;
    updateLiPill(true);
    updateProgress();
    const next = _afterLiConnect; _afterLiConnect = null;
    if (next) { toast("LinkedIn connected. Carrying on…", "success"); next(); }
    else toast("LinkedIn connected!", "success");
  } else if (e.data === "linkedin_error") {
    toast("LinkedIn connection failed. Try again.", "error");
  }
});

// ── LinkedIn pill ─────────────────────────────────────────────────────────────
async function checkLinkedInStatus() {
  try {
    const res = await fetch("/auth/linkedin/status", { headers: { "x-token": getToken() } });
    const data = await res.json();
    linkedInConnected = data.connected;
  } catch (_) {}
  _liKnown = true;
  updateLiPill(linkedInConnected);
  updateProgress();
}

function updateLiPill(connected) {
  const pill = document.getElementById("li-pill");
  const text = document.getElementById("li-pill-text");
  if (!pill) return;
  pill.classList.toggle("connected", connected);
  text.textContent = connected ? "LinkedIn Connected" : "Connect LinkedIn";
  pill.style.visibility = "";   // hidden until we know which of the two it is
  updateProgress();
}

// ── Onboarding progress strip ───────────────────────────────────────────────
// Step 1 is done once the account has written anything (this pass's count from /auth/me, or a
// post made on this visit), or while a post or carousel is on screen. Counting only what was on
// screen told people with dozens of posts to "Generate a post" on every visit.
let _everGenerated = false;
// Someone who only writes (never daily posting) would see step 3 for good; the × hides the strip
// for this account on this browser.
function _stepsHidden() {
  try { return localStorage.getItem("cm_steps_hidden:" + _uid()) === "1"; } catch (_) { return false; }
}
function hideProgress() {
  try { localStorage.setItem("cm_steps_hidden:" + _uid(), "1"); } catch (_) {}
  const strip = document.getElementById("progress-strip");
  if (strip) strip.style.display = "none";
}
function updateProgress() {
  const gen  = document.getElementById("pstep-generate");
  const li   = document.getElementById("pstep-linkedin");
  const auto = document.getElementById("pstep-automate");
  if (!gen || !li) return;
  // Set up = LinkedIn connected and a profile posting daily. Then the strip is noise.
  // Until both answers are in, it stays hidden rather than flashing.
  const strip = document.getElementById("progress-strip");
  const setUp = linkedInConnected && (_profiles || []).some(p => p.active);
  // No profile yet: the setup card says what's next, so the strip (and its "Connect LinkedIn") waits
  const noProfile = _profilesKnown && !(_profiles || []).length;
  if (strip) strip.style.display = (!_profilesKnown || !_liKnown || setUp || noProfile || _stepsHidden()) ? "none" : "";
  const liText = document.getElementById("linkedin-content");
  const carSec = document.getElementById("carousel-section");
  const hasGen = _everGenerated || !!(liText && liText.textContent.trim()) ||
                 !!(carSec && carSec.classList.contains("visible"));

  // Linear onboarding: a step turns "done" only once it AND every step before it is
  // complete; the "active" step is always the first one still incomplete. This keeps the
  // strip truthful — e.g. LinkedIn being connected doesn't jump ahead of an ungenerated post.
  const step1done = hasGen;
  const step2done = step1done && linkedInConnected;

  gen.classList.toggle("done", step1done);
  gen.classList.toggle("active", !step1done);

  li.classList.toggle("done", step2done);
  li.classList.toggle("active", step1done && !step2done);

  if (auto) {
    auto.classList.toggle("active", step2done);   // becomes the next step once post + LinkedIn are done
    auto.classList.remove("done");                // finishing setup is confirmed on /setup, not here
  }
}
function markGenerated() { _everGenerated = true; updateProgress(); refreshMeter(); _syncFormats(); _syncReadyBar(); }

async function handleLiClick() {
  if (linkedInConnected) {
    if (!(await voyceConfirm("Disconnect LinkedIn from Voyce?", { confirmText: "Disconnect", danger: true }))) return;
    fetch("/auth/linkedin/logout", { method: "POST", headers: { "x-token": getToken() } });
    linkedInConnected = false;
    updateLiPill(false);
    toast("LinkedIn disconnected.");
  } else {
    connectLinkedIn();
  }
}

async function connectLinkedIn() {
  if (window.partnerConsentFirst && partnerConsentFirst(connectLinkedIn)) return;   // a partner's client agrees first
  // Open the popup synchronously so the browser keeps the user-gesture context
  // (a popup opened after an awaited fetch would be blocked). The session token
  // goes in a header via /auth/linkedin/start — never in the URL.
  const popup = window.open("", "linkedin-auth", "width=600,height=700,scrollbars=yes");
  if (!popup) { toast("Popup blocked — please allow popups for this site.", "warn"); return; }
  try {
    const res = await fetch("/auth/linkedin/start", { method: "POST", headers: { "x-token": getToken(), "x-li-consent": window.__liConsent ? "1" : "" } });
    if (!res.ok) throw new Error();
    const { auth_url } = await res.json();
    popup.location.href = auth_url;
  } catch {
    popup.close();
    toast("Could not start LinkedIn connect. Please try again.", "warn");
  }
}

// ── Input tabs ────────────────────────────────────────────────────────────────
document.querySelectorAll(".input-tab").forEach(tab => {
  tab.addEventListener("click", () => _switchInputTab(tab.dataset.type));
});

// ── Generation progress ───────────────────────────────────────────────────────
let _genTimer = null;

function startGenProgress(stages) {
  const panel   = document.getElementById("gen-progress");
  const stageEl = document.getElementById("gen-stage");
  const bar     = document.getElementById("gen-bar");
  if (!panel) return;
  let stageIdx = 0, pct = 6, elapsed = 0;
  const stageEvery = 4500;
  stageEl.textContent = stages[0];
  bar.style.width = pct + "%";
  panel.classList.add("visible");
  panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  clearInterval(_genTimer);
  _genTimer = setInterval(() => {
    elapsed += 400;
    pct = Math.min(92, pct + (92 - pct) * 0.035);  // ease toward 92%, never finish on its own
    bar.style.width = pct + "%";
    const idx = Math.min(stages.length - 1, Math.floor(elapsed / stageEvery));
    if (idx !== stageIdx) {
      stageIdx = idx;
      stageEl.style.opacity = 0;
      setTimeout(() => { stageEl.textContent = stages[stageIdx]; stageEl.style.opacity = 1; }, 200);
    }
  }, 400);
}

function stopGenProgress() {
  clearInterval(_genTimer);
  _genTimer = null;
  const panel = document.getElementById("gen-progress");
  const bar   = document.getElementById("gen-bar");
  if (!panel) return;
  bar.style.width = "100%";
  setTimeout(() => { panel.classList.remove("visible"); bar.style.width = "0%"; }, 350);
}

// ── Generate ──────────────────────────────────────────────────────────────────
async function generate() {
  const content = document.getElementById("content-input").value.trim();
  if (!content) { showError("Please enter some content first."); return; }
  await _refreshToken();  // token may be stale after sleep/background throttling

  const btn     = document.getElementById("generate-btn");
  const btnText = document.getElementById("btn-text");
  const btnLoad = document.getElementById("btn-loader");

  btn.disabled = true;
  btnText.style.display = "none";
  btnLoad.style.display = "inline";

  document.getElementById("error-banner").style.display = "none";
  document.getElementById("output-section").classList.remove("visible");
  closePreview();   // the new post opens it again when it's written

  const fetchStage = activeType === "youtube" ? "Reading the video transcript…"
    : _linksIn(content).length ? "Reading the article…" : "Reading your content…";
  startGenProgress([
    fetchStage,
    "Analyzing tone & writing style…",
    "Drafting your LinkedIn post…",
    "Making it sound like you…",
    "Polishing the hook…",
    "Almost there…",
  ]);

  let textOk = false;
  try {
    const res = await fetch("/generate", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ input_type: activeType, content, profile_id: getActiveProfileId(), instruction: _briefText(), job: _starterJob })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Something went wrong.");
    renderOutputs(data);
    document.getElementById("output-section").classList.add("visible");
    markGenerated();
    openPreview();
    if (data.source_note) toast(data.source_note, "warn");   // a link in longer notes that wouldn't open
    textOk = true;
  } catch (err) {
    showError(err.message);
  } finally {
    stopGenProgress();
    btn.disabled = false;
    btnText.style.display = "inline";
    btnLoad.style.display = "none";
  }

  // If the "Add an AI image" toggle is on, create the illustration from the post we just made.
  // The post is already on screen and the button is re-enabled — the image fills in with its own loader.
  if (textOk && document.getElementById("add-image-toggle")?.checked) {
    await attachGenerateImage();
  }
}

// ── Draft persistence (survive a page refresh) ──────────────────────────────────
const _DRAFT_KEY = "cm_draft";
// The preview shows who the post is written as: the "Writing as" profile's name and title,
// with their LinkedIn photo only when that LinkedIn account is the profile's own (/author).
const _authorCache = {};
function _activeProfile() { return _profiles.find(p => p.id === getActiveProfileId()) || _profiles[0] || null; }
function _paintAuthor(name, title, photo) {
  const av = document.getElementById("li-avatar"), nm = document.getElementById("li-name"), tt = document.getElementById("li-title");
  if (av) {
    if (photo) { const img = new Image(); img.alt = ""; img.src = photo; av.replaceChildren(img); }
    else av.textContent = ((name || "").trim()[0] || "Y").toUpperCase();
  }
  if (nm) nm.textContent = name;
  if (tt) { tt.textContent = title || ""; tt.hidden = !title; }
}
async function _setPreviewAuthor() {
  const u = getUser(), prof = _activeProfile();
  _paintAuthor((prof && prof.name) || (u && (u.name || u.email)) || "You", (prof && prof.designation) || "", "");
  const key = (prof && prof.id) || "_me";
  try {
    if (!_authorCache[key]) {
      const r = await fetch("/author" + (prof ? "?profile_id=" + encodeURIComponent(prof.id) : ""), { headers: { "x-token": getToken() } });
      if (!r.ok) return;
      _authorCache[key] = await r.json();
    }
    const a = _authorCache[key], now = _activeProfile();
    if (((now && now.id) || "_me") === key) _paintAuthor(a.name || (prof && prof.name) || "You", a.title || "", a.photo || "");
    _syncDraft();   // the open draft's card gets the photo too
  } catch (_) {}
}
// The post as the user sees it. The preview is contenteditable, and pressing
// Enter there inserts <div>/<br> elements that textContent silently drops, so
// every line break typed by hand vanished from the posted text. innerText would
// keep them, but it depends on layout and the "…see more" fold, so walk the DOM.
function _editorText(el) {
  if (!el) return "";
  let out = "";
  const walk = (node) => {
    for (const n of node.childNodes) {
      if (n.nodeType === Node.TEXT_NODE) { out += n.nodeValue; continue; }
      if (n.nodeName === "BR") { out += "\n"; continue; }
      if (/^(DIV|P|LI)$/.test(n.nodeName) && out && !out.endsWith("\n")) out += "\n";
      walk(n);
    }
  };
  walk(el);
  return out.replace(/\s+$/, "");
}
function _postText() {
  return _editorText(document.getElementById("linkedin-content"));
}
// ── WhatsApp: send the post (and its image) as a sample ──────────────────────
// Writing as someone who is also a Sales lead with a mobile number: their chat opens directly
// (wa.me/<number>), which works even when they aren't in your contacts.
let _waTarget = null;
async function _syncWhatsAppTarget() {
  _waTarget = null;
  const btn = document.getElementById("wa-btn");
  if (btn) btn.textContent = "WhatsApp";
  const cb = document.getElementById("wa-btn-carousel"); if (cb) cb.textContent = "WhatsApp";
  const u = getUser(), prof = (typeof _activeProfile === "function") ? _activeProfile() : null;
  if (!u || !u.sales_access || !prof || !prof.name) return;
  const asked = prof.id;
  try {
    const r = await fetch("/sales/lead-for?name=" + encodeURIComponent(prof.name), { headers: { "x-token": getToken() } });
    const t = r.ok ? await r.json() : {};
    if ((_activeProfile() || {}).id !== asked) return;      // switched profile meanwhile
    if (t && t.whatsapp) {
      _waTarget = { ...t, name: prof.name || t.name };
      const lbl = "WhatsApp " + String(prof.name || t.name).split(" ")[0].replace(/[.,]$/, "");
      if (btn) btn.textContent = lbl;
      const cb = document.getElementById("wa-btn-carousel"); if (cb) cb.textContent = lbl;
    }
  } catch (_) {}
}
// What a prospect gets on WhatsApp: their post as it will look in the LinkedIn app, as one image.
// Drawn off-screen at phone width in LinkedIn's own font and colours (every line, no fold; the
// attached image or tweet card; hashtags in LinkedIn blue) on the feed's grey, so it reads on a
// phone and comes out the same whatever the size of this window. No made-up likes or comments.
let _h2cLoading = null;
function _loadHtml2Canvas() {
  if (window.html2canvas) return Promise.resolve();
  if (!_h2cLoading) _h2cLoading = new Promise((res, rej) => {
    const sc = document.createElement("script");
    sc.src = "https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/html2canvas.min.js";
    sc.onload = res; sc.onerror = () => { _h2cLoading = null; rej(new Error("image tool didn't load")); };
    document.head.appendChild(sc);
  });
  return _h2cLoading;
}
const _GLOBE_SVG = '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.3"/><path d="M1.7 8h12.6M8 1.7c2.1 2.3 2.1 10.3 0 12.6M8 1.7c-2.1 2.3-2.1 10.3 0 12.6"/></svg>';
function _el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
// opts (carousels): text = the caption, slides = slide image URLs laid out cols to a row, width in px
function _buildShot(opts = {}) {
  const shot = _el("div", "wa-shot"), card = _el("div", "wa-shot-card"), head = _el("div", "wa-shot-head");
  const av = document.getElementById("li-avatar").cloneNode(true);
  av.removeAttribute("id"); av.className = "wa-shot-av";
  const who = _el("div", "wa-shot-who"), title = document.getElementById("li-title");
  who.append(_el("div", "wa-shot-name", document.getElementById("li-name").textContent));
  if (title && !title.hidden && title.textContent.trim()) who.append(_el("div", "wa-shot-title", title.textContent));
  const when = _el("div", "wa-shot-when", "Now • ");
  when.insertAdjacentHTML("beforeend", _GLOBE_SVG);
  who.append(when);
  head.append(av, who, _el("div", "wa-shot-dots", "•••"));
  const text = _el("div", "wa-shot-text");
  (opts.text != null ? opts.text : _postText()).split(/(#[\p{L}_][\p{L}\p{N}_]*)/u).forEach((part, i) =>
    text.append(i % 2 ? _el("span", "wa-shot-tag", part) : document.createTextNode(part)));
  card.append(head, text);
  if (opts.width) shot.style.width = opts.width + "px";
  const media = document.getElementById("li-media"), img = document.getElementById("li-attach-img");
  if (opts.slides) {
    const grid = _el("div", "wa-shot-slides");
    grid.style.gridTemplateColumns = `repeat(${opts.cols || 2}, 1fr)`;
    grid.append(...opts.slides.map((u, i) => {
      const tile = _el("div", "wa-shot-tile"), im = _el("img");
      im.src = u;
      tile.append(im);
      if (opts.more && i === opts.slides.length - 1) {   // like a photo album: there's more inside
        const more = _el("div", "wa-shot-more", `+${opts.more}`);
        more.append(_el("small", "", `more slide${opts.more === 1 ? "" : "s"}`));
        tile.append(more);
      }
      return tile;
    }));
    card.append(grid);
  } else if (media && getComputedStyle(media).display !== "none" && img && img.getAttribute("src")) {
    const pic = _el("img", "wa-shot-img");
    pic.src = img.src;
    card.append(pic);
  }
  const bar = document.querySelector("#card-linkedin .li-reactbar");
  if (bar) card.append(bar.cloneNode(true));
  const foot = _el("div", "wa-shot-foot", "Drafted with ");
  foot.append(_el("b", "", "Voyce"));
  shot.append(card, foot);
  return shot;
}
async function _previewImage(opts) {
  await _loadHtml2Canvas();
  if (document.fonts && document.fonts.ready) await document.fonts.ready;
  const shot = _buildShot(opts);
  // Off the page's edge, and moved into view only in html2canvas's copy. (Not visibility:hidden:
  // html2canvas carries that onto the SVG icons, which then come out blank.)
  document.body.appendChild(shot);
  try {
    const canvas = await window.html2canvas(shot, {
      scale: 2.5, backgroundColor: "#f4f2ee", logging: false,
      onclone: doc => { const s = doc.querySelector(".wa-shot"); if (s) s.style.left = "0px"; },
    });
    return await new Promise(res => canvas.toBlob(res, "image/png"));
  } finally {
    shot.remove();
  }
}
// A carousel as one image, like a post: the caption, then every slide in a grid
async function _carouselImage(cols = 2, width = 0, max = 4) {   // 2x2 reads on a phone
  const blobs = await _carouselSlides();
  const urls = blobs.slice(0, max).map(b => URL.createObjectURL(b));
  try {
    const cap = ((document.getElementById("carousel-post-text") || {}).textContent || "").trim();
    return await _previewImage({ text: cap, slides: urls, cols, width, more: blobs.length - urls.length });
  } finally {
    urls.forEach(u => URL.revokeObjectURL(u));
  }
}
function _openChat(to, text) {
  const url = "https://wa.me/" + (to || "") + (text ? "?text=" + encodeURIComponent(text) : "");
  const w = window.open(url, "_blank");
  if (w) { try { w.opener = null; } catch (_) {} return true; }
  toast("The browser blocked WhatsApp from opening: allow pop-ups for this site, then press the button again.", "warn");
  return false;
}
function _waIntro(kind) {
  const first = _waTarget ? String(_waTarget.name || "").split(" ")[0].replace(/[.,]$/, "") : "";
  return first ? `Hi ${first}, here's a LinkedIn ${kind} Voyce wrote for you:` : "";
}
async function shareWhatsApp(btn) {
  if (!_postText()) { toast("Generate a post first.", "warn"); return; }
  const label = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "Preparing…"; }
  try {
    let png = null;
    try { png = await _previewImage(); } catch (_) {}
    if (!png) { toast("Couldn't make the post image. Use Copy and paste the text instead.", "warn"); return; }
    await _sendImageOnWhatsApp(png, "post");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = label; }
  }
}
// One image into WhatsApp, for a post and a carousel alike. Nobody in particular, and a share
// sheet that takes files (phones, Chrome/Edge on Windows): straight in. Otherwise a chat link
// carries text only, so the image goes to the clipboard and the chat opens to paste it into.
async function _sendImageOnWhatsApp(png, kind) {
  const to = (_waTarget && _waTarget.whatsapp) || "";
  const name = `linkedin-${kind}.png`;
  const file = new File([png], name, { type: "image/png" });
  if (!to && navigator.canShare && navigator.canShare({ files: [file] })) {
    try { await navigator.share({ files: [file] }); } catch (e) { if (!(e && e.name === "AbortError")) toast("Sharing didn't work here.", "warn"); }
    return;
  }
  let copied = false;
  if (navigator.clipboard && window.ClipboardItem) {
    try { await navigator.clipboard.write([new ClipboardItem({ "image/png": png })]); copied = true; } catch (_) {}
  }
  if (!copied) {   // no clipboard for images here: save it, to attach
    const a = document.createElement("a"); a.href = URL.createObjectURL(png); a.download = name; a.click();
  }
  _openChat(to, _waIntro(kind));
  const who = to ? String(_waTarget.name || "").split(" ")[0].replace(/[.,]$/, "") + "'s" : "the";
  const What = kind === "carousel" ? "Carousel" : "Post";
  const pdf = kind === "carousel" ? " For every slide full size, also attach the PDF (Download PDF)." : "";
  toast((copied ? `${What} copied as an image: paste it into ${who} chat (Ctrl+V) and send.`
                : `${What} saved as an image: attach it in ${who} chat.`) + pdf, "info");
}
// The carousel's slides, drawn from its PDF (pdf.js): the card shows them and the WhatsApp
// image is built from them.
let _pdfjsLoading = null;
function _loadPdfJs() {
  if (window.pdfjsLib) return Promise.resolve();
  if (!_pdfjsLoading) _pdfjsLoading = new Promise((res, rej) => {
    const sc = document.createElement("script");
    sc.src = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js";
    sc.onload = () => {
      if (!window.pdfjsLib?.GlobalWorkerOptions) { sc.onerror(); return; }
      window.pdfjsLib.GlobalWorkerOptions.workerSrc = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
      res();
    };
    sc.onerror = () => { _pdfjsLoading = null; rej(new Error("slide tool didn't load")); };
    document.head.appendChild(sc);
  });
  return _pdfjsLoading;
}
// Drawn once per carousel: the card shows these slides and WhatsApp sends the very same ones.
let _slidesKey = null, _slidesJob = null;
function _carouselSlides() {
  if (_slidesKey !== _carouselPdfBase64 || !_slidesJob) {
    const key = _slidesKey = _carouselPdfBase64;
    _slidesJob = _drawCarouselSlides(key);
    _slidesJob.catch(() => { if (_slidesKey === key) _slidesJob = null; });   // try again next time
  }
  return _slidesJob;
}
async function _drawCarouselSlides(b64) {
  await _loadPdfJs();
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const pdf = await window.pdfjsLib.getDocument({ data: bytes }).promise;
  const out = [];
  for (let i = 1; i <= pdf.numPages; i++) {
    const page = await pdf.getPage(i);
    const vp = page.getViewport({ scale: 1080 / page.getViewport({ scale: 1 }).width });
    const c = document.createElement("canvas"); c.width = Math.round(vp.width); c.height = Math.round(vp.height);
    await page.render({ canvasContext: c.getContext("2d"), viewport: vp }).promise;
    out.push(await new Promise(r => c.toBlob(r, "image/jpeg", 0.9)));
  }
  return out;
}
// A carousel into WhatsApp the way a post goes: one image that looks like it will on LinkedIn,
// the caption and then its first four slides two to a row (the fourth marked "+N more"). Ten
// slides in one picture came out too small to read on a phone; every slide, full size, is the PDF.
async function shareCarouselWhatsApp(btn) {
  if (!_carouselPdfBase64) { toast("Generate a carousel first.", "warn"); return; }
  const label = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "Preparing…"; }
  try {
    let png = null;
    try { png = await _carouselImage(); } catch (_) {}
    if (!png) {   // couldn't draw the slides here: send the PDF instead
      downloadCarousel(); _openChat((_waTarget && _waTarget.whatsapp) || "", _waIntro("carousel"));
      toast("Carousel PDF downloaded: attach it in the chat (📎 → Document) and send.", "info");
      return;
    }
    await _sendImageOnWhatsApp(png, "carousel");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = label; }
  }
}

function _resetPostButton() {
  const btn = document.getElementById("post-now-btn");
  if (btn) { btn.disabled = false; btn.textContent = "Post now"; }
}

// The accounts this account tags (tags.py, 2 Dec 2026): under the preview, which "@…" will go out as real tags.
let _tagList = null;
async function _loadTagList() {
  try {
    const r = await fetch("/tags", { headers: { "x-token": getToken() } });
    if (!r.ok) return;
    const d = await r.json();
    _tagList = [...(d.mine || []), ...(d.team || [])];
    _showTagHint();
  } catch (_) {}
}
function _showTagHint() {
  const el = document.getElementById("tag-hint");
  if (!el) return;
  const text = _postText() || "", found = [], seen = new Set();
  for (const t of _tagList || []) {
    for (const a of [t.handle, t.name]) {
      if (!a || seen.has(t.urn)) continue;
      const re = new RegExp("@" + a.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(?![\\w])", "i");
      if (re.test(text)) { seen.add(t.urn); found.push(t.name); }
    }
  }
  // An "@Name" not on any tag list goes out as plain text (7 Dec 2026: "@AWS's" went out untagged and the
  // author only found out on LinkedIn). Until the list has loaded, nothing is called untagged.
  const loose = _tagList ? _untaggedAts(text) : [];
  el.replaceChildren();
  if (found.length) el.appendChild(_el("div", "", "Tagged on LinkedIn: " + found.join(", ")));
  if (loose.length) el.appendChild(_el("div", "tag-warn", `Not a tag: ${loose.join(", ")} will show as plain text. ` +
    `To tag ${loose.length > 1 ? "them" : "it"}, add ${loose.length > 1 ? "them" : "it"} under Settings → Accounts you tag.`));
  el.hidden = !found.length && !loose.length;
}
// "@Name"s in the text that no tag list covers. An email or a link's "@" isn't one.
function _untaggedAts(text) {
  const aliases = [];
  for (const t of _tagList || []) for (const a of [t.handle, t.name]) {
    const v = String(a || "").split(/\s+/).join(" ");
    if (v) aliases.push(v);
  }
  const known = aliases.length ? new RegExp("^@(" + aliases.sort((a, b) => b.length - a.length)
    .map(a => a.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")(?![\\w])", "i") : null;
  const out = [], seen = new Set(), re = /(^|[^\w@./])@([A-Za-z0-9](?:[\w&.\-]*\w)?)/g;
  let m;
  while ((m = re.exec(text))) {
    const at = m.index + m[1].length;
    if (m[2].length < 2 || (known && known.test(text.slice(at)))) continue;
    const k = m[2].toLowerCase();
    if (!seen.has(k)) { seen.add(k); out.push("@" + m[2]); }
  }
  return out;
}

function saveDraft() {
  _syncDraft();
  _showTagHint();
  const post = _postText();
  if (!post) { localStorage.removeItem(_DRAFT_KEY); return; }
  try {
    localStorage.setItem(_DRAFT_KEY, JSON.stringify(
      _attachB64 ? { post, img: _attachB64, mime: _attachMime } : { post }));
  } catch (_) {
    try { localStorage.setItem(_DRAFT_KEY, JSON.stringify({ post })); } catch (_) {}  // image too big → keep text
  }
}
// Simulate LinkedIn's "...see more" fold so the preview shows exactly what
// survives in the feed before a tap — the hook test, live.
function _foldHeight(el) {
  const cs = getComputedStyle(el);
  const lh = parseFloat(cs.lineHeight) || 23;
  const pt = parseFloat(cs.paddingTop) || 0;
  return Math.round(lh * 3 + pt + 2);   // ~3 text lines, like the real feed
}
function _applyFold() {
  const el  = document.getElementById("linkedin-content");
  const btn = document.getElementById("li-see-more");
  if (!el || !btn) return;
  el.classList.add("li-clamp");
  el.style.maxHeight = _foldHeight(el) + "px";
  btn.textContent = "…see more";
  requestAnimationFrame(() => {
    const folded = el.scrollHeight > el.clientHeight + 4;
    btn.style.display = folded ? "" : "none";
    if (!folded) { el.classList.remove("li-clamp"); el.style.maxHeight = "none"; }
  });
}
function toggleFold() {
  const el  = document.getElementById("linkedin-content");
  const btn = document.getElementById("li-see-more");
  const nowClamped = el.classList.toggle("li-clamp");
  // Expanded shows the whole post: "" would fall back to the card's 480px cap and an inner scrollbar
  el.style.maxHeight = nowClamped ? _foldHeight(el) + "px" : "none";
  btn.textContent = nowClamped ? "…see more" : "see less";
}

function renderOutputs(data) {
  document.getElementById("linkedin-content").textContent = data.linkedin_post || "";
  _newDraft("post", { text: data.linkedin_post || "" });
  _loadHtml2Canvas().catch(() => {});
  _resetPostButton();   // a new post can be posted, even after the last one was
  _makeEditable();
  _applyFold();
  _setPreviewAuthor();
  if (!_attachIsUpload) attachRemove();   // keep a user-uploaded image; clear AI-generated ones
  saveDraft();
  // Fresh post → the old rewrites and hashtag suggestions belong to the old text
  hideVariants();
  window._tagPool = null;
  hideHashtags();
  _syncToolRuns();
  updateProgress();
}

// ── Editable post: the preview IS the editor (posting reads its textContent) ────
let _editableWired = false;
function _makeEditable() {
  const el = document.getElementById("linkedin-content");
  if (!el) return;
  el.setAttribute("contenteditable", "true");
  if (_editableWired) return;
  _editableWired = true;
  // On focus, unclamp so the whole post is editable; on blur, save + re-fold.
  el.addEventListener("focus", () => {
    el.classList.remove("li-clamp"); el.style.maxHeight = "";
    const b = document.getElementById("li-see-more"); if (b) b.style.display = "none";
  });
  el.addEventListener("blur", () => { saveDraft(); _applyFold(); });
}

// ── Rewrites: two alternate versions of the whole post, alongside the original ─
// The endpoint returns complete posts, not captions, so they are shown in full.
// A 120-character teaser was unreadable: the variants share their facts, so the
// openings often diverge only after the first sentence.
async function generateVariations() {
  const post = _postText().trim();
  if (!post) { toast("Generate a post first, then I can rewrite it.", "warn"); return; }
  showTool("rewrites");
  await _refreshToken();
  const row = document.getElementById("variants-row");
  row.style.display = "";
  row.innerHTML = `<div style="font-size:12.5px;color:#98a0ae;padding:6px 2px;">Rewriting this post two more ways…</div>`;
  try {
    const res = await fetch("/generate/variations", {
      method: "POST", headers: authHeaders(),
      body: JSON.stringify({ post, profile_id: getActiveProfileId(), instruction: _briefText() })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Couldn't write the rewrites.");
    const alts = (data.variants || []).filter(v => (v || "").trim());
    if (!alts.length) throw new Error("No rewrites came back — try again in a moment.");
    window._variants = [{ label: "Original", text: post, truncated: data.source_truncated === true }]
      .concat(alts.map((t, i) => ({ label: `Version ${i + 1}`, text: String(t).trim() })));
    _renderVariants(0);
  } catch (e) {
    row.innerHTML = `<div style="font-size:12.5px;color:#c0392b;padding:6px 2px;">${_escHtmlCreate(e.message)}</div>`;
  }
}

// ── Steering (26 Nov 2026): a brief before the post, an ask or a lever after it ──────────────────
function _briefText() {
  const el = document.getElementById("brief-input");
  return el && !el.hidden ? el.value.trim().slice(0, 400) : "";
}
function toggleBrief(open) {
  const el = document.getElementById("brief-input"), b = document.getElementById("brief-toggle");
  if (!el) return;
  el.hidden = open === undefined ? !el.hidden : !open;
  if (b) { b.setAttribute("aria-expanded", String(!el.hidden)); b.textContent = el.hidden ? "+ Add a brief: tone, angle, who it's for" : "− Brief for this post"; }
  if (!el.hidden) el.focus();
}
// The post rewritten as asked (or with a lever): it lands as a version to tap, the current text kept as "Original".
async function rewriteWithAsk(style) {
  const post = _postText().trim();
  if (!post) { toast("Write a post first, then tell Voyce what to change.", "warn"); return; }
  const input = document.getElementById("ask-input");
  const instruction = (input ? input.value : "").trim().slice(0, 400);
  if (!style && !instruction) { toast("Say what to change, e.g. \"less formal\" or \"lead with the client moment\".", "warn"); if (input) input.focus(); return; }
  showTool("rewrites");
  await _refreshToken();
  const note = document.getElementById("ask-note");
  const buttons = [...document.querySelectorAll("#tool-rewrites .tool-run")];
  buttons.forEach(b => b.disabled = true);
  if (note) { note.hidden = false; note.style.color = "#98a0ae"; note.textContent = "Rewriting… about 20 seconds"; }
  try {
    const res = await fetch("/generate/rewrite", {
      method: "POST", headers: authHeaders(),
      body: JSON.stringify({ post, instruction, style, profile_id: getActiveProfileId() })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Couldn't rewrite it. Try again.");
    const list = window._variants || [{ label: "Original", text: post }];
    if (!list.some(v => v.text.trim() === post)) list.push({ label: "Original", text: post });
    list.push({ label: data.style || "Your ask", text: String(data.post_text || "").trim() });
    window._variants = list;
    pickVariant(list.length - 1);
    const lines = (data.notes || []).slice();
    if (note) {
      note.style.color = "";
      note.innerHTML = lines.map(l => `<div>${_escHtmlCreate(l)}</div>`).join("") +
        (data.suggest_rule && instruction ? `<div style="margin-top:4px;color:#6b7280;">You've asked for this before. <button type="button" class="ask-rule" onclick="makeRuleFromAsk(this)">Make it a rule for every post</button></div>` : "");
      note.dataset.ask = instruction;
      note.hidden = !note.innerHTML;
    }
    toast(data.style ? `Rewritten: ${data.style}.` : "Rewritten.", "success");
  } catch (e) {
    if (note) { note.style.color = "#c0392b"; note.textContent = e.message; note.hidden = false; }
  }
  buttons.forEach(b => b.disabled = false);
}
async function makeRuleFromAsk(btn) {
  const note = document.getElementById("ask-note");
  const text = note ? (note.dataset.ask || "") : "";
  const pid = getActiveProfileId();
  if (!text || !pid) return;
  btn.disabled = true;
  try {
    const res = await fetch(`/companies/${encodeURIComponent(pid)}/rules`, { method: "POST", headers: authHeaders(), body: JSON.stringify({ text }) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Couldn't add the rule.");
    btn.replaceWith(Object.assign(document.createElement("span"), { textContent: "Added to your writing rules: every post follows it now." }));
    toast("Added to your writing rules.", "success");
  } catch (e) { toast(e.message, "warn"); btn.disabled = false; }
}

function _renderVariants(active) {
  const list = window._variants || [];
  const row = document.getElementById("variants-row");
  _markToolFilled("rewrites", list.length > 1);
  row.innerHTML = `
    <div class="cap-head"><span>Tap one to load it into the post.</span></div>
    ${list[0]?.truncated ? '<p role="status">Alternate versions used only the first 1,600 characters. Check the original ending for missing facts and qualifications before using a rewrite.</p>' : ''}
    <div class="cap-list">` +
    list.map((v, i) => `
      <div class="cap-opt${i === active ? " on" : ""}" onclick="pickVariant(${i})" role="button" tabindex="0"
           onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();pickVariant(${i});}">
        <div class="cap-opt-head">
          <span class="cap-opt-lab">${_escHtmlCreate(v.label)}</span>
          <span class="cap-opt-len">${v.text.length.toLocaleString()} characters</span>
          <span class="cap-opt-act">${i === active ? "✓ in the post" : "Use this"}</span>
        </div>
        <div class="cap-opt-text">${_escHtmlCreate(v.text)}</div>
      </div>`).join("") + `</div>`;
}

function hideVariants() {
  const row = document.getElementById("variants-row");
  if (row) { row.style.display = "none"; row.innerHTML = ""; }
  window._variants = null;
  _markToolFilled("rewrites", false);
}

// ── The tool panel ────────────────────────────────────────────────────────────
// Four tabs sharing one panel beside the work column. Each tool used to inject
// itself between the preview card's header and the post, which squeezed it into
// a gap and interrupted the thing that is meant to look like a LinkedIn post.
function showTool(name) {
  document.querySelectorAll(".tool-tab").forEach(t =>
    t.classList.toggle("active", t.dataset.tool === name));
  document.querySelectorAll(".tool-pane").forEach(p =>
    p.classList.toggle("active", p.id === `tool-${name}`));
  _syncToolRuns();
}

// A green dot on a tab means that tool has something in it right now.
function _markToolFilled(name, filled) {
  const tab = document.querySelector(`.tool-tab[data-tool="${name}"]`);
  if (tab) tab.classList.toggle("filled", !!filled);
}

// Rewrites and hashtags both need a post to work on. Rather than letting them
// fail with a toast, the buttons say so.
function _syncToolRuns() {
  const el = document.getElementById("linkedin-content");
  const hasPost = !!(el && (el.textContent || "").trim());
  [["rewrites-run", "⟳ Rewrite this post"], ["hashtags-run", "# Suggest hashtags"]].forEach(([id, label]) => {
    const b = document.getElementById(id);
    if (!b) return;
    b.disabled = !hasPost;
    b.textContent = hasPost ? label : "Generate a post first";
  });
}

// ── Hashtags ──────────────────────────────────────────────────────────────────
// Hashtags used to arrive only as whatever the generator felt like adding on the
// last line, with no way to change them short of retyping the post. These chips
// own that last line: the post text stays the single source of truth, so a tag
// typed by hand shows up selected and nothing here can desync from the box.
const _TAG_ONLY_LINE = /^#[0-9A-Za-z_]+(?:\s+#[0-9A-Za-z_]+)*$/;

function _splitTagLine(text) {
  const lines = String(text || "").split("\n");
  let end = lines.length;
  while (end > 0 && !lines[end - 1].trim()) end--;      // ignore trailing blank lines
  const last = end > 0 ? lines[end - 1].trim() : "";
  if (last && _TAG_ONLY_LINE.test(last)) {
    return { body: lines.slice(0, end - 1).join("\n").replace(/\s+$/, ""),
             tags: last.split(/\s+/) };
  }
  return { body: lines.slice(0, end).join("\n").replace(/\s+$/, ""), tags: [] };
}

function _normTag(t) {
  const tag = String(t || "").trim().replace(/^#+/, "").toLowerCase().replace(/[^0-9a-z]/g, "");
  return tag.length >= 2 ? "#" + tag : "";   // #ai, #hr, #ux are real tags
}
// A tag as it's written in the post: #AWSPartners stays #AWSPartners (_normTag is only for comparing).
function _tagShown(t) {
  const tag = String(t || "").trim().replace(/^#+/, "").replace(/[^0-9A-Za-z]/g, "");
  return tag.length >= 2 ? "#" + tag : "";
}

// Reads the post as Post does (_postText): .textContent drops the line breaks typed into the editor, so a
// hand-edited post lost them on the first chip tap (7 Dec 2026, CUSP).
function _writeTagLine(tags) {
  const el = document.getElementById("linkedin-content");
  if (!el) return;
  const { body } = _splitTagLine(_postText());
  const line = tags.join(" ");
  el.textContent = !tags.length ? body : (body ? `${body}\n\n${line}` : line);
  _showPostEnd(); saveDraft();
}
// After a hashtag tap the whole post stays open: the tag line is its last line, and folded back to three
// lines it was out of sight, so a tap looked like it had added nothing.
function _showPostEnd() {
  const el = document.getElementById("linkedin-content"), btn = document.getElementById("li-see-more");
  if (!el) return;
  el.classList.remove("li-clamp");
  el.style.maxHeight = "none";
  if (btn) requestAnimationFrame(() => {
    const long = el.scrollHeight > _foldHeight(el) + 4;
    btn.style.display = long ? "" : "none";
    btn.textContent = "see less";
  });
}

async function suggestHashtags() {
  const post = _postText().trim();
  if (!post) { toast("Generate a post first, then I can suggest hashtags.", "warn"); return; }
  showTool("hashtags");
  const row = document.getElementById("hashtags-row");
  // Already fetched once: re-render from the pool, no second round trip.
  if (window._tagPool && window._tagPool.length) { _renderHashtags(); return; }
  await _refreshToken();
  row.style.display = "";
  row.innerHTML = `<div style="font-size:12.5px;color:#98a0ae;padding:6px 2px;">Picking hashtags that fit this post…</div>`;
  try {
    const res = await fetch("/generate/hashtags", {
      method: "POST", headers: authHeaders(),
      body: JSON.stringify({ post, profile_id: getActiveProfileId() })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Couldn't suggest hashtags.");
    window._tagPool = (data.hashtags || []).map(_tagShown).filter(Boolean);
    _renderHashtags();
  } catch (e) {
    row.innerHTML = `<div style="font-size:12.5px;color:#c0392b;padding:6px 2px;">${_escHtmlCreate(e.message)}</div>`;
  }
}

function _renderHashtags() {
  const row = document.getElementById("hashtags-row");
  const el = document.getElementById("linkedin-content");
  if (!row || !el) return;
  row.style.display = "";
  const text = _postText();
  const written = _splitTagLine(text).tags.map(_tagShown).filter(Boolean);
  const active = written.map(_normTag);
  // A tag typed straight into the post is a real chip too, just an unsuggested one; a chip the post
  // already has reads as the post writes it (#AWSPartners, not #awspartners).
  const pool = [], seen = new Set();
  for (const t of [...(window._tagPool || []), ...written]) {
    const k = _normTag(t);
    if (!k || seen.has(k)) continue;
    seen.add(k);
    const i = active.indexOf(k);
    pool.push(i >= 0 ? written[i] : t);
  }
  const len = text.length;
  _markToolFilled("hashtags", active.length > 0);
  row.innerHTML = `
    <div class="cap-head">
      <span>Tap a tag and it goes straight onto the post's last line. Tap it again to take it off.</span>
      <button type="button" class="cap-x" onclick="refreshHashtags()" aria-label="Suggest again" title="Suggest again">↻</button>
    </div>
    <div class="tag-chips">` +
    pool.map(t => `<button type="button" class="tag-chip${active.includes(_normTag(t)) ? " on" : ""}"
        onclick="toggleHashtag('${t}')">${_escHtmlCreate(t)}</button>`).join("") + `</div>
    <div class="tag-add">
      <input id="tag-custom" placeholder="Type your own tag, e.g. FractionalCMO"
             onkeydown="if(event.key==='Enter'){event.preventDefault();addCustomHashtag();}" />
      <button type="button" class="action-btn" onclick="addCustomHashtag()">Add tag</button>
    </div>
    <div class="tag-count">${written.length ? `On the post's last line: <b>${_escHtmlCreate(written.join(" "))}</b>` : "No tags on the post yet"}` +
    ` · post is <b>${len.toLocaleString()}</b> of 3,000 characters</div>`;
}

function toggleHashtag(tag) {
  const t = _normTag(tag);
  if (!t) return;
  const tags = _splitTagLine(_postText()).tags.map(_tagShown).filter(Boolean);
  const i = tags.findIndex(x => _normTag(x) === t);
  if (i >= 0) tags.splice(i, 1); else tags.push(_tagShown(tag));
  _writeTagLine(tags);
  _renderHashtags();
}

function addCustomHashtag() {
  const input = document.getElementById("tag-custom");
  const raw = (input ? input.value : "").trim();
  if (!raw) {
    // Pressed with nothing typed, the button reads as "add the tags I picked": they are on already, so say so
    // and show them (7 Dec 2026: this said "A hashtag needs at least 2 letters", so the picks looked lost).
    const on = _splitTagLine(_postText()).tags.map(_tagShown).filter(Boolean);
    if (on.length) {
      _showPostEnd();
      toast(on.length > 1 ? `All ${on.length} tags are on the post's last line.` : "The tag is on the post's last line.", "success");
    } else {
      toast("Tap a tag above to put it on the post, or type your own here.", "warn");
    }
    return;
  }
  const t = _tagShown(raw);
  if (!t) { toast("A hashtag needs at least 2 letters or digits.", "warn"); return; }
  window._tagPool = window._tagPool || [];
  if (!window._tagPool.some(x => _normTag(x) === _normTag(t))) window._tagPool.push(t);
  const tags = _splitTagLine(_postText()).tags.map(_tagShown).filter(Boolean);
  if (!tags.some(x => _normTag(x) === _normTag(t))) { tags.push(t); _writeTagLine(tags); }
  _renderHashtags();
}

function refreshHashtags() {
  window._tagPool = null;
  suggestHashtags();
}

function hideHashtags() {
  const row = document.getElementById("hashtags-row");
  if (row) { row.style.display = "none"; row.innerHTML = ""; }
  _markToolFilled("hashtags", false);
}

function pickVariant(i) {
  const list = window._variants || [];
  const el = document.getElementById("linkedin-content");
  if (!el || !list[i]) return;
  // Swapping used to overwrite the box outright, so any hand edit was gone with
  // no way back — and "Original" only restored the text as it was when Rewrites
  // ran. Anything not already an option is kept as one before it gets replaced.
  const live = _postText().trim();
  if (live && !list.some(v => v.text.trim() === live)) {
    list.push({ label: "Your edit", text: live });
  }
  el.textContent = list[i].text;
  _applyFold(); saveDraft();
  _renderVariants(i);
  el.scrollIntoView({ behavior: "smooth", block: "center" });
}

// The empty preview and the tools panel are as tall as Compose (CSS reads --compose-h), so the
// columns line up; it follows Compose as it changes (the picker appearing, a resized text box).
(function () {
  const card = document.querySelector(".input-card");
  if (!card || !window.ResizeObserver) return;
  new ResizeObserver(() => document.documentElement.style.setProperty("--compose-h", card.getBoundingClientRect().height + "px")).observe(card);
})();

// ── Recent drafts: every post and carousel made on Write, as small cards under the preview ──
// In IndexedDB, not localStorage: a draft keeps its image or carousel PDF and who it was written as,
// so opening one brings back exactly what was made, with the right photo and WhatsApp chat.
// The old text-only history (cm_history) moves in once.
// 5 Dec 2026 (fix D): each draft is also kept on the account (/write-drafts, write_drafts.py), so Recent is the same
// on any laptop or phone and Write posts show in Post history. This browser's copy stays the fast one; a draft made
// elsewhere arrives as text + thumbnail, and its picture or PDF is fetched when it's opened.
const _DRAFTS_MAX = 60;
let _drafts = [], _draftsAll = false, _draftsDb = null;
let _draftsReady = Promise.resolve();   // the first load of Recent (startApp)
let _activeDraftId = null, _activeCarouselDraftId = null;   // what the preview and the carousel card show
function _draftsStore(mode) {
  if (!_draftsDb) _draftsDb = new Promise((res, rej) => {
    const r = indexedDB.open("voyce", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("drafts", { keyPath: "id" });
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
  return _draftsDb.then(db => db.transaction("drafts", mode).objectStore("drafts"));
}
function _idbReq(req) {
  return new Promise((res, rej) => { req.onsuccess = () => res(req.result); req.onerror = () => rej(req.error); });
}
async function _putDraft(d) { try { await _idbReq((await _draftsStore("readwrite")).put(d)); } catch (_) {} }
async function _dropDraft(id) { try { await _idbReq((await _draftsStore("readwrite")).delete(id)); } catch (_) {} }
function _uid() { return (getUser() || {}).id || ""; }
async function _loadDrafts() {
  try {
    const all = await _idbReq((await _draftsStore("readonly")).getAll());
    _drafts = all.filter(d => d.uid === _uid());   // a shared computer: only this account's drafts
    let old = [];
    try { old = JSON.parse(localStorage.getItem("cm_history") || "[]"); } catch (_) {}
    const add = old.filter(o => o && o.text && !_drafts.some(d => d.id === o.ts))
                   .map(o => ({ id: o.ts, uid: _uid(), kind: "post", text: o.text }));
    if (add.length) {
      const st = await _draftsStore("readwrite");
      await Promise.all(add.map(d => _idbReq(st.put(d))));
      _drafts.push(...add);
    }
    if (old.length) localStorage.removeItem("cm_history");
  } catch (_) {}   // no IndexedDB here (some private windows): drafts last for this visit
  _drafts.sort((a, b) => b.id - a.id);
  _renderDrafts();
  await _mergeAccountDrafts();
}

// ── The account's copy (fix D) ──
// One request at a time, in order: a new draft, its edits, then "posted" or "kept" for it.
let _syncChain = Promise.resolve();
const _syncTimers = {};
function _queueSync(job) { _syncChain = _syncChain.then(job).catch(() => {}); return _syncChain; }
function _mediaSig(d) {
  const m = d.kind === "carousel" ? (d.pdf || "") : (d.img || "");
  return m ? `${m.length}:${m.slice(0, 24)}${m.slice(-24)}` : "";
}
// Sends the draft (debounced while typing); its picture or PDF only when that changed since the last send
function _pushDraft(d, now) {
  if (!d || !d.id) return;
  clearTimeout(_syncTimers[d.id]);
  const go = () => _queueSync(() => _sendDraft(d));
  if (now) go(); else _syncTimers[d.id] = setTimeout(go, 1500);
}
async function _sendDraft(d) {
  if (!_drafts.includes(d) || !getToken()) return;   // removed meanwhile, or signed out
  const body = { kind: d.kind === "carousel" ? "carousel" : "post", profile_id: d.profileId || "", name: d.name || "",
                 text: d.text || "", hook: d.hook || "", updated_ms: d.upd || d.id };
  if (d.kind === "carousel") { if (d.look) body.look = d.look; if (d.content) body.content = d.content; }
  const sig = _mediaSig(d);
  const missing = d.kind === "carousel" ? (!d.pdf && (d.has_pdf || d.mediaAway)) : (!d.img && (d.has_img || d.mediaAway));
  const noFile = !!d._noFile;   // an older draft on its first trip up: text only, its file stays on this device
  delete d._noFile;
  if (noFile) body.media_away = true;
  else if (sig !== d._sig && !missing) {   // a draft from another device whose picture isn't here yet keeps the account's
    if (d.kind === "carousel") { if (d.pdf) body.pdf = d.pdf; }
    else {
      body.img = d.img || ""; body.mime = d.mime || "image/png"; body.alt = d.renderedAlt || "";
      body.image_style = d.imageStyle || ""; body.image_format = d.imageFormat || "";
      body.image_upload = !!d.upload;
    }
    body.media_ms = d.mupd || d.id;
  }
  try {
    const r = await fetch(`/write-drafts/${d.id}`, { method: "PUT", headers: authHeaders(), body: JSON.stringify(body) });
    if (r.ok) { if (!noFile) d._sig = sig; _putDraft(d); }
    else if (r.status === 410) { _forgetDraft(d.id); _renderDrafts(); }   // removed on another device
  } catch (_) {}
}
// Posted from Write, or kept for a posting day: the card and Post history say so, on every device
function _markDraft(id, status, keptFor) {
  const d = _drafts.find(x => x.id === id);
  if (!d) return;
  d.status = status; d.kept_for = keptFor || "";
  _putDraft(d); _renderDrafts();
  _pushDraft(d, true);
  _queueSync(() => fetch(`/write-drafts/${d.id}/status`, { method: "POST", headers: authHeaders(),
                                                          body: JSON.stringify({ status, kept_for: keptFor || "" }) }));
}
function _forgetDraft(id) {
  _drafts = _drafts.filter(d => d.id !== id);
  if (_activeDraftId === id) _activeDraftId = null;
  if (_activeCarouselDraftId === id) _activeCarouselDraftId = null;
  _dropDraft(id);
}
// On load: drafts made on other devices come in, edits made elsewhere win when newer, drafts removed elsewhere go,
// and drafts only this browser has (made before 5 Dec 2026, or offline) go up to the account.
async function _mergeAccountDrafts() {
  if (!getToken()) return;
  let data;
  try {
    const r = await fetch("/write-drafts", { headers: { "x-token": getToken() } });
    if (!r.ok) return;
    data = await r.json();
  } catch (_) { return; }
  const gone = new Set((data.deleted || []).map(Number));
  [..._drafts].forEach(d => {
    if (gone.has(d.id) && d.id !== _activeDraftId && d.id !== _activeCarouselDraftId) _forgetDraft(d.id);
  });
  const mine = new Map(_drafts.map(d => [d.id, d])), seen = new Set();
  for (const s of data.drafts || []) {
    const id = Number(s.cid);
    seen.add(id);
    const d = mine.get(id);
    if (!d) {
      const nd = { id, uid: _uid(), kind: s.kind === "carousel" ? "carousel" : "post", profileId: s.profile_id || "",
                   name: s.name || "", photo: "", text: s.text || "", hook: s.hook || "", look: s.look,
                   has_img: !!s.has_img, has_pdf: !!s.has_pdf, mediaAway: !!s.media_dropped, thumb: s.thumb || "",
                   status: s.status || "", kept_for: s.kept_for || "", upd: s.updated_ms || id, mupd: s.media_ms || 0,
                   fromAccount: true };
      nd._sig = _mediaSig(nd);
      _drafts.push(nd); _putDraft(nd);
      continue;
    }
    let changed = false;
    if ((s.updated_ms || 0) > (d.upd || d.id) && s.text && s.text !== d.text && d.id !== _activeDraftId) {
      d.text = s.text; d.upd = s.updated_ms; changed = true;
    }
    if ((s.media_ms || 0) > (d.mupd || d.id) && d.id !== _activeDraftId && d.id !== _activeCarouselDraftId) {
      d.img = undefined; d.pdf = undefined; d.has_img = !!s.has_img; d.has_pdf = !!s.has_pdf; d.thumb = s.thumb || "";
      d.mediaAway = !!s.media_dropped; d.mupd = s.media_ms; d._sig = ""; changed = true;
    }
    if ((s.status || "") !== (d.status || "") || (s.kept_for || "") !== (d.kept_for || "")) {
      d.status = s.status || ""; d.kept_for = s.kept_for || ""; changed = true;
    }
    if (changed) _putDraft(d);
  }
  _drafts.sort((a, b) => b.id - a.id);
  _drafts.splice(_DRAFTS_MAX).forEach(x => _dropDraft(x.id));
  _renderDrafts();
  // Up to the account: what only this browser has. Pictures and PDFs go up for the newest drafts only (about 8 MB),
  // the rest as text with a note that the file stays here, so the first sync after the update isn't a huge upload.
  // Oldest first, so the newest end up kept.
  const up = _drafts.filter(d => !seen.has(d.id) && !gone.has(d.id));
  let allowance = 8 * 1024 * 1024;
  up.forEach(d => {
    const m = d.kind === "carousel" ? (d.pdf || "") : (d.img || "");
    if (!m) return;
    if (m.length <= allowance) allowance -= m.length; else d._noFile = true;
  });
  up.reverse().forEach(d => _pushDraft(d, true));
}
// A draft made on another device: its picture or carousel PDF, fetched when it's opened
async function _fetchDraftFiles(d) {
  try {
    const r = await fetch(`/write-drafts/${d.id}`, { headers: { "x-token": getToken() } });
    if (!r.ok) return false;
    const s = await r.json();
    if (s.pdf) d.pdf = s.pdf;
    if (s.content) d.content = s.content;
    if (s.look) d.look = s.look;
    if (s.img) {
      d.img = s.img; d.mime = s.mime || "image/png";
      d.renderedAlt = s.alt || "";
      d.imageStyle = s.image_style || "";
      d.imageFormat = s.image_format || "";
      d.upload = !!s.image_upload;
    }
    d._sig = _mediaSig(d);
    _putDraft(d);
    return d.kind === "carousel" ? !!d.pdf : !!d.img;
  } catch (_) { return false; }
}
function _newDraft(kind, fields) {
  _draftOpenVersion++;
  const prof = _activeProfile(), a = _authorCache[(prof && prof.id) || "_me"] || {};
  const id = Math.max(Date.now(), _drafts.length ? _drafts[0].id + 1 : 0);   // unique: it's the store's key
  const d = { id, uid: _uid(), kind, profileId: prof ? prof.id : "",
              name: a.name || (prof && prof.name) || (getUser() || {}).name || "", photo: a.photo || "",
              upd: id, mupd: id, ...fields };
  _drafts.unshift(d);
  _drafts.splice(_DRAFTS_MAX).forEach(x => _dropDraft(x.id));
  _putDraft(d);
  if (kind === "carousel") _activeCarouselDraftId = d.id; else _activeDraftId = d.id;
  _renderDrafts();
  _pushDraft(d, true);   // on the account too (fix D)
}
// The open draft follows edits, an added or removed image, and the author's photo once it loads.
function _syncDraft() {
  const d = _drafts.find(x => x.id === _activeDraftId);
  if (!d) return;
  const text = _postText().trim();
  if (!text) return;
  const a = _authorCache[d.profileId || "_me"] || {};
  const next = { text, imageStyle: _attachB64 ? _madeKind : "", imageFormat: _attachB64 ? _madeFormat : "",
                 renderedAlt: _attachB64 ? _attachedAlt : "", img: _attachB64 || "", mime: _attachMime, upload: _attachIsUpload,
                 photo: a.photo || d.photo || "", name: a.name || d.name || "" };
  if (Object.keys(next).every(k => (d[k] ?? "") === (next[k] ?? ""))) return;
  if (next.text !== d.text) d.upd = Date.now();
  if (next.img !== (d.img || "")) { d.mupd = Date.now(); d.has_img = !!next.img; d.mediaAway = false; d.thumb = ""; }
  Object.assign(d, next);
  _putDraft(d);
  _renderDrafts();
  _pushDraft(d);   // the account's copy follows (fix D)
}
let _draftOpenVersion = 0;
async function openDraft(id) {
  const version = ++_draftOpenVersion, profile = getActiveProfileId();
  const d = _drafts.find(x => x.id === id);
  if (!d) return;
  // Made on another device: its picture or PDF comes from the account first (fix D)
  const needs = d.kind === "carousel" ? (!d.pdf && d.has_pdf && !d.mediaAway) : (!d.img && d.has_img && !d.mediaAway);
  const available = !needs || await _fetchDraftFiles(d);
  if (version !== _draftOpenVersion || profile !== getActiveProfileId() || !_drafts.includes(d)) return;
  if (!available) {
    toast("Could not load the saved media. Try opening the draft again.", "warn");
    return;
  }
  if (d.kind === "carousel" && !d.pdf) {
    toast("This carousel's slides are on the device it was made on. Open it there, or copy its text from Post history.", "warn");
    return;
  }
  if (d.kind !== "carousel" && d.has_img && !d.img && d.mediaAway)
    setTimeout(() => toast("Its picture is on the device it was made on. The text is here; add a picture if you like.", ""), 300);
  // Back to the person it was written as: the preview's name and photo, and the WhatsApp chat
  if (d.profileId && d.profileId !== getActiveProfileId() && _profiles.some(p => p.id === d.profileId)) pickProfile(d.profileId);
  if (d.kind === "carousel") {
    _activeCarouselDraftId = d.id;
    _showCarouselResult({ pdf_base64: d.pdf, post_text: d.text, hook: d.hook, content: d.content, look: d.look });
  } else {
    _activeDraftId = d.id;   // edits from here update this same draft
    const el = document.getElementById("linkedin-content");
    el.textContent = d.text;
    _resetPostButton(); _makeEditable(); _applyFold();
    _attachB64 = d.img || null; _attachMime = d.mime || "image/png"; _attachIsUpload = !!d.upload;
    _cancelAttachmentWork();
    _attachedAlt = "";
    // Source cards need the original article. The input box may now hold a different link.
    _madeKind = d.img && !d.upload && d.imageStyle !== "source" ? d.imageStyle || "" : "";
    _madeTheme = "";
    _setImageMeta(d.img ? d.imageFormat || "" : "", "");
    _syncImageEdit(_madeFormat);
    _showImageOptions([], "");
    _colourHint();
    if (d.img) _renderAttachment(`data:${_attachMime};base64,${d.img}`, d.renderedAlt); else _attachState("empty");
    saveDraft();
    hideVariants(); window._tagPool = null; hideHashtags();   // they belonged to the other post
    document.getElementById("output-section").classList.add("visible");
    _syncToolRuns();
    openPreview();
  }
  _renderDrafts();
}
function deleteDraft(id) {
  _forgetDraft(id);
  _renderDrafts();
  clearTimeout(_syncTimers[id]);
  // gone from every device (fix D)
  _queueSync(() => fetch(`/write-drafts/${id}`, { method: "DELETE", headers: { "x-token": getToken() } }));
}
function _ago(ts) {
  const s = (Date.now() - ts) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  if (s < 172800) return "yesterday";
  return new Date(ts).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}
function _draftCard(d) {
  const open = d.id === (d.kind === "carousel" ? _activeCarouselDraftId : _activeDraftId);
  const c = _el("div", "draft-card" + (open ? " open" : ""));
  c.tabIndex = 0; c.setAttribute("role", "button"); c.title = "Open this draft";
  c.onclick = () => openDraft(d.id);
  c.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openDraft(d.id); } };
  if (d.kind === "carousel") {
    const t = _el("div", "draft-thumb draft-slide");
    t.append(_el("span", "", d.hook || (d.text || "").split("\n")[0]));
    c.append(t);
  } else if (d.img || d.thumb) {   // a draft from another device shows its thumbnail until it's opened (fix D)
    const t = _el("div", "draft-thumb"), im = _el("img");
    im.alt = ""; im.loading = "lazy";
    im.src = d.img ? `data:${d.mime || "image/png"};base64,${d.img}` : `data:image/jpeg;base64,${d.thumb}`;
    t.append(im); c.append(t);
  }
  const pic = !!(d.img || d.thumb);
  // Drafts from the old history don't say who they were written as
  const who = _el("div", "draft-who" + (d.name ? "" : " anon")), av = _el("span", "draft-av");
  const photo = d.photo || (_authorCache[d.profileId || "_me"] || {}).photo;
  if (photo) { const im = _el("img"); im.alt = ""; im.src = photo; av.append(im); }
  else av.textContent = ((d.name || "?").trim()[0] || "?").toUpperCase();
  who.append(av, _el("span", "draft-name", d.name || "Earlier draft"));
  c.append(who);
  c.append(_el("div", "draft-text" + (d.kind === "post" && !pic ? " long" : ""), (d.text || "").replace(/\n\s*\n+/g, "\n")));
  const foot = _el("div", "draft-foot");
  const state = d.status === "posted" ? "Posted" : d.status === "kept" ? `Kept for ${d.kept_for || "later"}` : "";
  foot.append(_el("span", "draft-kind", (d.kind === "carousel" ? "Carousel" : pic || d.has_img ? "Post · image" : "Post")
                                        + (state ? ` · ${state}` : "")),
              _el("span", open ? "draft-open" : "", open ? "Open" : _ago(d.id)));
  c.append(foot);
  const del = _el("button", "draft-del", "×");
  del.type = "button"; del.title = "Remove this draft"; del.setAttribute("aria-label", "Remove this draft");
  del.onclick = e => { e.stopPropagation(); deleteDraft(d.id); };
  c.append(del);
  return c;
}
// Two rows to start with; the rest behind "Show all"
function _capDrafts() {
  const grid = document.getElementById("drafts-grid"), more = document.getElementById("drafts-more");
  if (!grid) return;
  const tpl = getComputedStyle(grid).gridTemplateColumns;
  const cap = 2 * (tpl && tpl !== "none" ? tpl.split(" ").filter(Boolean).length : 3);
  const cards = [...grid.querySelectorAll(".draft-card")];
  cards.forEach((c, i) => { c.hidden = !_draftsAll && i >= cap; });
  if (more) {
    more.style.display = cards.length > cap ? "" : "none";
    more.textContent = _draftsAll ? "Show fewer" : `Show all ${cards.length}`;
  }
}
// Drafts follow "Writing as": one person's samples at a time, everyone's a click away under All.
// Drafts from the old history don't say who they were for, so they show under All only.
let _draftsScope = "profile";
function _scopedDrafts() {
  if (_draftsScope === "all" || _profiles.length < 2) return _drafts;
  const pid = getActiveProfileId();
  return _drafts.filter(d => d.profileId === pid);
}
function setDraftsScope(scope) { _draftsScope = scope; _draftsAll = false; _renderDrafts(); }
function _scopeBtn(scope, label) {
  const b = _el("button", _draftsScope === scope ? "on" : "", label);
  b.type = "button";
  b.onclick = () => setDraftsScope(scope);
  return b;
}
function _renderDrafts() {
  const sec = document.getElementById("drafts-section"), grid = document.getElementById("drafts-grid");
  if (!sec || !grid) return;
  const list = _scopedDrafts(), prof = _activeProfile(), split = _profiles.length >= 2;
  const n = document.getElementById("recent-n");   // the Recent button by the box says how many there are
  if (n) { n.textContent = list.length; n.hidden = !list.length; }
  const count = document.getElementById("drafts-count"), filter = document.getElementById("drafts-filter");
  count.textContent = list.length;
  count.hidden = split;   // the filter carries the counts
  if (filter) {
    filter.hidden = !split;
    if (split) {
      const mine = _drafts.filter(d => d.profileId === (prof && prof.id)).length;
      filter.replaceChildren(_scopeBtn("profile", `${String((prof && prof.name) || "This profile").split(" ")[0]} · ${mine}`),
                             _scopeBtn("all", `All · ${_drafts.length}`));
    }
  }
  if (list.length) grid.replaceChildren(...list.map(_draftCard));
  else grid.replaceChildren(_el("div", "drafts-empty", `No drafts as ${(prof && prof.name) || "this profile"} yet. Generate one and it shows up here.`));
  _capDrafts();
}
function toggleAllDrafts() { _draftsAll = !_draftsAll; _capDrafts(); }
window.addEventListener("resize", () => { clearTimeout(window._draftsRz); window._draftsRz = setTimeout(_capDrafts, 150); });

// ── Post Now ──────────────────────────────────────────────────────────────────
async function postToLinkedIn() {
  if (!_ensurePostingConnected(postToLinkedIn)) return;
  const text = _postText();
  if (!text) { toast("Generate content first.", "warn"); return; }
  const loose = _tagList ? _untaggedAts(text) : [];
  const looseNote = !loose.length ? "" : ` Note: ${loose.join(", ")} will go out as plain text, not ${loose.length > 1 ? "tags" : "a tag"}, ` +
    `because ${loose.length > 1 ? "they aren't" : "it isn't"} under Settings → Accounts you tag.`;
  if (!(await voyceConfirm("This publishes the post above to your LinkedIn profile right away. To change the wording first, click the text and edit it, then come back here." + looseNote,
                           { title: "Post to LinkedIn now?", confirmText: "Post now" }))) return;
  await _refreshToken();

  const btn = document.getElementById("post-now-btn");
  btn.disabled = true;
  btn.textContent = "Posting…";

  try {
    let res;
    if (_attachB64) {
      // Text + attached image → single-image LinkedIn post
      const bytes = Uint8Array.from(atob(_attachB64), c => c.charCodeAt(0));
      const blob = new Blob([bytes], { type: _attachMime });
      const fd = new FormData();
      fd.append("file", blob, "post-image." + _attachExt());
      if (_attachedAlt) fd.append("alt_text", _attachedAlt);
      fd.append("text", text);
      fd.append("profile_id", getActiveProfileId());
      res = await fetch("/post/linkedin/image", { method: "POST", headers: { "x-token": getToken() }, body: fd });
    } else {
      res = await fetch("/post/linkedin", {
        method: "POST", headers: authHeaders(),
        body: JSON.stringify({ text, profile_id: getActiveProfileId() })
      });
    }
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to post.");
    btn.textContent = "Posted!";
    btn.classList.add("primary");
    toast("Posted to LinkedIn!", "success");
    _markDraft(_activeDraftId, "posted");
  } catch (err) {
    toast(err.message, "error");
    _resetPostButton();
  }
}

// ── Save for later (2 Dec 2026): keep the post for one of the profile's next posting days ──────────────────
// It waits in Today with "Post it now instead" and Skip, and goes out at the profile's usual time that day.
// (Replaced "Schedule": an exact time, text only, which nobody had used.)
let _keepKind = "post";
function _keepText() {
  return _keepKind === "carousel" ? (document.getElementById("carousel-post-text").textContent || "").trim() : _postText();
}
function _keepProfileId() {
  return _keepKind === "carousel" ? (_carouselProfileId || getActiveProfileId()) : getActiveProfileId();
}
function _seatTaps() { return !!window.PARTNER && !window.PARTNER.auto_posting; }
async function openKeep(kind) {
  _keepKind = kind === "carousel" ? "carousel" : "post";
  if (!_ensurePostingConnected(() => openKeep(kind))) return;
  if (!_keepText()) { toast("Write the post first.", "warn"); return; }
  if (_keepKind === "carousel" && !_carouselPdfBase64) { toast("Make the carousel first.", "warn"); return; }
  await _refreshToken();
  const sel = document.getElementById("keep-day"), btn = document.getElementById("confirm-keep-btn");
  const note = document.getElementById("keep-note");
  sel.replaceChildren(_el("option", "", "Loading your posting days…"));
  sel.disabled = true; btn.disabled = true;
  note.textContent = "Your posting days in the next four weeks, one post a day.";
  document.getElementById("schedule-modal").style.display = "flex";
  try {
    const res = await fetch(`/hold-days?profile_id=${encodeURIComponent(_keepProfileId() || "")}`, { headers: { "x-token": getToken() } });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Couldn't load your posting days.");
    sel.replaceChildren();
    (data.days || []).forEach(d => { const o = _el("option", "", d.label); o.value = d.date; sel.appendChild(o); });
    if (!sel.options.length) {
      sel.appendChild(_el("option", "", "No free posting day"));
      note.textContent = "Every posting day in the next four weeks already has a post. Post this one now, or skip one in Today.";
      return;
    }
    sel.disabled = false; btn.disabled = false;
    note.textContent = _seatTaps()   // a partner's client: nothing goes out without their tap (partners.py auto_posting)
      ? "That morning it comes back to Today and we email you, so you can approve it. Until then it waits in Today, where you can post it sooner or skip it."
      : `It posts on that day at your usual time, ${data.post_time}. Until then it waits in Queue, where you can post it sooner or skip it.`;
  } catch (err) {
    closeSchedule();
    toast(err.message, "error");
  }
}

async function confirmKeep() {
  const day = document.getElementById("keep-day").value;
  const btn = document.getElementById("confirm-keep-btn");
  if (!day) return;
  btn.disabled = true; btn.textContent = "Keeping…";
  try {
    const fd = new FormData();
    fd.append("publish_on", day);
    fd.append("text", _keepText());
    fd.append("profile_id", _keepProfileId() || "");
    if (_keepKind === "carousel") {
      fd.append("kind", "carousel");
      const pdf = Uint8Array.from(atob(_carouselPdfBase64), c => c.charCodeAt(0));
      fd.append("file", new Blob([pdf], { type: "application/pdf" }), "carousel.pdf");
      try { (await _carouselSlides()).slice(0, 20).forEach((b, i) => fd.append("slides", b, `slide-${i + 1}.jpg`)); } catch (_) {}
    } else if (_attachB64) {
      fd.append("kind", "image");
      if (_attachedAlt) fd.append("alt_text", _attachedAlt);
      const bytes = Uint8Array.from(atob(_attachB64), c => c.charCodeAt(0));
      fd.append("file", new Blob([bytes], { type: _attachMime }), "post-image." + _attachExt());
    }
    const res = await fetch("/pending/keep", { method: "POST", headers: { "x-token": getToken() }, body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Couldn't keep it. Try again.");
    closeSchedule();
    toast(_seatTaps() ? `Saved for ${data.label}. That morning it comes back to Today for your OK.`
      : `Kept for ${data.label}. It posts that day at ${data.post_time}, and waits in Queue until then.`, "success");
    _markDraft(_keepKind === "carousel" ? _activeCarouselDraftId : _activeDraftId, "kept", data.label);
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false; btn.textContent = "Keep it";
  }
}

function closeSchedule() {
  document.getElementById("schedule-modal").style.display = "none";
}

function closeScheduleIfBg(e) {
  if (e.target === document.getElementById("schedule-modal")) closeSchedule();
}

// ── Queue ─────────────────────────────────────────────────────────────────────
async function loadQueue() {
  try {
    const res = await fetch("/schedule/list", { headers: { "x-token": getToken() } });
    const posts = await res.json();
    renderQueue(posts);
  } catch (_) {}
}

function renderQueue(posts) {
  const section = document.getElementById("queue-section");
  const list    = document.getElementById("queue-list");
  if (!posts.length) { section.classList.remove("visible"); return; }

  section.classList.add("visible");
  list.innerHTML = posts.map(p => {
    const statusKey = p.status.replace(/[^a-z_]/gi, "").toLowerCase();
    return `<div class="queue-item">
      <span class="queue-preview">${_escHtmlCreate(p.preview)}</span>
      <span class="queue-time">${new Date(p.scheduled_at).toLocaleString()}</span>
      <span class="queue-status ${statusKey}">${_escHtmlCreate(p.status)}</span>
      ${p.status === "scheduled" ? `<button class="queue-cancel" onclick="cancelPost('${p.id}')" title="Cancel">✕</button>` : ""}
    </div>`;
  }).join("");
}

async function cancelPost(jobId) {
  await fetch(`/schedule/${jobId}`, { method: "DELETE", headers: { "x-token": getToken() } });
  await loadQueue();
  toast("Scheduled post cancelled.");
}

setInterval(loadQueue, 15000);

// ── Carousel ──────────────────────────────────────────────────────────────────
let _carouselPdfBase64 = null;
let _carouselContent = null, _carouselLook = "", _carouselProfileId = "";   // the slides as written, their look, whose they are

// fromPost: made from the post on screen (the Carousel tile). An empty box also falls back to the post, so a
// post opened from onboarding's "Edit in Write" makes a carousel instead of an error (12 Nov 2026).
async function generateCarousel(fromPost = false) {
  const typed = document.getElementById("content-input").value.trim();
  const usePost = (fromPost || !typed) && _hasPost();
  const content = usePost ? _postText().trim() : typed;
  const inputType = usePost ? "text" : activeType;
  if (!content) { showError("Write your post first, or type an idea in the box, then make the carousel."); return; }
  await _refreshToken();

  const btn     = document.getElementById("carousel-btn");
  const btnText = document.getElementById("carousel-btn-text");
  const btnLoad = document.getElementById("carousel-btn-loader");

  btn.disabled = true;
  btnText.style.display = "none";
  btnLoad.style.display = "inline";
  document.getElementById("error-banner").style.display = "none";
  document.getElementById("carousel-section").classList.remove("visible");

  startGenProgress([
    "Reading your content…",
    "Planning the slide story…",
    "Writing slide copy…",
    "Designing & rendering the PDF…",
    "Almost there…",
  ]);

  try {
    const res = await fetch("/generate/carousel", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ input_type: inputType, content, profile_id: getActiveProfileId(), instruction: _briefText() })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Carousel generation failed.");
    _showCarouselResult(data);
    _newDraft("carousel", { text: data.post_text || "", pdf: data.pdf_base64, hook: data.hook || "",
                            content: data.content || null, look: data.look || "" });
    toast("Your carousel is ready. Check the slides, then post it.", "success");
  } catch (err) {
    showError(err.message);
  } finally {
    stopGenProgress();
    btn.disabled = false;
    btnText.style.display = "inline";
    btnLoad.style.display = "none";
  }
}

// Shared: drop a {pdf_base64, post_text, hook, content, look} result into the carousel preview + post UI.
function _showCarouselResult(data) {
  _carouselPdfBase64 = data.pdf_base64;
  _carouselContent = data.content || null;
  _carouselLook = data.look || "";
  _carouselProfileId = getActiveProfileId();   // a draft switches "Writing as" back before this
  _paintLooks();
  document.getElementById("carousel-post-text").textContent = data.post_text || "";
  document.getElementById("carousel-hook-label").textContent = data.hook ? `"${data.hook}"` : "";
  const postBtn = document.getElementById("post-carousel-btn");
  postBtn.textContent = "Post to LinkedIn";
  postBtn.disabled = false;
  document.getElementById("carousel-section").classList.add("visible");
  _showCarouselSlides();
  markGenerated();
  openPreview();
}

// A brand kit's looks under the slides: the same carousel redrawn in another look. Drawing only,
// so switching doesn't use a generation.
function _paintLooks() {
  const box = document.getElementById("carousel-looks");
  if (!box) return;
  const prof = (_profiles || []).find(p => p.id === _carouselProfileId);   // the author's looks, whoever is picked now
  const looks = (((prof && prof.brand_kit) || {}).looks || []).slice(0, 3);
  const typed = _carouselContent?.deck === "lines" && _carouselContent.lines_slides?.length;
  if (!_carouselContent || (!typed && looks.length < 2)) { box.hidden = true; box.replaceChildren(); return; }
  box.hidden = false;
  box.replaceChildren();
  if (typed) {
    const layout = _carouselContent.deck_style || "lines";
    const row = _el("div", "carousel-layouts");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", "Carousel layout");
    row.append(_el("span", "", "Layout"));
    for (const key of ["lines", "report", "memo", "route", "pulse"]) {
      const b = _el("button", key === layout ? "on" : "", { lines: "Bold", report: "Report", memo: "Letter", route: "Path", pulse: "Colour" }[key]);
      b.type = "button";
      b.setAttribute("aria-pressed", String(key === layout));
      b.onclick = () => _redrawCarousel(_carouselLook, key);
      row.append(b);
    }
    row.append(_el("small", "", "Switch layouts without using another generation."));
    box.append(row);
    const art = _el("div", "carousel-layouts carousel-art");
    if (_carouselContent.cover_art) {
      const toggle = _el("button", "", _carouselContent.hide_art ? "Show illustration" : "Hide illustration");
      toggle.type = "button";
      toggle.onclick = () => _redrawCarousel(_carouselLook, layout, "toggle");
      art.append(toggle);
    }
    const draw = _el("button", "", _carouselContent.cover_art ? "Replace illustration · 1 AI picture" : "Illustrate cover · 1 AI picture");
    draw.type = "button";
    draw.setAttribute("aria-describedby","cover-art-terms");
    draw.onclick = () => _redrawCarousel(_carouselLook, layout, "create");
    const terms = _el("small", "", "Voyce draws a picture for the first slide and checks it before you see it. It uses 1 AI picture only when one comes back.");
    terms.id = "cover-art-terms";
    art.append(draw, terms);
    box.append(art);
  }
  if (looks.length < (typed ? 1 : 2)) return;
  box.append(_el("span", "", "Colours"), ...looks.map((l, i) => {
    const key = i ? `brand-${i + 1}` : "brand";
    const b = _el("button", key === _carouselLook ? "on" : "");
    b.type = "button";
    b.title = key === _carouselLook ? "This look" : "Redraw these slides in this look";
    const bg = _el("i"), accent = _el("i");
    bg.style.background = (l && l.bg) || "#fff";
    accent.style.background = (l && l.accent) || "#999";
    b.append(bg, accent, document.createTextNode((l && l.name) || `Look ${i + 1}`));
    b.onclick = () => _redrawCarousel(key);
    return b;
  }));
}

async function _redrawCarousel(look, layout = _carouselContent?.deck_style, artAction = "") {
  if (!_carouselContent || (!artAction && look === _carouselLook && layout === _carouselContent.deck_style)) return;
  const original = _carouselContent, draftId = _activeCarouselDraftId, profileId = _carouselProfileId;
  const previousPdf = _carouselPdfBase64;
  const content = layout ? {...original, deck_style:layout} : original;
  const illustrate = artAction === "create";
  if (artAction === "toggle") content.hide_art = !original.hide_art;
  const box = document.getElementById("carousel-looks");
  const status = _el("small", "", illustrate ? "Illustrating and checking the cover…" : "Redrawing slides…");
  status.setAttribute("role","status");
  box.append(status);
  box.querySelectorAll("button").forEach(x => { x.disabled = true; });
  try {
    await _refreshToken();
    const res = await fetch("/render/carousel", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ profile_id: profileId, content, theme: look, illustrate })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Couldn't redraw the carousel.");
    if (data.cover_art) {
      content.cover_art = data.cover_art;
      content.hide_art = false;
      refreshMeter();
    }
    if (original !== _carouselContent || draftId !== _activeCarouselDraftId) {
      // A draft switch during illustration must never apply a paid cover to the next post.
      const prior = _drafts.find(item => item.id === draftId);
      if (prior && data.cover_art && prior.pdf === previousPdf) {
        Object.assign(prior,{pdf:data.pdf_base64,content,look,upd:Date.now(),mupd:Date.now()});
        _putDraft(prior); _renderDrafts(); _pushDraft(prior);
      }
      return;
    }
    _carouselContent = content;
    _carouselPdfBase64 = data.pdf_base64;
    _carouselLook = look;
    const d = _drafts.find(x => x.id === _activeCarouselDraftId);
    if (d) { d.pdf = data.pdf_base64; d.content = content; d.look = look; d.upd = Date.now(); d.mupd = Date.now(); _putDraft(d); _renderDrafts(); _pushDraft(d); }
    _showCarouselSlides();
  } catch (err) {
    showError(err.message);
  }
  _paintLooks();
}

function downloadCarousel() {
  if (!_carouselPdfBase64) { toast("Generate a carousel first.", "warn"); return; }
  const a = document.createElement("a");
  a.href = "data:application/pdf;base64," + _carouselPdfBase64;
  a.download = "carousel.pdf";
  a.click();
}

// Look at the slides without committing to a download. A blob URL, not a data:
// one — Chrome refuses to hand a data:application/pdf to its PDF viewer.
let _carouselBlobUrl = null;
// Every slide, right in the carousel card (it used to show only the caption: the slides were a
// download or a new tab away). Click one to open the deck at that page.
// Shown the way LinkedIn shows a carousel: one slide at a time from the cover, with arrows, a
// counter and a progress bar, since the cover is what earns the swipe. "All N slides" lays
// them out side by side for proofreading.
let _slideUrls = [], _slideIdx = 0, _slidesAll = false;
async function _showCarouselSlides() {
  const box = document.getElementById("carousel-slides");
  if (!box) return;
  const key = _carouselPdfBase64;
  _slideUrls.forEach(u => URL.revokeObjectURL(u));
  _slideUrls = [];
  box.replaceChildren(_el("div", "slides-note", "Drawing the slides…"));
  try {
    const blobs = await _carouselSlides();
    if (key !== _carouselPdfBase64) return;   // a newer carousel took its place
    _slideUrls = blobs.map(b => URL.createObjectURL(b));
    _slideIdx = 0;
    _slidesAll = false;
    _paintSlides();
  } catch (_) {
    if (key === _carouselPdfBase64) box.replaceChildren(_el("div", "slides-note", "Couldn't draw the slides here. View slides opens them."));
  }
}
function _paintSlides() {
  const box = document.getElementById("carousel-slides");
  const n = _slideUrls.length;
  if (!box || !n) return;
  const mode = _el("button", "slides-mode", _slidesAll ? "◫ One at a time" : `▦ All ${n} slides`);
  mode.type = "button";
  mode.onclick = () => { _slidesAll = !_slidesAll; _paintSlides(); };
  if (_slidesAll) {
    const grid = _el("div", "slides-grid");
    grid.append(..._slideUrls.map((u, i) => {
      const im = _el("img");
      im.src = u; im.alt = `Slide ${i + 1}`; im.title = `Slide ${i + 1}`;
      im.onclick = () => { _slideIdx = i; _slidesAll = false; _paintSlides(); };
      return im;
    }));
    box.replaceChildren(grid, mode);
    return;
  }
  const viewer = _el("div", "slide-viewer"), stage = _el("div", "slide-stage"), im = _el("img");
  im.alt = ""; im.title = "Click to see it large";
  im.draggable = false;
  im.onclick = () => viewCarouselSlides(_slideIdx + 1);
  const nav = (cls, label, d) => {
    const b = _el("button", "slide-nav " + cls, label);
    b.type = "button"; b.setAttribute("aria-label", d < 0 ? "Previous slide" : "Next slide");
    b.onclick = () => _goSlide(d);
    return b;
  };
  const prev = nav("prev", "‹", -1), next = nav("next", "›", 1), count = _el("span", "slide-count");
  const bar = _el("div", "slide-progress"), fill = _el("i");
  bar.append(fill);
  stage.tabIndex = 0;
  stage.setAttribute("aria-label", "Carousel slides: use the arrow keys");
  stage.onkeydown = e => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); _goSlide(e.key === "ArrowLeft" ? -1 : 1); } };
  let sx = null, sy = 0;   // swipe on touch screens
  stage.onpointerdown = e => { sx = e.clientX; sy = e.clientY; };
  stage.onpointerup = e => {
    if (sx === null) return;
    const dx = e.clientX - sx, dy = e.clientY - sy;
    sx = null;
    if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy)) _goSlide(dx < 0 ? 1 : -1);
  };
  stage.append(im, prev, next, count);
  viewer.append(stage, bar);
  box.replaceChildren(viewer, mode);
  _slideEls = { im, prev, next, count, fill };
  _goSlide(0);
}
let _slideEls = null;
function _goSlide(d) {
  const n = _slideUrls.length;
  if (!n || !_slideEls) return;
  _slideIdx = Math.max(0, Math.min(n - 1, _slideIdx + d));
  const { im, prev, next, count, fill } = _slideEls;
  im.src = _slideUrls[_slideIdx];
  im.alt = `Slide ${_slideIdx + 1} of ${n}`;
  prev.hidden = _slideIdx === 0;
  next.hidden = _slideIdx === n - 1;
  count.textContent = `${_slideIdx + 1} / ${n}`;
  fill.style.width = `${((_slideIdx + 1) / n) * 100}%`;
}
function viewCarouselSlides(page) {
  if (!_carouselPdfBase64) { toast("Generate a carousel first.", "warn"); return; }
  try {
    if (_carouselBlobUrl) URL.revokeObjectURL(_carouselBlobUrl);
    const bytes = Uint8Array.from(atob(_carouselPdfBase64), c => c.charCodeAt(0));
    _carouselBlobUrl = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
    const w = window.open(_carouselBlobUrl + (typeof page === "number" ? "#page=" + page : ""), "_blank");
    if (!w) toast("Your browser blocked the popup — use Download PDF instead.", "warn");
  } catch (_) {
    toast("Couldn't open the slides. Download the PDF instead.", "error");
  }
}

async function postCarousel() {
  if (!_ensurePostingConnected(postCarousel)) return;
  if (!_carouselPdfBase64) { toast("Generate a carousel first.", "warn"); return; }
  if (!(await voyceConfirm("This publishes the carousel and its caption to your LinkedIn profile right away.",
                           { title: "Post to LinkedIn now?", confirmText: "Post now" }))) return;

  const text = document.getElementById("carousel-post-text").textContent;
  const btn  = document.getElementById("post-carousel-btn");
  btn.disabled = true;
  btn.textContent = "Posting…";

  try {
    const pdfBytes = Uint8Array.from(atob(_carouselPdfBase64), c => c.charCodeAt(0));
    const blob = new Blob([pdfBytes], { type: "application/pdf" });
    const formData = new FormData();
    formData.append("file", blob, "carousel.pdf");
    formData.append("text", text);
    formData.append("profile_id", getActiveProfileId());

    const res = await fetch("/post/linkedin/carousel", {
      method: "POST",
      headers: { "x-token": getToken() },
      body: formData
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to post carousel.");
    btn.textContent = "Posted!";
    toast("Carousel posted to LinkedIn!", "success");
    _markDraft(_activeCarouselDraftId, "posted");
  } catch (err) {
    toast(err.message, "error");
    btn.textContent = "Post to LinkedIn";
    btn.disabled = false;
  }
}

// ── Image attachment (optional image on the LinkedIn post) ──────────────────────
let _attachB64  = null;         // base64 (no data: prefix) of the attached image
let _attachMime = "image/png";
let _attachIsUpload = false;    // true if the user uploaded their own (preserve across regeneration)

function _attachExt() { return _attachMime.includes("jpeg") ? "jpg" : (_attachMime.split("/")[1] || "png"); }

// Show one of the three image states: "empty" | "loading" | "has".
function _attachState(state) {
  const media = document.getElementById("li-media");
  const load  = document.getElementById("li-attach-loading");
  if (media) media.style.display = state === "has"     ? "flex" : "none";
  if (load)  load.style.display  = state === "loading" ? "flex" : "none";
}

let _attachedAlt = "";
function _renderAttachment(dataUrl, renderedAlt = "") {
  _attachedAlt = renderedAlt || "";
  const regenerate = document.getElementById("attach-regenerate");
  if (regenerate) regenerate.hidden = !_madeKind;
  const img = document.getElementById("li-attach-img");
  if (img) {
    img.src = dataUrl;
    img.alt = _attachedAlt || "Attached image";
  }
  _attachState("has");
}

function attachRemove() {
  _setImageMeta("", ""); _showImageOptions([], ""); _syncImageEdit("");
  _attachB64 = null;
  _cancelAttachmentWork();
  _attachedAlt = "";
  _attachMime = "image/png";
  _attachIsUpload = false;
  _attachState("empty");
  const inp = document.getElementById("attach-upload");
  if (inp) inp.value = "";
  _madeKind = ""; _colourHint();
  saveDraft();
}

// Generate an on-brand illustration FOR THE CURRENT POST and attach it.
// Used both by the "Add an AI image" toggle (during generate) and the Regenerate button.
// ── Image design: which design, which colours, and options to pick from ────────
// The card colour sets, mirrored from carousel._ED_THEMES: [key, name, background, accent].
const _CARD_THEMES = [["light", "Cream", "#f4f0e8", "#24365e"], ["mint", "Mint", "#e7f5ed", "#1d4ed8"],
  ["sky", "Sky", "#eaf2fb", "#047857"], ["sage", "Sage", "#ecf1e8", "#1e305c"], ["lavender", "Lavender", "#f1edfb", "#5b21b6"],
  ["peach", "Peach", "#fdefe5", "#0f666b"], ["rose", "Rose", "#fcedf1", "#881337"], ["sand", "Sand", "#f3ede0", "#166534"],
  ["forest", "Forest", "#112b22", "#78e2b2"], ["dark", "Charcoal", "#16181d", "#d6aa48"]];
const _FORMAT_NAMES = { cheat_sheet: "Cheat sheet", compare: "Comparison", myth: "Myth vs Truth", concept: "Idea picture", photo_card: "Photo + headline", list_card: "List card", quote_card: "Quote card", tweet_card: "Tweet-style post", statement_card: "Statement card", note_card: "Handwritten note", page_card: "Book page", notebook: "Notebook", object_quote: "Quote on an object", diagram: "Diagram", your_photo: "Your photo", explainer: "Explainer sketch", scene: "Photo", source: "Source card" };
const _DESIGNED = ["hook_smart", "hook", "hook_native", "hook_modern", "illustration", "concept", "photo_text", "list", "quote", "diagram", "your_photo", "tweet", "statement"];   // colours apply
// Drawn by the image model: changeable in words under the picture, and made one at a time
const _DRAWN_FORMATS = ["concept", "photo_card", "scene", "notebook"];
let _imgTheme = "";   // "" = surprise me (the author's brand look when the profile has one)
function _themeName(k) {
  const t = _CARD_THEMES.find(x => x[0] === k);
  return t ? t[1] : (String(k || "").startsWith("brand") ? "Your brand" : "");
}
function _paintSwatches() {
  const box = document.getElementById("img-swatches");
  if (!box) return;
  const any = _el("button", "img-sw img-sw-any" + (_imgTheme ? "" : " on"), "Surprise me");
  any.type = "button"; any.title = "A different colour set each time";
  any.onclick = () => { _imgTheme = ""; _paintSwatches(); };
  box.replaceChildren(any, ..._CARD_THEMES.map(([k, name, bg, accent]) => {
    const b = _el("button", "img-sw" + (_imgTheme === k ? " on" : ""));
    b.type = "button"; b.title = name; b.setAttribute("aria-label", name);
    b.style.background = bg;
    const dot = _el("i"); dot.style.background = accent; b.append(dot);
    b.onclick = () => { _imgTheme = k; _paintSwatches(); };
    return b;
  }));
  _colourHint();
}
// The colours are a setting for the next card made, not a recolour of the one on the post. Tapping a
// colour used to change only a ring, so people thought it was broken: this line says what the pick did.
let _madeKind = "", _madeTheme = "";   // the card on the post now and the colours it was made with
function _colourHint() {
  const el = document.getElementById("img-colour-hint");
  if (!el) return;
  const pick = _imgTheme ? `<b>${_themeName(_imgTheme)}</b> is set` : "<b>Surprise me</b> is on";
  const onPost = _attachB64 && !_attachIsUpload && _DESIGNED.includes(_madeKind);
  if (onPost && _imgTheme === _madeTheme)
    el.innerHTML = "To try other colours on your card, pick one and press <b>Make it</b> on that card again.";
  else if (onPost)
    el.innerHTML = `${pick} for your next card. The card on your post keeps its colours until you press <b>Make it</b> again.`;
  else if (_imgTheme)
    el.innerHTML = `${pick}. Now press <b>Make it</b> on an Idea picture, Diagram, Quote, List, Statement, Your photo or Photo + headline card.`;
  else
    el.innerHTML = "Pick colours before you press <b>Make it</b>. They're used for Idea pictures, Diagrams, Quote, List, Statement, Your photo and Photo + headline cards. With <b>Surprise me</b>, Voyce chooses.";
}
// "Show 3 options" is for the designed cards; an idea picture is made one at a time
function _syncDesignRow() {
  const style = (document.querySelector('input[name="img-style"]:checked') || {}).value || "illustration";
  // An idea picture is drawn whole, so each colour would be a new picture: one at a time
  const three = document.querySelector(".img-three");
  if (three) three.style.display = (style.startsWith("myth") || ["concept", "notebook"].includes(style)) ? "none" : "";
}
document.querySelectorAll('input[name="img-style"]').forEach(r => r.addEventListener("change", _syncDesignRow));
_paintSwatches();
_syncDesignRow();
let _madeFormat = "";
function _setImageMeta(format, theme) {
  _madeFormat = format || "";
  const el = document.getElementById("img-meta");
  if (!el) return;
  const f = _FORMAT_NAMES[format] || "";
  el.textContent = f ? f + (theme && _themeName(theme) ? " · " + _themeName(theme) : "") : "";
}
function _showImageOptions(options, format) {
  const box = document.getElementById("img-options");
  if (!box) return;
  if (!options || options.length < 2) { box.hidden = true; box.replaceChildren(); return; }
  box.hidden = false;
  box.replaceChildren(...options.map((o, i) => {
    const b = _el("button", i === 0 ? "on" : ""), im = _el("img");
    b.type = "button"; b.title = "Use this one";
    im.src = "data:image/png;base64," + o.image_base64; im.alt = _themeName(o.theme);
    b.append(im, document.createTextNode(_themeName(o.theme)));
    b.onclick = () => {
      _cancelAttachmentWork();
      _attachB64 = o.image_base64; _attachMime = "image/png"; _attachIsUpload = false;
      _renderAttachment("data:image/png;base64," + o.image_base64, o.rendered_alt);
      box.querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
      _setImageMeta(format, o.theme);
      saveDraft();
    };
    return b;
  }));
}

// Regenerate makes the format on the post again. A chart or a comparison built from their own figures or photos comes out
// the same every time, so it asks for those again instead of spending a generation on a copy (27 Dec 2026: Regenerate on
// a comparison used to replace it with an Auto picture).
let _attachmentVersion = 0;
function _cancelAttachmentWork() {
  _attachmentVersion++;
  _attachState(_attachB64 ? "has" : "empty");
}
function _attachmentRequest() {
  const version = ++_attachmentVersion, profile = getActiveProfileId(), draft = _activeDraftId;
  return () => version === _attachmentVersion && profile === getActiveProfileId() && draft === _activeDraftId;
}
async function attachRegenerate() {
  const style = _madeKind;
  if (!style) {
    toast("Choose a format under the post to make a new image.", "warn");
    return;
  }
  if (style === "data_chart") { openDataChart(); return; }
  if (["pair_photo", "pair_data", "pair_slope"].includes(style)) {
    const current = _attachmentRequest();
    const comparison = await pairInputs(style);
    if (comparison && current()) await attachGenerateImage({style, comparison});
    return;
  }
  await attachGenerateImage({style});
}

async function attachGenerateImage(extra = null) {
  // extra: fields for one request that isn't a picked style (the chart from your numbers sends style "data_chart")
  const post = _postText().trim();
  const source = post || document.getElementById("content-input").value.trim();
  if (!source) { toast("Generate or write a post first.", "warn"); return; }

  const imgStyle = (extra && extra.style) || (document.querySelector('input[name="img-style"]:checked') || {}).value || "illustration";
  // Source cards render from the article's own page — they need the URL, not the post text.
  // The first link in the box, from either tab: a note can sit beside it (7 Dec 2026)
  const articleUrl = activeType === "youtube" ? "" : (_linksIn(document.getElementById("content-input").value)[0] || "");
  if (imgStyle === "source" && !articleUrl) {
    toast("Source cards need an article link: paste it in the box above the post first.", "warn");
    _attachState(_attachB64 ? "has" : "empty");
    return;
  }

  const current = _attachmentRequest();
  await _refreshToken();
  if (!current()) return;
  _attachState("loading");
  try {
    const res = await fetch("/generate/image", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify(
        imgStyle === "source"
          ? { input_type: "url", content: articleUrl, style: "source", post_text: source, profile_id: getActiveProfileId() }
          : { input_type: "text", content: source, style: imgStyle, post_text: imgStyle === "illustration" ? post : "", profile_id: getActiveProfileId(), theme: _imgTheme,
              reference_b64: _styleRefB64 && _AI_STYLES.includes(imgStyle) ? _styleRefB64 : "",
              options: (document.getElementById("img-three") || {}).checked && _DESIGNED.includes(imgStyle) ? 3 : 1,
              ...(extra || {}) }
      )
    });
    const data = await res.json();
    if (!current()) return;
    if (!res.ok) {
      if (data.detail === "LIMIT_REACHED" || String(data.detail || "").startsWith("PASS_LIMIT_REACHED:")) {
        toast(data.detail === "LIMIT_REACHED" ? "You've used the 5 free tries of your first week. Upgrade to keep going."
          : String(data.detail).slice("PASS_LIMIT_REACHED:".length), "warn");
        if (typeof openUpgradeModal === "function") openUpgradeModal();
        _attachState(_attachB64 ? "has" : "empty");
        return;
      }
      if (String(data.detail || "").startsWith("NO_PHOTOS:")) {   // "Your photo" needs one of theirs first
        toast(String(data.detail).slice("NO_PHOTOS:".length), "warn");
        _attachState(_attachB64 ? "has" : "empty");
        openPhotos();
        return;
      }
      if (String(data.detail || "").startsWith("AI_PICTURES_USED:")) {   // the plan's AI pictures, not its generations
        toast(String(data.detail).slice("AI_PICTURES_USED:".length), "warn");
        _attachState(_attachB64 ? "has" : "empty");
        return;
      }
      if (String(data.detail || "").startsWith("CHART_DATA:")) {   // their numbers couldn't make an honest chart
        toast(String(data.detail).slice("CHART_DATA:".length), "warn");
        _attachState(_attachB64 ? "has" : "empty");
        return false;
      }
      throw new Error(data.detail || "Image generation failed.");
    }
    _attachB64  = data.image_base64;
    _attachMime = "image/png";
    _attachIsUpload = false;
    _madeKind = imgStyle; _madeTheme = _imgTheme;
    _renderAttachment("data:image/png;base64," + data.image_base64, data.rendered_alt);
    const fmt = imgStyle === "source" ? "source" : data.format;
    _setImageMeta(fmt, data.theme);
    _syncImageEdit(fmt);
    _showImageOptions(data.options, fmt);
    _colourHint();
    saveDraft();
    toast((data.options && data.options.length > 1 ? "3 options ready: pick one under the image." : "Image added to your post.")
      + (data.notice ? " " + data.notice : ""), "success");
    refreshMeter();
    return true;
  } catch (err) {
    if (!current()) return;
    const msg = /failed to fetch|networkerror|load failed/i.test(err.message || "")
      ? "The image took too long to generate. Your post is ready without it — or hit Regenerate to try again."
      : err.message;
    toast(msg, "error");
    _attachState(_attachB64 ? "has" : "empty");
  }
}

function attachTriggerUpload() {
  const input = document.getElementById("attach-upload");
  if (input) input.click();
}

async function attachHandleUpload(event) {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";  // allow re-selecting the same file later
  if (!file) return;
  if (!file.type.startsWith("image/")) { toast("Please choose an image file (PNG or JPG).", "warn"); return; }
  if (file.size > 8 * 1024 * 1024) { toast("Image is too large — please use one under 8 MB.", "warn"); return; }

  const current = _attachmentRequest();
  const dataUrl = await new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = reject;
    r.readAsDataURL(file);
  });
  if (!current()) return;
  _attachB64  = String(dataUrl).split(",")[1];
  _attachMime = file.type || "image/png";
  _attachIsUpload = true;
  _madeKind = ""; _madeTheme = ""; _syncImageEdit(""); _colourHint();
  _setImageMeta("", ""); _showImageOptions([], "");   // their own image: no design label
  _renderAttachment(dataUrl);
  saveDraft();
  toast("Image added to your post.", "success");
}

// ── Copy ──────────────────────────────────────────────────────────────────────
function copyContent(id, btn) {
  const el = document.getElementById(id);
  // Not innerText: the clamped preview visually hides lines, but the clipboard
  // must always get the full post — with any line breaks the user typed.
  navigator.clipboard.writeText(el.isContentEditable ? _editorText(el) : el.textContent).then(() => {
    // The button has to be passed in. This used to grab the card's first
    // .action-btn, which stopped being the Copy button the moment anything was
    // added ahead of it — so Copy was relabelling Rewrites as "Copied!".
    const target = btn || el.closest(".output-card").querySelector(".action-btn");
    if (!target) return;
    const label = target.textContent;
    target.textContent = "Copied!";
    target.classList.add("copied");
    setTimeout(() => { target.textContent = label; target.classList.remove("copied"); }, 2000);
  });
}

// ── Sign out ──────────────────────────────────────────────────────────────────
async function doAppLogout() {
  if (window.vReset) vReset();
  try { await fetch("/auth/logout", { method: "POST", headers: { "x-token": getToken() } }); } catch (_) {}
  localStorage.removeItem("cm_user");
  if (window.Clerk) { try { await window.Clerk.signOut(); } catch (_) {} }
  window.location.href = "/login";
}

// ── Write, Layout A (Nov 2026): the menu's profile and plan, today's ideas, the format tiles ────────
// What's left in the plan, in the menu. Every action on the page says what it uses, and this is the total.
function _renderMeter(g) {
  const box = document.getElementById("side-meter");
  if (!box || !g) return;
  const row = (id, left, limit, word) => {
    const n = document.getElementById(id + "-n"), t = document.getElementById(id + "-t"), bar = document.getElementById(id + "-bar");
    if (limit === -1 || limit == null) {
      n.textContent = "Unlimited"; t.textContent = word; bar.parentElement.style.display = "none";
    } else {
      n.textContent = Math.max(0, left); t.textContent = `of ${limit} ${word} left`;
      bar.parentElement.style.display = "";
      bar.style.width = (limit ? Math.max(0, Math.min(1, left / limit)) * 100 : 0) + "%";
    }
  };
  row("sm-gens", (g.limit ?? -1) - (g.used ?? 0), g.limit, g.plan === "free" ? "free tries" : "generations");
  row("sm-ai", (g.ai_limit ?? -1) - (g.ai_used ?? 0), g.ai_limit, "AI pictures");
  const k = document.getElementById("sm-k");
  if (k) {
    const until = g.expires_at ? new Date(g.expires_at).toLocaleDateString([], { day: "numeric", month: "short" }) : "";
    k.textContent = g.plan === "admin" ? "Team account" : g.plan === "partner" ? `${(window.PARTNER || {}).brand || "Your"} seat · refills ${g.refills_at ? new Date(g.refills_at).toLocaleDateString([], { day: "numeric", month: "short" }) : "monthly"}`
      : g.plan === "pro" ? ((g.autopay && g.autopay.on && g.autopay.next_charge_at)
          ? `Pro · renews ${new Date(g.autopay.next_charge_at).toLocaleDateString([], { day: "numeric", month: "short" })}`
          : `${g.autopay ? "Pro" : "Your pass"}${until ? ` · until ${until}` : ""}`) : "Free plan";
  }
  box.hidden = false;
}
async function refreshMeter() {
  try {
    const r = await fetch("/auth/me", { headers: { "x-token": getToken() } });
    if (!r.ok) return;
    const u = await r.json();
    localStorage.setItem("cm_user", JSON.stringify(u));
    _renderMeter(u.gen_info);
  } catch (_) {}
}

// Who the post is written as, in the menu; with two or more profiles, clicking it switches
async function _paintSideProfile() {
  const box = document.getElementById("side-prof"), prof = _activeProfile();
  if (!box || !prof) return;
  const av = document.getElementById("side-prof-av");
  const name = prof.name || "You", sub = _profiles.length >= 2 ? "Switch profile ▾" : (prof.designation || "Writing as");
  document.getElementById("side-prof-name").textContent = name;
  document.getElementById("side-prof-sub").textContent = sub;
  const shown = av.querySelector("img");   // last visit's photo, from _paintSideFromCache, stays until this one's known
  if (!(shown && shown.dataset.pid === prof.id)) av.textContent = ((prof.name || "Y").trim()[0] || "Y").toUpperCase();
  box.hidden = false;
  let photo = "";
  try {
    const key = prof.id;
    if (!_authorCache[key]) {
      const r = await fetch("/author?profile_id=" + encodeURIComponent(prof.id), { headers: { "x-token": getToken() } });
      if (r.ok) _authorCache[key] = await r.json();
    }
    const a = _authorCache[key];
    if ((_activeProfile() || {}).id !== key) return;
    photo = (a && a.photo) || "";
    if (photo) { const img = new Image(); img.alt = ""; img.src = photo; img.dataset.pid = key; av.replaceChildren(img); }
    else av.textContent = ((prof.name || "Y").trim()[0] || "Y").toUpperCase();
  } catch (_) {}
  try {
    localStorage.setItem("cm_side", JSON.stringify({ uid: (window.Clerk && Clerk.user && Clerk.user.id) || "", pid: prof.id, name, sub, photo }));
  } catch (_) {}
}
// The menu's profile on a reload, before /companies answers: last visit's name and photo, if it's the same person and profile
function _paintSideFromCache(uid) {
  try {
    const c = JSON.parse(localStorage.getItem("cm_side") || "null");
    if (!c || c.uid !== uid || c.pid !== getActiveProfileId()) return;
    const box = document.getElementById("side-prof"), av = document.getElementById("side-prof-av");
    if (!box || !av) return;
    document.getElementById("side-prof-name").textContent = c.name;
    document.getElementById("side-prof-sub").textContent = c.sub;
    if (c.photo) { const img = new Image(); img.alt = ""; img.src = c.photo; img.dataset.pid = c.pid; av.replaceChildren(img); }
    else av.textContent = ((c.name || "Y").trim()[0] || "Y").toUpperCase();
    box.hidden = false;
  } catch (_) {}
}

// Today's ideas: made by 5-7 AM for people who come back, or now on a first visit (then it checks back)
let _todayIdeas = [], _todayTimer = null, _todayStartedFor = "";
async function loadTodayIdeas(attempt = 0) {
  clearTimeout(_todayTimer);
  const sec = document.getElementById("today-ideas"), grid = document.getElementById("today-grid"), pid = getActiveProfileId();
  if (!sec || !grid) return;
  if (!pid) { sec.hidden = true; return; }
  if (!attempt) _todayStartedFor = pid;
  try {
    const r = await fetch(`/companies/${encodeURIComponent(pid)}/today-ideas`, { headers: { "x-token": getToken() } });
    if (!r.ok) { sec.hidden = true; return; }
    const d = await r.json();
    if (pid !== getActiveProfileId()) return;   // they switched profile while it loaded
    if (d.status === "making") {
      sec.hidden = false;
      grid.innerHTML = '<div class="tday-wait" style="grid-column:1/-1">Picking today’s ideas from this week’s news on your topics. '
        + 'This takes about a minute; you can type your own above meanwhile.<i style="width:72%"></i><i style="width:54%"></i></div>';
      if (attempt < 16) _todayTimer = setTimeout(() => loadTodayIdeas(attempt + 1), 15000);
      return;
    }
    if (d.status !== "ready") { sec.hidden = true; return; }
    _todayIdeas = d.ideas || [];
    sec.hidden = false;
    if (!_todayIdeas.length) {
      grid.innerHTML = '<div class="tday-wait" style="grid-column:1/-1">Nothing this week cleared the bar for an idea worth your name today. '
        + 'Type your own above; tomorrow’s ideas arrive in the morning.</div>';
      return;
    }
    const day = s => String(s || "").slice(0, 16);
    grid.style.gridTemplateColumns = `repeat(${Math.min(3, _todayIdeas.length)}, minmax(0, 1fr))`;   // two ideas share the row
    grid.innerHTML = _todayIdeas.map((it, i) => {
      const url = /^https?:\/\//.test(it.source_url || "") ? it.source_url : "";
      const src = url
        ? `From: <a href="${_escHtmlCreate(url)}" target="_blank" rel="noopener">${_escHtmlCreate(it.source_title || "the article")}</a>`
          + (it.published ? " · " + _escHtmlCreate(day(it.published)) : "")
        : "From: your own career";
      // "Best pick" only for an idea that cleared the editor's full bar; a near miss filling the row says so
      const badge = it.near ? '<span class="tday-best tday-near">Also worth a look</span>'
                  : i === 0 ? '<span class="tday-best">Best pick</span>' : "";
      return `<div class="tday${it.near ? " near" : ""}">${badge}
        <span class="tday-tag">${_escHtmlCreate(it.topic || "Today")}</span>
        <h3>${_escHtmlCreate(it.opening)}</h3>
        <div class="tday-why">${_escHtmlCreate(it.angle)}</div>
        <div class="tday-src">${src}</div>
        <div class="tday-use"><button type="button" onclick="useTodayIdea(${i})">Use this →</button><span>Writes the post · uses 1 generation</span></div>
      </div>`;
    }).join("");
  } catch (_) { sec.hidden = true; }
}
function useTodayIdea(i) {
  const it = _todayIdeas[i];
  if (!it) return;
  _switchInputTab("text");
  document.getElementById("content-input").value = it.brief || it.opening;
  document.querySelectorAll(".tday").forEach((el, j) => el.classList.toggle("chosen", j === i));
  generate();
}

// The format tiles: examples until a post is written, then each one is made on click
let _fmtPostExample = null;
// Advice is tied to the current editor text and profile. A suggestion never starts a generation.
// Format results belong to the profile selected when the file picker opened.
(() => {
  const panel = document.getElementById("format-study");
  if (!panel) return;
  const file = document.getElementById("study-file");
  const upload = document.getElementById("study-import");
  const remove = document.getElementById("study-clear");
  const message = document.getElementById("study-message");
  const profile = () => _profiles.find(p => p.id === getActiveProfileId());
  let selected, busy = false;
  function paint() {
    const p = profile(), r = p?.format_results;
    upload.disabled = busy || !p;
    remove.disabled = busy;
    remove.hidden = !r;
    const status = document.getElementById("study-status");
    if (!p || !r) {
      status.textContent = !p ? "Select a saved profile first."
        : p.name + " · No results yet. Complete six pairs to start comparing formats.";
      return;
    }
    if (r.version !== 2) {
      status.textContent = p.name + " · Reimport your tracker to check for outliers. Suggestions use the draft alone until then.";
      return;
    }
    const finding = r.concentrated
      ? "One post accounts for over half of all saves and sends. Suggestions use the draft alone until more results come in."
      : r.choice ? (r.choice === "list" ? "Single images lead on typical performance." : "Documents lead on typical performance.")
      : "No clear lead yet. Suggestions use the draft alone.";
    const ties = r.pairs - r.image_wins - r.document_wins;
    status.textContent = p.name + " · Imported " + r.imported + " UTC · " + r.pairs
      + " matched pairs · " + r.excluded + " unmatched or low-reach posts excluded. "
      + "Across " + r.events + " saves and sends, images won " + r.image_wins
      + " pairs and documents won " + r.document_wins + " (" + ties + " tied). "
      + "Median saves and sends per 1,000 impressions at seven days were " + r.image
      + " for images and " + r.document + " for documents. " + finding;
  }
  panel.addEventListener("toggle", paint);
  document.addEventListener("visual-context-change", () => {
    selected = null;
    message.textContent = "";
    queueMicrotask(paint);
  });
  upload.onclick = () => { selected = profile(); file.value = ""; file.click(); };
  file.onchange = () => {
    if (selected && selected === profile() && file.files.length) update(selected, file.files[0]);
  };
  remove.onclick = () => { if (profile()) update(profile(), null); };
  async function update(p, csv) {
    if (busy) return;
    if (csv && csv.size > 150000) { message.textContent = "Use a tracker under 150 KB."; return; }
    if ((!csv || p.format_results) && !confirm((csv ? "Replace" : "Clear") + " results for " + p.name + "?")) return;
    busy = true;
    paint();
    message.textContent = "Updating…";
    try {
      const tracker = csv && await csv.text();
      await _refreshToken();
      if (profile() !== p) return;
      const res = await fetch("/visual/results" + (csv ? "" : "?profile_id=" + encodeURIComponent(p.id)), {
        method: csv ? "POST" : "DELETE", headers: authHeaders(),
        body: csv ? JSON.stringify({profile_id:p.id, tracker}) : undefined
      });
      const data = await res.json();
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check your tracker and try again.");
      p.format_results = csv ? data : null;
      if (profile() === p) {
        document.dispatchEvent(new Event("visual-context-change"));
        message.textContent = csv ? "Saved. Select Suggest a visual to use these results." : "Results cleared.";
      }
    } catch (e) {
      if (profile() === p) message.textContent = e.message || "Could not update results.";
    } finally {
      busy = false;
      paint();
    }
  }
})();

(() => {
  const button = document.getElementById("visual-suggest");
  const result = document.getElementById("visual-result");
  const formats = document.getElementById("formats");
  if (!button || !result || !formats) return;
  let current = null;
  function clear() {
    current = null;
    button.disabled = false;
    result.replaceChildren();
    formats.querySelector(".visual-pick")?.classList.remove("visual-pick");
  }
  function valid(snapshot) {
    if (current !== snapshot) return false;
    if (snapshot.profile_id !== getActiveProfileId() || snapshot.post_text !== _postText().trim()
        || formats.dataset.mode !== "make") {
      clear();
      return false;
    }
    return true;
  }
  function append(tag, text) {
    const el = document.createElement(tag);
    el.textContent = text;
    result.append(el);
    return el;
  }
  document.addEventListener("visual-context-change", clear);
  document.getElementById("linkedin-content")?.addEventListener("input", clear);
  const editor = document.getElementById("linkedin-content");
  if (editor) new MutationObserver(() => { if (current) valid(current); })
    .observe(editor, {childList:true, characterData:true, subtree:true});
  button.addEventListener("click", async () => {
    clear();
    const snapshot = {profile_id:getActiveProfileId(), post_text:_postText().trim()};
    if (!snapshot.post_text) { result.textContent = "Write your post first."; return; }
    current = snapshot;
    button.disabled = true;
    result.textContent = "Checking the post and available formats…";
    try {
      await _refreshToken();
      if (!valid(snapshot)) return;
      const res = await fetch("/visual/suggest", {
        method:"POST", headers:authHeaders(), body:JSON.stringify(snapshot)
      });
      const pick = await res.json();
      if (!valid(snapshot)) return;
      if (!res.ok) {
        result.textContent = typeof pick.detail === "string" ? pick.detail : "Check your post and try again.";
        return;
      }
      result.replaceChildren();
      append("strong", pick.label);
      append("div", pick.reason);
      for (const line of pick.evidence) append("blockquote", line);
      append("div", pick.mode === "profile" ? "Your seven-day results helped choose between two formats that fit this draft." : pick.mode === "model" ? "AI suggestion based on your draft" : "Based on the structure of your draft").className = "va-note";
      const tile = [...formats.querySelectorAll(".fmt")].find(el => el.dataset.fmt === pick.tile);
      if (!tile || pick.tile === "post") return;
      const show = append("button", pick.tile === "data_chart" ? "Open visual editor" : "Show this format");
      show.type = "button";
      show.className = "action-btn";
      show.onclick = () => {
        if (!valid(snapshot)) return;
        if (tile.hidden) {
          const target = Object.keys(formatGroups).find(key => formatGroups[key].includes(pick.tile));
          filterFormats(target || "all");
        }
        if (pick.tile === "data_chart") {
          if (sceneRoles[pick.variant] && !document.getElementById("chart-data").value.trim()
              && !document.getElementById("chart-shot").files?.length) {
            const radio = document.querySelector('input[name="chart-layout"][value="' + pick.variant + '"]');
            if (radio) { radio.click(); radio.closest("details")?.setAttribute("open", ""); }
          }
          openDataChart();
          return;
        }

        const variant = tile.querySelector(".fmt-variant");
        if (variant && [...variant.options].some(option => option.value === pick.variant)
            && variant.value !== pick.variant) {
          variant.value = pick.variant;
          variant.dispatchEvent(new Event("change"));
        }
        tile.classList.add("visual-pick");
        tile.scrollIntoView({block:"center", behavior:"smooth"});
        tile.querySelector(".fmt-make")?.focus({preventScroll:true});
      };
    } catch {
      if (valid(snapshot)) result.textContent = "Couldn’t check this draft. Try again or pick a format below.";
    } finally {
      if (current === snapshot) button.disabled = false;
    }
  });
})();

function _syncFormats() {
  const f = document.getElementById("formats");
  if (!f) return;
  const out = document.getElementById("output-section");
  const hasPost = !!(out && out.classList.contains("visible")) && !!_postText().trim();
  if (!hasPost) document.dispatchEvent(new Event("visual-context-change"));
  f.dataset.mode = hasPost ? "make" : "examples";
  document.getElementById("formats-k").textContent = hasPost ? "Make it" : "What Voyce makes from your idea";
  document.getElementById("formats-sub").textContent = hasPost
    ? "your post is written · click any format to make it from the post"
    : "Format examples · Write a post above to create your own.";
  const thumb = f.querySelector('[data-fmt="post"] .fmt-thumb'), cost = f.querySelector('[data-fmt="post"] .fmt-cost');
  if (_fmtPostExample === null && thumb) _fmtPostExample = thumb.innerHTML;
  if (thumb) {
    if (hasPost) {
      const t = _postText().trim(), first = t.split("\n")[0];
      thumb.innerHTML = `<b>${_escHtmlCreate(first)}</b><br>${_escHtmlCreate(t.slice(first.length).trim().slice(0, 220))}…`;
    } else thumb.innerHTML = _fmtPostExample;
  }
  if (cost) cost.textContent = hasPost ? "Used 1 generation" : "Uses 1 generation";
  if (!hasPost) f.querySelectorAll(".fmt.made").forEach(el => el.classList.remove("made"));
}
// An example tile clicked before a post exists used to do nothing at all (5 Nov audit): say what comes first
(() => {
  const f = document.getElementById("formats");
  if (!f) return;
  f.addEventListener("click", e => {
    if (f.dataset.mode !== "examples" || !e.target.closest(".fmt") || e.target.closest(".fmt-variant")) return;
    toast("Write your post first: type an idea above and press Write my post. Then each of these is one click.", "warn");
    const ta = document.getElementById("content-input");
    if (ta) { ta.focus({ preventScroll: true }); ta.scrollIntoView({ behavior: "smooth", block: "center" }); }
  });
})();

// ── Who Voyce is writing as, and what it knows about them (12 Nov 2026 first-run audit) ──────────────
// 3 of 5 real sign-ups took Skip and wrote with no profile, under a line promising "your voice, your topics
// and this week's news". With no profile the page now says so; with one, a card shows the four things that
// made the hand-made sample packs good (their posts, career PDF, beliefs, rules) and what is still missing.
function _isOwnProfile(p) {
  const u = getUser() || {}, norm = s => String(s || "").toLowerCase().replace(/\s+/g, " ").trim();
  if (!p) return false;
  if (norm(p.name) && norm(p.name) === norm(u.name)) return true;
  return (_profiles || []).length === 1 && p.profile_type === "personal" && !u.sales_access;
}
function paintCaptionLearning() {
  const panel = document.getElementById("caption-learning");
  if (!panel) return;
  const p = _profiles.find(x => x.id === getActiveProfileId());
  panel.hidden = !p;
  if (!p) return;
  const count = p.caption_count || 0;
  document.getElementById("caption-state").textContent = p.name + (p.caption_learning
    ? " · On · " + count + " of 8 published edits recorded. " + (count < 3 ? "Guidance starts after three." : "Guidance is active.")
    : " · Off");
  const button = document.getElementById("caption-toggle");
  button.textContent = p.caption_learning ? "Turn off and clear" : "Use my edits";
  button.disabled = false;
  button.onclick = async () => {
    if (p.id !== getActiveProfileId()) return;
    const enabled = !p.caption_learning;
    if (!enabled && !confirm("Turn off learning and clear the saved writing patterns for " + p.name + "?")) return;
    button.disabled = true;
    try {
      await _refreshToken();
      if (p.id !== getActiveProfileId()) return;
      const res = await fetch("/voice/learning", {method:"PUT", headers:authHeaders(),
        body:JSON.stringify({profile_id:p.id, enabled})});
      if (!res.ok) throw new Error();
      const data = await res.json();
      p.caption_learning = data.enabled;
      p.caption_count = data.count;
      if (p.id === getActiveProfileId()) paintCaptionLearning();
    } catch {
      if (p.id === getActiveProfileId()) {
        button.disabled = false;
        document.getElementById("caption-state").textContent = "Could not update the preference. Reload to check its status.";
      }
    }
  };
}

function _syncProfileState() {
  paintCaptionLearning();
  const none = _profilesKnown && !(_profiles || []).length;
  const card = document.getElementById("setup-card");
  if (card) card.hidden = !none || !!window.PARTNER;   // a partner's seats are set up by the partner
  const pill = document.getElementById("li-pill");      // LinkedIn waits until there's someone to post as
  if (pill) pill.style.display = none ? "none" : "";
  const how = document.getElementById("box-how"), p = _activeProfile();
  if (how) {
    if (none || !p) _boxHowBase = "in a plain, general voice until Voyce knows you";
    else {
      const own = _isOwnProfile(p), first = String(p.name || "").trim().split(/\s+/)[0] || "their";
      const voice = (p.linkedin_top_posts || []).length > 0;
      _boxHowBase = voice
        ? (own ? "in your voice, from what you type here" : `in ${first}'s voice, from what you type here`)
        : window.PARTNER ? "from what you type here"   // the partner sets up their clients' voice
        : (own ? "from what you type here, in a clear voice until you add your posts"
               : `from what you type here, in a clear voice until you add ${first}'s posts`);
    }
    _syncBoxHow();   // a link in the box says so instead (_syncBoxHow)
  }
  updateProgress();
  _renderTeach();
  _syncOwnDesign();
}

// A profile with its own picture template (sketch_banner.py; MB Sam's, 2 Dec 2026): the Idea picture tile becomes
// "Your design", first after the post, with an example in their design, so they know it was made for them. Every
// other profile keeps "Idea picture" where it was.
const _OWN_DESIGNS = { sketch_banner: { img: "/static/write-examples/your-design-sketch-banner.jpg",
  note: "Your own picture design, made for you: a wide cream picture, your two-line headline and one sketched idea." } };
let _ownDesignHome = null;
function _syncOwnDesign() {
  const tile = document.querySelector('.fmt[data-fmt="concept"]');
  if (!tile) return;
  const own = _OWN_DESIGNS[((_activeProfile() || {}).picture_template) || ""];
  const name = tile.querySelector(".fmt-hd b"), img = tile.querySelector(".fmt-thumb img");
  const radio = document.querySelector('input[name="img-style"][value="concept"]');
  const rlabel = radio && radio.parentElement, rtext = rlabel && rlabel.querySelector("span");
  if (!tile.dataset.home) {   // what the tile looks like for everyone else, and where it sits
    tile.dataset.home = "1";
    _ownDesignHome = { next: tile.nextElementSibling, name: name.textContent, img: img.getAttribute("src"),
                       rtext: rtext ? rtext.textContent : "", rtitle: rlabel ? rlabel.title : "" };
  }
  let badge = tile.querySelector(".fmt-own");
  if (own) {
    name.textContent = "Your design";
    if (!badge) {
      badge = _el("span", "fmt-own", "Made for you");
      tile.querySelector(".fmt-hd").insertBefore(badge, tile.querySelector(".fmt-ai"));
    }
    img.src = own.img;
    img.classList.add("fmt-own-img");
    tile.title = own.note;
    tile.classList.add("fmt-own-tile");
    const post = document.querySelector('.fmt[data-fmt="post"]');
    if (post && post.nextElementSibling !== tile) post.after(tile);
    if (rtext) rtext.textContent = "Your design";
    if (rlabel) rlabel.title = own.note;
    _FORMAT_NAMES.concept = "Your design";
  } else if (tile.classList.contains("fmt-own-tile")) {
    name.textContent = _ownDesignHome.name;
    if (badge) badge.remove();
    img.src = _ownDesignHome.img;
    img.classList.remove("fmt-own-img");
    tile.title = "";
    tile.classList.remove("fmt-own-tile");
    if (_ownDesignHome.next && _ownDesignHome.next.parentElement) _ownDesignHome.next.before(tile);
    if (rtext) rtext.textContent = _ownDesignHome.rtext;
    if (rlabel) rlabel.title = _ownDesignHome.rtitle;
    _FORMAT_NAMES.concept = "Idea picture";
  }
  filterFormats(document.getElementById("format-gallery")?.dataset.group);
}

const _TEACH_Q = "What advice do you find yourself repeating to clients?";
function _teachHidden(pid) { try { return localStorage.getItem("cm_teach_hidden:" + pid) === "1"; } catch (_) { return false; } }
function hideTeach() {
  const p = _activeProfile();
  if (p) { try { localStorage.setItem("cm_teach_hidden:" + p.id, "1"); } catch (_) {} }
  const c = document.getElementById("teach-card");
  if (c) c.hidden = true;
  if (window.vTrack) vTrack("teach_card_hidden");
}
function _lengthRange(k) {
  const m = String(k || "").match(/(\d{2,4})\s*(?:-|–|—|to)\s*(\d{2,4})\s*words/i);
  return m ? `${m[1]}–${m[2]} words` : "";
}
function _clipText(s, n) { s = String(s || ""); return s.length > n ? s.slice(0, n).replace(/\s+\S*$/, "") + "…" : s; }
function _renderTeach() {
  const card = document.getElementById("teach-card"), rows = document.getElementById("teach-rows");
  if (!card || !rows) return;
  const p = _activeProfile();
  // A partner's clients are set up by the partner (CUSP promises it sets up the voice): not shown there for now
  if (!p || p.profile_type !== "personal" || _teachHidden(p.id) || window.PARTNER) { card.hidden = true; return; }
  const own = _isOwnProfile(p), first = String(p.name || "").trim().split(/\s+/)[0] || "them";
  const your = own ? "your" : "their", you = own ? "you" : first;
  const posts = (p.linkedin_top_posts || []).length, style = String((p.linkedin_analysis || {}).writing_style || "").trim();
  const notes = (p.author_notes || []).length, facts = !!String(p.profile_facts || "").trim();
  const rules = String(p.knowledge || ""), len = _lengthRange(rules);
  const own_rules = rules.split("\n").filter(l => l.trim() && !/^length:/i.test(l.trim())).length;   // beyond the length Voyce added
  const pid = encodeURIComponent(p.id);
  const items = [
    { key: "voice", done: posts > 0, title: own ? "Your voice" : `${first}'s voice`,
      d: posts > 0 ? `Learned from ${posts} post${posts > 1 ? "s" : ""}${style ? ": " + _clipText(style, 110) : "."}`
                   : `Add 2–3 of ${your} LinkedIn posts so new ones sound like ${you}, at ${your} usual length.`,
      btn: posts > 0 ? "Add more" : "Add posts", href: `/setup?teach=voice&p=${pid}#profiles` },
    { key: "career", done: facts, title: own ? "Your career" : `${first}'s career`,
      d: facts ? `Career facts are in, from ${your} LinkedIn PDF. Posts use ${your} real roles and years.`
               : `Upload ${your} LinkedIn profile as a PDF so posts use ${your} real roles and years, not guesses. On LinkedIn: ${your} profile → More → Save to PDF.`,
      btn: facts ? "Replace PDF" : "Upload PDF", act: () => document.getElementById("teach-pdf").click() },
    { key: "belief", done: notes > 0, title: own ? "What you believe" : `What ${first} believes`,
      d: notes > 0 ? `${notes} note${notes > 1 ? "s" : ""} saved. Voyce builds posts around them.`
                   : (own ? `"${_TEACH_Q}" A sentence or two. Voyce builds a post around it.`
                          : `What advice does ${first} keep repeating to clients? A sentence or two. Voyce builds a post around it.`),
      btn: notes > 0 ? "Add another" : "Answer", act: teachToggleBelief },
    { key: "rules", done: own_rules > 0, title: own ? "Your rules" : `${first}'s rules`,
      d: own_rules > 0 ? `${len ? "Length " + len + ". " : ""}${own_rules} rule${own_rules > 1 ? "s" : ""} Voyce follows in every post.`
                       : `${len ? "Length " + len + ", from " + your + " posts. " : ""}Add anything Voyce must never say or claim, like client names or prices.`,
      btn: own_rules > 0 ? "Edit rules" : "Add rules", href: `/setup?teach=rules&p=${pid}#profiles` },
  ];
  const done = items.filter(i => i.done).length;
  if (done === items.length) { card.hidden = true; return; }   // nothing left to teach: the card goes
  document.getElementById("teach-h").textContent = own ? "Teach Voyce about you" : `Teach Voyce about ${first}`;
  document.getElementById("teach-n").textContent = `${done} of ${items.length} done`;
  document.getElementById("teach-sub").textContent = own ? "Each one makes your posts sound more like you and less like AI."
    : `Each one makes ${first}'s posts sound more like ${first} and less like AI.`;
  const next = items.find(i => !i.done);   // one primary button: the next thing to do
  rows.replaceChildren(...items.map(i => {
    const row = _el("div", "teach-row" + (i.done ? " done" : ""));
    row.dataset.key = i.key;
    const dot = _el("span", "teach-dot", i.done ? "✓" : "");
    dot.setAttribute("aria-hidden", "true");
    const body = _el("div", "");
    body.append(_el("b", "", i.title), _el("span", "teach-d", i.d));
    let btn;
    if (i.href) {
      btn = _el("a", "teach-btn", i.btn); btn.href = i.href;
      btn.onclick = () => { if (window.vTrack) vTrack("teach_action", { part: i.key }); };
    } else {
      btn = _el("button", "teach-btn", i.btn); btn.type = "button"; btn.id = `teach-${i.key}-btn`; btn.onclick = i.act;
    }
    if (i === next) btn.classList.add("primary");
    row.append(dot, body, btn);
    return row;
  }));
  card.hidden = false;
}
function teachToggleBelief() {
  const row = document.querySelector('#teach-rows .teach-row[data-key="belief"]');
  if (!row) return;
  const open = row.querySelector(".teach-answer");
  if (open) { open.remove(); return; }
  const box = _el("div", "teach-answer");
  const ta = document.createElement("textarea");
  ta.id = "teach-belief-text"; ta.maxLength = 1200; ta.placeholder = "Say it the way you would to a client.";
  ta.setAttribute("aria-label", _TEACH_Q);
  const acts = _el("div", "");
  const save = _el("button", "teach-btn primary", "Save"); save.type = "button"; save.id = "teach-belief-save"; save.onclick = teachSaveBelief;
  const cancel = _el("button", "teach-btn", "Cancel"); cancel.type = "button"; cancel.onclick = () => box.remove();
  acts.append(save, cancel); box.append(ta, acts); row.append(box);
  ta.focus();
}
async function teachSaveBelief() {
  const p = _activeProfile(), ta = document.getElementById("teach-belief-text"), btn = document.getElementById("teach-belief-save");
  const text = ((ta && ta.value) || "").trim();
  if (!p || !text) { toast("Write a sentence or two first.", "warn"); if (ta) ta.focus(); return; }
  btn.disabled = true; btn.textContent = "Saving…";
  try {
    const r = await fetch(`/companies/${encodeURIComponent(p.id)}/notes`, {
      method: "POST", headers: authHeaders(),
      body: JSON.stringify({ text, kind: "process", source: "added", question: _TEACH_Q }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || "Couldn't save that. Try again.");
    p.author_notes = [...(p.author_notes || []), d];
    if (window.vTrack) vTrack("teach_action", { part: "belief" });
    toast("Saved. Voyce builds an upcoming post around it.", "success");
    _renderTeach();
  } catch (e) {
    toast(e.message, "error");
    btn.disabled = false; btn.textContent = "Save";
  }
}
async function teachUploadPdf(input) {
  const p = _activeProfile(), f = input.files && input.files[0];
  if (!p || !f) return;
  const btn = document.getElementById("teach-career-btn"), label = btn ? btn.textContent : "";
  if (!/\.pdf$/i.test(f.name)) { toast("Choose the PDF saved from the LinkedIn profile (More → Save to PDF).", "warn"); input.value = ""; return; }
  if (btn) { btn.disabled = true; btn.textContent = "Reading…"; }
  const form = new FormData();
  form.append("file", f);
  try {
    await _refreshToken();
    const r = await fetch(`/companies/${encodeURIComponent(p.id)}/upload-linkedin`, { method: "POST", body: form, headers: { "x-token": getToken() } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || "Couldn't read that PDF. Save it from LinkedIn again and retry.");
    if (d.facts) p.profile_facts = "read";
    if (window.vTrack) vTrack("teach_action", { part: "career" });
    toast("Career facts read. Posts now use the real roles and years.", "success");
    _renderTeach();
  } catch (e) {
    toast(e.message, "error");
    if (btn) { btn.disabled = false; btn.textContent = label; }
  } finally { input.value = ""; }
}

function pairInputs(style) {
  const dialog = document.getElementById("pair-input"), form = dialog.querySelector("form");
  const photos = style === "pair_photo";
  const profile = getActiveProfileId();
  const draft = String(_activeDraftId);
  if (dialog.dataset.profile !== String(profile) || dialog.dataset.draft !== draft ||
      dialog.dataset.photos !== String(photos)) form.reset();
  dialog.dataset.draft = draft;
  dialog.dataset.profile = String(profile);
  dialog.dataset.photos = String(photos);
  dialog.querySelector("h3").textContent = photos ? "Compare two photos" : "Compare two periods";
  form.elements.headline.placeholder = photos ? "What changed?" : "Median days per stage";
  form.elements.first.placeholder = photos ? "Before" : "April";
  form.elements.second.placeholder = photos ? "After" : "May";
  if (photos) {   // the usual words are filled in; they can still be changed
    form.elements.first.value = form.elements.first.value || "Before";
    form.elements.second.value = form.elements.second.value || "After";
  }
  form.querySelector(".pair-images").disabled = form.querySelector(".pair-images").hidden = !photos;
  form.querySelector(".pair-figures").disabled = form.querySelector(".pair-figures").hidden = photos;
  const error = form.querySelector("[role=alert]"), submit = form.querySelector("[type=submit]");
  error.textContent = "";
  // Made smaller here: a phone photo is 12 to 24 megapixels, and the card shows it at most 936 pixels wide.
  async function read(file) {
    if (!file.size || file.size > 25000000) throw Error("Choose photos up to 25 MB each.");
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      await new Promise((ok, no) => { img.onload = ok; img.onerror = () => no(Error("Could not read the photo. Try a JPG or PNG.")); img.src = url; });
      const k = Math.min(1, 1900 / Math.max(img.naturalWidth, img.naturalHeight));
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
      const g = c.getContext("2d");
      g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height);
      g.drawImage(img, 0, 0, c.width, c.height);
      return c.toDataURL("image/jpeg", 0.9);
    } finally { URL.revokeObjectURL(url); }
  }
  return new Promise(resolve => {
    let result = null;
    dialog.onclose = () => {
      if (photos) form.reset();
      dialog.onclose = form.onsubmit = null;
      resolve(result);
    };
    form.onsubmit = async function handleSubmit(event) {
      event.preventDefault();
      submit.disabled = true;
      try {
        const input = new FormData(form);
        const fields = {title: input.get("headline"), left: input.get("first"), right: input.get("second"), source: input.get("credit")};
        if (photos) fields.images = await Promise.all(["before","after"].map(key => read(input.get(key))));
        else fields.data = input.get("figures");
        if (!dialog.open || form.onsubmit !== handleSubmit) return;
        if (profile === getActiveProfileId()) result = fields;
        dialog.close();
      } catch (err) { error.textContent = err.message; }
      finally { submit.disabled = false; }
    };
    dialog.showModal();
  });
}

function showCardSample(select) {
  const tile = select.closest(".fmt");
  const name = select.value === "sheet_auto" ? "sheet_check" : select.value === "hook_smart" ? "hook" : select.value === "myth_news" ? "myth" : select.value;
  const thumb = tile.querySelector(".fmt-thumb img");
  thumb.src = "/static/write-examples/" + name + ".jpg?v=4";
  thumb.alt = select.selectedOptions[0].textContent + " sample";
  const cost = tile.querySelector(".fmt-cost");
  cost.textContent = select.value === "myth_art" ? "1 generation + up to 1 AI picture" : "Uses 1 generation";
  const guidance = {
    sheet_check: "Four checks and a closing action.",
    sheet_diagnose: "Two symptoms and what to inspect.",
    sheet_annotate: "Include a short passage with three parts.",
    sheet_timer: "Four steps with minutes for each.",
    sheet_lookup: "Four signals and what to check.",
    sheet_fill: "Include a completed example.",
    sheet_anatomy: "Four lines from a worked example.",
    sheet_radial: "One idea with four related questions.",
    sheet_roadmap: "Four ordered steps.",
    sheet_rewrite: "Two before-and-after wording pairs.",
    sheet_pocket: "Three situations and responses.",
    sheet_score: "Four yes/no questions.",
    sheet_flow: "Two yes/no decisions and their outcomes.",
    pair_edit: "Include both lines in your post.",
    pair_matrix: "Compare two options on three criteria.",
    pair_bridge: "Show a handoff with and without a next step.",
    pair_photo: "Choose two photos.",
    pair_data: "Enter three pairs of values.",
    pair_slope: "Enter three pairs of values."
  };
  if (guidance[select.value]) cost.textContent += " · " + guidance[select.value];
  cost.classList.toggle("ai", select.value === "myth_art");
  tile.classList.remove("made");
}

async function makeFormat(kind, el) {
  const f = document.getElementById("formats");
  if (!f || f.dataset.mode !== "make") {
    toast("Write the post first: then each format is one click.", "warn");
    return;
  }
  const btn = el && el.tagName === "BUTTON" ? el : null, tile = el && el.closest ? el.closest(".fmt") : null;
  if (btn) { btn.disabled = true; btn.dataset.label = btn.textContent; btn.textContent = "Making…"; }
  try {
    if (kind === "carousel") {
      await generateCarousel(true);   // from the post on screen, like every other tile
      const cs = document.getElementById("carousel-section");
      if (tile && cs && cs.classList.contains("visible")) tile.classList.add("made");
    } else {
      const radio = document.querySelector(`input[name="img-style"][value="${kind}"]`);
      if (radio) { radio.checked = true; _syncDesignRow(); }
      let extra = null;
      if (kind.startsWith("pair_") || kind.startsWith("sheet_")) {
        extra = {style: kind};
        if (["pair_photo","pair_data","pair_slope"].includes(kind)) {
          const current = _attachmentRequest();
          extra.comparison = await pairInputs(kind);
          if (!extra.comparison || !current()) return;
        }
      }
      const before = _attachB64;
      openPreview();   // the picture is drawn inside the post, so the post is open while it's made
      if (!(await attachGenerateImage(extra))) return;
      if (tile && _attachB64 && _attachB64 !== before) {
        document.querySelectorAll(".fmt.made:not([data-fmt='carousel'])").forEach(x => x.classList.remove("made"));
        tile.classList.add("made");   // one picture per post: the one on the post now
      }
    }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = btn.dataset.label || "Make it"; }
  }
}

// Chart from your numbers (30 Nov 2026): their own figures, pasted or in a screenshot, drawn exactly as given.
const reportExample = "Title: Website performance\nPassed: 15\nTo review: 2\nUnmeasured: 1";
const radarExample = "Metric | With rebuild | Original site\nPhone | 96 | 49\nFreshness | 89 | 40\nTrust | 94 | 67\nConversion | 90 | 52\nAI answers | 97 | 58\nStructured data | 95 | 32\nSearch | 48 | 27\nAccessibility | 54 | 35\nSpeed | 57 | 47";
const chartHints = {
  storyboard: ["Use Before, Action, After or Problem, Action, Result on three lines. Include only an outcome you know.", "Title: A stalled referral\nBefore: The brief named no owner.\nAction: We sent a message asking who would call.\nAfter: The partner confirmed a call date."],
  decision: ["Ask a yes/no question in the title. Give one action each for Yes and No.", "Title: Does the quote include a delivery date?\nYes: Compare the date with the project schedule.\nNo: Ask the supplier for a date before scoring delivery."],
  iceberg: ["Use Visible for what readers see and Hidden for a documented detail beneath it.", "Title: The work behind a workshop\nVisible: A one-hour session with the team\nHidden: Interviewing participants, testing exercises and revising the brief"],
  cycle: ["Start with Cycle | Action. Add four distinct stages in clockwise order, each with one short action.", "Title: A weekly product feedback loop\nCycle | Action\nListen | Collect one friction point\nPrioritise | Pick a change to test\nTry | Release it to a small group\nReview | Ask what still gets in the way"],
  lesson: ["Enter three rows labelled Rule, Example and Check. Keep each explanation short.", "Title: Make the handoff specific\nRule | Name the person responsible and the next action.\nExample | Maya will send the revised quote by Tuesday at noon.\nCheck | Could someone tell who goes next without opening the email thread?"],
  interval: ["Use a header ending in Low | Median | High. Add 2–5 rows in the same unit. Supply the median for each row.", "Title: Delivery time in days\nRoute | Low | Median | High\nNorth | 2 | 4 | 7\nEast | 3 | 5 | 9\nSouth | 1 | 2 | 5\nWest | 4 | 6 | 8"],
  swimlane: ["Use two or three roles. Enter each step in order, one owner and one action per line.","Title: After the demo, who moves next?\nPartner | Share the buyer’s goal\nSeller | Draft the next step\nBuyer | Confirm the owner\nSeller | Send the recap"],
  heatmap: ["Header plus 2–5 rows and 2–5 columns. Use one measure throughout. No blank cells.","Title: Checkout wait in minutes\nTime | Mon | Tue | Wed | Thu | Fri\n10 am | 3 | 5 | 4 | 6 | 7\nNoon | 7 | 8 | 9 | 8 | 10\n3 pm | 4 | 7 | 8 | 11 | 16\n6 pm | 6 | 6 | 8 | 9 | 12"],
  waterfall: ["Starting amount, 2–4 signed changes, then the final total. All running totals must be nonnegative.","Title: How a 40-hour brief became 52 hours\nPlan | 40\nNew scope | +16\nQA savings | -8\nReview | +4\nFinal | 52"],
  sankey: ["Start with a total count. Split it into 2–4 non-overlapping outcomes for the same group.","Title: Where learners stood at week six\nEnrolled | 60\nCompleted | 42\nIn progress | 12\nWithdrew | 6"],
  scatter: ["Name the two measures in the header, then add 3–12 short labels and their X and Y values.","Title: Which store deserves a closer look?\nStore | Orders per day | Returns per 100 orders\nA | 12 | 4\nB | 21 | 2\nC | 31 | 8\nD | 41 | 4\nE | 48 | 10\nF | 53 | 5\nG | 62 | 3\nH | 69 | 6"],
  multiples: ["Compare 2–4 series with 3–8 shared, equally spaced periods. Use the same unit for every series.","Title: First response time in minutes\nChannel | Jan | Feb | Mar | Apr | May | Jun\nEmail | 6 | 7 | 7 | 5 | 4 | 3\nChat | 2 | 3 | 2 | 2 | 3 | 2\nPhone | 3 | 3 | 4 | 5 | 7 | 8\nSocial | 8 | 6 | 5 | 5 | 4 | 4"],
  report: ["Enter counts first, then two scores per metric from 0 to 100. The first count sets the centre percentage. Omit totals.", reportExample + "\n\n" + radarExample],
  radar: ["Compare two series on 4 to 10 metrics. Use whole scores from 0 to 100 on the same scale.", "Title: Website performance\n" + radarExample],
  breakdown: ["Use 2 to 4 separate categories. The first count sets the centre percentage. Omit the total.", reportExample],
  "auto": [
    "Paste numbers or a table, or add a screenshot. Voyce picks the chart that fits. Put a headline on the first line after Title: if you have one.",
    "2023: 1200\n2024: 2050\n2025: 3900"
  ],
  "bars": [
    "Compare 2 to 6 values with longer labels",
    "First meetings: 25\nProposals sent: 5\nWins: 0"
  ],
  "columns": [
    "Compare 2 to 6 values with short labels",
    "East: 32\nNorth: 60\nWest: 42"
  ],
  "dots": [
    "Compare 2 to 6 values on the same scale",
    "Support: 81%\nSales: 68%\nEngineering: 90%"
  ],
  "tiles": [
    "Show 2 to 6 related metrics in the same unit",
    "Invited: 40\nJoined: 32\nFinished: 24"
  ],
  "slope": [
    "Two comparable values in the order they happened",
    "Before: 38%\nAfter: 57%"
  ],
  "line": [
    "A trend over 3 to 8 equally spaced periods",
    "Jan: 18\nFeb: 23\nMar: 14\nApr: 32"
  ],
  "area": [
    "Volume over 3 to 8 equally spaced periods",
    "Jan: 20\nFeb: 18\nMar: 27\nApr: 36"
  ],
  "funnel": [
    "3 to 6 stages of the same group, in order",
    "Applied: 140\nInterviewed: 45\nHired: 12"
  ],
  "target": [
    "Label your numbers Actual and Target",
    "Actual: 85\nTarget: 100"
  ],
  "ring": [
    "One share of a whole, including fractional values",
    "1 in 3 participants completed the course"
  ],
  "grid": [
    "One whole percentage of a group",
    "64% of participants completed the course"
  ],
  "stat": [
    "One figure with its meaning",
    "38 teams completed the workshop"
  ]
};
// Only copy complete, explicitly labelled lines. Never infer the missing branch or outcome.
const sceneRoles = {
  storyboard: [["before", "problem", "challenge"], ["action", "change"], ["after", "result", "outcome"]],
  decision: [["yes"], ["no"]],
  iceberg: [["visible"], ["hidden"]]
};
function sceneFromPost(kind, post) {
  const roles = sceneRoles[kind];
  if (!roles) return "";
  const lines = post.split(/\n/).map(s => s.trim()).filter(Boolean);
  if (!lines.length) return "";
  const title = lines[0].replace(/^title:\s*/i, "");
  const picked = lines.filter(line => roles.some(group => group.includes(line.split(":")[0].trim().toLowerCase())) && line.includes(":"));
  if (!title || title.length > 70 || picked.includes(lines[0]) || picked.length !== roles.length ||
      (kind === "decision" && !title.endsWith("?"))) return "";
  if (!picked.every((line, i) => roles[i].includes(line.split(":")[0].trim().toLowerCase()) &&
      line.slice(line.indexOf(":") + 1).trim())) return "";
  if (picked.every(line => /^\s*[$€£₹]?[-+]?\d[\d.,]*%?\s*$/.test(line.slice(line.indexOf(":") + 1)))) return "";
  const sample = ["Title: " + title, ...picked].join("\n");
  return sample.length <= 5000 ? sample : "";
}
function syncSceneCopy() {
  const button = document.getElementById("scene-copy");
  if (!button) return;
  const kind = document.querySelector('input[name="chart-layout"]:checked')?.value;
  button.hidden = !sceneRoles[kind] || !!document.getElementById("chart-data").value.trim()
    || !sceneFromPost(kind, _postText());
}
document.getElementById("scene-copy")?.addEventListener("click", () => {
  const field = document.getElementById("chart-data");
  const kind = document.querySelector('input[name="chart-layout"]:checked')?.value;
  const value = sceneFromPost(kind, _postText());
  if (!value || field.value.trim()) return syncSceneCopy();
  field.value = value;
  field.dispatchEvent(new Event("input"));
  field.focus();
});
const sceneDesigns = {
  storyboard: {rows:"Vertical rows", columns:"Three columns", outcome:"Highlighted outcome", scene:"Connected scene"},
  decision: {fork:"Side by side", stacked:"Stacked answers"},
  iceberg: {peak:"Iceberg on the left", waterline:"Iceberg on the right"}
};
const sceneExample = "Title: Two prices at checkout\nBefore: The cart showed the old price.\nAction: We checked the price tag.\nAfter: The receipt matched the shelf price.";
function updateSceneExample() {
  const picker = document.getElementById("scene-design");
  const kind = picker.dataset.kind;
  if (!sceneDesigns[kind]) return;
  const auto = picker.value === "auto";
  const sample = kind === "storyboard" && !auto ? sceneExample : chartHints[kind][1];
  document.getElementById("scene-design-help").textContent = picker.value === "scene"
    ? "Use three different objects from one setting, such as a cart, price tag and receipt."
    : auto ? "Choose automatically based on your wording." : "This layout stays selected for this format.";
  const image = document.querySelector("#chart-sample img");
  image.src = "/static/write-examples/chart-" + kind + (auto ? "" : "-" + picker.value) + ".jpg?v=2";
  image.alt = sample;
  document.getElementById("chart-data").placeholder = sample;
}
document.getElementById("scene-design")?.addEventListener("change", () => {
  updateSceneExample();
  document.getElementById("chart-sample").open = true;
});
function updateChartHint() {
  const selected = document.querySelector('input[name="chart-layout"]:checked');
  const [hint, example] = chartHints[selected?.value] || chartHints.auto;
  document.getElementById("chart-hint").textContent = hint;
  const ta = document.getElementById("chart-data");
  const preview = document.getElementById("chart-sample");
  const hasPreview = !!sceneRoles[selected?.value] || ["cycle", "lesson", "interval"].includes(selected?.value);
  if (preview) {
    preview.hidden = !hasPreview;
    if (hasPreview) {
      const image = preview.querySelector("img");
      image.src = "/static/write-examples/chart-" + selected.value + ".jpg?v=2";
      image.alt = example;
    } else {
      preview.open = false;
    }
  }
  const picker = document.getElementById("scene-design");
  const kind = selected?.value || "auto";
  document.getElementById("scene-design-options").hidden = !sceneDesigns[kind];
  if (picker.dataset.kind !== kind) {
    picker.dataset.kind = kind;
    picker.replaceChildren(new Option("Auto", "auto"));
    for (const [id, label] of Object.entries(sceneDesigns[kind] || {})) picker.add(new Option(label, id));
  }
  const structured = hasPreview || ["report", "breakdown", "radar", "swimlane", "heatmap", "waterfall", "sankey", "scatter", "multiples"].includes(selected?.value);
  ta.placeholder = example;
  updateSceneExample();
  ta.rows = structured ? Math.min(15, example.split("\n").length + 1) : 5;
  document.getElementById("report-tools").hidden = !structured;
  document.getElementById("report-size").hidden = selected?.value !== "report";
  document.getElementById("chart-shot-label").hidden = structured;
  document.getElementById("chart-shot").hidden = structured;
  document.getElementById("report-example").disabled = !!ta.value.trim();
}
document.getElementById("chart-layouts")?.addEventListener("change", updateChartHint);

document.getElementById("chart-data")?.addEventListener("input", () => {
  document.getElementById("report-example").disabled = !!document.getElementById("chart-data").value.trim();
});
document.getElementById("report-example")?.addEventListener("click", () => {
  const ta = document.getElementById("chart-data");
  if (ta.value.trim()) return;
  ta.value = ta.placeholder;
  ta.dispatchEvent(new Event("input"));
  ta.focus();
});

let chartSuggestionVersion = 0;
function resetChartSuggestion() {
  syncSceneCopy();
  chartSuggestionVersion++;
  const data = document.getElementById("chart-data").value.trim();
  const auto = document.querySelector('input[name="chart-layout"]:checked')?.value === "auto";
  if (auto) document.getElementById("chart-data").rows = Math.max(5, Math.min(15, data.split("\n").length + 1));
  const btn = document.getElementById("chart-suggest");
  const labelled = /^title:/i.test(data) && Object.keys(sceneRoles).some(key => sceneFromPost(key, data));
  btn.hidden = !auto || !(data.includes("|") || labelled) || !!document.getElementById("chart-shot").files?.length;
  btn.disabled = false;
  document.getElementById("chart-suggestion").textContent = "";
}
document.getElementById("chart-shot")?.addEventListener("change", resetChartSuggestion);
document.getElementById("chart-data")?.addEventListener("input", resetChartSuggestion);
document.getElementById("chart-layouts")?.addEventListener("change", resetChartSuggestion);
document.getElementById("chart-suggest")?.addEventListener("click", async event => {
  const version = ++chartSuggestionVersion;
  const btn = event.currentTarget;
  const result = document.getElementById("chart-suggestion");
  const chart_data = document.getElementById("chart-data").value;
  btn.disabled = true;
  result.textContent = "Checking your table…";
  try {
    await _refreshToken();
    if (version !== chartSuggestionVersion) return;
    const res = await fetch("/chart/suggest", {
      method: "POST", headers: authHeaders(), body: JSON.stringify({chart_data})
    });
    const answer = await res.json();
    if (version !== chartSuggestionVersion) return;
    if (!res.ok) {
      result.textContent = typeof answer.detail === "string" ? answer.detail : "Check the rows and try again.";
      return;
    }
    result.textContent = answer.reason;
  } catch {
    if (version === chartSuggestionVersion) result.textContent = "Couldn’t check the table. Try again or choose a format.";
  } finally {
    if (version === chartSuggestionVersion) btn.disabled = false;
  }
});

function openDataChart(el) {
  const f = document.getElementById("formats");
  if (!f || f.dataset.mode !== "make") {
    toast("Write the post first: then each format is one click.", "warn");
    return;
  }
  const panel = document.getElementById("data-chart");
  if (!panel) return;
  panel.hidden = false;
  syncSceneCopy();
  panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  const ta = document.getElementById("chart-data");
  if (ta) ta.focus();
}

function closeDataChart() {
  const panel = document.getElementById("data-chart");
  if (panel) panel.hidden = true;
}

function _fileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result || "").split(",").pop());
    r.onerror = () => reject(new Error("That screenshot couldn't be read."));
    r.readAsDataURL(file);
  });
}

async function makeDataChart(btn) {
  const data = (document.getElementById("chart-data") || {}).value || "";
  const shotInput = document.getElementById("chart-shot");
  const shot = shotInput && !shotInput.hidden && shotInput.files && shotInput.files[0];
  const source = (document.getElementById("chart-source") || {}).value || "";
  if (!data.trim() && !shot) { toast(shotInput?.hidden ? "Enter your data or insert an example first." : "Paste your numbers or add a screenshot first.", "warn"); return; }
  if (shot && shot.size > 10 * 1024 * 1024) { toast("That screenshot is over 10 MB: try a smaller one.", "warn"); return; }
  if (btn) { btn.disabled = true; btn.dataset.label = btn.textContent; btn.textContent = "Making…"; }
  try {
    const before = _attachB64;
    const current = _attachmentRequest();
    const extra = { style: "data_chart", chart_data: data, chart_source: source,
                    scene_design: document.getElementById("scene-design")?.value || "auto",
                    chart_layout: document.querySelector('input[name="chart-layout"]:checked')?.value || "auto",
                    chart_wide: !!document.querySelector('input[name="chart-layout"][value="report"]:checked') && document.getElementById("chart-size")?.value === "wide",
                    chart_image_b64: shot ? await _fileAsBase64(shot) : "" };
    if (!current()) return;
    openPreview();   // the chart is drawn inside the post, like every other picture
    if (!(await attachGenerateImage(extra))) return;
    if (_attachB64 && _attachB64 !== before) {
      document.querySelectorAll(".fmt.made:not([data-fmt='carousel'])").forEach(x => x.classList.remove("made"));
      const tile = document.querySelector(".fmt[data-fmt='data_chart']");
      if (tile) tile.classList.add("made");
      closeDataChart();
    }
  } catch (err) {
    toast(err.message || "The chart couldn't be made.", "error");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = btn.dataset.label || "Make the chart"; }
  }
}
// One set of tiles retains each selection when switching categories.
const formatGroups = {
  start: ["post","your_photo","carousel","explainer","diagram","list"],
  guide: ["carousel","diagram","list","sheet","data_chart"],
  compare: ["pair","myth","diagram","data_chart"],
  words: ["post","hook","quote","page","note","notebook"],
  art: ["your_photo","explainer","concept","notebook"]
};
function filterFormats(group, remember = false) {
  const grid = document.getElementById("format-gallery");
  if (!grid) return;
  if (group !== "all" && !Object.hasOwn(formatGroups, group)) group = "start";
  const tiles = grid.querySelectorAll(".fmt");
  grid.dataset.group = group;
  for (const tile of tiles) {
    tile.hidden = group !== "all" && !formatGroups[group].includes(tile.dataset.fmt)
      && !(group === "start" && tile.classList.contains("fmt-own-tile"));
  }
  document.querySelectorAll(".format-filters button").forEach(btn => {
    btn.setAttribute("aria-pressed", String(btn.dataset.group === group));
    if (btn.dataset.group === "all") btn.textContent = "All formats (" + tiles.length + ")";
  });
  if (remember) {
    try { localStorage.setItem("cm_format_group", group); } catch (_) {}
  }
}
document.addEventListener("DOMContentLoaded", () => {
  let group;
  try {
    group = localStorage.getItem("cm_format_group") || (localStorage.getItem("cm_more_styles") === "1" ? "all" : "start");
  } catch (_) {}
  document.querySelectorAll(".format-filters button").forEach(btn => {
    btn.addEventListener("click", () => filterFormats(btn.dataset.group, true));
  });
  filterFormats(group);
});
(() => {   // the tiles and the ready bar follow the post: shown, cleared, edited, or opened from a draft
  // The slide-out and its scrim move to the page's top level, so the scrim covers the menu too
  // instead of stacking inside the page's column.
  ["work-preview", "recent-panel", "wp-scrim"].forEach(id => { const el = document.getElementById(id); if (el) document.body.appendChild(el); });
  const out = document.getElementById("output-section");
  if (out && window.MutationObserver) new MutationObserver(_syncFormats).observe(out, { attributes: true, attributeFilter: ["class"] });
  if (!window.MutationObserver) return;
  const watch = new MutationObserver(_syncReadyBar);
  ["output-section", "carousel-section"].forEach(id => {
    const el = document.getElementById(id);
    if (el) watch.observe(el, { attributes: true, attributeFilter: ["class"] });
  });
  const text = document.getElementById("linkedin-content");
  if (text) watch.observe(text, { childList: true, characterData: true, subtree: true });
})();

// The post and the carousel open in a slide-out; the bar under the box brings them back
let _previewReturn = null;
function _hasPost() {
  const out = document.getElementById("output-section");
  return !!(out && out.classList.contains("visible")) && !!_postText().trim();
}
function _hasCarousel() {
  const cs = document.getElementById("carousel-section");
  return !!(cs && cs.classList.contains("visible"));
}
// One slide-out at a time: the post (#work-preview) or Recent (#recent-panel), over one scrim
function _openPanel(id) {
  const panel = document.getElementById(id);
  if (!panel || panel.classList.contains("open")) return;
  const other = document.querySelector(".work-preview.open");
  if (other) other.classList.remove("open");   // a draft opened from Recent: the post takes its place
  else _previewReturn = document.activeElement;
  panel.classList.add("open");
  document.getElementById("wp-scrim").classList.add("on");
  document.documentElement.classList.add("panel-open");
  setTimeout(() => { const c = panel.querySelector(".wp-close"); if (c) c.focus({ preventScroll: true }); }, 60);
}
function openPreview() {
  document.getElementById("wp-title").textContent = _hasPost() || !_hasCarousel() ? "Your post" : "Your carousel";
  _openPanel("work-preview");
}
function openRecent() {
  _renderDrafts();
  _openPanel("recent-panel");
}
function closePreview() {
  const open = document.querySelector(".work-preview.open");
  if (!open) return;
  open.classList.remove("open");
  document.getElementById("wp-scrim").classList.remove("on");
  document.documentElement.classList.remove("panel-open");
  if (_previewReturn && _previewReturn.focus) _previewReturn.focus({ preventScroll: true });
}
function _syncReadyBar() {
  const bar = document.getElementById("ready-bar");
  if (!bar) return;
  const post = _hasPost(), car = _hasCarousel();
  bar.classList.toggle("on", post || car);
  if (!post && !car) return;
  const first = post ? _postText().trim().split("\n")[0] : (document.getElementById("carousel-hook-label").textContent || "").replace(/^"|"$/g, "");
  document.getElementById("rb-k").textContent = post && car ? "Your post and carousel are ready" : post ? "Your post is ready" : "Your carousel is ready";
  document.getElementById("rb-first").textContent = first;
  document.getElementById("rb-open").textContent = post ? "Preview post →" : "Preview carousel →";
}
// Esc closes the top layer only: the schedule pop-up or the upgrade box over the slide-out first
// (the confirm dialog catches its own Esc before this sees it).
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  const sched = document.getElementById("schedule-modal"), up = document.getElementById("upgrade-modal");
  if (sched && sched.style.display === "flex") { closeSchedule(); return; }
  if (up && up.style.display === "flex") return;
  closePreview();
});


// ── Change the picture in words (Nov 2026): the image model edits the same picture, Claude checks it ──────────
function _syncImageEdit(format) {
  const f = document.getElementById("img-edit");
  if (!f) return;
  f.hidden = !_DRAWN_FORMATS.includes(format || "");
  const inp = document.getElementById("img-edit-input");
  if (inp) inp.value = "";
}
async function attachEditImage(ev) {
  if (ev) ev.preventDefault();
  const inp = document.getElementById("img-edit-input"), btn = document.getElementById("img-edit-btn");
  const instruction = (inp && inp.value || "").trim();
  if (!instruction) { toast("Say what to change, for example \"make the folder blue\".", "warn"); return; }
  if (!_attachB64) return;
  const current = _attachmentRequest();
  await _refreshToken();
  if (!current()) return;
  if (btn) { btn.disabled = true; btn.textContent = "Changing…"; }
  try {
    const res = await fetch("/generate/image/edit", { method: "POST", headers: authHeaders(),
      body: JSON.stringify({ image_base64: _attachB64, instruction, profile_id: getActiveProfileId() }) });
    const data = await res.json();
    if (!current()) return;
    if (!res.ok) throw new Error(data.detail || "Couldn't change the picture.");
    _attachB64 = data.image_base64; _attachMime = "image/png"; _attachIsUpload = false;
    _renderAttachment("data:image/png;base64," + data.image_base64, data.rendered_alt);
    _showImageOptions([], "");
    if (inp) inp.value = "";
    saveDraft();
    toast("Picture changed.", "success");
  } catch (err) {
    if (!current()) return;
    toast(err.message, "error");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Change"; }
  }
}

// ── Your photos: the author's own photos for "Your photo" pictures ────────────────────────────────────────
function openPhotos() {
  const pid = getActiveProfileId();
  if (!pid) { toast("Pick a profile first.", "warn"); return; }
  document.getElementById("photos-modal").style.display = "flex";
  _loadPhotos();
}
function closePhotos() { document.getElementById("photos-modal").style.display = "none"; }
async function _loadPhotos() {
  const grid = document.getElementById("photos-grid");
  grid.replaceChildren(Object.assign(document.createElement("div"), { className: "empty", textContent: "Loading…" }));
  try {
    await _refreshToken();
    const res = await fetch(`/profiles/${encodeURIComponent(getActiveProfileId())}/photos`, { headers: authHeaders() });
    const list = await res.json();
    if (!res.ok) throw new Error(list.detail || "Couldn't load your photos.");
    if (!list.length) {
      grid.replaceChildren(Object.assign(document.createElement("div"), { className: "empty",
        textContent: "No photos yet. Add one or two, then make a \"Your photo\" picture." }));
      return;
    }
    grid.replaceChildren(...list.map(p => {
      const fig = document.createElement("figure"), im = document.createElement("img"), del = document.createElement("button");
      im.src = "data:image/jpeg;base64," + p.thumb; im.alt = "";
      del.type = "button"; del.textContent = "Remove"; del.onclick = () => _deletePhoto(p.id);
      fig.append(im, del);
      return fig;
    }));
  } catch (e) {
    grid.replaceChildren(Object.assign(document.createElement("div"), { className: "empty", textContent: e.message }));
  }
}
async function uploadPhotos(event) {
  const files = Array.from(event.target.files || []);
  event.target.value = "";
  if (!files.length) return;
  const btn = document.getElementById("photos-add-btn");
  if (btn) { btn.disabled = true; btn.textContent = "Adding…"; }
  let added = 0;
  try {
    await _refreshToken();
    for (const file of files) {
      if (!file.type.startsWith("image/")) continue;
      const dataUrl = await new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = bad; r.readAsDataURL(file); });
      const res = await fetch(`/profiles/${encodeURIComponent(getActiveProfileId())}/photos`, { method: "POST",
        headers: authHeaders(), body: JSON.stringify({ image_base64: String(dataUrl).split(",")[1] }) });
      const data = await res.json();
      if (!res.ok) { toast(data.detail || "Couldn't add that photo.", "warn"); break; }
      added++;
    }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Add photos"; }
  }
  if (added) toast(added === 1 ? "Photo added." : `${added} photos added.`, "success");
  _loadPhotos();
}
async function _deletePhoto(id) {
  await _refreshToken();
  const res = await fetch(`/profiles/${encodeURIComponent(getActiveProfileId())}/photos/${encodeURIComponent(id)}`,
    { method: "DELETE", headers: authHeaders() });
  if (!res.ok) toast("Couldn't remove that photo.", "error");
  _loadPhotos();
}


// ── A picture they like as a style reference (Nov 2026): AI pictures follow its look, never its words ──────
let _styleRefB64 = null;
const _AI_STYLES = ["myth_art", "illustration", "concept", "notebook", "scene", "photo_text"];
async function setStyleRef(event) {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";
  if (!file) return;
  if (!file.type.startsWith("image/")) { toast("Please choose a picture (PNG or JPG).", "warn"); return; }
  if (file.size > 10 * 1024 * 1024) { toast("That picture is too large: use one under 10 MB.", "warn"); return; }
  const dataUrl = await new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = bad; r.readAsDataURL(file); });
  _styleRefB64 = String(dataUrl).split(",")[1];
  const th = document.getElementById("img-ref-thumb");
  th.src = dataUrl; th.hidden = false;
  document.getElementById("img-ref-clear").hidden = false;
  document.getElementById("img-ref-add").textContent = "Change";
  toast("Your next AI picture will follow this look.", "success");
}
function clearStyleRef() {
  _styleRefB64 = null;
  const th = document.getElementById("img-ref-thumb");
  th.hidden = true; th.removeAttribute("src");
  document.getElementById("img-ref-clear").hidden = true;
  document.getElementById("img-ref-add").textContent = "+ A picture you like";
}
