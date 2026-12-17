// Panneau de détail d'une séance : résumé, courbes (FC, allure, puissance), zones de FC, tours,
// détail d'une séance de musculation.
import { state } from "./state.js";
import * as api from "./api.js";
import { escapeHtml, afficherToast } from "./main.js";
import { dupliquerSeanceMuscu, ouvrirEditionMusculation } from "./ui_musculation.js";

export function formaterDureeMin(minVal) {
  const totSec = Math.max(0, Math.round((Number(minVal) || 0) * 60));
  const h = Math.floor(totSec / 3600);
  const m = Math.floor((totSec % 3600) / 60);
  const s = totSec % 60;
  if (h > 0) return `${h}h${String(m).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export async function ouvrirDetailSeance(actId) {
  if (!actId) return;
  state.seanceInspecteeId = String(actId);

  try {
    const act = await api.apiGetActiviteDetail(actId);

    document.getElementById("detail-titre").innerText = act.nom_seance || act.sport || "Séance";
    const noteSource =
      act.source_donnees === "coros_resume"
        ? " • Résumé COROS : courbe, tours et zones arriveront avec « Enrichir les séances » (menu ⌚)"
        : act.source_donnees === "coros_sans_fit"
        ? " • Résumé COROS (fichier détaillé indisponible chez COROS)"
        : "";
    document.getElementById("detail-sous-titre").innerText = `${act.date || "-"} • ${act.sport || "-"}${noteSource}`;

    const distTxt = act.distance_km > 0 ? `${Number(act.distance_km).toFixed(2)} km` : "—";
    const fcTxt = act.bpm_moy > 0 ? `${act.bpm_moy} / ${act.bpm_max || "-"} bpm` : "—";
    const decVal = act.decouplage_isole?.disponible
      ? `${act.decouplage_isole.decouplage_isole_pct} %`
      : act.decouplage_pct
      ? `${act.decouplage_pct} %`
      : "—";
    const chargeTxt = act.np_watts > 0
      ? `${act.np_watts} W NP`
      : act.puissance_moy > 0
      ? `${act.puissance_moy} W`
      : act.training_load > 0
      ? `Load ${Math.round(act.training_load)}`
      : "—";

    document.getElementById("detail-metrics-grid").innerHTML = `
      <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-3">
        <span class="text-[11px] text-slate-400">Durée</span>
        <p class="text-base font-bold text-white mt-0.5">${formaterDureeMin(act.duree_min)}</p>
      </div>
      <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-3">
        <span class="text-[11px] text-slate-400">Distance</span>
        <p class="text-base font-bold text-sky-300 mt-0.5">${distTxt}</p>
      </div>
      <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-3">
        <span class="text-[11px] text-slate-400">FC Moy / Max</span>
        <p class="text-base font-bold text-rose-300 mt-0.5">${fcTxt}</p>
      </div>
      <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-3">
        <span class="text-[11px] text-slate-400">Découplage / Puiss.</span>
        <p class="text-base font-bold text-emerald-300 mt-0.5">${decVal} • ${chargeTxt}</p>
      </div>
    `;

    renderDetailMusculation(act);
    renderDetailTelemetryChart(act);
    renderDetailZonesFC(act);
    renderDetailLaps(act);

    document.getElementById("detail-drawer").classList.remove("hidden");
  } catch (err) {
    afficherToast("Erreur : " + err.message, "error");
  }
}

export function renderDetailMusculation(act) {
  const box = document.getElementById("detail-muscu-box");
  const list = document.getElementById("detail-muscu-list");
  const actions = document.getElementById("detail-muscu-actions");
  if (!box || !list || !actions) return;

  const isMuscu = /muscu|strength|renfo|ppg/i.test(String(act.sport || ""));
  if (!isMuscu) {
    box.classList.add("hidden");
    actions.classList.add("hidden");
    actions.innerHTML = "";
    list.innerHTML = "";
    return;
  }

  box.classList.remove("hidden");
  actions.classList.remove("hidden");
  const estManuelle = String(act.activity_id || "").startsWith("manual_");
  actions.innerHTML = `
    <div class="flex flex-wrap items-center gap-2">
      <button type="button" id="btn-dup-muscu-detail" class="px-3 py-1.5 rounded-lg text-xs font-semibold bg-cyan-500/20 hover:bg-cyan-500/30 text-cyan-200 border border-cyan-500/40 transition">
        Dupliquer la séance
      </button>
      ${
        estManuelle
          ? `<button type="button" id="btn-edit-muscu-detail" class="px-3 py-1.5 rounded-lg text-xs font-semibold bg-purple-500/20 hover:bg-purple-500/30 text-purple-200 border border-purple-500/40 transition">
               Modifier la séance
             </button>`
          : ""
      }
    </div>
  `;
  document.getElementById("btn-dup-muscu-detail").onclick = () => dupliquerSeanceMuscu(act);
  if (estManuelle) {
    document.getElementById("btn-edit-muscu-detail").onclick = () => ouvrirEditionMusculation(act);
  }

  const dyn = act.dynamiques || {};
  const exercices = Array.isArray(dyn.exercices_liste) ? dyn.exercices_liste : [];
  const resumeMeta = [
    dyn.groupe_musculaire ? `Focus : ${escapeHtml(dyn.groupe_musculaire)}` : "",
    dyn.rpe_effort ? `RPE : ${escapeHtml(dyn.rpe_effort)}` : "",
    dyn.tonnage_total_kg ? `Tonnage : ${dyn.tonnage_total_kg} kg` : ""
  ]
    .filter(Boolean)
    .join(" • ");

  if (exercices.length === 0) {
    list.innerHTML = `<p class="text-slate-400">${resumeMeta || "Aucun détail d'exercice enregistré."}</p>`;
    return;
  }

  list.innerHTML =
    (resumeMeta ? `<p class="text-slate-400 mb-2">${resumeMeta}</p>` : "") +
    exercices
      .map((ex) => {
        const seriesTxt = (ex.series || [])
          .map((s) => `${s.reps}×${s.poids_kg > 0 ? `${s.poids_kg}kg` : "PDC"}`)
          .join(", ");
        return `
          <div class="flex flex-wrap items-center justify-between gap-2 py-1.5 border-b border-slate-800/70">
            <span class="font-semibold text-slate-200">${escapeHtml(ex.nom || "Exercice")}</span>
            <span class="font-mono text-purple-300">${escapeHtml(seriesTxt)}</span>
          </div>`;
      })
      .join("");
}

export function renderDetailTelemetryChart(act) {
  const box = document.getElementById("detail-chart-box");
  const canvas = document.getElementById("detailChart");
  if (!canvas || !box) return;

  if (state.detailChartInstance) {
    state.detailChartInstance.destroy();
    state.detailChartInstance = null;
  }

  const samples = Array.isArray(act.courbe) ? act.courbe : [];
  if (samples.length === 0) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");

  const labels = samples.map((p, idx) => (p.t !== undefined && p.t !== null ? `${Math.round(p.t)}'` : `${idx}`));
  const hrData = samples.map((p) => p.hr ?? null);
  const hasPower = samples.some((p) => (p.pwr || 0) > 0);
  const perfData = samples.map((p) => (hasPower ? (p.pwr || null) : (p.vit_kmh || null)));

  const datasets = [
    {
      label: "FC (bpm)",
      data: hrData,
      borderColor: "#f43f5e",
      backgroundColor: "rgba(244, 63, 94, 0.12)",
      borderWidth: 1.8,
      pointRadius: 0,
      tension: 0.25,
      yAxisID: "y"
    }
  ];

  if (perfData.some((v) => v !== null && v > 0)) {
    datasets.push({
      label: hasPower ? "Puissance (W)" : "Vitesse (km/h)",
      data: perfData,
      borderColor: "#38bdf8",
      backgroundColor: "rgba(56, 189, 248, 0.1)",
      borderWidth: 1.5,
      pointRadius: 0,
      tension: 0.25,
      yAxisID: "y1"
    });
  }

  state.detailChartInstance = new Chart(canvas.getContext("2d"), {
    type: "line",
    data: { labels, datasets },
    options: {
      responsive: true,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: "#cbd5e1" } } },
      scales: {
        x: { ticks: { color: "#94a3b8", maxTicksLimit: 10 }, grid: { display: false } },
        y: { position: "left", ticks: { color: "#fda4af" }, grid: { color: "rgba(148,163,184,0.08)" } },
        y1: { position: "right", ticks: { color: "#7dd3fc" }, grid: { drawOnChartArea: false } }
      }
    }
  });
}

export function renderDetailZonesFC(act) {
  const container = document.getElementById("detail-zones");
  if (!container) return;

  const zones = Array.isArray(act.zones_fc) ? act.zones_fc : [];
  if (zones.length === 0) {
    container.innerHTML = `<span class="text-xs text-slate-500">Aucune répartition cardiaque disponible.</span>`;
    return;
  }

  container.innerHTML = zones
    .map((z) => {
      const label = z.zone || `Z${z.zoneNumber || "?"}`;
      const rawMin =
        z.minutes ??
        z.temps_min ??
        (z.secsInZone ? Math.round((Number(z.secsInZone) / 60) * 10) / 10 : 0);
      const minVal = Number(rawMin) || 0;
      const seuilTxt = z.seuil_bas ? ` <span class="text-slate-500">(≥${z.seuil_bas})</span>` : "";
      return `
        <span class="px-2.5 py-1 rounded-lg text-xs bg-slate-950 border border-slate-800 text-slate-300">
          <strong class="text-white">${escapeHtml(label)}</strong>${seuilTxt} : ${minVal} min
        </span>`;
    })
    .join("");
}

export function renderDetailLaps(act) {
  const box = document.getElementById("detail-laps-box");
  const tbody = document.getElementById("detail-laps-body");
  if (!box || !tbody) return;

  const laps = Array.isArray(act.laps) ? act.laps : [];
  if (laps.length === 0) {
    box.classList.add("hidden");
    tbody.innerHTML = "";
    return;
  }
  box.classList.remove("hidden");

  const natation = /swim|natation|nage/i.test(String(act.sport || ""));
  const TYPES = { ACTIVE: "Effort", REST: "Repos", WARMUP: "Échauffement", COOLDOWN: "Retour au calme", RECOVERY: "Récupération", INTERVAL: "Intervalle", OTHER: "Autre" };
  tbody.innerHTML = laps
    .map((lap, idx) => {
      const km = Number(lap.distance_km) || 0;
      const dist = km > 0 ? (natation ? `${Math.round(km * 1000)} m` : `${km.toFixed(2)} km`) : "-";
      const duree = lap.duree_min !== undefined ? formaterDureeMin(lap.duree_min) : "-";
      const allure = lap.allure || (lap.vitesse_kmh > 0 ? `${lap.vitesse_kmh} km/h` : "-");
      const fc = lap.bpm_moy ? `${lap.bpm_moy}/${lap.bpm_max || "-"}` : "-";
      const pwr = lap.puissance_w ? `${lap.puissance_w} W` : "-";
      const cad = lap.cadence ? `${lap.cadence}` : "-";
      const gct = lap.gct_ms ? `${lap.gct_ms} ms` : "-";
      return `
        <tr class="text-slate-300">
          <td class="py-1.5 pr-3 font-mono text-slate-400">#${lap.tour || idx + 1}</td>
          <td class="py-1.5 pr-3">${escapeHtml(TYPES[lap.type] || lap.type || "-")}</td>
          <td class="py-1.5 pr-3">${dist}</td>
          <td class="py-1.5 pr-3 font-mono">${duree}</td>
          <td class="py-1.5 pr-3 text-sky-300">${escapeHtml(allure)}</td>
          <td class="py-1.5 pr-3">${fc}</td>
          <td class="py-1.5 pr-3 text-amber-300">${pwr}</td>
          <td class="py-1.5 pr-3">${cad}</td>
          <td class="py-1.5">${gct}</td>
        </tr>`;
    })
    .join("");
}

export function fermerDetailDrawer() {
  state.seanceInspecteeId = null;
  document.getElementById("detail-drawer")?.classList.add("hidden");
}
