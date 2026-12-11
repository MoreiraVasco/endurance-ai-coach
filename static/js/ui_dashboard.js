import { DISCIPLINES_JOURS_FIXES, ETATS_FORME, state } from "./state.js";
import * as api from "./api.js";
import {
  escapeHtml,
  afficherToast,
  formaterDateFr,
  chargerDashboard
} from "./main.js";
import { styleBadgeDiscipline } from "./ui_planning.js";

export const CATALOGUE_EXERCICES = [
  {
    groupe: "Jambes & Chaîne postérieure",
    items: [
      "Squat barre",
      "Goblet Squat haltère",
      "Presse à cuisses",
      "Fentes bulgares",
      "Fentes marchées",
      "Soulevé de terre roumain",
      "Hip Thrust",
      "Leg Extension",
      "Leg Curl ischios",
      "Extensions mollets debout",
      "Extensions mollets assis"
    ]
  },
  {
    groupe: "Haut du corps pectoraux & triceps",
    items: [
      "Développé couché",
      "Développé incliné haltères",
      "Développé militaire",
      "Développé machine convergente",
      "Élévations latérales",
      "Dips",
      "Pompes"
    ]
  },
  {
    groupe: "Haut du corps dos & biceps",
    items: [
      "Tirage vertical poulie",
      "Tractions",
      "Rowing barre / haltère",
      "Tirage horizontal poulie",
      "Curl biceps barre / haltères",
      "Curl poulie",
      "Curl poulie marteau",
      "Face Pull poulie"
    ]
  },
  {
    groupe: "Gainage & Core",
    items: [
      "Gainage planche (sec)",
      "Gainage latéral (sec)",
      "Ab Wheel / Roue abdos",
      "Relevés de jambes suspendu",
      "Russian Twist",
      "Bird-Dog / Dead Bug"
    ]
  }
];

export function ouvrirModalMuscu() {
  state.muscuEditId = null;
  document.getElementById("muscu-panel-title").innerText = "Nouvelle séance de musculation";
  document.getElementById("muscu-submit-btn").innerText = "Enregistrer la séance";
  document.getElementById("muscu-date").value = new Date().toISOString().slice(0, 10);
  document.getElementById("muscu-duree").value = "45";
  document.getElementById("muscu-bpm-moy").value = "";
  document.getElementById("muscu-bpm-max").value = "";
  state.exercicesMuscu = [
    {
      nom: "Squat barre",
      series: [
        { reps: 10, poids: 40 },
        { reps: 10, poids: 40 },
        { reps: 10, poids: 40 }
      ]
    }
  ];
  renderExercicesMuscu();
  document.getElementById("muscu-modal").classList.remove("hidden");
}

export function fermerModalMuscu() {
  document.getElementById("muscu-modal").classList.add("hidden");
}

export function genererOptionsExercices(selectedNom) {
  return CATALOGUE_EXERCICES.map(
    (cat) => `
    <optgroup label="${cat.groupe}">
      ${cat.items
        .map((nom) => `<option value="${nom}" ${nom === selectedNom ? "selected" : ""}>${nom}</option>`)
        .join("")}
    </optgroup>
  `
  ).join("");
}

export function renderExercicesMuscu() {
  const container = document.getElementById("muscu-exercices-container");
  const recap = document.getElementById("muscu-recap-live");

  if (state.exercicesMuscu.length === 0) {
    container.innerHTML = `<p class="text-xs text-slate-500 italic">Aucun exercice ajouté. Clique sur « + Ajouter un exercice ».</p>`;
    recap.innerText = "";
    return;
  }

  let totalSeries = 0;
  let totalTonnage = 0;

  container.innerHTML = state.exercicesMuscu
    .map((exo, exoIdx) => {
      const seriesHtml = exo.series
        .map((s, sIdx) => {
          totalSeries += 1;
          totalTonnage += (Number(s.reps) || 0) * (Number(s.poids) || 0);
          return `
        <div class="flex flex-wrap items-center gap-2 bg-slate-950/80 border border-slate-800/80 rounded-lg px-2.5 py-1.5 text-xs">
          <span class="font-semibold text-purple-300 w-14">Série ${sIdx + 1}</span>

          <div class="flex items-center gap-1">
            <span class="text-slate-400">Reps :</span>
            <button type="button" onclick="ajusterSerieMuscu(${exoIdx}, ${sIdx}, 'reps', -1)" class="w-6 h-6 bg-slate-800 hover:bg-slate-700 rounded text-slate-200 font-bold">-</button>
            <input type="number" min="1" max="300" value="${s.reps}" onchange="definirSerieMuscu(${exoIdx}, ${sIdx}, 'reps', this.value)" class="w-14 text-center bg-slate-900 border border-slate-700 rounded py-0.5 text-slate-100 font-semibold" />
            <button type="button" onclick="ajusterSerieMuscu(${exoIdx}, ${sIdx}, 'reps', 1)" class="w-6 h-6 bg-slate-800 hover:bg-slate-700 rounded text-slate-200 font-bold">+</button>
          </div>

          <div class="flex items-center gap-1 ml-1">
            <span class="text-slate-400">Poids (kg) :</span>
            <button type="button" onclick="ajusterSerieMuscu(${exoIdx}, ${sIdx}, 'poids', -2.5)" class="px-1.5 h-6 bg-slate-800 hover:bg-slate-700 rounded text-slate-200 font-bold">-2.5</button>
            <input type="number" min="0" max="500" step="0.5" value="${s.poids}" onchange="definirSerieMuscu(${exoIdx}, ${sIdx}, 'poids', this.value)" class="w-16 text-center bg-slate-900 border border-slate-700 rounded py-0.5 text-slate-100 font-semibold" />
            <button type="button" onclick="ajusterSerieMuscu(${exoIdx}, ${sIdx}, 'poids', 2.5)" class="px-1.5 h-6 bg-slate-800 hover:bg-slate-700 rounded text-slate-200 font-bold">+2.5</button>
          </div>

          <button type="button" onclick="supprimerSerieMuscu(${exoIdx}, ${sIdx})" class="ml-auto text-slate-500 hover:text-rose-400 px-1.5" title="Supprimer cette série">✕</button>
        </div>`;
        })
        .join("");

      return `
      <div class="bg-slate-950/60 border border-slate-800 rounded-xl p-3 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <select onchange="choisirExerciceMuscu(${exoIdx}, this.value)" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-white">
            ${genererOptionsExercices(exo.nom)}
          </select>
          <div class="flex items-center gap-2">
            <button type="button" onclick="ajouterSerieMuscu(${exoIdx})" class="px-2.5 py-1 rounded-lg text-[11px] bg-slate-800 hover:bg-slate-700 text-emerald-300 font-semibold">+ Série</button>
            <button type="button" onclick="supprimerExerciceMuscu(${exoIdx})" class="px-2 py-1 rounded-lg text-[11px] bg-rose-500/15 hover:bg-rose-500/25 text-rose-300">Retirer</button>
          </div>
        </div>
        <div class="space-y-1.5">${seriesHtml}</div>
      </div>`;
    })
    .join("");

  recap.innerText = `${state.exercicesMuscu.length} exercice(s) • ${totalSeries} série(s) • Tonnage : ${Math.round(totalTonnage)} kg`;
}

export function ajouterExerciceMuscu() {
  state.exercicesMuscu.push({
    nom: "Gainage planche (sec)",
    series: [
      { reps: 45, poids: 0 },
      { reps: 45, poids: 0 }
    ]
  });
  renderExercicesMuscu();
}

// Appelée depuis le <select> de chaque exercice : `state` n'est pas accessible depuis un attribut HTML
export function choisirExerciceMuscu(exoIdx, nom) {
  const exo = state.exercicesMuscu[exoIdx];
  if (exo) exo.nom = nom;
}

export function supprimerExerciceMuscu(idx) {
  state.exercicesMuscu.splice(idx, 1);
  renderExercicesMuscu();
}

export function ajouterSerieMuscu(exoIdx) {
  const series = state.exercicesMuscu[exoIdx].series;
  const derniere = series[series.length - 1] || { reps: 10, poids: 0 };
  series.push({ reps: derniere.reps, poids: derniere.poids });
  renderExercicesMuscu();
}

export function supprimerSerieMuscu(exoIdx, sIdx) {
  state.exercicesMuscu[exoIdx].series.splice(sIdx, 1);
  renderExercicesMuscu();
}

export function ajusterSerieMuscu(exoIdx, sIdx, champ, delta) {
  const s = state.exercicesMuscu[exoIdx].series[sIdx];
  const minVal = champ === "reps" ? 1 : 0;
  s[champ] = Math.max(minVal, Math.round((Number(s[champ]) + delta) * 10) / 10);
  renderExercicesMuscu();
}

export function definirSerieMuscu(exoIdx, sIdx, champ, val) {
  const s = state.exercicesMuscu[exoIdx].series[sIdx];
  const minVal = champ === "reps" ? 1 : 0;
  s[champ] = Math.max(minVal, Number(val) || minVal);
  renderExercicesMuscu();
}

export async function enregistrerMusculation(btn) {
  const payload = {
    date_act: document.getElementById("muscu-date").value,
    groupe_musculaire: document.getElementById("muscu-groupe").value,
    duree_min: parseFloat(document.getElementById("muscu-duree").value || "45"),
    rpe: parseInt(document.getElementById("muscu-rpe").value || "7", 10),
    bpm_moy: parseInt(document.getElementById("muscu-bpm-moy").value || "0", 10) || 0,
    bpm_max: parseInt(document.getElementById("muscu-bpm-max").value || "0", 10) || 0,
    exercices: state.exercicesMuscu
  };

  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Enregistrement...";
  try {
    const data = await api.apiSaveMusculation(state.muscuEditId, payload);
    fermerModalMuscu();
    afficherToast(
      data.seances_validees
        ? `Séance de musculation enregistrée ! ${data.seances_validees} séance(s) du planning validée(s).`
        : "Séance de musculation enregistrée !",
      "success"
    );
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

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
      const isRepos = (s.discipline || "").toLowerCase().includes("repos");
      // Envoi sur la montre choisie ; COROS ne reçoit que course, vélo et trail, d'aujourd'hui à J+90 :
      // sinon, la raison (calculée par le serveur) remplace le bouton
      const coros = state.montre.marque === "coros";
      const envoyable = !isRepos && s.etapes_garmin && s.etapes_garmin.length > 0;
      const actionMontre = !envoyable
        ? ""
        : coros && s.envoi_coros
        ? `<span class="text-[11px] text-slate-500">${escapeHtml(s.envoi_coros)}</span>`
        : `<button type="button" onclick="envoyerVersMontre(${idx}, this)" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/40 transition">
               Envoyer ${coros ? "COROS" : "Garmin"}
             </button>`;

      return `
        <article class="glass-card rounded-xl p-4 flex flex-col justify-between space-y-3 border border-slate-800/90">
          <div class="space-y-2.5">
            <div class="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-2">
              <div>
                <span class="text-sm font-extrabold text-white">${escapeHtml(s.jour)}</span>
                ${s.date_fr ? `<span class="text-xs text-slate-400 ml-1.5">${escapeHtml(s.date_fr)}</span>` : ""}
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
      const isMuscu = /muscu|strength|renfo|ppg/i.test(String(sport || ""));
      const btnDupliquer = isMuscu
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

function _peuplerFormulaireMusculation(act, { modeDuplication = false } = {}) {
  state.muscuEditId = modeDuplication ? null : act.activity_id;
  const dyn = act.dynamiques || {};

  document.getElementById("muscu-panel-title").innerText = modeDuplication
    ? "Dupliquer la séance de musculation"
    : "Modifier la séance de musculation";
  document.getElementById("muscu-submit-btn").innerText = modeDuplication
    ? "Enregistrer la copie"
    : "Enregistrer les modifications";

  const dateInput = document.getElementById("muscu-date");
  if (dateInput) {
    dateInput.value = modeDuplication
      ? new Date().toISOString().slice(0, 10)
      : String(act.date || "").slice(0, 10);
  }

  const selGroupe = document.getElementById("muscu-groupe");
  if (selGroupe && dyn.groupe_musculaire) {
    selGroupe.value = dyn.groupe_musculaire;
  }
  document.getElementById("muscu-duree").value = Math.round(Number(act.duree_min) || 45);
  document.getElementById("muscu-rpe").value = String(parseInt(String(dyn.rpe_effort || "7"), 10) || 7);
  document.getElementById("muscu-bpm-moy").value = act.bpm_moy || "";
  document.getElementById("muscu-bpm-max").value = act.bpm_max || "";

  const exosRaw = Array.isArray(dyn.exercices_liste) ? dyn.exercices_liste : [];
  state.exercicesMuscu = exosRaw.length
    ? exosRaw.map((ex) => ({
        nom: ex.nom,
        series: (ex.series || []).map((s) => ({
          reps: Number(s.reps) || 10,
          poids: Number(s.poids_kg ?? s.poids ?? 0)
        }))
      }))
    : [{ nom: "Squat barre", series: [{ reps: 10, poids: 40 }] }];

  renderExercicesMuscu();
  fermerDetailDrawer();
  document.getElementById("muscu-modal").classList.remove("hidden");

  if (modeDuplication && dateInput) {
    setTimeout(() => {
      dateInput.focus();
      try {
        if (typeof dateInput.showPicker === "function") {
          dateInput.showPicker();
        }
      } catch {
        // Ignore si le navigateur bloque l'ouverture automatique du sélecteur de date
      }
    }, 60);
  }
}

export function ouvrirEditionMusculation(act) {
  _peuplerFormulaireMusculation(act, { modeDuplication: false });
}

export async function dupliquerSeanceMuscu(actIdOrObj, event) {
  if (event) event.stopPropagation();
  if (!actIdOrObj) return;

  try {
    let act = actIdOrObj;
    if (typeof actIdOrObj === "string") {
      act = await api.apiGetActiviteDetail(actIdOrObj);
    }
    _peuplerFormulaireMusculation(act, { modeDuplication: true });
    afficherToast("Choisis la date cible puis clique sur « Enregistrer la copie ».", "info");
  } catch (err) {
    afficherToast("Erreur : " + err.message, "error");
  }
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

  tbody.innerHTML = laps
    .map((lap, idx) => {
      const dist = lap.distance_km > 0 ? `${Number(lap.distance_km).toFixed(2)} km` : "-";
      const duree = lap.duree_min !== undefined ? formaterDureeMin(lap.duree_min) : "-";
      const allure = lap.allure || (lap.vitesse_kmh > 0 ? `${lap.vitesse_kmh} km/h` : "-");
      const fc = lap.bpm_moy ? `${lap.bpm_moy}/${lap.bpm_max || "-"}` : "-";
      const pwr = lap.puissance_w ? `${lap.puissance_w} W` : "-";
      const cad = lap.cadence ? `${lap.cadence}` : "-";
      const gct = lap.gct_ms ? `${lap.gct_ms} ms` : "-";
      return `
        <tr class="text-slate-300">
          <td class="py-1.5 pr-3 font-mono text-slate-400">#${lap.tour || idx + 1}</td>
          <td class="py-1.5 pr-3">${escapeHtml(lap.type || "-")}</td>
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
    state.macroVolumeChartInstance = new Chart(macroCanvas.getContext("2d"), {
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
    });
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

      state.efChartInstance = new Chart(efCanvas.getContext("2d"), {
        type: "line",
        data: { labels: allDates, datasets },
        options: {
          responsive: true,
          interaction: { mode: "index", intersect: false },
          plugins: { legend: { labels: { color: "#cbd5e1", boxWidth: 12 } } },
          scales
        }
      });
    }
  }

  // 3. Répartition Cardiaque par Séance (15 dernières activités)
  const hrCanvas = document.getElementById("hrChart");
  if (hrCanvas) {
    if (state.chartInstance) state.chartInstance.destroy();
    const recent = [...(activites || [])].reverse();
    state.chartInstance = new Chart(hrCanvas.getContext("2d"), {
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
    });
  }
}
