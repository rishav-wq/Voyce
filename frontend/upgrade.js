// upgrade.js: the one plan screen and Razorpay checkout, for Write (/tool) and Setup (/setup), opened in place.
// Relies on the host page defining getToken() and toast(). The plans, prices and savings all come from the server
// (payments.plans_for): one month on autopay, or 3 or 6 months paid once (29 Dec 2026).
(function () {
  const CSS = `
  #upgrade-modal { position: fixed; inset: 0; z-index: 9700; background: rgba(16,24,40,.45); align-items: center; justify-content: center; padding: 16px; box-sizing: border-box; }
  #upgrade-modal * { box-sizing: border-box; }
  #upgrade-modal .up-box { background: #fff; border-radius: 18px; padding: 28px 28px 20px; width: 100%; max-width: 480px; max-height: 94vh; overflow-y: auto; position: relative; outline: none; box-shadow: 0 20px 60px rgba(0,0,0,.18); color: #16181d; font-size: 14px; line-height: 1.5; text-align: left; }
  #upgrade-modal .up-x { position: absolute; top: 12px; right: 12px; width: 36px; height: 36px; background: none; border: none; font-size: 18px; color: #6b7180; cursor: pointer; border-radius: 8px; }
  #upgrade-modal .up-x:hover { background: #f1f3f7; }
  #upgrade-modal h2 { font-size: 22px; line-height: 1.25; font-weight: 700; letter-spacing: -.01em; margin: 0 40px 4px 0; color: #16181d; }
  #upgrade-modal .up-lead { margin: 0 0 18px; color: #5b6270; }
  #upgrade-modal fieldset { border: 0; margin: 0; padding: 0; min-width: 0; display: grid; gap: 8px; }
  #upgrade-modal .up-plan { display: grid; grid-template-columns: 20px 1fr auto; gap: 12px; align-items: center; padding: 13px 16px; border: 1.5px solid #d3d8e0; border-radius: 12px; cursor: pointer; transition: border-color .12s, background .12s; margin: 0; }
  #upgrade-modal .up-plan:hover { border-color: #9aa6bd; }
  #upgrade-modal .up-plan.on { border-color: #24365e; box-shadow: inset 0 0 0 .5px #24365e; background: #f6f8fc; }
  #upgrade-modal .up-plan:has(input:focus-visible) { outline: 2px solid #24365e; outline-offset: 2px; }
  #upgrade-modal .up-plan input { appearance: none; -webkit-appearance: none; width: 20px; height: 20px; margin: 0; border: 1.5px solid #9aa6bd; border-radius: 50%; background: #fff; cursor: pointer; padding: 0; }
  #upgrade-modal .up-plan input:checked { border: 6px solid #24365e; }
  #upgrade-modal .up-plan input:focus-visible { outline: none; }
  #upgrade-modal .up-term { font-size: 15px; font-weight: 700; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  #upgrade-modal .up-tag { font-size: 11.5px; font-weight: 600; color: #fff; background: #24365e; border-radius: 999px; padding: 2px 9px; }
  #upgrade-modal .up-per { font-size: 13px; color: #5b6270; }
  #upgrade-modal .up-per b { color: #057642; font-weight: 600; }
  #upgrade-modal .up-amt { font-size: 19px; font-weight: 700; letter-spacing: -.01em; white-space: nowrap; font-variant-numeric: tabular-nums; }
  #upgrade-modal ul { list-style: none; margin: 0; padding: 0; }
  #upgrade-modal li { display: flex; gap: 10px; align-items: flex-start; padding: 4px 0; color: #3d4351; }
  #upgrade-modal li::before { content: "✓"; color: #057642; font-weight: 700; flex: none; }
  #upgrade-modal li b { color: #16181d; }
  #upgrade-modal .up-with { margin: 12px 0 0; min-height: 109px; }
  #upgrade-modal .up-all { margin: 10px 0 16px; padding-top: 12px; border-top: 1px solid #e4e7ec; }
  #upgrade-modal .up-all p { margin: 0 0 4px; font-weight: 700; }
  #upgrade-pay-btn { display: block; width: 100%; padding: 14px; background: #24365e; color: #fff; border: none; border-radius: 10px; font: inherit; font-size: 15px; font-weight: 700; cursor: pointer; transition: background .15s; }
  #upgrade-pay-btn:hover { background: #1c2b4d; } #upgrade-pay-btn:disabled { opacity: .65; cursor: default; }
  #upgrade-modal .up-small { font-size: 12.5px; color: #5b6270; margin: 10px 0 0; text-align: center; }
  #upgrade-modal .up-small a { color: #24365e; }
  #upgrade-modal .up-links { margin-top: 4px; } #upgrade-modal .up-links a { display: inline-block; padding: 6px 2px; color: #5b6270; }
  #billing-history { margin-top: 10px; max-height: 160px; overflow-y: auto; border-top: 1px solid #e4e7ec; padding-top: 10px; font-size: 12.5px; color: #5b6270; }
  #billing-history div { display: flex; justify-content: space-between; padding: 5px 0; }
  @media (max-width: 480px) {
    #upgrade-modal { padding: 10px; align-items: flex-end; }
    #upgrade-modal .up-box { padding: 22px 18px 14px; }
    #upgrade-modal .up-plan { padding: 11px 13px; gap: 10px; } #upgrade-modal .up-amt { font-size: 18px; }
    #upgrade-modal .up-links { font-size: 12px; } #upgrade-modal .up-links a { padding: 10px 1px; }
  }
  @media (prefers-reduced-motion: reduce) { #upgrade-modal .up-plan, #upgrade-pay-btn { transition: none; } }`;

  const MODAL_HTML = `
  <div id="upgrade-modal" role="dialog" aria-modal="true" aria-labelledby="up-title" style="display:none;" onclick="if(event.target===this)closeUpgradeModal()">
    <div class="up-box" tabindex="-1">
      <button type="button" class="up-x" onclick="closeUpgradeModal()" aria-label="Close">✕</button>
      <h2 id="up-title">Choose your plan</h2>
      <p class="up-lead" id="up-lead">The same Voyce Pro on each one.</p>
      <fieldset id="upgrade-plans" aria-label="How long"></fieldset>
      <ul class="up-with" id="up-with"></ul>
      <div class="up-all"><p>What Pro gives you</p><ul id="up-all"></ul></div>
      <button type="button" id="upgrade-pay-btn" onclick="startUpgradePayment()">Continue</button>
      <p class="up-small" id="up-terms"></p>
      <p class="up-small up-links"><a href="mailto:hello@voyce.co.in?subject=Voyce Pro">Help</a> · <a href="#" onclick="toggleBillingHistory();return false;">Past payments</a> · <a href="#" onclick="restorePurchase();return false;">Restore purchase</a></p>
      <div id="billing-history" style="display:none;"></div>
    </div>
  </div>`;

  function _ensureModal() {
    if (document.getElementById("upgrade-modal")) return;
    const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
    const wrap = document.createElement("div");
    wrap.innerHTML = MODAL_HTML.trim();
    document.body.appendChild(wrap.firstElementChild);
  }
  if (document.body) _ensureModal();
  else document.addEventListener("DOMContentLoaded", _ensureModal);

  let _payConfig = null, _term = "", _opener = null;
  const _CURRENCY_SYMBOLS = { INR: "₹", USD: "$", EUR: "€", GBP: "£" };
  const $ = (id) => document.getElementById(id);
  const _num = (n) => Number.isInteger(n) ? n.toLocaleString("en-IN") : n.toFixed(2);
  const _money = (paise) => (_CURRENCY_SYMBOLS[_payConfig.currency] || _payConfig.currency + " ") + _num(paise / 100);
  const _usd = (n) => "$" + (Number.isInteger(n) ? n : n.toFixed(2));
  const _plan = () => (_payConfig.plans || []).find((p) => p.term === _term) || _payConfig.plans[0];
  const _months = (p) => p.months === 1 ? "1 month" : p.months + " months";

  function _drawPlans() {
    const box = $("upgrade-plans");
    box.innerHTML = _payConfig.plans.map((p) => {
      const abroad = p.usd !== undefined;   // outside India the page speaks dollars; Razorpay charges the rupee amount
      const per = p.months === 1 ? "Renews monthly, cancel anytime"
        : `${abroad ? _usd(p.usd_per_month) : _money(p.per_month)} a month · <b>save ${abroad ? _usd(p.usd_saves) : _money(p.saves)}</b>`;
      return `<label class="up-plan" data-term="${p.term}"><input type="radio" name="up-term" value="${p.term}">
        <span><span class="up-term">${_months(p)}${p.suggested ? '<span class="up-tag">Suggested</span>' : ""}</span><span class="up-per">${per}</span></span>
        <span class="up-amt">${abroad ? _usd(p.usd) : _money(p.amount)}</span></label>`;
    }).join("");
    box.querySelectorAll("input").forEach((i) => i.addEventListener("change", () => setUpgradeTerm(i.value)));
    const cap = _payConfig.pass_generations, pics = _payConfig.pass_ai_pictures;
    $("up-all").innerHTML = [
      "Drafts on your days, approved in a tap",
      cap ? `${cap} posts a month, ${pics} with AI pictures` : `Unlimited posts (fair use), ${pics} AI pictures`,
      "How your posts did, every Sunday",
      "3 profiles, one of them on morning drafts",
    ].map((t) => `<li><span>${t}</span></li>`).join("");
    if (_payConfig.plans.length === 1) { $("up-title").textContent = "Voyce Pro"; $("up-lead").textContent = "Your price, kept for your account."; }
  }

  function _payLabel() {
    const p = _plan(), amt = p.usd !== undefined ? _usd(p.usd) : _money(p.amount);
    return p.autopay ? `Start autopay, ${amt} a month →` : `Pay ${amt} for ${_months(p)} →`;
  }

  // The chosen plan: what it comes with, what is charged and when, and the button that says the amount.
  window.setUpgradeTerm = function (term) {
    if (!_payConfig || !_payConfig.configured) return;
    _term = term; const p = _plan(); _term = p.term;
    document.querySelectorAll("#upgrade-plans .up-plan").forEach((l) => {
      const on = l.dataset.term === _term;
      l.classList.toggle("on", on); l.querySelector("input").checked = on;
    });
    const abroad = p.usd !== undefined;
    $("up-with").innerHTML = (p.autopay ? [
      abroad ? `Paid by card, charged in rupees (${_money(p.amount)})` : "Paid by UPI Autopay or card",
      "Turn autopay off in Settings and you won't be charged again",
    ] : [
      "<b>A 30-minute set-up call</b> with Rishav, who built Voyce, to start from your stories and photos",
      `<b>Not for you in the first ${_payConfig.refund_days} days?</b> We refund the months you haven't used`,
      ...(_payConfig.autopay_on ? ["Your monthly autopay turns off, and the days you've already paid for are added"] : []),
    ]).map((t) => `<li><span>${t}</span></li>`).join("");
    $("up-terms").textContent = p.autopay
      ? "Charged monthly through Razorpay until you turn autopay off. Payments already made aren't refunded."
      : `One payment through Razorpay${abroad ? `, in rupees (${_money(p.amount)})` : ""}. Nothing renews by itself; we remind you before it ends.`;
    const btn = $("upgrade-pay-btn");
    if (btn && !btn.disabled) btn.textContent = _payLabel();
  };

  function _toast(msg, type) { if (typeof toast === "function") toast(msg, type); }
  function _onSetup() { return typeof loadPlanBanner === "function"; }
  // After "restore": on Setup redraw in place, elsewhere reload.
  function _refreshPlan() {
    if (_onSetup()) loadPlanBanner(); else setTimeout(() => window.location.reload(), 1300);
  }
  // After paying, the one thing left is choosing the days (28 Dec 2026). Elsewhere than Setup this used to reload the
  // page before it could go there.
  function _afterPayment() {
    if (_onSetup()) {
      if (typeof loadPlans === "function") loadPlans();   // the free week's card, which ends in "See Pro", goes
      Promise.resolve(loadPlanBanner()).then(() => { if (window.vfAfterPayment) vfAfterPayment(); });
    }
    else setTimeout(() => { window.location.href = "/setup?start=1"; }, 1600);
  }

  window.openUpgradeModal = function () {
    if (window.vTrack) vTrack("upgrade_opened", { page: location.pathname });
    _ensureModal();
    _opener = document.activeElement;
    $("upgrade-modal").style.display = "flex";
    document.querySelector("#upgrade-modal .up-box").focus({ preventScroll: true });
    loadPaymentConfig();
  };

  window.closeUpgradeModal = function () {
    const m = $("upgrade-modal");
    if (!m || m.style.display === "none") return;
    m.style.display = "none";
    if (_opener && _opener.focus && document.contains(_opener)) _opener.focus({ preventScroll: true });
    _opener = null;
  };

  document.addEventListener("keydown", (e) => {
    const m = $("upgrade-modal");
    if (!m || m.style.display === "none") return;
    if (e.key === "Escape") return window.closeUpgradeModal();
    if (e.key !== "Tab") return;   // keep the keyboard inside the box while it is open
    const f = [...m.querySelectorAll("button, a[href], input")].filter((x) => x.offsetParent && !x.disabled && (x.type !== "radio" || x.checked));
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && (document.activeElement === first || !f.includes(document.activeElement))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });

  window.loadPaymentConfig = async function () {
    if (_payConfig) return _payConfig;
    try {
      const res = await fetch("/payments/config", { headers: { "x-token": getToken() || "" } });
      if (!res.ok) return null;
      const c = await res.json();
      if (!c.configured || !(c.plans || []).length) return c;
      _payConfig = c;
      _drawPlans();
      setUpgradeTerm((c.plans.find((p) => p.suggested) || c.plans[0]).term);
    } catch (_) {}
    return _payConfig;
  };

  function loadRazorpayScript() {
    return new Promise((resolve, reject) => {
      if (window.Razorpay) return resolve();
      const s = document.createElement("script");
      s.src = "https://checkout.razorpay.com/v1/checkout.js";
      s.onload = resolve;
      s.onerror = () => reject(new Error("Could not load payment script"));
      document.head.appendChild(s);
    });
  }

  window.startUpgradePayment = async function () {
    const btn = document.getElementById("upgrade-pay-btn");
    const config = await loadPaymentConfig();
    if (!config || !config.configured) {
      window.location.href = "mailto:hello@voyce.co.in?subject=Upgrade to Voyce Pro&body=Hi, I'd like to upgrade my account to Pro.";
      return;
    }
    btn.disabled = true;
    btn.textContent = "Starting secure checkout…";
    try {
      await loadRazorpayScript();
      // One month is a subscription on autopay (086fd8c); 3 and 6 months are one Razorpay order each.
      const plan = _plan(), once = !plan.autopay;
      const res = await fetch(once ? "/payments/create-order" : "/payments/create-subscription",
        { method: "POST", headers: { "Content-Type": "application/json", "x-token": getToken() },
          body: once ? JSON.stringify({ term: plan.term }) : undefined });
      if (!res.ok) throw new Error((await res.json()).detail || "Could not start payment");
      const sub = await res.json();

      const rzp = new Razorpay({
        key: sub.key_id,
        ...(once ? { order_id: sub.order_id, amount: sub.amount, currency: sub.currency } : { subscription_id: sub.subscription_id }),
        name: "Voyce",
        description: once ? `Voyce Pro · ${_months(plan)}, one payment` : "Voyce Pro · monthly, cancel anytime",
        theme: { color: "#24365e" },
        handler: async (response) => {
          try {
            const vres = await fetch("/payments/verify", {
              method: "POST",
              headers: { "Content-Type": "application/json", "x-token": getToken() },
              body: JSON.stringify(once ? {
                razorpay_order_id: response.razorpay_order_id,
                razorpay_payment_id: response.razorpay_payment_id,
                razorpay_signature: response.razorpay_signature,
              } : {
                razorpay_subscription_id: response.razorpay_subscription_id,
                razorpay_payment_id: response.razorpay_payment_id,
                razorpay_signature: response.razorpay_signature,
              }),
            });
            if (!vres.ok) throw new Error("verification failed");
            _toast(once ? `You're on Pro for ${_months(plan)}. Check your email to book your set-up call.`
                        : "You're on Pro. Autopay is on, and you can turn it off any time in Settings.", "success");
            window.closeUpgradeModal();
            _afterPayment();
          } catch (_) {
            _toast("Payment received but verification failed — contact support and we'll fix it.", "error");
          }
        },
        modal: { ondismiss: () => _toast("Payment cancelled", "error") },
      });
      rzp.on("payment.failed", () => _toast("Payment failed — you have not been charged. Please try again.", "error"));
      rzp.open();
    } catch (err) {
      _toast("Error: " + err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = _payLabel();
    }
  };

  window.restorePurchase = async function () {
    try {
      const res = await fetch("/payments/restore", { method: "POST", headers: { "x-token": getToken() } });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "restore failed");
      const data = await res.json();
      if (data.restored) {
        _toast("Purchase restored. You're on Pro.", "success");
        window.closeUpgradeModal();
        _refreshPlan();
      } else if (data.gen_info && (data.gen_info.plan === "pro" || data.gen_info.plan === "admin")) {
        _toast("Your account is already on Pro.", "success");
        window.closeUpgradeModal();
        _refreshPlan();
      } else {
        _toast("No completed payment found. If you were charged, contact support.", "warn");
      }
    } catch (err) {
      _toast("Error: " + err.message, "error");
    }
  };

  window.toggleBillingHistory = async function () {
    const box = document.getElementById("billing-history");
    if (box.style.display !== "none") { box.style.display = "none"; return; }
    box.style.display = "block";
    box.innerHTML = "<div>Loading…</div>";
    try {
      const res = await fetch("/payments/history", { headers: { "x-token": getToken() } });
      if (!res.ok) throw new Error("could not load");
      const data = await res.json();
      if (!data.payments.length) {
        box.innerHTML = "<div>No payments yet.</div>";
        return;
      }
      box.innerHTML = data.payments.map((p) => {
        const sym = _CURRENCY_SYMBOLS[p.currency] || p.currency + " ";
        const amt = (p.amount / 100).toFixed(2).replace(/\.00$/, "");
        const date = (p.paid_at || p.created_at || "").slice(0, 10);
        const long = { quarter: " · 3 months", half: " · 6 months", annual: " · a year" }[p.term] || "";
        return `<div><span>${date} · Voyce Pro${long}</span><b>${sym}${Number(amt).toLocaleString("en-IN")}</b></div>`;
      }).join("");
    } catch (_) {
      box.innerHTML = '<div style="color:#c0392b;">Could not load billing history.</div>';
    }
  };
})();
