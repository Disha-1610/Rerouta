const REJECT_REASONS = {
  DEPARTS_BEFORE_YOU_CAN_LEAVE: "Leaves before you can get off the train",
  WRONG_PICKUP_STATION: "Departs from a different station",
  NO_SEATS: "No seats available",
  ONWARD_TRAIN_MISSED: "Misses the onward connecting train",
  ONWARD_TRAIN_UNKNOWN: "Onward connecting train not found",
};

const PRESETS = {
  perfect: {
    train1_scheduled_arrival: "12:10",
    train1_delay_minutes: 0,
    connecting_scheduled_departure: "13:30",
    min_transfer_minutes: 15,
    data_age_minutes: 0,
    platform: "4",
    platform_changed: false,
  },
  tight: {
    train1_scheduled_arrival: "12:10",
    train1_delay_minutes: 5,
    connecting_scheduled_departure: "13:00",
    min_transfer_minutes: 15,
    data_age_minutes: 0,
    platform: "9",
    platform_changed: false,
  },
  likely_miss: {
    train1_scheduled_arrival: "12:10",
    train1_delay_minutes: 45,
    connecting_scheduled_departure: "13:00",
    min_transfer_minutes: 20,
    data_age_minutes: 5,
    platform: "14",
    platform_changed: true,
  },
  already_missed: {
    train1_scheduled_arrival: "12:10",
    train1_delay_minutes: 70,
    connecting_scheduled_departure: "13:00",
    min_transfer_minutes: 30,
    data_age_minutes: 0,
    platform: "14",
    platform_changed: false,
  },
  stale: {
    train1_scheduled_arrival: "12:10",
    train1_delay_minutes: 25,
    connecting_scheduled_departure: "13:00",
    min_transfer_minutes: 15,
    data_age_minutes: 60,
    platform: "9",
    platform_changed: false,
  },
};

const els = {
  tabReplay: document.getElementById("tab-replay"),
  tabCustom: document.getElementById("tab-custom"),
  replayControls: document.getElementById("replay-controls"),
  customPanel: document.getElementById("custom-panel"),
  customForm: document.getElementById("custom-form"),
  inputRoute: document.getElementById("input-route"),
  inputSchedArr: document.getElementById("input-sched-arr"),
  inputDelay: document.getElementById("input-delay"),
  inputSchedDep: document.getElementById("input-sched-dep"),
  inputMinTransfer: document.getElementById("input-min-transfer"),
  inputDataAge: document.getElementById("input-data-age"),
  inputPlatform: document.getElementById("input-platform"),
  inputPlatformChanged: document.getElementById("input-platform-changed"),
  btnRunCustom: document.getElementById("btn-run-custom"),
  customLoading: document.getElementById("custom-loading"),
  emptyStateText: document.getElementById("empty-state-text"),
  resultModeBadge: document.getElementById("result-mode-badge"),
  tickCounter: document.getElementById("tick-counter"),
  btnSimulate: document.getElementById("btn-simulate"),
  btnReset: document.getElementById("btn-reset"),
  errorBanner: document.getElementById("error-banner"),
  emptyState: document.getElementById("empty-state"),
  dashboard: document.getElementById("dashboard"),
  changeBanner: document.getElementById("change-banner"),
  changeTitle: document.getElementById("change-title"),
  changeDetails: document.getElementById("change-details"),
  chipDataAge: document.getElementById("chip-data-age"),
  chipConfidence: document.getElementById("chip-confidence"),
  fogBand: document.getElementById("fog-band"),
  markerSchedArr: document.getElementById("marker-sched-arr"),
  markerExpArr: document.getElementById("marker-exp-arr"),
  markerCutoff: document.getElementById("marker-cutoff"),
  markerDep: document.getElementById("marker-dep"),
  valSchedArr: document.getElementById("val-sched-arr"),
  valExpArr: document.getElementById("val-exp-arr"),
  valCutoff: document.getElementById("val-cutoff"),
  valDep: document.getElementById("val-dep"),
  valEarliest: document.getElementById("val-earliest"),
  valLatest: document.getElementById("val-latest"),
  riskBadge: document.getElementById("risk-level-badge"),
  riskPercent: document.getElementById("risk-percent"),
  riskPointer: document.getElementById("risk-pointer"),
  recoveryStatusLabel: document.getElementById("recovery-status-label"),
  recoveryClosedMsg: document.getElementById("recovery-closed-msg"),
  travelerMessage: document.getElementById("traveler-message"),
  optionCards: document.getElementById("option-cards"),
  rejectedDetails: document.getElementById("rejected-details"),
  rejectedSummary: document.getElementById("rejected-summary"),
  rejectedList: document.getElementById("rejected-list"),
  traceTickBadge: document.getElementById("trace-tick-badge"),
  traceList: document.getElementById("trace-list"),
};

let activeMode = "REPLAY";
let traceHistory = [];

function formatIstTime(isoString) {
  if (!isoString) return "--:--";
  const match = isoString.match(/T(\d{2}:\d{2})/);
  return match ? `${match[1]} IST` : isoString;
}

function formatInr(amount) {
  if (amount === null || amount === undefined) return "—";
  return `₹${Number(amount).toLocaleString("en-IN")}`;
}

function showError(message) {
  els.errorBanner.textContent = message;
  els.errorBanner.classList.remove("hidden");
}

function clearError() {
  els.errorBanner.textContent = "";
  els.errorBanner.classList.add("hidden");
}

function setMode(mode) {
  activeMode = mode;
  clearError();
  const isCustom = mode === "CUSTOM";
  els.tabReplay.classList.toggle("active", !isCustom);
  els.tabReplay.setAttribute("aria-selected", String(!isCustom));
  els.tabCustom.classList.toggle("active", isCustom);
  els.tabCustom.setAttribute("aria-selected", String(isCustom));

  els.replayControls.classList.toggle("hidden", isCustom);
  els.tickCounter.classList.toggle("hidden", isCustom);
  els.customPanel.classList.toggle("hidden", !isCustom);

  if (isCustom) {
    els.dashboard.classList.add("hidden");
    els.emptyState.classList.remove("hidden");
    els.emptyStateText.innerHTML =
      "Pick a preset or enter timings above, then press <strong>Run agents on these timings</strong>.";
    traceHistory = [];
    renderTrace();
  } else {
    els.emptyStateText.innerHTML =
      "Press <strong>Simulate new update</strong> to replay the first train status snapshot.";
    loadInitialState();
  }
}

function renderTimeline(view, envelope) {
  const age = view.data_age_minutes;
  els.chipDataAge.textContent = age !== null ? `Data ${age} min old` : "Data age unknown";

  const conf = view.confidence_level || "UNKNOWN";
  els.chipConfidence.textContent = `Confidence: ${conf}`;
  els.chipConfidence.dataset.level = conf;

  const schedArrMs = Date.parse(view.scheduled_arrival);
  const expArrMs = Date.parse(envelope.facts.arriving_train.expected_arrival);
  const cutoffMs = Date.parse(view.boarding_closes_at);
  const depMs = Date.parse(view.scheduled_departure);
  const earliestMs = view.eta_band ? Date.parse(view.eta_band.earliest) : expArrMs;
  const latestMs = view.eta_band ? Date.parse(view.eta_band.latest) : expArrMs;

  const allTimes = [schedArrMs, expArrMs, cutoffMs, depMs, earliestMs, latestMs].filter(Number.isFinite);
  const minMs = Math.min(...allTimes) - 5 * 60000;
  const maxMs = Math.max(...allTimes) + 5 * 60000;
  const span = Math.max(1, maxMs - minMs);
  const pct = (ms) => `${Math.max(2, Math.min(98, ((ms - minMs) / span) * 100))}%`;

  els.markerSchedArr.style.left = pct(schedArrMs);
  els.markerExpArr.style.left = pct(expArrMs);
  els.markerCutoff.style.left = pct(cutoffMs);
  els.markerDep.style.left = pct(depMs);

  els.valSchedArr.textContent = formatIstTime(view.scheduled_arrival);
  els.valExpArr.textContent = formatIstTime(envelope.facts.arriving_train.expected_arrival);
  els.valCutoff.textContent = formatIstTime(view.boarding_closes_at);
  els.valDep.textContent = formatIstTime(view.scheduled_departure);

  if (view.eta_band) {
    const leftPct = ((earliestMs - minMs) / span) * 100;
    const rightPct = ((latestMs - minMs) / span) * 100;
    els.fogBand.style.left = `${Math.max(0, leftPct)}%`;
    els.fogBand.style.width = `${Math.max(4, rightPct - leftPct)}%`;
    els.valEarliest.textContent = formatIstTime(view.eta_band.earliest);
    els.valLatest.textContent = formatIstTime(view.eta_band.latest);
  }
}

function renderRisk(view) {
  const level = view.risk_level || "UNKNOWN";
  const pMiss = view.p_miss !== null && view.p_miss !== undefined ? view.p_miss : 0;
  const percentText = view.p_miss !== null ? `${Math.round(pMiss * 1000) / 10}%` : "N/A";

  els.riskBadge.textContent = level;
  els.riskBadge.dataset.level = level;
  els.riskPercent.textContent = percentText;
  els.riskPointer.style.left = `${Math.max(0, Math.min(100, pMiss * 100))}%`;

  document.querySelectorAll(".risk-segment").forEach((seg) => {
    seg.classList.toggle("active", seg.dataset.band === level);
  });
}

function renderChangeBanner(change) {
  if (!change || change.kind === "NONE") {
    els.changeBanner.classList.add("hidden");
    return;
  }
  els.changeBanner.classList.remove("hidden");
  const details = change.details || {};
  if (change.kind === "RECOVERY_OPENED") {
    els.changeTitle.textContent = "Recovery started";
    els.changeDetails.textContent = `Top option: ${details.primary_option_id || "see options below"}.`;
  } else if (change.kind === "PLAN_CHANGED") {
    els.changeTitle.textContent = "Plan changed";
    const prevId = details.previous_primary_option_id;
    const nextId = details.primary_option_id;
    els.changeDetails.textContent = `${prevId} no longer reachable. New top option: ${nextId}.`;
  } else {
    els.changeTitle.textContent = "Status updated";
    els.changeDetails.textContent = "";
  }
}

function renderRecovery(recovery) {
  if (!recovery || recovery.gate === "CLOSED") {
    els.recoveryStatusLabel.textContent = "Gate closed";
    els.recoveryClosedMsg.classList.remove("hidden");
    els.travelerMessage.classList.add("hidden");
    els.optionCards.innerHTML = "";
    els.rejectedDetails.classList.add("hidden");
    return;
  }

  els.recoveryClosedMsg.classList.add("hidden");
  els.recoveryStatusLabel.textContent = recovery.status;

  if (recovery.traveler_message) {
    els.travelerMessage.textContent = recovery.traveler_message;
    els.travelerMessage.classList.remove("hidden");
  } else {
    els.travelerMessage.classList.add("hidden");
  }

  const oldRects = new Map();
  els.optionCards.querySelectorAll("[data-option-id]").forEach((node) => {
    oldRects.set(node.dataset.optionId, node.getBoundingClientRect());
  });

  const options = [];
  if (recovery.primary_option) {
    options.push({ ...recovery.primary_option, isPrimary: true });
  }
  (recovery.alternatives || []).slice(0, 2).forEach((alt) => {
    options.push({ ...alt, isPrimary: false });
  });

  els.optionCards.innerHTML = "";
  const primaryLabel = recovery.committed ? "Recommended" : "Your choices";

  options.slice(0, 3).forEach((opt) => {
    const card = document.createElement("article");
    card.className = `option-card${opt.isPrimary ? " is-primary" : ""}`;
    card.dataset.optionId = opt.id;

    const roleLabel = opt.isPrimary ? primaryLabel : "Alternative";
    const isTight = Array.isArray(opt.flags) && opt.flags.includes("TIGHT_MARGIN");
    const tightHtml = isTight
      ? `<span class="tight-badge">Tight: only ${opt.margin_minutes} min margin</span>`
      : "";

    card.innerHTML = `
      <div class="option-top">
        <span class="option-role">${roleLabel}</span>
        <span class="option-type">${opt.type}</span>
      </div>
      <div class="option-id">${opt.id}</div>
      <div class="option-times">
        Leave by <strong>${formatIstTime(opt.departs_at)}</strong><br />
        Arrives <strong>${formatIstTime(opt.arrives_at)}</strong>
      </div>
      <div class="option-meta">
        Fare <strong>${formatInr(opt.price_inr)}</strong> &middot;
        Margin <strong>${opt.margin_minutes ?? "—"} min</strong>
      </div>
      ${tightHtml}
    `;
    els.optionCards.appendChild(card);
  });

  requestAnimationFrame(() => {
    els.optionCards.querySelectorAll("[data-option-id]").forEach((node) => {
      const oldRect = oldRects.get(node.dataset.optionId);
      if (!oldRect) return;
      const newRect = node.getBoundingClientRect();
      const dx = oldRect.left - newRect.left;
      const dy = oldRect.top - newRect.top;
      if (dx !== 0 || dy !== 0) {
        node.style.transform = `translate(${dx}px, ${dy}px)`;
        node.style.transition = "none";
        requestAnimationFrame(() => {
          node.style.transition = "transform 450ms ease";
          node.style.transform = "";
        });
      }
    });
  });

  const rejected = recovery.rejected_options || [];
  if (rejected.length > 0) {
    els.rejectedDetails.classList.remove("hidden");
    els.rejectedSummary.textContent = `Not available (${rejected.length})`;
    els.rejectedList.innerHTML = rejected
      .map((item) => {
        const plain = REJECT_REASONS[item.reason_code] || item.reason_code;
        return `<li><strong>${item.id}</strong>: ${plain}</li>`;
      })
      .join("");
  } else {
    els.rejectedDetails.classList.add("hidden");
  }
}

function renderTrace() {
  if (traceHistory.length === 0) {
    els.traceTickBadge.textContent = "Idle";
    els.traceList.innerHTML = `<p class="muted">No agent steps recorded yet.</p>`;
    return;
  }

  els.traceTickBadge.textContent =
    activeMode === "CUSTOM" ? "Custom run" : `Tick ${traceHistory[0].tick}`;
  els.traceList.innerHTML = traceHistory
    .map((entry) => {
      const byAgent = new Map();
      entry.steps.forEach((step) => {
        if (!byAgent.has(step.agent)) byAgent.set(step.agent, []);
        byAgent.get(step.agent).push(step);
      });

      const agentBlocks = Array.from(byAgent.entries())
        .map(([agent, steps]) => {
          const stepRows = steps
            .map((step) => {
              let llmMeta = "";
              if (step.action === "llm_call" && step.details) {
                const provider = step.details.provider || "fake";
                const model = step.details.model_id || "deterministic";
                const latency = step.details.latency_ms ?? step.duration_ms ?? 0;
                llmMeta = `<div class="trace-llm-meta">${provider} &middot; ${model} &middot; ${latency} ms</div>`;
              }
              return `
                <div class="trace-step">
                  <span class="status-dot" data-status="${step.status}"></span>
                  <div>
                    <div>${step.summary}</div>
                    ${llmMeta}
                  </div>
                </div>
              `;
            })
            .join("");

          return `
            <div class="trace-agent-group">
              <div class="trace-agent-name">${agent}</div>
              ${stepRows}
            </div>
          `;
        })
        .join("");

      const title = activeMode === "CUSTOM" ? "Custom Scenario" : `Update ${entry.tick}`;
      return `
        <div class="trace-tick-group">
          <div class="trace-tick-title">${title}</div>
          ${agentBlocks}
        </div>
      `;
    })
    .join("");
}

function renderState(state) {
  els.tickCounter.textContent = `Update ${state.tick_index} of ${state.total_ticks}`;
  els.btnSimulate.disabled = !state.can_advance;

  const mode = state.mode || "REPLAY";
  els.resultModeBadge.textContent = mode;
  els.resultModeBadge.className = `mode-badge ${mode === "CUSTOM" ? "mode-custom" : "mode-replay"}`;

  if (!state.envelope || !state.view) {
    els.emptyState.classList.remove("hidden");
    els.dashboard.classList.add("hidden");
    return;
  }

  els.emptyState.classList.add("hidden");
  els.dashboard.classList.remove("hidden");
  renderChangeBanner(state.view.change);
  renderTimeline(state.view, state.envelope);
  renderRisk(state.view);
  renderRecovery(state.envelope.recovery);
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const payload = await response.json();
      if (typeof payload.detail === "string") {
        detail = payload.detail;
      } else if (Array.isArray(payload.detail)) {
        detail = payload.detail.map((err) => `${err.loc.join(".")}: ${err.msg}`).join("; ");
      }
    } catch {
      // keep default message
    }
    throw new Error(detail);
  }
  return response.json();
}

async function loadRoutes() {
  try {
    const data = await fetchJson("/api/routes");
    els.inputRoute.innerHTML = (data.routes || [])
      .map((r) => `<option value="${r.route_id}">${r.label}</option>`)
      .join("");
  } catch (err) {
    showError(err.message);
  }
}

async function loadInitialState() {
  try {
    clearError();
    const state = await fetchJson("/api/state");
    if (state.tick_index > 0) {
      const trace = await fetchJson("/api/trace");
      traceHistory = [trace];
    } else {
      traceHistory = [];
    }
    renderState(state);
    renderTrace();
  } catch (err) {
    showError(err.message);
  }
}

els.tabReplay.addEventListener("click", () => setMode("REPLAY"));
els.tabCustom.addEventListener("click", () => setMode("CUSTOM"));

document.querySelectorAll(".btn-preset").forEach((btn) => {
  btn.addEventListener("click", () => {
    const preset = PRESETS[btn.dataset.preset];
    if (!preset) return;
    els.inputSchedArr.value = preset.train1_scheduled_arrival;
    els.inputDelay.value = String(preset.train1_delay_minutes);
    els.inputSchedDep.value = preset.connecting_scheduled_departure;
    els.inputMinTransfer.value = String(preset.min_transfer_minutes);
    els.inputDataAge.value = String(preset.data_age_minutes);
    els.inputPlatform.value = preset.platform || "";
    els.inputPlatformChanged.checked = preset.platform_changed;
  });
});

els.customForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();
  els.btnRunCustom.disabled = true;
  els.customLoading.classList.remove("hidden");
  try {
    const payload = {
      route_id: els.inputRoute.value,
      train1_scheduled_arrival: els.inputSchedArr.value,
      train1_delay_minutes: Number(els.inputDelay.value),
      connecting_scheduled_departure: els.inputSchedDep.value,
      min_transfer_minutes: Number(els.inputMinTransfer.value),
      data_age_minutes: Number(els.inputDataAge.value),
      platform: els.inputPlatform.value.trim() || null,
      platform_changed: els.inputPlatformChanged.checked,
    };
    const state = await fetchJson("/api/scenarios/custom", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    traceHistory = [{ tick: 1, steps: state.trace || [] }];
    renderState(state);
    renderTrace();
  } catch (err) {
    showError(err.message);
  } finally {
    els.btnRunCustom.disabled = false;
    els.customLoading.classList.add("hidden");
  }
});

els.btnSimulate.addEventListener("click", async () => {
  try {
    clearError();
    const state = await fetchJson("/api/simulate-next", { method: "POST" });
    const trace = await fetchJson("/api/trace");
    traceHistory = [trace, ...traceHistory.filter((item) => item.tick !== trace.tick)];
    renderState(state);
    renderTrace();
  } catch (err) {
    showError(err.message);
  }
});

els.btnReset.addEventListener("click", async () => {
  try {
    clearError();
    const state = await fetchJson("/api/reset", { method: "POST" });
    traceHistory = [];
    renderState(state);
    renderTrace();
  } catch (err) {
    showError(err.message);
  }
});

loadRoutes();
loadInitialState();
