import { DISCIPLINES_JOURS_FIXES, ETATS_FORME, state } from "./state.js";
import * as api from "./api.js";
import { escapeHtml, afficherToast, chargerDashboard } from "./main.js";
import { badgeMoment, styleBadgeDiscipline } from "./ui_planning.js";
import { envoiMontre } from "./ui_seance.js";
import { SPORTS, dateCourte, duree, jourCourt, sportDe, traitSport } from "./formats.js";

function texteEtatForme(etat) {
  const libelle = etat.libelle || ETATS_FORME[etat.etat] || etat.etat;
  const morceaux = [`État déclaré : ${libelle}`];
  if (etat.precisions) morceaux.push(`« ${etat.precisions} »`);
  const aEviter = (etat.disciplines_a_eviter || []).map(
    (d) => DISCIPLINES_JOURS_FIXES.find((x) => x.key === d)?.label || d
  );
  if (aEviter.length) morceaux.push(`à éviter : ${aEviter.join(", ")}`);
  return morceaux.join(" — ");
}

export function renderPlanIA(rapport) {
  const grid = document.getElementById("training-grid");
  const bilanEl = document.getElementById("bilan-texte");
  const ajustEl = document.getElementById("ajustements-liste");
  const semBadge = document.getElementById("semaine-badge");
  const dateEl = document.getElementById("rapport-date");

  // Mémorisé pour proposer à nouveau l'état déclaré (ex. blessure en cours) à la prochaine génération
  state.dernierEtatForme = null;
  state.dateDernierRapport = rapport?.date || null;

  if (!rapport) {
    state.planActuel = [];
    grid.innerHTML = "";
    return;
  }

  dateEl.innerText = `Généré le ${rapport.date || "-"}`;
  if (semBadge && rapport.numero_semaine) {
    semBadge.innerText = `Semaine ${rapport.numero_semaine} (${rapport.periode_semaine || ""})`;
    semBadge.classList.remove("hidden");
  }

  let obj = {};
  try {
    obj = JSON.parse(rapport.contenu);
  } catch {
    bilanEl.innerText = rapport.contenu || "";
    return;
  }

  if (obj.ia?.nom) {
    const modele = obj.ia.modele ? ` (${obj.ia.modele})` : "";
    const relais = obj.ia.secours_de ? `, en secours de ${obj.ia.secours_de}` : "";
    dateEl.innerText += ` avec ${obj.ia.nom}${modele}${relais}`;
  }
  bilanEl.innerText = obj.bilan_semaine || "";
  const etatDeclare = obj.etat_forme_declare || null;
  state.dernierEtatForme = etatDeclare;
  const afficherEtat = etatDeclare && (etatDeclare.etat !== "rien" || etatDeclare.precisions);
  const items = [
    ...(afficherEtat
      ? [{ txt: texteEtatForme(etatDeclare), type: ["bien", "rien"].includes(etatDeclare.etat) ? "ok" : "etat" }]
      : []),
    ...(obj.alertes_fatigue || []).map((a) => ({ txt: a, type: "alert" })),
    ...(obj.ajustements_cles || []).map((a) => ({ txt: a, type: "adj" })),
    ...(obj.points_forts || []).map((p) => ({ txt: p, type: "ok" })),
    ...(obj.corrections_garde_fous || []).map((c) => ({ txt: `Correction automatique : ${c}`, type: "fix" }))
  ];
  ajustEl.innerHTML = items.length
    ? items
        .map((it) => {
          const col =
            it.type === "alert"
              ? "text-amber-300"
              : it.type === "adj"
              ? "text-sky-300"
              : it.type === "fix"
              ? "text-violet-300"
              : it.type === "etat"
              ? "text-rose-300 font-semibold"
              : "text-emerald-300";
          return `<li class="${col}">${escapeHtml(it.txt)}</li>`;
        })
        .join("")
    : `<li class="text-slate-500 italic list-none">Aucun point particulier.</li>`;

  state.planActuel = obj.programme_semaine_suivante || [];
  grid.innerHTML = state.planActuel
    .map((s, idx) => {
      // Envoi sur la montre choisie, ou la raison qui l'empêche
      const envoi = envoiMontre(s);
      const actionMontre = envoi.possible
        ? `<button type="button" onclick="envoyerVersMontre(${idx}, this)" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/40 transition">
               Envoyer ${state.montre.marque === "coros" ? "COROS" : "Garmin"}
             </button>`
        : envoi.raison
        ? `<span class="text-[11px] text-slate-500">${escapeHtml(envoi.raison)}</span>`
        : "";

      return `
        <article class="glass-card rounded-xl p-4 flex flex-col justify-between space-y-3 border border-slate-800/90">
          <div class="space-y-2.5">
            <div class="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-2">
              <div>
                <span class="text-sm font-extrabold text-white">${escapeHtml(s.jour)}</span>
                ${s.date_fr ? `<span class="text-xs text-slate-400 ml-1.5">${escapeHtml(s.date_fr)}</span>` : ""}
                ${badgeMoment(s.moment)}
              </div>
              <span class="px-2 py-0.5 rounded text-[11px] font-medium border ${styleBadgeDiscipline(s.discipline)}">
                ${escapeHtml(s.discipline)}
              </span>
            </div>

            <div class="flex flex-wrap items-center gap-2 text-xs">
              ${s.volume ? `<span class="font-bold text-white bg-slate-950 border border-slate-800 px-2 py-0.5 rounded">${escapeHtml(s.volume)}</span>` : ""}
              ${s.intensite ? `<span class="text-amber-300 font-medium">${escapeHtml(s.intensite)}</span>` : ""}
              ${s.cible_cardio_allure ? `<span class="text-sky-300">${escapeHtml(s.cible_cardio_allure)}</span>` : ""}
            </div>

            <p class="text-xs text-slate-300 leading-relaxed">${escapeHtml(s.consignes || "")}</p>

            ${
              s.nutrition
                ? `<div class="text-[11px] text-emerald-300/90 bg-emerald-950/20 border border-emerald-500/20 rounded-lg px-2.5 py-1.5">
                     <strong>Nutrition :</strong> ${escapeHtml(s.nutrition)}
                   </div>`
                : ""
            }

            ${
              s.justification_ecart_excel
                ? `<div class="text-[11px] text-slate-400 bg-slate-950/60 border border-slate-800 rounded-lg px-2.5 py-1.5">
                     <strong class="text-slate-300">Arbitrage :</strong> ${escapeHtml(s.justification_ecart_excel)}
                   </div>`
                : ""
            }
          </div>

          <div class="flex items-center justify-end pt-1">
            ${actionMontre}
          </div>
        </article>`;
    })
    .join("");
}

export function filtrerHistorique(filtre, btn) {
  state.filtreHistoriqueActif = filtre;
  document.querySelectorAll(".hist-filter-btn").forEach((b) => {
    b.classList.remove("bg-slate-800", "text-white", "font-semibold");
    b.classList.add("text-slate-400");
  });
  if (btn) {
    btn.classList.add("bg-slate-800", "text-white", "font-semibold");
    btn.classList.remove("text-slate-400");
  }
  renderActivites();
}

const ICONE_COPIER =
  '<svg class="h-[18px] w-[18px]" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
const ICONE_CORBEILLE =
  '<svg class="h-[18px] w-[18px]" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="m19 6-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>';

const estMuscu = (sport) => /muscu|strength|renfo|ppg/i.test(String(sport || ""));

/** Téléphone : une séance de l'historique en carte ; un appui ouvre son détail. */
function htmlCarteActivite(a) {
  const [dateAct, sport, distKm, dureeMin, bpmMoy, bpmMax, z2Min, z3Min, decoup, pwrMoy, , , actId, charge, npW] = a;
  const heure = /\d{2}:\d{2}/.exec(String(dateAct || "").slice(11));
  const quand = [`${jourCourt(dateAct)} ${dateCourte(dateAct)}`.trim() || dateAct, heure && heure[0] !== "00:00" ? heure[0] : ""];
  const volume = [distKm > 0 ? `${Number(distKm).toFixed(1).replace(".", ",")} km` : "", duree(dureeMin)];
  const mesures = [
    bpmMoy ? `FC ${bpmMoy} / ${bpmMax || "-"}` : "",
    z2Min > 0 ? `Z2 ${duree(z2Min)}` : "",
    z3Min > 0 ? `> Z2 ${duree(z3Min)}` : "",
    npW > 0 ? `${npW} W NP` : pwrMoy > 0 ? `${pwrMoy} W` : "",
    decoup ? `découplage ${String(decoup).replace(".", ",")} %` : "",
    charge ? `charge ${Math.round(charge)}` : ""
  ];
  const joindre = (morceaux) => escapeHtml(morceaux.filter(Boolean).join(" • "));
  const enResume = a[16] === "coros_resume" || a[16] === "coros_sans_fit";
  const bouton = "flex h-11 w-11 items-center justify-center rounded-lg text-slate-400 active:bg-slate-800";
  return `
    <li class="flex items-center">
      <button type="button" onclick="ouvrirDetailSeance('${escapeHtml(actId)}')" class="flex min-w-0 flex-1 gap-3 py-3 pl-4 text-left active:bg-slate-800/50">
        <span class="w-1 shrink-0 self-stretch rounded-full ${traitSport(sport)}" aria-hidden="true"></span>
        <span class="min-w-0 flex-1">
          <span class="flex items-baseline justify-between gap-2">
            <span class="truncate text-sm font-semibold text-white">${escapeHtml(SPORTS[sportDe(sport)].nom || sport)}</span>
            <span class="shrink-0 text-xs text-slate-400">${joindre(quand)}</span>
          </span>
          <span class="mt-0.5 block text-sm font-semibold text-slate-200">${joindre(volume)}${enResume ? ' <span class="text-[11px] font-medium text-amber-300">résumé COROS</span>' : ""}</span>
          <span class="mt-0.5 flex flex-wrap gap-x-3 text-xs leading-relaxed text-slate-400">${mesures.filter(Boolean).map((m) => `<span>${escapeHtml(m)}</span>`).join("")}</span>
        </span>
      </button>
      <span class="flex shrink-0 flex-col pr-1.5">
        ${estMuscu(sport) ? `<button type="button" aria-label="Dupliquer la séance" onclick="dupliquerSeanceMuscu('${escapeHtml(actId)}', event)" class="${bouton}">${ICONE_COPIER}</button>` : ""}
        <button type="button" aria-label="Supprimer la séance" onclick="supprimerSeance('${escapeHtml(actId)}', event)" class="${bouton}">${ICONE_CORBEILLE}</button>
      </span>
    </li>`;
}

export function renderActivites() {
  const tbody = document.getElementById("activites-body");
  const badge = document.getElementById("history-count-badge");
  if (!tbody) return;

  const filtrees = state.toutesActivites.filter((a) => {
    if (state.filtreHistoriqueActif === "all") return true;
    const sp = (a[1] || "").toLowerCase();
    return sp.includes(state.filtreHistoriqueActif);
  });

  if (badge) badge.innerText = `${filtrees.length}`;

  document.getElementById("activites-cartes").innerHTML = filtrees.length
    ? filtrees.map(htmlCarteActivite).join("")
    : '<li class="px-4 py-6 text-center text-sm text-slate-400">Aucune séance.</li>';

  tbody.innerHTML = filtrees
    .map((a) => {
      const [
        dateAct,
        sport,
        distKm,
        dureeMin,
        bpmMoy,
        bpmMax,
        z2Min,
        z3Min,
        decoup,
        pwrMoy,
        cadMoy,
        teAero,
        actId,
        load,
        npW
      ] = a;
      const volTxt =
        distKm > 0
          ? `${Number(distKm).toFixed(1)} km • ${Math.round(dureeMin)} min`
          : `${Math.round(dureeMin)} min`;
      const pwrTxt = npW > 0 ? `${npW} W NP` : pwrMoy > 0 ? `${pwrMoy} W` : "-";
      // Séance COROS sans fichier détaillé (limite de 50 fichiers par 24 h) : signalée dans l'historique
      const source = a[16];
      const badgeResume =
        source === "coros_resume" || source === "coros_sans_fit"
          ? `<span class="ml-1 px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-500/10 text-amber-300 border border-amber-500/30" title="${
              source === "coros_resume"
                ? "Résumé COROS : courbe, tours et zones arriveront avec « Enrichir les séances » (menu ⌚)"
                : "Résumé COROS : fichier détaillé indisponible chez COROS"
            }">résumé</span>`
          : "";
      const btnDupliquer = estMuscu(sport)
        ? `<button type="button" onclick="dupliquerSeanceMuscu('${escapeHtml(actId)}', event)" class="px-2 py-1 rounded text-[11px] bg-purple-500/15 hover:bg-purple-500/25 text-purple-300 border border-purple-500/30 mr-1 transition" title="Dupliquer cette séance à la date souhaitée">
             Dupliquer
           </button>`
        : "";
      return `
        <tr onclick="ouvrirDetailSeance('${escapeHtml(actId)}')" class="hover:bg-slate-800/40 cursor-pointer transition">
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">${escapeHtml(dateAct)}</td>
          <td class="py-2.5 pr-3 whitespace-nowrap">
            <span class="px-2 py-0.5 rounded text-[11px] font-medium border ${styleBadgeDiscipline(sport)}">${escapeHtml(sport)}</span>${badgeResume}
          </td>
          <td class="py-2.5 pr-3 whitespace-nowrap font-semibold text-white">${volTxt}</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">${bpmMoy || "-"} / ${bpmMax || "-"}</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-emerald-400 font-semibold">${Math.round(z2Min || 0)}m</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-rose-400">${Math.round(z3Min || 0)}m</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">${decoup ? `${decoup}%` : "-"}</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">Load ${Math.round(load || 0)} • ${pwrTxt}</td>
          <td class="py-2.5 text-right whitespace-nowrap">
            ${btnDupliquer}
            <button type="button" onclick="supprimerSeance('${escapeHtml(actId)}', event)" class="px-2 py-1 rounded text-[11px] bg-rose-500/15 hover:bg-rose-500/25 text-rose-300">
              Suppr.
            </button>
          </td>
        </tr>`;
    })
    .join("");
}

export async function supprimerSeance(actId, event) {
  if (event) event.stopPropagation();
  if (!confirm("Supprimer cette séance ?")) return;
  try {
    await api.apiSupprimerActivite(actId);
    afficherToast("Séance supprimée.", "success");
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

export function ouvrirModalCorbeille() {
  const list = document.getElementById("ignorees-list");
  list.innerHTML = state.activitesIgnorees.length
    ? state.activitesIgnorees
        .map(
          (it) => `
      <div class="flex items-center justify-between bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs">
        <div>
          <span class="mr-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-slate-800 text-slate-300 border border-slate-700">${
            String(it.activity_id || "").startsWith("coros_") ? "COROS" : "Garmin"
          }</span>
          <span class="font-semibold text-white">${escapeHtml(it.date_act || "-")}</span> •
          <span class="text-sky-300">${escapeHtml(it.sport || "-")}</span> •
          <span class="text-slate-400">${Math.round(it.duree_min || 0)} min</span>
        </div>
        <button type="button" onclick="restaurerSeance('${escapeHtml(it.activity_id)}', this)" class="px-2.5 py-1 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold">
          Restaurer
        </button>
      </div>`
        )
        .join("")
    : `<p class="text-xs text-slate-500">Aucune activité dans la corbeille.</p>`;
  document.getElementById("ignorees-modal").classList.remove("hidden");
}

export function fermerModalCorbeille() {
  document.getElementById("ignorees-modal").classList.add("hidden");
}

export async function restaurerSeance(actId, btn) {
  const txtOrig = btn ? btn.innerText : "";
  if (btn) {
    btn.disabled = true;
    btn.innerText = "...";
  }
  try {
    await api.apiRestaurerActivite(actId);
    fermerModalCorbeille();
    afficherToast(`Séance restaurée depuis ${String(actId).startsWith("coros_") ? "COROS" : "Garmin"} !`, "success");
    await chargerDashboard();
  } catch (e) {
    // Le bouton redevient utilisable (il restait bloqué sur « ... » après un échec)
    if (btn) {
      btn.disabled = false;
      btn.innerText = txtOrig;
    }
    afficherToast("Erreur de restauration : " + e.message, "error");
  }
}

const TELEPHONE = window.matchMedia("(max-width: 767px)");
const jourEtMois = (iso) => String(iso || "").slice(5, 10).split("-").reverse().join("/"); // « 25/12 »

/**
 * Réglages d'un graphique pour l'écran : sur téléphone, presque carré (sinon les barres n'ont que quelques pixels de
 * haut), libellés d'axe courts et à plat ; l'infobulle garde le libellé complet. Sur ordinateur, `options` tel quel.
 */
function adapterGraphique(config, libellesCourts) {
  if (!TELEPHONE.matches) return config;
  const complets = config.data.labels;
  const { options } = config;
  config.data.labels = libellesCourts;
  options.aspectRatio = 1.15;
  options.plugins.tooltip = { callbacks: { title: (points) => complets[points[0]?.dataIndex] || "" } };
  Object.assign(options.scales.x.ticks, { maxRotation: 0, autoSkip: true, autoSkipPadding: 8 });
  return config;
}

export function renderGraphiques(macro, activites) {
  const semaines = macro?.semaines || [];

  // 1. Volume & Charge Hebdomadaire (8 sem.)
  const macroBadge = document.getElementById("macro-volume-badge");
  const totHeures8s = semaines.reduce((acc, s) => acc + (Number(s.duree_totale_heures) || 0), 0);
  if (macroBadge) {
    macroBadge.innerText = `${totHeures8s.toFixed(1)} h sur 8 sem.`;
  }

  const macroCanvas = document.getElementById("macroVolumeChart");
  if (macroCanvas) {
    if (state.macroVolumeChartInstance) state.macroVolumeChartInstance.destroy();
    state.macroVolumeChartInstance = new Chart(macroCanvas.getContext("2d"), adapterGraphique({
      type: "bar",
      data: {
        labels: semaines.map((s) => s.label),
        datasets: [
          {
            label: "Course (km)",
            data: semaines.map((s) => s.course_km || 0),
            backgroundColor: "rgba(56, 189, 248, 0.75)",
            yAxisID: "y"
          },
          {
            label: "Vélo (h)",
            data: semaines.map((s) => s.velo_heures || 0),
            backgroundColor: "rgba(251, 191, 36, 0.75)",
            yAxisID: "y"
          },
          {
            label: "Natation (km)",
            data: semaines.map((s) => s.natation_km || 0),
            backgroundColor: "rgba(16, 185, 129, 0.75)",
            yAxisID: "y"
          },
          {
            label: "Charge d'entraînement",
            data: semaines.map((s) => s.charge_totale || 0),
            type: "line",
            borderColor: "#f43f5e",
            backgroundColor: "rgba(244, 63, 94, 0.2)",
            tension: 0.3,
            yAxisID: "y1"
          }
        ]
      },
      options: {
        responsive: true,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: "#cbd5e1", boxWidth: 12 } } },
        scales: {
          x: { ticks: { color: "#94a3b8" }, grid: { display: false } },
          y: { position: "left", ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
          y1: { position: "right", ticks: { color: "#fda4af" }, grid: { drawOnChartArea: false } }
        }
      }
    }, semaines.map((s) => String(s.label || "").split(" ")[0])));
  }

  // 2. Efficiency Factor (EF) en Zone 2 Pure
  const runEF = macro?.ef_course_z2 || [];
  const bikeEF = macro?.ef_velo_z2 || [];
  const badgesEl = document.getElementById("ef-badges");
  const emptyMsgEl = document.getElementById("ef-empty-msg");
  const efCanvas = document.getElementById("efChart");

  if (badgesEl) {
    const chips = [];
    if (runEF.length > 0) {
      const evo = macro.ef_course_evolution_pct;
      const evoTxt = evo !== null && evo !== undefined ? ` (${evo >= 0 ? "+" : ""}${evo}%)` : "";
      chips.push(
        `<span class="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-semibold">CAP EF : ${runEF[runEF.length - 1].ef}${evoTxt}</span>`
      );
    }
    if (bikeEF.length > 0) {
      const evo = macro.ef_velo_evolution_pct;
      const evoTxt = evo !== null && evo !== undefined ? ` (${evo >= 0 ? "+" : ""}${evo}%)` : "";
      chips.push(
        `<span class="px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30 font-semibold">Vélo EF : ${bikeEF[bikeEF.length - 1].ef}${evoTxt}</span>`
      );
    }
    badgesEl.innerHTML = chips.join("");
  }

  if (efCanvas) {
    if (state.efChartInstance) {
      state.efChartInstance.destroy();
      state.efChartInstance = null;
    }

    if (runEF.length === 0 && bikeEF.length === 0) {
      efCanvas.classList.add("hidden");
      emptyMsgEl?.classList.remove("hidden");
    } else {
      efCanvas.classList.remove("hidden");
      emptyMsgEl?.classList.add("hidden");

      const allDates = [...new Set([...runEF.map((p) => p.date), ...bikeEF.map((p) => p.date)])].sort();
      const runMap = Object.fromEntries(runEF.map((p) => [p.date, p.ef]));
      const bikeMap = Object.fromEntries(bikeEF.map((p) => [p.date, p.ef]));

      const datasets = [];
      if (runEF.length > 0) {
        datasets.push({
          label: "EF CAP (m/min / BPM)",
          data: allDates.map((d) => runMap[d] ?? null),
          borderColor: "#10b981",
          backgroundColor: "rgba(16, 185, 129, 0.15)",
          tension: 0.3,
          spanGaps: true,
          yAxisID: "y"
        });
      }
      if (bikeEF.length > 0) {
        datasets.push({
          label: "EF Vélo (W / BPM)",
          data: allDates.map((d) => bikeMap[d] ?? null),
          borderColor: "#fbbf24",
          backgroundColor: "rgba(251, 191, 36, 0.15)",
          tension: 0.3,
          spanGaps: true,
          yAxisID: runEF.length > 0 ? "y1" : "y"
        });
      }

      const scales = {
        x: { ticks: { color: "#94a3b8" }, grid: { display: false } },
        y: { position: "left", ticks: { color: "#6ee7b7" }, grid: { color: "rgba(148,163,184,0.08)" } }
      };
      if (runEF.length > 0 && bikeEF.length > 0) {
        scales.y1 = { position: "right", ticks: { color: "#fcd34d" }, grid: { drawOnChartArea: false } };
      }

      state.efChartInstance = new Chart(efCanvas.getContext("2d"), adapterGraphique({
        type: "line",
        data: { labels: allDates, datasets },
        options: {
          responsive: true,
          interaction: { mode: "index", intersect: false },
          plugins: { legend: { labels: { color: "#cbd5e1", boxWidth: 12 } } },
          scales
        }
      }, allDates.map(jourEtMois)));
    }
  }

  // 3. Répartition Cardiaque par Séance (15 dernières activités)
  const hrCanvas = document.getElementById("hrChart");
  if (hrCanvas) {
    if (state.chartInstance) state.chartInstance.destroy();
    const recent = [...(activites || [])].reverse();
    state.chartInstance = new Chart(hrCanvas.getContext("2d"), adapterGraphique({
      type: "bar",
      data: {
        labels: recent.map((a) => `${(a[0] || "").slice(5)} (${a[1] || ""})`),
        datasets: [
          {
            label: "Zone 2 (min)",
            data: recent.map((a) => Math.round(Number(a[6]) || 0)),
            backgroundColor: "rgba(16, 185, 129, 0.8)"
          },
          {
            label: "> Zone 2 (min)",
            data: recent.map((a) => Math.round(Number(a[7]) || 0)),
            backgroundColor: "rgba(244, 63, 94, 0.8)"
          }
        ]
      },
      options: {
        responsive: true,
        plugins: { legend: { labels: { color: "#cbd5e1", boxWidth: 12 } } },
        scales: {
          x: { stacked: true, ticks: { color: "#94a3b8" }, grid: { display: false } },
          y: { stacked: true, ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } }
        }
      }
    }, recent.map((a) => jourEtMois(a[0]))));
  }
}
