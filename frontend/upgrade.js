// upgrade.js — shared Pro upgrade modal + Razorpay checkout.
// Included on both /tool (Create) and /setup so "Upgrade" opens IN PLACE, no navigation.
// Relies on the host page defining getToken() and toast(); refreshes plan state on success.
(function () {
  const MODAL_HTML = `
  <div id="upgrade-modal" style="display:none;position:fixed;inset:0;z-index:10000;background:rgba(0,0,0,0.45);align-items:center;justify-content:center;padding:16px;" onclick="if(event.target===this)closeUpgradeModal()">
    <div style="background:#fff;border-radius:20px;padding:36px 32px;max-width:420px;width:90%;box-shadow:0 20px 60px rgba(0,0,0,0.18);position:relative;max-height:92vh;overflow-y:auto;">
      <button onclick="closeUpgradeModal()" aria-label="Close" style="position:absolute;top:14px;right:18px;background:none;border:none;font-size:20px;color:#aaa;cursor:pointer;">✕</button>
      <div style="text-align:center;margin-bottom:24px;">
        <div style="font-size:13px;font-weight:700;color:#24365e;text-transform:uppercase;letter-spacing:1px;margin-bottom:8px;">Pro Plan</div>
        <div style="font-size:48px;font-weight:900;line-height:1;color:#16181d;"><sup id="upgrade-currency" style="font-size:22px;vertical-align:top;margin-top:10px;display:inline-block;"></sup><span id="upgrade-price">&nbsp;</span></div>
        <div id="upgrade-sub" style="font-size:13px;color:#6b7280;margin-top:4px;">&nbsp;</div>
        <div id="upgrade-term" style="display:flex;gap:8px;justify-content:center;margin-top:14px;">
          <button type="button" data-term="monthly" onclick="setUpgradeTerm('monthly')" style="font:inherit;font-size:13px;font-weight:600;padding:7px 12px;border-radius:999px;border:1.5px solid #d3d8e0;background:#fff;color:#24365e;cursor:pointer;">Monthly</button>
          <button type="button" data-term="annual" onclick="setUpgradeTerm('annual')" style="font:inherit;font-size:13px;font-weight:600;padding:7px 12px;border-radius:999px;border:1.5px solid #d3d8e0;background:#fff;color:#24365e;cursor:pointer;">A year · 2 months free</button>
        </div>
      </div>
      <ul style="list-style:none;margin:0 0 28px;padding:0;">
        <li style="padding:8px 0;border-bottom:1px solid #eef1f6;font-size:14px;color:#444;display:flex;gap:10px;align-items:flex-start;"><span style="color:#24365e;font-weight:800;">✓</span><span id="upgrade-gens"><strong>Your posts</strong> written and emailed on the days you choose</span></li>
        <li style="padding:8px 0;border-bottom:1px solid #eef1f6;font-size:14px;color:#444;display:flex;gap:10px;align-items:flex-start;"><span style="color:#24365e;font-weight:800;">✓</span><span id="upgrade-ai"><strong>AI pictures</strong> every month · image cards unlimited</span></li>
        <li style="padding:8px 0;border-bottom:1px solid #eef1f6;font-size:14px;color:#444;display:flex;gap:10px;align-items:flex-start;"><span style="color:#24365e;font-weight:800;">✓</span><span><strong>A post every morning</strong>, ready for you to approve</span></li>
        <li style="padding:8px 0;border-bottom:1px solid #eef1f6;font-size:14px;color:#444;display:flex;gap:10px;align-items:flex-start;"><span style="color:#24365e;font-weight:800;">✓</span><span id="upgrade-profiles">Up to <strong>3 profiles</strong>, each can post to its own LinkedIn</span></li>
        <li style="padding:8px 0;border-bottom:1px solid #eef1f6;font-size:14px;color:#444;display:flex;gap:10px;align-items:flex-start;"><span style="color:#24365e;font-weight:800;">✓</span><span>Carousels in your daily posts</span></li>
        <li style="padding:8px 0;border-bottom:1px solid #eef1f6;font-size:14px;color:#444;display:flex;gap:10px;align-items:flex-start;"><span style="color:#24365e;font-weight:800;">✓</span><span id="upgrade-drafts">Previews and idea lists</span></li>
        <li style="padding:8px 0;font-size:14px;color:#444;display:flex;gap:10px;align-items:flex-start;"><span style="color:#24365e;font-weight:800;">✓</span><span>Every daily post logged with its source</span></li>
      </ul>
      <button id="upgrade-pay-btn" onclick="startUpgradePayment()" style="display:block;width:100%;padding:14px;background:#24365e;color:#fff;border:none;border-radius:10px;font-size:15px;font-weight:700;text-align:center;cursor:pointer;transition:background 0.15s;" onmouseover="this.style.background='#1c2b4d'" onmouseout="this.style.background='#24365e'">
        Start Pro with autopay →
      </button>
      <div style="text-align:center;font-size:12px;color:#aaa;margin-top:12px;">Secured by Razorpay · Pro activates instantly · <a href="mailto:hello@voyce.co.in?subject=Upgrade to Voyce Pro" style="color:#24365e;">need help?</a></div>
      <div style="text-align:center;font-size:12px;color:#aaa;margin-top:6px;">
        <a href="#" onclick="restorePurchase();return false;" style="color:#888;">Paid but still on Free? Restore purchase</a>
        &nbsp;·&nbsp;
        <a href="#" onclick="toggleBillingHistory();return false;" style="color:#888;">Billing history</a>
      </div>
      <div id="billing-history" style="display:none;margin-top:14px;max-height:160px;overflow-y:auto;border-top:1px solid #eaeef4;padding-top:10px;"></div>
    </div>
  </div>`;

  function _ensureModal() {
    if (document.getElementById("upgrade-modal")) return;
    const wrap = document.createElement("div");
    wrap.innerHTML = MODAL_HTML.trim();
    document.body.appendChild(wrap.firstElementChild);
  }
  if (document.body) _ensureModal();
  else document.addEventListener("DOMContentLoaded", _ensureModal);

  let _payConfig = null;
  let _term = "monthly";   // or "annual": one payment for a year (5 Dec 2026)
  const _CURRENCY_SYMBOLS = { INR: "₹", USD: "$", EUR: "€", GBP: "£" };

  // The price, the line under it and the button, for the chosen term.
  window.setUpgradeTerm = function (term) {
    _term = term === "annual" ? "annual" : "monthly";
    document.querySelectorAll("#upgrade-term button").forEach((b) => {
      const on = b.dataset.term === _term;
      b.style.background = on ? "#24365e" : "#fff"; b.style.color = on ? "#fff" : "#24365e"; b.style.borderColor = on ? "#24365e" : "#d3d8e0";
    });
    if (!_payConfig || !_payConfig.configured) return;
    const inIndia = _payConfig.region === "IN";
    const annual = _term === "annual";
    const value = (annual ? _payConfig.annual_amount : _payConfig.amount) / 100;
    const cur = document.getElementById("upgrade-currency");
    const pr = document.getElementById("upgrade-price");
    if (cur) cur.textContent = _CURRENCY_SYMBOLS[_payConfig.currency] || _payConfig.currency + " ";
    if (pr) pr.textContent = Number.isInteger(value) ? value.toLocaleString("en-IN") : value.toFixed(2);
    const sub = document.getElementById("upgrade-sub");
    if (sub) sub.textContent = annual
      ? (inIndia ? "a year · ten months' price for twelve · one payment, no autopay"
                 : "a year · that's $490, charged in rupees · one payment, no autopay")
      : (inIndia ? "a month · UPI Autopay or card · cancel anytime"
                 : "That's $49 a month, charged in rupees · renews monthly by card · cancel anytime");
    const btn = document.getElementById("upgrade-pay-btn");
    if (btn && !btn.disabled) btn.textContent = annual ? "Pay for a year →" : "Start Pro with autopay →";
  };

  // Refresh plan state after a successful upgrade — smoothly on /setup, via reload elsewhere.
  function _refreshPlan() {
    if (typeof loadPlanBanner === "function") loadPlanBanner();
    else setTimeout(() => window.location.reload(), 1300);
  }
  function _toast(msg, type) { if (typeof toast === "function") toast(msg, type); }

  window.openUpgradeModal = function () {
    if (window.vTrack) vTrack("upgrade_opened", { page: location.pathname });
    _ensureModal();
    const m = document.getElementById("upgrade-modal");
    m.style.display = "flex";
    loadPaymentConfig();
    const payBtn = document.getElementById("upgrade-pay-btn");
    if (payBtn) payBtn.focus();
  };

  window.closeUpgradeModal = function () {
    const m = document.getElementById("upgrade-modal");
    if (m) m.style.display = "none";
  };

  document.addEventListener("keydown", (e) => { if (e.key === "Escape") window.closeUpgradeModal(); });

  window.loadPaymentConfig = async function () {
    if (_payConfig) return _payConfig;
    try {
      const res = await fetch("/payments/config", { headers: { "x-token": getToken() || "" } });
      if (!res.ok) return null;
      _payConfig = await res.json();
      if (_payConfig.configured) {
        const value = _payConfig.amount / 100;
        const cur = document.getElementById("upgrade-currency");
        const pr = document.getElementById("upgrade-price");
        if (cur) cur.textContent = _CURRENCY_SYMBOLS[_payConfig.currency] || _payConfig.currency + " ";
        if (pr) pr.textContent = Number.isInteger(value) ? value.toLocaleString("en-IN") : value.toFixed(2);
        // The server prices by the visitor's country; say what this price covers.
        const inIndia = _payConfig.region === "IN";
        const sub = document.getElementById("upgrade-sub");
        if (sub) sub.textContent = inIndia
          ? "a month · founding India price · UPI Autopay or card · cancel anytime"
          : "That's $49 a month · renews monthly by card · cancel anytime";
        const prof = document.getElementById("upgrade-profiles");
        if (prof) prof.innerHTML = "<strong>1 profile</strong> on morning drafts · 3 profiles in all, each on its own LinkedIn";
        const drafts = document.getElementById("upgrade-drafts");
        if (drafts) drafts.innerHTML = inIndia ? "Previews and idea lists come out of the " + (_payConfig.pass_generations || 60) : "<strong>Unlimited</strong> previews and idea lists";
        const gens = document.getElementById("upgrade-gens");
        if (gens) gens.innerHTML = inIndia
          ? "<strong>" + (_payConfig.pass_generations || 60) + " generations</strong> a month (daily posts included)"
          : "<strong>Unlimited</strong> generations";
        const ai = document.getElementById("upgrade-ai");
        if (ai) ai.innerHTML = "<strong>" + (_payConfig.pass_ai_pictures || (inIndia ? 10 : 40)) + " AI pictures</strong> a month · image cards unlimited";
        setUpgradeTerm(_term);
      }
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
      const annual = _term === "annual";
      // Monthly Pro is sold on autopay (086fd8c): a subscription. A year is one Razorpay order (5 Dec 2026):
      // mandates run silently only up to ₹15,000 a payment, so a year can't be autopay.
      const res = await fetch(annual ? "/payments/create-order" : "/payments/create-subscription",
        { method: "POST", headers: { "Content-Type": "application/json", "x-token": getToken() },
          body: annual ? JSON.stringify({ term: "annual" }) : undefined });
      if (!res.ok) throw new Error((await res.json()).detail || "Could not start payment");
      const sub = await res.json();

      const rzp = new Razorpay({
        key: sub.key_id,
        ...(annual ? { order_id: sub.order_id, amount: sub.amount, currency: sub.currency } : { subscription_id: sub.subscription_id }),
        name: "Voyce",
        description: annual ? "Voyce Pro · one year" : "Voyce Pro · monthly, cancel anytime",
        theme: { color: "#24365e" },
        handler: async (response) => {
          try {
            const vres = await fetch("/payments/verify", {
              method: "POST",
              headers: { "Content-Type": "application/json", "x-token": getToken() },
              body: JSON.stringify(annual ? {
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
            _toast(annual ? "🎉 Welcome to Voyce Pro for a year. We'll remind you before it ends."
                          : "🎉 Welcome to Voyce Pro! Autopay is on, and you can turn it off any time in Settings.", "success");
            window.closeUpgradeModal();
            _refreshPlan();
            // The one thing left after paying is choosing the days (28 Dec 2026)
            setTimeout(function () { window.location.href = "/setup?start=1"; }, 1600);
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
      btn.textContent = _term === "annual" ? "Pay for a year →" : "Start Pro with autopay →";
    }
  };

  window.restorePurchase = async function () {
    try {
      const res = await fetch("/payments/restore", { method: "POST", headers: { "x-token": getToken() } });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "restore failed");
      const data = await res.json();
      if (data.restored) {
        _toast("🎉 Purchase restored — welcome to Pro!", "success");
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
    box.innerHTML = '<div style="font-size:12px;color:#aaa;">Loading…</div>';
    try {
      const res = await fetch("/payments/history", { headers: { "x-token": getToken() } });
      if (!res.ok) throw new Error("could not load");
      const data = await res.json();
      if (!data.payments.length) {
        box.innerHTML = '<div style="font-size:12px;color:#aaa;">No payments yet.</div>';
        return;
      }
      box.innerHTML = data.payments.map((p) => {
        const sym = _CURRENCY_SYMBOLS[p.currency] || p.currency + " ";
        const amt = (p.amount / 100).toFixed(2).replace(/\.00$/, "");
        const date = (p.paid_at || p.created_at || "").slice(0, 10);
        return `<div style="display:flex;justify-content:space-between;font-size:12.5px;color:#555;padding:5px 0;border-bottom:1px solid #f7f5ff;">
          <span>${date} · Voyce Pro</span><span style="font-weight:700;">${sym}${amt}</span>
        </div>`;
      }).join("");
    } catch (_) {
      box.innerHTML = '<div style="font-size:12px;color:#c0392b;">Could not load billing history.</div>';
    }
  };
})();
