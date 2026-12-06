/** Modular DOM renderers for MedPulse AI dashboard views using DocumentFragment batching. */

import { esc, renderHtmlFragment } from "./a11y.js";
import { renderRunwayChart } from "./charts.js";

/** @param {string} venClass @param {string} venLabel */
export function venPill(venClass, venLabel) {
  const c = (venClass || "E").toUpperCase();
  const cls = c === "V" ? "pill-ven-v" : c === "N" ? "pill-ven-n" : "pill-ven-e";
  return `<span class="pill ${cls}">${esc(c)} · ${esc(venLabel || c)}</span>`;
}

/** @param {boolean} req @param {string} tempRange */
export function coldChainBadge(req, tempRange) {
  if (!req) return "";
  return `<span class="pill pill-cold"><span aria-hidden="true">❄</span> ${esc(tempRange || "2°C–8°C")}</span>`;
}

/** @param {string} sev */
export function severityPill(sev) {
  if (["CRITICAL", "AT_RISK_HIGH", "EXPIRED", "ORDER_REQUIRED"].includes(sev)) {
    return `<span class="pill pill-critical">${esc(sev.replace(/_/g, " "))}</span>`;
  }
  if (["WARNING", "AT_RISK_EXCESS", "EXPIRING_SOON", "PO_IN_TRANSIT"].includes(sev)) {
    return `<span class="pill pill-warning">${esc(sev.replace(/_/g, " "))}</span>`;
  }
  if (["COVERED_BY_TRANSFER", "FEFO_SALVAGE"].includes(sev)) {
    return `<span class="pill pill-info">${esc(sev.replace(/_/g, " "))}</span>`;
  }
  return `<span class="pill pill-healthy">${esc(sev.replace(/_/g, " "))}</span>`;
}

/** Render AI Decision Intelligence causal card HTML. */
export function renderAiCardHtml(ins, compact = false) {
  let actionHtml = "";
  if (ins.action_type === "TRANSFER") {
    actionHtml = `<button class="btn btn-accent btn-sm" data-ai-action="TRANSFER" data-payload='${esc(JSON.stringify(ins.action_payload))}' type="button">${esc(ins.action_label)}</button>`;
  } else if (ins.action_type === "PROCURE") {
    actionHtml = `<button class="btn btn-primary btn-sm" data-ai-action="PROCURE" data-payload='${esc(JSON.stringify(ins.action_payload))}' type="button">${esc(ins.action_label)}</button>`;
  }
  return `
    <article class="ai-card">
      <div class="ai-card-header">
        <div>${venPill(ins.ven_class, ins.ven_label)} ${severityPill(ins.severity)} ${coldChainBadge(ins.requires_cold_chain, "2°C–8°C")}<span class="ai-card-title" style="margin-left:8px;">${esc(ins.title)}</span></div>
        ${actionHtml}
      </div>
      <div class="ai-triad" style="${compact ? "grid-template-columns:1fr;" : ""}">
        <div class="ai-block"><span class="ai-block-label ai-why">WHY (Causal Root)</span><div>${esc(ins.why)}</div></div>
        <div class="ai-block"><span class="ai-block-label ai-which">WHICH (Facilities &amp; Staff)</span><div>${esc(ins.which)}</div></div>
        <div class="ai-block"><span class="ai-block-label ai-how">HOW (Risk Reduction)</span><div>${esc(ins.how)}</div></div>
      </div>
    </article>`;
}

/** Render Command Center overview KPIs, facility cards, chart, and AI feed. */
export function renderOverview(d, state) {
  const k = d.kpis;
  renderHtmlFragment(document.getElementById("kpi-strip"), `
    <div class="kpi-card"><div class="kpi-label">Critical Stockouts</div><div class="kpi-value" style="color:${k.critical_stockouts > 0 ? "#fca5a5" : "#6ee7b7"}">${k.critical_stockouts}</div><div class="kpi-sub">${k.warning_stockouts} warning · ${k.total_usable_units.toLocaleString()} usable units</div></div>
    <div class="kpi-card"><div class="kpi-label">At-Risk Expiry Units</div><div class="kpi-value" style="color:${k.at_risk_expiry_units > 0 ? "#fcd34d" : "#6ee7b7"}">${k.at_risk_expiry_units}</div><div class="kpi-sub">₹${k.at_risk_expiry_value_inr.toLocaleString()} potential expiry loss</div></div>
    <div class="kpi-card"><div class="kpi-label">Smart Redistribution</div><div class="kpi-value" style="color:#7dd3fc">${k.recommended_transfers}</div><div class="kpi-sub">${k.salvageable_expiry_units} expiry units salvageable · ${k.completed_transfers_count} dispatched</div></div>
    <div class="kpi-card"><div class="kpi-label">Net Procurement Needed</div><div class="kpi-value">${k.procurement_orders_needed}</div><div class="kpi-sub">Est. ₹${k.procurement_estimated_inr.toLocaleString()} after transfer offset</div></div>
  `);
  renderHtmlFragment(document.getElementById("facility-cards"), d.facilities.map((f) => {
    const sel = String(f.id) === String(state.selectedFacilityId);
    return `<div class="facility-card ${sel ? "selected" : ""}" data-facility-card="${f.id}" role="button" tabindex="0" aria-pressed="${sel}">
      <div style="display:flex; justify-content:space-between; align-items:center;"><span class="pill pill-neutral">${esc(f.code)}</span>${f.critical_count > 0 ? `<span class="pill pill-critical">${f.critical_count} Critical</span>` : `<span class="pill pill-healthy">Stable</span>`}</div>
      <h3>${esc(f.name)}</h3><div class="facility-staff">${esc(f.lead_staff_role)}: ${esc(f.lead_staff_name)}</div>
      <div class="facility-stats"><span>Stock: <strong>${f.total_units}</strong></span><span>At-Risk Exp: <strong>${f.at_risk_expiry_units}</strong></span></div>
    </div>`;
  }).join(""));
  renderRunwayChart(document.getElementById("runway-chart"), d.stockouts, state.user.preferences.critical_days, state.user.preferences.warning_days);
  renderHtmlFragment(document.getElementById("overview-ai-feed"), d.ai_insights.slice(0, 3).map((ins) => renderAiCardHtml(ins, true)).join("") || `<p class="muted-note">All supply lines balanced.</p>`);
}

/** Render filtered Predictive Stockout Watchlist table. */
export function renderStockoutsTable(d, state) {
  if (!d) return;
  const q = state.stockoutSearch.toLowerCase();
  const rows = d.stockouts.filter((s) => {
    if (state.stockoutSeverity !== "ALL" && s.severity !== state.stockoutSeverity) return false;
    if (state.stockoutVen !== "ALL" && (s.ven_class || "E") !== state.stockoutVen) return false;
    return !q || `${s.facility_name} ${s.staff_name} ${s.medicine_name} ${s.medicine_code}`.toLowerCase().includes(q);
  });
  renderHtmlFragment(document.getElementById("stockouts-tbody"), rows.map((s) => {
    const pct = s.days_to_stockout === null ? 100 : Math.min(100, (s.days_to_stockout / 30) * 100);
    const col = s.severity === "CRITICAL" ? "#ef4444" : s.severity === "WARNING" ? "#f59e0b" : "#10b981";
    return `<tr>
      <td><strong>${esc(s.facility_name)}</strong><br/><span class="muted-note">${esc(s.staff_role)}: ${esc(s.staff_name)}</span></td>
      <td><strong>${esc(s.medicine_name)}</strong><br/>${venPill(s.ven_class, s.ven_label)} ${coldChainBadge(s.requires_cold_chain, s.storage_temp_range)}</td>
      <td><strong>${s.current_stock}</strong> ${esc(s.unit)}</td>
      <td>${s.daily_consumption_rate} ${esc(s.unit)}/d</td>
      <td><div class="runway-bar-wrap"><div class="runway-bar" aria-hidden="true"><div class="runway-fill" style="width:${pct}%; background:${col}"></div></div><strong class="mono">${s.days_to_stockout === null ? "∞" : `${s.days_to_stockout}d`}</strong></div></td>
      <td class="mono muted-note">${esc(s.projected_stockout_date || "—")}</td>
      <td>${severityPill(s.severity)}</td>
      <td><button class="btn btn-outline btn-sm" data-edit-rate="${s.facility_id}:${s.medicine_id}:${s.daily_consumption_rate}" type="button" aria-label="Edit burn rate for ${esc(s.medicine_name)} at ${esc(s.facility_name)}">Edit Rate</button></td>
    </tr>`;
  }).join(""));
}

/** Render FEFO Expiry, Smart Redistribution, Routes, and Safe Swaps sections. */
export function renderOperationsViews(d) {
  const k = d.kpis;
  renderHtmlFragment(document.getElementById("expiry-summary-banner"), `<div><strong>FEFO Expiry Risk Summary:</strong> ${k.at_risk_expiry_units} total units will expire before local consumption.</div><span class="pill pill-warning">Potential Waste Exposure: ₹${k.at_risk_expiry_value_inr.toLocaleString()}</span>`);
  renderHtmlFragment(document.getElementById("expiry-tbody"), d.expiry_batches.map((b) => `<tr>
    <td class="mono">${esc(b.batch_code)}</td><td>${esc(b.facility_name)}</td>
    <td><strong>${esc(b.medicine_name)}</strong><br/>${venPill(b.ven_class, b.ven_label)} ${coldChainBadge(b.requires_cold_chain, b.storage_temp_range)}</td>
    <td>${b.quantity} ${esc(b.unit)}</td><td class="mono">${esc(b.expiry_date)}</td><td>${b.days_until_expiry}d</td>
    <td>${b.expected_consumed_before_expiry} ${esc(b.unit)}</td>
    <td><strong style="color:${b.at_risk_expiry_units > 0 ? "#fcd34d" : "#6ee7b7"}">${b.at_risk_expiry_units}</strong></td>
    <td>₹${b.at_risk_value_inr.toLocaleString()}</td><td>${severityPill(b.status)}</td>
  </tr>`).join(""));

  renderHtmlFragment(document.getElementById("transfer-recs-list"), d.transfer_recommendations.length ? d.transfer_recommendations.map((r, idx) => `
    <div class="rec-card">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
        <div><span class="mono" style="color:#7dd3fc;">${esc(r.recommendation_id)} · ${esc(r.medicine_name)}</span> ${venPill(r.ven_class, r.ven_label)} ${coldChainBadge(r.requires_cold_chain, r.storage_temp_range)}</div>
        ${severityPill(r.priority_type)}
      </div>
      <div class="rec-route">
        <div><strong>${esc(r.source_facility_name)}</strong><br/><span class="muted-note">${esc(r.source_staff_name)} · Batch ${esc(r.source_batch_code)}</span></div>
        <div style="font-weight:800; color:#5eead4;">→ ${r.recommended_quantity} ${esc(r.unit)} →</div>
        <div style="text-align:right;"><strong>${esc(r.target_facility_name)}</strong><br/><span class="muted-note">${esc(r.target_staff_name)}</span></div>
      </div>
      <div class="guardrail-strip">
        <div class="guardrail-box ok"><strong>Shelf-Life Viability</strong><span>${r.usable_units}/${r.recommended_quantity} usable · ${r.transit_hours}h transit</span></div>
        <div class="guardrail-box ok"><strong>Donor Safety Shield</strong><span>Buffer ${r.donor_days_before}d → ${r.donor_days_after}d (≥ ${r.donor_min_buffer_days}d)</span></div>
        <div class="guardrail-box ok"><strong>Thermal Guardrail</strong><span>${r.requires_cold_chain ? `<span aria-hidden="true">❄</span> 2°C–8°C Verified` : "Ambient (15°C–25°C)"}</span></div>
      </div>
      <div class="rec-metrics"><span>Runway: <strong>${r.target_days_before}d → ${r.target_days_after}d</strong></span><span>Expiry Saved: <strong>${r.expiry_units_saved} ${esc(r.unit)}</strong></span></div>
      <p class="muted-note">${esc(r.rationale)}</p>
      <button class="btn btn-accent btn-sm" data-approve-rec="${idx}" type="button">Approve &amp; Dispatch ${r.recommended_quantity} ${esc(r.unit)}</button>
    </div>`).join("") : `<p class="muted-note">No redistribution transfers needed for the selected scope.</p>`);

  renderHtmlFragment(document.getElementById("transfers-history-tbody"), d.recent_transfers.length ? d.recent_transfers.map((t) => `<tr>
    <td class="mono">#${t.id}</td>
    <td><strong>${esc(t.medicine_name)}</strong> ${venPill(t.ven_class, t.ven_class)}<br/><span class="mono muted-note">${esc(t.batch_code)} (exp ${esc(t.expiry_date)})</span></td>
    <td>${esc(t.source_facility_name)} → ${esc(t.target_facility_name)}</td>
    <td><strong>${t.quantity} ${esc(t.unit)}</strong><br/><span class="muted-note">Usable: ${t.usable_units || t.quantity}</span></td>
    <td>${t.donor_days_before ? `${t.donor_days_before}d → ${t.donor_days_after}d` : `+${t.days_gained_target}d`}</td>
    <td>${t.requires_cold_chain ? (t.cold_chain_verified ? `<span class="pill pill-cold"><span aria-hidden="true">❄</span> Verified</span>` : `<span class="pill pill-critical">Blocked</span>`) : `<span class="pill pill-neutral">Ambient</span>`}</td>
    <td>${esc(t.approved_by_name)}<br/><span class="muted-note">${esc(t.approved_by_role)}</span></td>
    <td class="mono muted-note">${esc(t.challan_number || `#${t.id}`)}<div style="margin-top:4px; display:flex; gap:4px; flex-wrap:wrap;"><button class="btn btn-outline btn-sm" data-download-challan="${t.id}" type="button">Challan</button>${t.coordinator_approved_by_id ? `<span class="pill pill-healthy">2-Tier Signed</span>` : `<button class="btn btn-primary btn-sm" data-coord-signoff="${t.id}" type="button">Sign-Off</button>`}</div></td>
  </tr>`).join("") : `<tr><td colspan="8" class="muted-note">No transfers dispatched yet.</td></tr>`);

  renderHtmlFragment(document.getElementById("routes-tbody"), (d.routes || []).map((rt) => `<tr>
    <td><strong>${esc(rt.source_code)}</strong> (${esc(rt.source_name)}) → <strong>${esc(rt.target_code)}</strong> (${esc(rt.target_name)})</td>
    <td>${rt.distance_km} km</td><td>${rt.transit_hours}h (${rt.transit_days}d)</td>
    <td>${rt.cold_chain_capable ? `<span class="pill pill-cold"><span aria-hidden="true">❄</span> 2°C–8°C Ready</span>` : `<span class="pill pill-critical">No Reefer</span>`}</td>
    <td>${rt.insulated_box_holdover_hours}h</td>
    <td>${rt.is_disrupted ? `<span class="pill pill-critical"><span aria-hidden="true">⛔</span> ${esc(rt.disruption_reason || "Disrupted")}</span>` : `<span class="muted-note">${esc(rt.route_notes)}</span>`} <button class="btn btn-outline btn-sm" data-toggle-route="${rt.id}:${rt.is_disrupted ? 0 : 1}" type="button">${rt.is_disrupted ? "Restore" : "Simulate Flood"}</button></td>
  </tr>`).join(""));

  renderHtmlFragment(document.getElementById("swaps-list"), (d.substitutions || []).length ? d.substitutions.map((sw, idx) => `
    <div class="rec-card">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;"><div><span class="mono" style="color:#fcd34d;">${esc(sw.facility_code)} · ${esc(sw.facility_name)}</span> ${venPill(sw.ven_class, sw.ven_label)}</div><span class="pill pill-critical">${sw.primary_days_to_stockout}d left (&lt; 5d)</span></div>
      <div class="rec-route"><div><strong>${esc(sw.primary_medicine_name)}</strong><br/><span class="muted-note">${sw.primary_stock} ${esc(sw.primary_unit)} left</span></div><div style="font-weight:800; color:#fcd34d;">⇄ ${sw.conversion_ratio}:1 ⇄</div><div style="text-align:right;"><strong>${esc(sw.substitute_medicine_name)}</strong><br/><span class="muted-note">${sw.substitute_available_stock} ${esc(sw.substitute_unit)} on hand</span></div></div>
      <div class="rec-metrics"><span>Rule: <strong>${esc(sw.dose_rule)}</strong></span><span>Allocate: <strong>${sw.recommended_substitute_quantity} ${esc(sw.substitute_unit)}</strong></span></div>
      <div class="field"><label for="swap-notes-${idx}">Pharmacist Sign-Off Notes</label><input id="swap-notes-${idx}" type="text" aria-describedby="swap-hint-${idx}" value="${esc(sw.pharmacist_signoff_notes)}" /><span id="swap-hint-${idx}" class="sr-only">Clinical verification notes for ${esc(sw.substitute_medicine_name)}</span></div>
      <button class="btn btn-primary btn-sm" data-approve-swap="${idx}" type="button">Approve Clinical Swap (${sw.recommended_substitute_quantity} ${esc(sw.substitute_unit)})</button>
    </div>`).join("") : `<p class="muted-note">No &lt; 5-day transfer-blocked stockouts requiring substitution.</p>`);

  renderHtmlFragment(document.getElementById("swaps-history-tbody"), (d.substitution_history || []).length ? d.substitution_history.map((sh) => `<tr>
    <td class="mono">#${sh.id}</td><td>${esc(sh.facility_name)}</td><td>${esc(sh.primary_medicine_name)} → <strong>${esc(sh.substitute_medicine_name)}</strong></td>
    <td>${sh.substitute_quantity_allocated} ${esc(sh.substitute_unit)}</td><td class="muted-note">${esc(sh.dose_rule)}</td>
    <td>${esc(sh.pharmacist_notes)}</td><td>${esc(sh.approved_by_name)}<br/><span class="muted-note">${esc(sh.approved_by_role)}</span></td>
  </tr>`).join("") : `<tr><td colspan="7" class="muted-note">No clinical substitutions approved yet.</td></tr>`);
}

/** Render Resilience, Governance, Procurement, AI Intel, and Audit views. */
export function renderGovernanceAndPlanning(d) {
  renderHtmlFragment(document.getElementById("spoilage-alerts-list"), (d.spoilage_alerts || []).length ? d.spoilage_alerts.map((al) => `
    <div class="rec-card">
      <div style="display:flex; justify-content:space-between; align-items:center;"><strong>${esc(al.facility_code)} · ${esc(al.facility_name)}</strong>${severityPill(al.risk_level)}</div>
      <div class="rec-metrics"><span>Fridge: <strong>${esc(al.fridge_status)} (${al.fridge_temp_c}°C)</strong></span><span>Ambient: <strong>${al.ambient_temp_c}°C</strong> ${al.heatwave_alert ? '<span aria-hidden="true">🔥</span> Heatwave' : ""}</span><span>At-Risk 2°C–8°C: <strong>${al.at_risk_spoilage_units} units</strong></span></div>
      <p class="muted-note">${esc(al.recommended_action)}</p>
      <div style="display:flex; gap:8px;"><button class="btn btn-outline btn-sm" data-thermal="${al.facility_id}:BROKEN:12.5:40.0:1" type="button">Simulate Broken Fridge</button><button class="btn btn-accent btn-sm" data-thermal="${al.facility_id}:HEALTHY:4.2:30.0:0" type="button">Restore Healthy</button></div>
    </div>`).join("") : `<p class="muted-note">All hospital cold-storage fridges are healthy.</p>`);

  renderHtmlFragment(document.getElementById("milk-run-list"), (d.milk_run_bundles || []).length ? d.milk_run_bundles.map((b) => `
    <div class="rec-card">
      <div style="display:flex; justify-content:space-between; align-items:center;"><span class="mono" style="color:#5eead4;">${esc(b.bundle_id)} · ${esc(b.donor_facility_name)}</span><span class="pill pill-healthy">Saves ₹${b.transport_cost_saved_inr.toLocaleString()}</span></div>
      <div class="rec-route"><strong>Tour: ${esc(b.route_sequence)}</strong><span>${b.stop_count} stops · ${b.total_units} units</span></div>
      <div class="rec-metrics"><span>Separate: <strong>${b.separate_trips_distance_km} km</strong></span><span>Milk-Run: <strong>${b.milk_run_distance_km} km</strong></span><span>Saved: <strong>${b.distance_saved_km} km</strong></span></div>
    </div>`).join("") : `<p class="muted-note">No multi-stop milk-run bundles available.</p>`);

  renderHtmlFragment(document.getElementById("surges-list"), (d.surges || []).map((sg) => `
    <div class="ai-card" style="padding:12px;"><div class="ai-card-header"><div><strong>${esc(sg.name)}</strong> <span class="pill ${sg.is_active ? "pill-critical" : "pill-neutral"}">${sg.is_active ? `ACTIVE (${sg.demand_multiplier}x)` : `Inactive (${sg.demand_multiplier}x)`}</span></div><button class="btn ${sg.is_active ? "btn-outline" : "btn-primary"} btn-sm" data-toggle-surge="${sg.id}:${sg.is_active ? 0 : 1}" type="button">${sg.is_active ? "Deactivate" : "Activate Surge"}</button></div><p class="muted-note">${esc(sg.notes)}</p></div>`).join(""));

  renderHtmlFragment(document.getElementById("admissions-tbody"), (d.admissions || []).length ? d.admissions.map((ad) => `<tr>
    <td>${esc(ad.facility_code)}</td><td><strong>${esc(ad.medicine_name)}</strong></td><td><span class="pill pill-info">${esc(ad.event_type)}</span></td>
    <td>${ad.patient_count} (+${(ad.patient_count * ad.extra_units_per_patient).toFixed(0)} ${esc(ad.unit)})</td><td>${ad.scheduled_days_ahead}d</td>
  </tr>`).join("") : `<tr><td colspan="5" class="muted-note">No upcoming scheduled admissions.</td></tr>`);

  if (d.counterfactual) {
    const cf = d.counterfactual;
    renderHtmlFragment(document.getElementById("counterfactual-box"), `
      <div class="rec-card" style="border-color:rgba(239,68,68,0.4);"><strong style="color:#fca5a5;">Without MedPulse AI (Baseline Do-Nothing)</strong><div class="rec-metrics"><span>Critical Stockouts: <strong>${cf.without_medpulse.critical_stockouts}</strong></span><span>Expiry Exposure: <strong>₹${cf.without_medpulse.expiry_waste_exposure_inr.toLocaleString()}</strong></span><span>Spoilage Exposure: <strong>₹${cf.without_medpulse.spoilage_exposure_inr.toLocaleString()}</strong></span></div></div>
      <div class="rec-card" style="border-color:rgba(16,185,129,0.45);"><strong style="color:#6ee7b7;">With MedPulse AI (Active Intelligence)</strong><div class="rec-metrics"><span>Runway Protected: <strong>+${cf.with_medpulse.stockout_days_protected}d</strong></span><span>Expiry Salvaged: <strong>${cf.with_medpulse.expiry_units_salvaged} units</strong></span><span>Total Value Protected: <strong>₹${cf.with_medpulse.total_value_protected_inr.toLocaleString()}</strong></span></div></div>
    `);
  }
  renderHtmlFragment(document.getElementById("anomalies-list"), (d.diversion_anomalies || []).length ? d.diversion_anomalies.map((an) => `<div class="ai-card" style="padding:12px;"><div class="ai-card-header"><strong>${esc(an.facility_name)} · ${esc(an.medicine_name)}</strong>${severityPill(an.severity)}</div><p class="muted-note">${esc(an.summary)}</p></div>`).join("") : `<p class="muted-note">No burn-rate diversion anomalies detected.</p>`);
  renderHtmlFragment(document.getElementById("supplier-delay-box"), `
    <div class="field"><label for="sd-med">Select Medicine</label><select id="sd-med">${d.medicines.map((m) => `<option value="${m.id}">${esc(m.name)} (+${m.supplier_delay_days || 0}d delay)</option>`).join("")}</select></div>
    <div class="field"><label for="sd-days">Supplier Delay (Days)</label><input id="sd-days" type="number" min="0" max="60" aria-describedby="sd-days-hint" value="5" /><span id="sd-days-hint" class="sr-only">Enter delay between 0 and 60 days</span></div>
    <button id="sd-apply-btn" class="btn btn-primary btn-sm" type="button">Apply Supplier Delay Shift</button>
  `);
  renderHtmlFragment(document.getElementById("procurement-tbody"), d.procurement_plan.map((p, idx) => `<tr>
    <td>${esc(p.facility_name)}</td><td><strong>${esc(p.medicine_name)}</strong><br/>${venPill(p.ven_class, p.ven_label)} ${coldChainBadge(p.requires_cold_chain, p.storage_temp_range)}</td>
    <td>${p.current_stock} ${esc(p.unit)}</td><td><strong>${p.reorder_point}</strong> <span class="muted-note">(${p.lead_time_days}d+${p.safety_stock_days}d)</span></td>
    <td>+${p.pending_transfer_in} / -${p.pending_transfer_out}</td><td>${p.effective_stock}</td><td>${p.remaining_deficit_after_transfers}</td>
    <td><strong>${p.recommended_order_qty}</strong></td><td>₹${p.estimated_order_cost_inr.toLocaleString()}</td>
    <td>${p.status === "ORDER_REQUIRED" ? `<button class="btn btn-primary btn-sm" data-approve-po="${idx}" type="button">Approve PO (${p.recommended_order_qty})</button>` : severityPill(p.status)}</td>
  </tr>`).join(""));
  renderHtmlFragment(document.getElementById("po-history-tbody"), d.procurement_orders.length ? d.procurement_orders.map((po) => `<tr>
    <td class="mono">PO-${String(po.id).padStart(4, "0")}</td><td>${esc(po.facility_name)}</td><td>${esc(po.medicine_name)}</td>
    <td>${po.quantity} ${esc(po.unit)}</td><td>₹${Number(po.total_cost_inr).toLocaleString()}</td><td>${severityPill(po.status)}</td>
    <td>${esc(po.approved_by_name)}</td><td>${po.status === "ORDERED" ? `<button class="btn btn-outline btn-sm" data-receive-po="${po.id}" type="button">Mark Received</button>` : `<span class="muted-note">Stocked</span>`}</td>
  </tr>`).join("") : `<tr><td colspan="8" class="muted-note">No purchase orders placed yet.</td></tr>`);
  renderHtmlFragment(document.getElementById("ai-insights-full"), d.ai_insights.length ? d.ai_insights.map((ins) => renderAiCardHtml(ins, false)).join("") : `<p class="muted-note">No active anomalies.</p>`);
  renderHtmlFragment(document.getElementById("audit-tbody"), d.audit_logs.map((a) => `<tr>
    <td class="mono muted-note">${esc(a.created_at.slice(0, 19).replace("T", " "))}</td><td><span class="pill pill-neutral">${esc(a.event_type)}</span></td>
    <td>${esc(a.user_name)}<br/><span class="muted-note">${esc(a.user_role)}</span></td><td>${esc(a.facility_name || "Network")}</td><td>${esc(a.summary)}</td>
  </tr>`).join(""));
}
