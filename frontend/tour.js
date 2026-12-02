// tour.js — "What is Voyce?": the 75-second walkthrough in a popup (28 Nov 2026).
// Opens once by itself for an account made from TOUR_SINCE on, the first time it lands on Write or Queue, unless that
// visit carries a post fresh from onboarding (Edit in Write) — then it waits for the next visit. "How Voyce works" in the
// menu opens it any time. Never autoplays; sound is the viewer's choice. Off on partner sites (the video says Voyce).
(function () {
  // video v=2: "posts on the days you choose" (2 Dec 2026)
  const SRC = "/static/video/voyce-walkthrough.mp4?v=2", POSTER = "/static/video/voyce-walkthrough.jpg";
  const TOUR_SINCE = "2026-11-28";
  const CHAPTERS = [["What it is", 0], ["Teach it", 15.8], ["Write", 36.2], ["Formats", 41.0], ["Your week", 49.2], ["Your morning email", 55.5]];
  // A post handed over from onboarding is read (and cleared) by app.js later; note it now, before that happens.
  const arrivedWithPost = (() => { try { return !!(localStorage.getItem("cm_seed_post") || localStorage.getItem("cm_seed_topic")); } catch (_) { return false; } })();

  const CSS = `
  .tour-link .tl-short{display:none}
  @media (max-width:600px){.tour-link .tl-long{display:none}.tour-link .tl-short{display:inline}}
  #tour-modal{display:none;position:fixed;inset:0;z-index:10001;background:rgba(16,20,30,.55);align-items:center;justify-content:center;padding:16px;transition:background .4s,backdrop-filter .4s}
  #tour-modal.playing{background:rgba(16,20,30,.72);backdrop-filter:blur(7px);-webkit-backdrop-filter:blur(7px)}
  #tour-modal .tm-card{background:#fff;border-radius:18px;width:min(940px,100%);max-height:94vh;overflow:auto;box-shadow:0 24px 70px rgba(16,24,40,.28);position:relative}
  #tour-modal .tm-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:20px 22px 12px}
  #tour-modal .tm-head h2{margin:0;font-size:21px;font-weight:700;color:#16181d;letter-spacing:-.01em}
  #tour-modal .tm-head p{margin:4px 0 0;font-size:13.5px;color:#5b6270}
  #tour-modal .tm-x{background:none;border:none;font-size:20px;line-height:1;color:#8a919e;cursor:pointer;padding:4px 6px}
  #tour-modal video{display:block;width:100%;aspect-ratio:16/9;background:#eef0f4}
  #tour-modal .tm-ch{display:flex;flex-wrap:wrap;gap:6px;padding:12px 22px 0}
  #tour-modal .tm-ch button{font:inherit;font-size:12.5px;padding:5px 11px;border-radius:999px;border:1.5px solid #d3d8e0;background:#fff;color:#24365e;cursor:pointer}
  #tour-modal .tm-ch button.on{background:#24365e;border-color:#24365e;color:#fff}
  #tour-modal .tm-foot{display:flex;justify-content:flex-end;align-items:center;gap:10px;padding:14px 22px 20px}
  #tour-modal .tm-skip{background:none;border:none;font:inherit;font-size:13.5px;color:#5b6270;cursor:pointer;padding:8px}
  #tour-modal .tm-go{font:inherit;font-size:14.5px;font-weight:600;background:#24365e;color:#fff;border:none;border-radius:10px;padding:10px 18px;cursor:pointer}
  @media (max-width:600px){#tour-modal{padding:0;align-items:flex-end}#tour-modal .tm-card{border-radius:16px 16px 0 0;max-height:96vh}
    #tour-modal .tm-head{padding:16px 16px 10px}#tour-modal .tm-ch{padding:10px 16px 0}#tour-modal .tm-foot{padding:12px 16px 16px}}`;

  const HTML = `
  <div id="tour-modal" role="dialog" aria-modal="true" aria-labelledby="tm-title" onclick="if(event.target===this)closeTour()">
    <div class="tm-card">
      <div class="tm-head">
        <div><h2 id="tm-title">What is Voyce?</h2><p>A 75-second tour of how it works. Turn the sound on.</p></div>
        <button class="tm-x" onclick="closeTour()" aria-label="Close">✕</button>
      </div>
      <video id="tm-video" controls playsinline preload="metadata" poster="${POSTER}">
        <source src="${SRC}" type="video/mp4">
      </video>
      <div class="tm-ch" id="tm-ch">${CHAPTERS.map(([t, s], i) => `<button type="button" data-i="${i}" onclick="tourChapter(${s})">${t}</button>`).join("")}</div>
      <div class="tm-foot">
        <button class="tm-skip" onclick="closeTour()">Skip for now</button>
        <button class="tm-go" onclick="closeTour()">Start writing →</button>
      </div>
    </div>
  </div>`;

  const _uid = () => { try { return (typeof getUser === "function" && (getUser() || {}).id) || "anon"; } catch (_) { return "anon"; } };
  const _key = () => "voyce_tour_seen:" + _uid();
  const _seen = () => { try { return !!localStorage.getItem(_key()); } catch (_) { return true; } };
  const _markSeen = () => { try { localStorage.setItem(_key(), new Date().toISOString()); } catch (_) {} };
  const _track = (e, p) => { if (window.vTrack) { try { vTrack(e, p || {}); } catch (_) {} } };

  function _ensure() {
    if (document.getElementById("tour-modal")) return;
    const w = document.createElement("div"); w.innerHTML = HTML.trim(); document.body.appendChild(w.firstElementChild);
    const v = document.getElementById("tm-video");
    let played = false;
    const m = document.getElementById("tour-modal");
    v.addEventListener("play", () => { m.classList.add("playing"); if (!played) { played = true; _track("tour_played"); } });   // the page behind blurs while it plays
    v.addEventListener("pause", () => m.classList.remove("playing"));
    v.addEventListener("ended", () => { m.classList.remove("playing"); _track("tour_completed"); });
    v.addEventListener("timeupdate", () => {   // the chapter playing is the one lit
      let on = 0; CHAPTERS.forEach(([, s], i) => { if (v.currentTime >= s - 0.05) on = i; });
      document.querySelectorAll("#tm-ch button").forEach((b, i) => b.classList.toggle("on", i === on));
    });
  }

  window.openTour = function (auto) {
    if (window.PARTNER) return;
    _ensure();
    document.getElementById("tour-modal").style.display = "flex";
    _markSeen();
    _track("tour_opened", { auto: !!auto, page: location.pathname });
    const go = document.querySelector("#tour-modal .tm-go"); if (go) go.focus();
  };
  window.closeTour = function () {
    const m = document.getElementById("tour-modal"); if (!m || m.style.display === "none") return;
    const v = document.getElementById("tm-video");
    _track("tour_closed", { at: Math.round((v && v.currentTime) || 0) });
    if (v) v.pause();
    m.style.display = "none";
  };
  window.tourChapter = function (s) {
    const v = document.getElementById("tm-video"); if (!v) return;
    v.currentTime = s; v.play().catch(() => {});
  };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") window.closeTour(); });

  function _maybeAuto() {
    if (window.PARTNER || arrivedWithPost || _seen()) return;
    let u = null; try { u = typeof getUser === "function" ? getUser() : null; } catch (_) {}
    if (!u || !u.id || u.needs_onboarding) return;
    if (!u.created_at || String(u.created_at).slice(0, 10) < TOUR_SINCE) return;   // new accounts only; others use the menu
    if (document.querySelector("#upgrade-modal[style*='flex'], #preview-modal[style*='flex']")) return;   // never on top of another box
    window.openTour(true);
  }
  function _menuLinks() {   // the menu link is hidden on partner sites
    document.querySelectorAll(".tour-link").forEach((a) => { a.hidden = !!window.PARTNER; });
  }
  const start = () => {
    const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
    _menuLinks(); setTimeout(_maybeAuto, 1500);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
