/** Main MedPulse AI SPA controller wired to modular renderers and live FastAPI endpoints. */

import { closeModal, debounce, esc, initA11yKeyboardHandlers, openModal, renderHtmlFragment, showToast } from "./a11y.js";
import { apiRequest, clearToken } from "./api.js";
import { initAuthHandlers, loadAuthMetadata, restoreSession } from "./auth.js";
import { renderGovernanceAndPlanning, renderOperationsViews, renderOverview, renderStockoutsTable } from "./render.js";

const state = {
  user: null, dashboard: null, selectedFacilityId: "", activeView: "overview",
  stockoutSearch: "", stockoutSeverity: "ALL", stockoutVen: "ALL",
};

const VIEW_META = {
  overview: ["Network Command Center", "Live SQLite-backed Bengaluru last-mile inventory telemetry"],
  stockouts: ["Predictive Stockout Watchlist", "VEN-prioritized Days-to-Stockout computed from SQLite batches & burn rates"],
  expiry: ["FEFO Expiry Intelligence", "First-Expired-First-Out batch risk & salvageable waste value"],
  transfers: ["Smart Resource Redistribution", "Viability, 14-day Donor Safety Shield & 2°C–8°C Cold-Chain guardrails"],
  swaps: ["Safe Medicine Swaps", "Therapeutic substitution & dose-split engine for < 5d transfer-blocked stockouts"],
  resilience: ["Resilience & Demand Ops", "Spoilage early warning, 1-van milk-runs, outbreak surges & scheduled admissions"],
  governance: ["Governance & Crisis Sandbox", "Crash-cart locks, quarantine controls, diversion anomalies, challans & counterfactuals"],
  procurement: ["Intelligent Procurement Planning", "VEN-ranked Transfer-Adjusted Reorder Points (ROP) & purchase orders"],
  ai: ["AI Decision Intelligence", "Plain-English WHY, WHICH & HOW causal recommendations"],
  audit: ["Audit Trail & Preferences", "SQLite user preferences and immutable operational ledger"],
};

/** Switch active dashboard section and update ARIA tab states. */
function switchView(viewName) {
  state.activeView = viewName;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    const active = btn.dataset.view === viewName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".view-section").forEach((sec) => sec.classList.toggle("hidden", sec.id !== `view-${viewName}`));
  const [title, sub] = VIEW_META[viewName] || VIEW_META.overview;
  document.getElementById("view-title").textContent = title;
  document.getElementById("view-subtitle").textContent = sub;
  window.scrollTo({ top: 0, behavior: "instant" });
}

/** Populate user profile chrome and preference controls. */
function renderUserChrome() {
  const u = state.user;
  if (!u) return;
  const initials = u.full_name.split(" ").filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("");
  document.getElementById("user-avatar").textContent = initials || "MP";
  document.getElementById("user-full-name").textContent = u.full_name;
  document.getElementById("user-role-facility").textContent = `${u.role}${u.facility_code ? ` · ${u.facility_code}` : ""}`;
  document.getElementById("pref-critical-days").value = u.preferences.critical_days;
  document.getElementById("pref-warning-days").value = u.preferences.warning_days;
  document.getElementById("pref-expiry-window").value = u.preferences.expiry_window_days;
  document.getElementById("pref-compact-view").checked = u.preferences.compact_view;
  renderHtmlFragment(document.getElementById("account-details-box"), `
    <div><strong>Name:</strong> ${esc(u.full_name)}</div>
    <div><strong>Email:</strong> <span class="mono">${esc(u.email)}</span></div>
    <div><strong>Role:</strong> ${esc(u.role)}</div>
    <div><strong>Assigned Facility:</strong> ${esc(u.facility_name || "Regional Oversight")}</div>
    <div><strong>Active Thresholds:</strong> Critical ≤ ${u.preferences.critical_days}d · Warning ≤ ${u.preferences.warning_days}d · Expiry ${u.preferences.expiry_window_days}d</div>
  `);
  document.getElementById("app-screen").classList.toggle("compact", Boolean(u.preferences?.compact_view));
}

/** Fetch live dashboard telemetry from SQLite-backed FastAPI endpoints. */
async function refreshDashboard() {
  const qs = state.selectedFacilityId ? `?facility_id=${state.selectedFacilityId}` : "";
  try {
    state.dashboard = await apiRequest(`/api/dashboard${qs}`);
    renderDashboard();
  } catch (err) {
    showToast(`Failed to load live dashboard: ${err.message}`, true);
    const kpiStrip = document.getElementById("kpi-strip");
    if (kpiStrip && !state.dashboard) {
      renderHtmlFragment(kpiStrip, `<div class="alert-error" role="alert">Unable to fetch live supply telemetry (${esc(err.message)}). Click "Refresh Live Data" to retry.</div>`);
    }
  }
}

/** Update sidebar counters, facility filter options, and all view panels. */
function renderDashboard() {
  const d = state.dashboard;
  if (!d) return;
  const k = d.kpis;
  document.getElementById("nav-badge-critical").textContent = k.critical_stockouts;
  document.getElementById("nav-badge-expiry").textContent = Math.round(k.at_risk_expiry_units);
  document.getElementById("nav-badge-transfers").textContent = k.recommended_transfers;
  document.getElementById("nav-badge-swaps").textContent = k.safe_swaps_available || 0;
  document.getElementById("nav-badge-resilience").textContent = (d.spoilage_alerts?.length || 0) + (k.active_surges_count || 0) + (k.disrupted_routes_count || 0);
  document.getElementById("nav-badge-procurement").textContent = k.procurement_orders_needed;
  document.getElementById("nav-badge-ai").textContent = d.ai_insights.length;

  const facSelect = document.getElementById("facility-filter");
  renderHtmlFragment(facSelect, `<option value="">All Facilities (Bengaluru Network)</option>` + d.facilities.map((f) => `<option value="${f.id}">${esc(f.code)} · ${esc(f.name)}</option>`).join(""));
  facSelect.value = state.selectedFacilityId;

  renderOverview(d, state);
  renderStockoutsTable(d, state);
  renderOperationsViews(d);
  renderGovernanceAndPlanning(d);
}

/** Open modal to receive a new medicine batch. */
function openReceiveBatchModal() {
  const d = state.dashboard;
  const expDefault = new Date(Date.now() + 60 * 86400000).toISOString().slice(0, 10);
  openModal("Receive New Medicine Batch", `<form id="modal-batch-form" class="modal-form">
    <div class="field"><label for="mb-fac">Facility</label><select id="mb-fac">${d.facilities.map((f) => `<option value="${f.id}">${esc(f.name)}</option>`).join("")}</select></div>
    <div class="field"><label for="mb-med">Medicine</label><select id="mb-med">${d.medicines.map((m) => `<option value="${m.id}">${esc(m.name)} (${esc(m.unit)})</option>`).join("")}</select></div>
    <div class="field-row">
      <div class="field"><label for="mb-code">Batch Code</label><input id="mb-code" required aria-required="true" value="BATCH-${Math.floor(1000 + Math.random() * 9000)}" /></div>
      <div class="field"><label for="mb-qty">Quantity</label><input id="mb-qty" type="number" step="1" min="1" required aria-required="true" value="30" /></div>
    </div>
    <div class="field"><label for="mb-exp">Expiry Date</label><input id="mb-exp" type="date" required aria-required="true" value="${expDefault}" /></div>
    <button type="submit" class="btn btn-primary">Save Batch to SQLite</button>
  </form>`);
  document.getElementById("modal-batch-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiRequest("/api/inventory/batches", { method: "POST", body: JSON.stringify({ facility_id: Number(document.getElementById("mb-fac").value), medicine_id: Number(document.getElementById("mb-med").value), batch_code: document.getElementById("mb-code").value.trim(), quantity: Number(document.getElementById("mb-qty").value), expiry_date: document.getElementById("mb-exp").value }) });
      closeModal(); showToast("Batch received and persisted to SQLite."); await refreshDashboard();
    } catch (err) { showToast(err.message, true); }
  });
}

/** Open modal to dispense stock using FEFO batch order. */
function openDispenseModal() {
  const d = state.dashboard;
  openModal("Dispense Stock (FEFO Deduction)", `<form id="modal-dispense-form" class="modal-form">
    <div class="field"><label for="md-fac">Facility</label><select id="md-fac">${d.facilities.map((f) => `<option value="${f.id}">${esc(f.name)}</option>`).join("")}</select></div>
    <div class="field"><label for="md-med">Medicine</label><select id="md-med">${d.medicines.map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join("")}</select></div>
    <div class="field"><label for="md-qty">Quantity to Dispense</label><input id="md-qty" type="number" step="0.5" min="0.5" required aria-required="true" value="2" /></div>
    <button type="submit" class="btn btn-primary">Dispense via FEFO</button>
  </form>`);
  document.getElementById("modal-dispense-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiRequest("/api/inventory/consume", { method: "POST", body: JSON.stringify({ facility_id: Number(document.getElementById("md-fac").value), medicine_id: Number(document.getElementById("md-med").value), quantity: Number(document.getElementById("md-qty").value) }) });
      closeModal(); showToast(`Dispensed ${res.dispensed_quantity} units of ${res.medicine_name}.`); await refreshDashboard();
    } catch (err) { showToast(err.message, true); }
  });
}

/** Open manual transfer modal with live guardrail pre-flight validation. */
function openCustomTransferModal() {
  const d = state.dashboard;
  const usable = d.expiry_batches.filter((b) => b.quantity > 0 && b.days_until_expiry > 0);
  openModal("Manual Inter-Facility Transfer", `<form id="modal-xfer-form" class="modal-form">
    <div class="field"><label for="mx-batch">Source Batch</label><select id="mx-batch">${usable.map((b) => `<option value="${b.batch_id}" data-fac="${b.facility_id}" data-med="${b.medicine_id}">${esc(b.facility_code)} · ${esc(b.medicine_name)} · ${esc(b.batch_code)} (${b.quantity} avail)</option>`).join("")}</select></div>
    <div class="field"><label for="mx-tgt">Target Facility</label><select id="mx-tgt">${d.facilities.map((f) => `<option value="${f.id}">${esc(f.name)}</option>`).join("")}</select></div>
    <div class="field"><label for="mx-qty">Quantity</label><input id="mx-qty" type="number" step="1" min="1" required aria-required="true" value="5" /></div>
    <div id="mx-guardrails" class="muted-note" style="background:var(--surface); padding:10px; border-radius:8px; border:1px solid var(--border);" role="status" aria-live="polite">Checking guardrails...</div>
    <div class="field"><label for="mx-rat">Rationale</label><input id="mx-rat" required aria-required="true" value="Manual coordinator transfer" /></div>
    <button id="mx-submit" type="submit" class="btn btn-accent">Approve &amp; Dispatch</button>
  </form>`);
  const runCheck = debounce(async () => {
    const sel = document.getElementById("mx-batch"), opt = sel.options[sel.selectedIndex], box = document.getElementById("mx-guardrails"), btn = document.getElementById("mx-submit");
    if (!opt) return;
    try {
      const check = await apiRequest("/api/transfers/validate", { method: "POST", body: JSON.stringify({ source_facility_id: Number(opt.dataset.fac), target_facility_id: Number(document.getElementById("mx-tgt").value), medicine_id: Number(opt.dataset.med), source_batch_id: Number(sel.value), quantity: Number(document.getElementById("mx-qty").value || 1) }) });
      if (!check.found && check.block_reasons?.length) { renderHtmlFragment(box, `<span style="color:#fca5a5;">${esc(check.block_reasons[0])}</span>`); btn.disabled = true; return; }
      const html = [`<div><strong>Viability:</strong> ${esc(check.viability_reason)}</div>`, `<div><strong>Donor Shield:</strong> ${esc(check.donor_shield_reason)}</div>`, `<div><strong>Cold-Chain:</strong> ${esc(check.cold_chain_reason)}</div>`];
      if (!check.can_dispatch) html.push(`<div style="color:#fca5a5; margin-top:4px;"><strong>Transfer Blocked:</strong> ${esc(check.block_reasons.join(" | "))}</div>`);
      renderHtmlFragment(box, html.join(""));
      btn.disabled = !check.can_dispatch;
    } catch (err) { box.textContent = err.message; }
  }, 120);
  ["mx-batch", "mx-tgt", "mx-qty"].forEach((id) => { document.getElementById(id).addEventListener("change", runCheck); document.getElementById(id).addEventListener("input", runCheck); });
  runCheck();
  document.getElementById("modal-xfer-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const sel = document.getElementById("mx-batch"), opt = sel.options[sel.selectedIndex];
    try {
      const res = await apiRequest("/api/transfers/approve", { method: "POST", body: JSON.stringify({ source_facility_id: Number(opt.dataset.fac), target_facility_id: Number(document.getElementById("mx-tgt").value), medicine_id: Number(opt.dataset.med), source_batch_id: Number(sel.value), quantity: Number(document.getElementById("mx-qty").value), rationale: document.getElementById("mx-rat").value.trim() }) });
      closeModal(); showToast(`Dispatched ${res.quantity} units to ${res.target_facility_name}.`); await refreshDashboard();
    } catch (err) { showToast(err.message, true); }
  });
}

/** Open modal to schedule upcoming surgical, maternity, or chronic demand. */
function openAdmissionModal() {
  const d = state.dashboard;
  openModal("Schedule Surgery / Ward Admission", `<form id="modal-adm-form" class="modal-form">
    <div class="field"><label for="ma-fac">Facility</label><select id="ma-fac">${d.facilities.map((f) => `<option value="${f.id}">${esc(f.name)}</option>`).join("")}</select></div>
    <div class="field"><label for="ma-med">Medicine</label><select id="ma-med">${d.medicines.map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join("")}</select></div>
    <div class="field-row">
      <div class="field"><label for="ma-type">Event Type</label><select id="ma-type"><option value="SURGERY">SURGERY</option><option value="MATERNITY">MATERNITY</option><option value="CHRONIC_CYCLE">CHRONIC_CYCLE</option></select></div>
      <div class="field"><label for="ma-pts">Patients</label><input id="ma-pts" type="number" min="1" required aria-required="true" value="10" /></div>
    </div>
    <div class="field-row">
      <div class="field"><label for="ma-units">Extra Units / Patient</label><input id="ma-units" type="number" step="0.5" min="0.5" required aria-required="true" value="2" /></div>
      <div class="field"><label for="ma-days">Days Ahead</label><input id="ma-days" type="number" min="1" required aria-required="true" value="4" /></div>
    </div>
    <button type="submit" class="btn btn-primary">Save Scheduled Demand</button>
  </form>`);
  document.getElementById("modal-adm-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiRequest("/api/admissions", { method: "POST", body: JSON.stringify({ facility_id: Number(document.getElementById("ma-fac").value), medicine_id: Number(document.getElementById("ma-med").value), event_type: document.getElementById("ma-type").value, patient_count: Number(document.getElementById("ma-pts").value), extra_units_per_patient: Number(document.getElementById("ma-units").value), scheduled_days_ahead: Number(document.getElementById("ma-days").value) }) });
      closeModal(); showToast("Scheduled clinical demand added."); await refreshDashboard();
    } catch (err) { showToast(err.message, true); }
  });
}

/** Download a digital transfer challan text file for a dispatched transfer. */
async function downloadChallan(tid) {
  try {
    const ch = (await apiRequest(`/api/transfers/${tid}/challan`)).challan;
    const text = [
      "MEDPULSE AI — DIGITAL TRANSFER CHALLAN",
      `Challan No: ${ch.challan_number || `CHLN-${ch.id}`}`,
      `Medicine: ${ch.medicine_name} (${ch.medicine_code})`,
      `Batch: ${ch.batch_code} | Exp: ${ch.expiry_date} | Qty: ${ch.quantity} ${ch.unit}`,
      `From: ${ch.source_facility_name} (${ch.source_staff})`,
      `To: ${ch.target_facility_name} (${ch.target_staff})`,
      `Approved By: ${ch.approved_by_name} (${ch.approved_by_role})`,
      `Coordinator Sign-Off: ${ch.coordinator_name || "Pending"}`,
    ].join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    a.download = `${ch.challan_number || `challan-${tid}`}.txt`;
    a.click();
    showToast(`Downloaded ${a.download}`);
  } catch (err) { showToast(err.message, true); }
}

/** Open modal to update a facility medicine's daily consumption rate. */
function openEditRateModal(raw) {
  const [fid, mid, curr] = raw.split(":");
  openModal("Update Daily Consumption Rate", `<form id="modal-rate-form" class="modal-form"><div class="field"><label for="mr-val">New Daily Consumption Rate (units/day)</label><input id="mr-val" type="number" step="0.05" min="0" required aria-required="true" value="${curr}" /></div><button type="submit" class="btn btn-primary">Save Rate &amp; Recalculate</button></form>`);
  document.getElementById("modal-rate-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await apiRequest("/api/inventory/consumption-rate", { method: "PATCH", body: JSON.stringify({ facility_id: Number(fid), medicine_id: Number(mid), daily_consumption_rate: Number(document.getElementById("mr-val").value) }) });
      closeModal();
      showToast("Consumption rate updated.");
      await refreshDashboard();
    } catch (err) { showToast(err.message, true); }
  });
}

const DELEGATED_ACTIONS = [
  ["[data-coord-signoff]", async (el) => { const res = await apiRequest(`/api/transfers/${Number(el.dataset.coordSignoff)}/coordinator-signoff`, { method: "POST" }); showToast(`Dual-tier sign-off recorded by ${res.coordinator_approved_by}.`); }],
  ["[data-toggle-route]", async (el) => { const [id, st] = el.dataset.toggleRoute.split(":"); await apiRequest(`/api/routes/${id}/disruption`, { method: "PATCH", body: JSON.stringify({ is_disrupted: st === "1", disruption_reason: "Monsoon Highway Flooding" }) }); showToast(st === "1" ? "Route marked disrupted — rerouter active." : "Route restored."); }],
  ["[data-thermal]", async (el) => { const [fid, fs, ft, at, hw] = el.dataset.thermal.split(":"); await apiRequest(`/api/facilities/${fid}/thermal`, { method: "PATCH", body: JSON.stringify({ fridge_status: fs, fridge_temp_c: Number(ft), ambient_temp_c: Number(at), heatwave_alert: hw === "1" }) }); showToast(`Updated facility thermal status to ${fs}.`); }],
  ["[data-toggle-surge]", async (el) => { const [sid, act] = el.dataset.toggleSurge.split(":"); await apiRequest(`/api/surges/${sid}`, { method: "PATCH", body: JSON.stringify({ is_active: act === "1" }) }); showToast("Outbreak surge forecast updated."); }],
  ["[data-approve-swap]", async (el) => { const idx = Number(el.dataset.approveSwap), sw = state.dashboard.substitutions[idx], notes = document.getElementById(`swap-notes-${idx}`)?.value?.trim() || sw.pharmacist_signoff_notes; const res = await apiRequest("/api/substitutions/approve", { method: "POST", body: JSON.stringify({ facility_id: sw.facility_id, primary_medicine_id: sw.primary_medicine_id, substitute_medicine_id: sw.substitute_medicine_id, primary_quantity_equivalent: sw.recommended_primary_equivalent, pharmacist_notes: notes }) }); showToast(`Clinical Swap #${res.swap_id} approved.`); }],
  ["[data-approve-rec]", async (el) => { const r = state.dashboard.transfer_recommendations[Number(el.dataset.approveRec)]; const res = await apiRequest("/api/transfers/approve", { method: "POST", body: JSON.stringify({ source_facility_id: r.source_facility_id, target_facility_id: r.target_facility_id, medicine_id: r.medicine_id, source_batch_id: r.source_batch_id, quantity: r.recommended_quantity, rationale: r.rationale }) }); showToast(`Dispatched ${res.quantity} ${r.unit} of ${res.medicine_name} to ${res.target_facility_name}.`); }],
  ["[data-approve-po]", async (el) => { const p = state.dashboard.procurement_plan[Number(el.dataset.approvePo)]; const res = await apiRequest("/api/procurement/order", { method: "POST", body: JSON.stringify({ facility_id: p.facility_id, medicine_id: p.medicine_id, quantity: p.recommended_order_qty, rationale: `ROP replenishment: ${p.current_stock} <= ${p.reorder_point}` }) }); showToast(`PO #${res.order_id} approved for ${res.facility_name}.`); }],
  ["[data-receive-po]", async (el) => { const res = await apiRequest(`/api/procurement/${Number(el.dataset.receivePo)}/receive`, { method: "POST" }); showToast(`PO #${res.order_id} received into batch ${res.batch_code}.`); }],
  ["[data-ai-action]", async (el) => { const kind = el.dataset.aiAction, payload = JSON.parse(el.dataset.payload); const res = await apiRequest(kind === "TRANSFER" ? "/api/transfers/approve" : "/api/procurement/order", { method: "POST", body: JSON.stringify(payload) }); showToast(kind === "TRANSFER" ? `AI Transfer Dispatched: ${res.quantity} units.` : `AI Purchase Order #${res.order_id} approved.`); }],
];

/** Handle delegated action clicks across dashboard cards and ledgers. */
async function handleDelegatedClick(e) {
  const gotoBtn = e.target.closest("[data-goto]");
  if (gotoBtn) { switchView(gotoBtn.dataset.goto); return; }
  const facCard = e.target.closest("[data-facility-card]");
  if (facCard) { state.selectedFacilityId = state.selectedFacilityId === facCard.dataset.facilityCard ? "" : facCard.dataset.facilityCard; await refreshDashboard(); return; }
  const challanBtn = e.target.closest("[data-download-challan]");
  if (challanBtn) { await downloadChallan(Number(challanBtn.dataset.downloadChallan)); return; }
  for (const [sel, fn] of DELEGATED_ACTIONS) {
    const target = e.target.closest(sel);
    if (target) { try { await fn(target); await refreshDashboard(); } catch (err) { showToast(err.message, true); } return; }
  }
  if (e.target.id === "sd-apply-btn") {
    try { await apiRequest(`/api/medicines/${Number(document.getElementById("sd-med").value)}/delay`, { method: "PATCH", body: JSON.stringify({ supplier_delay_days: Number(document.getElementById("sd-days").value) }) }); showToast("Supplier delay shift applied."); await refreshDashboard(); } catch (err) { showToast(err.message, true); }
  } else if (e.target.closest("[data-edit-rate]")) {
    openEditRateModal(e.target.closest("[data-edit-rate]").dataset.editRate);
  }
}

/** Enter authenticated dashboard view. */
async function handleEnterApp(user) {
  state.user = user;
  state.selectedFacilityId = user.preferences?.default_facility_id ? String(user.preferences.default_facility_id) : "";
  document.getElementById("auth-screen").classList.add("hidden");
  document.getElementById("app-screen").classList.remove("hidden");
  renderUserChrome();
  await refreshDashboard();
}

/** Wire all static DOM controls and keyboard handlers. */
function wireAppEvents() {
  initA11yKeyboardHandlers();
  document.getElementById("sidebar-nav").addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) switchView(b.dataset.view); });
  document.body.addEventListener("click", handleDelegatedClick);
  document.getElementById("facility-filter").addEventListener("change", async (e) => { state.selectedFacilityId = e.target.value; await refreshDashboard(); });
  document.getElementById("stockout-search").addEventListener("input", debounce((e) => { state.stockoutSearch = e.target.value; renderStockoutsTable(state.dashboard, state); }, 150));
  document.getElementById("stockout-severity-filter").addEventListener("change", (e) => { state.stockoutSeverity = e.target.value; renderStockoutsTable(state.dashboard, state); });
  document.getElementById("stockout-ven-filter").addEventListener("change", (e) => { state.stockoutVen = e.target.value; renderStockoutsTable(state.dashboard, state); });
  document.getElementById("refresh-btn").addEventListener("click", refreshDashboard);
  document.getElementById("logout-btn").addEventListener("click", () => { clearToken(); state.user = null; state.dashboard = null; document.getElementById("app-screen").classList.add("hidden"); document.getElementById("auth-screen").classList.remove("hidden"); });
  document.getElementById("open-batch-btn").addEventListener("click", openReceiveBatchModal);
  document.getElementById("open-dispense-btn").addEventListener("click", openDispenseModal);
  document.getElementById("open-custom-transfer-btn").addEventListener("click", openCustomTransferModal);
  document.getElementById("open-admission-btn").addEventListener("click", openAdmissionModal);
  document.getElementById("modal-close-btn").addEventListener("click", closeModal);
  document.getElementById("preferences-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      state.user = await apiRequest("/api/auth/preferences", { method: "PATCH", body: JSON.stringify({ critical_days: Number(document.getElementById("pref-critical-days").value), warning_days: Number(document.getElementById("pref-warning-days").value), expiry_window_days: Number(document.getElementById("pref-expiry-window").value), compact_view: document.getElementById("pref-compact-view").checked }) });
      renderUserChrome(); await refreshDashboard(); showToast("User preferences saved to SQLite.");
    } catch (err) { showToast(err.message, true); }
  });
}

(async function bootstrap() {
  initAuthHandlers(handleEnterApp);
  wireAppEvents();
  await loadAuthMetadata();
  const user = await restoreSession();
  if (user) await handleEnterApp(user);
})();
