// Séances de musculation : catalogue d'exercices, fenêtre de saisie (exercices, séries, charges),
// enregistrement, modification et duplication d'une séance.
import { state } from "./state.js";
import * as api from "./api.js";
import { afficherToast, chargerDashboard } from "./main.js";
import { fermerDetailDrawer } from "./ui_detail_seance.js";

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
          <select onchange="choisirExerciceMuscu(${exoIdx}, this.value)" class="min-w-0 max-w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-white">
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
