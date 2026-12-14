import { MOMENTS_JOURNEE, state } from "./state.js";
import * as api from "./api.js";
import {
  escapeHtml,
  afficherToast,
  formaterDateFr,
  changerOnglet,
  chargerDashboard
} from "./main.js";

/** Pastilles du moment d'une séance : « matin » ou « matin (à la suite) » ; vide si le moment est libre. */
export function badgeMoment(moment) {
  const libelle = MOMENTS_JOURNEE[(moment || "").split(" ")[0]];
  if (!libelle) return "";
  const classes = "ml-1.5 px-1.5 py-0.5 rounded text-[11px] font-medium border";
  const suite = moment.includes("à la suite")
    ? `<span class="${classes} bg-cyan-500/10 text-cyan-300 border-cyan-500/30" title="À enchaîner directement après la séance précédente">↳ À la suite</span>`
    : "";
  return `<span class="${classes} bg-amber-500/10 text-amber-300 border-amber-500/30">${libelle}</span>${suite}`;
}

export function styleBadgeDiscipline(discipline) {
  const d = (discipline || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "");
  if (d.includes("objectif") || d.includes("competition")) {
    return "bg-rose-500/15 text-rose-300 border-rose-500/40";
  }
  if (d.includes("nat") || d.includes("swim")) {
    return "bg-emerald-500/15 text-emerald-300 border-emerald-500/40";
  }
  if (d.includes("velo") || d.includes("cycl") || d.includes("bik") || d.includes("ride")) {
    return "bg-amber-500/15 text-amber-300 border-amber-500/40";
  }
  if (d.includes("cap") || d.includes("course") || d.includes("run")) {
    return "bg-sky-500/15 text-sky-300 border-sky-500/40";
  }
  if (d.includes("musc") || d.includes("renf") || d.includes("strength")) {
    return "bg-purple-500/15 text-purple-300 border-purple-500/40";
  }
  return "bg-slate-800/80 text-slate-300 border-slate-700";
}

export function changerSousOngletExcel(nom) {
  state.sousOngletExcelActif = nom;
  const sousOnglets = ["quotidien", "hebdo", "reperes", "regles"];
  sousOnglets.forEach((key) => {
    const panel = document.getElementById(`excel-subpanel-${key}`);
    const btn = document.getElementById(`excel-subbtn-${key}`);
    if (!panel || !btn) return;
    if (key === nom) {
      panel.classList.remove("hidden");
      btn.classList.remove("text-slate-400", "hover:text-slate-200");
      btn.classList.add("bg-emerald-500", "text-slate-950");
    } else {
      panel.classList.add("hidden");
      btn.classList.remove("bg-emerald-500", "text-slate-950");
      btn.classList.add("text-slate-400", "hover:text-slate-200");
    }
  });
  majCompteurSousOngletExcel();
}

export function majCompteurSousOngletExcel() {
  const el = document.getElementById("excel-sub-counter");
  if (!el || !state.planningExcelActuel || !state.planningExcelActuel.actif) return;
  if (state.sousOngletExcelActif === "hebdo") {
    el.innerText = `${(state.planningExcelActuel.semaines || []).length} semaine(s) programmée(s)`;
  } else if (state.sousOngletExcelActif === "reperes") {
    el.innerText = "Repères chronométriques & protocoles nutritionnels";
  } else if (state.sousOngletExcelActif === "regles") {
    el.innerText = `${(state.planningExcelActuel.feuilles || []).length} onglet(s) dans le classeur`;
  }
}

export function changerModeVueQuotidien(mode) {
  state.modeVueQuotidienExcel = mode;
  const btnGrouped = document.getElementById("excel-view-grouped");
  const btnFlat = document.getElementById("excel-view-flat");
  if (btnGrouped && btnFlat) {
    if (mode === "grouped") {
      btnGrouped.classList.add("bg-slate-800", "text-white", "font-semibold");
      btnGrouped.classList.remove("text-slate-400", "font-medium");
      btnFlat.classList.remove("bg-slate-800", "text-white", "font-semibold");
      btnFlat.classList.add("text-slate-400", "font-medium");
    } else {
      btnFlat.classList.add("bg-slate-800", "text-white", "font-semibold");
      btnFlat.classList.remove("text-slate-400", "font-medium");
      btnGrouped.classList.remove("bg-slate-800", "text-white", "font-semibold");
      btnGrouped.classList.add("text-slate-400", "font-medium");
    }
  }
  renderPlanningQuotidienExcel();
}

export function allerSemaineCibleExcel() {
  if (!state.planningExcelActuel || !state.planningExcelActuel.actif) return;
  changerOnglet("excel");
  changerSousOngletExcel("quotidien");
  const cibleCode = state.planningExcelActuel.semaine_a_planifier?.semaine_code;
  const selSem = document.getElementById("excel-filter-semaine");
  if (selSem && cibleCode) {
    selSem.value = cibleCode;
  }
  document.getElementById("excel-filter-discipline").value = "all";
  document.getElementById("excel-filter-phase").value = "all";
  document.getElementById("excel-filter-statut").value = "all";
  document.getElementById("excel-search-input").value = "";
  renderPlanningQuotidienExcel();
}

export function ouvrirSemaineDansQuotidien(semaineCode) {
  changerSousOngletExcel("quotidien");
  const selSem = document.getElementById("excel-filter-semaine");
  if (selSem) selSem.value = semaineCode;
  renderPlanningQuotidienExcel();
}

export function naviguerSemaineExcel(delta) {
  if (!state.planningExcelActuel || !state.planningExcelActuel.semaines?.length) return;
  const selSem = document.getElementById("excel-filter-semaine");
  const codes = state.planningExcelActuel.semaines.map((s) => s.semaine_code);
  const valActuelle = selSem.value;

  if (valActuelle === "all") {
    const cible = state.planningExcelActuel.semaine_a_planifier?.semaine_code || codes[0];
    selSem.value = cible;
  } else {
    const idx = codes.indexOf(valActuelle);
    const nouvelIdx = Math.max(0, Math.min(codes.length - 1, (idx === -1 ? 0 : idx) + delta));
    selSem.value = codes[nouvelIdx];
  }
  renderPlanningQuotidienExcel();
}

export function reinitialiserFiltresExcel() {
  document.getElementById("excel-filter-semaine").value = "all";
  document.getElementById("excel-filter-discipline").value = "all";
  document.getElementById("excel-filter-phase").value = "all";
  document.getElementById("excel-filter-statut").value = "all";
  document.getElementById("excel-search-input").value = "";
  renderPlanningQuotidienExcel();
}

export function styleBadgeStatutExcel(statut) {
  const s = (statut || "").toLowerCase();
  if (s === "fait") {
    return "bg-emerald-500/15 text-emerald-300 border-emerald-500/40";
  }
  if (s.includes("adapt")) {
    return "bg-amber-500/15 text-amber-300 border-amber-500/40";
  }
  if (s.includes("annul")) {
    return "bg-rose-500/15 text-rose-300 border-rose-500/40";
  }
  return "bg-slate-800/90 text-slate-300 border-slate-700";
}

export function correspondDisciplineExcel(discipline, filtre) {
  if (filtre === "all") return true;
  const d = (discipline || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "");
  if (filtre === "natation") return d.includes("nat") || d.includes("swim");
  if (filtre === "velo") return d.includes("velo") || d.includes("cycl") || d.includes("bike");
  if (filtre === "cap") return d.includes("cap") || d.includes("course") || d.includes("run");
  if (filtre === "muscu") return d.includes("musc") || d.includes("renf") || d.includes("ppg");
  if (filtre === "repos") return d.includes("repos") || d.includes("off");
  return true;
}

export function renderPageProgrammeExcel(planning) {
  const emptyBox = document.getElementById("excel-page-empty");
  const contentBox = document.getElementById("excel-page-content");
  const navBadge = document.getElementById("tab-excel-badge");
  const objBanner = document.getElementById("excel-objectif-banner");
  const titreObj =
    planning?.en_tete_objectif?.titre_objectif ||
    state.profilEntrainementActif?.nom_competition ||
    "";

  if (objBanner) {
    objBanner.innerText = titreObj ? `Objectif actif : ${titreObj}` : "";
  }

  if (!planning || !planning.actif) {
    emptyBox.classList.remove("hidden");
    contentBox.classList.add("hidden");
    if (navBadge) navBadge.classList.add("hidden");
    return;
  }

  emptyBox.classList.add("hidden");
  contentBox.classList.remove("hidden");

  const semaines = planning.semaines || [];
  const seances = planning.seances || [];
  const feuilles = planning.feuilles || [];
  const cible = planning.semaine_a_planifier || {};

  if (navBadge) {
    navBadge.innerText = `${semaines.length} sem.`;
    navBadge.classList.remove("hidden");
  }

  document.getElementById("excel-page-filename").innerText = planning.fichier || "Planning.xlsx";
  const dateDebutPrep = semaines[0]?.date_debut || "-";
  const dateFinPrep = semaines[semaines.length - 1]?.date_fin || "-";
  document.getElementById("excel-page-meta").innerText =
    `Importé le ${planning.date_import || "-"} • Période : ${dateDebutPrep} → ${dateFinPrep} • ${feuilles.length} onglet(s) intégrés`;

  const totMin = semaines.reduce((acc, s) => acc + (s.volume_total_min || 0), 0);
  const totHeures = Math.round((totMin / 60) * 10) / 10;
  const totNatMin = semaines.reduce((acc, s) => acc + (s.natation_min || 0), 0);
  const totVeloMin = semaines.reduce((acc, s) => acc + (s.velo_min || 0), 0);
  const totCapMin = semaines.reduce((acc, s) => acc + (s.course_min || 0), 0);
  const totMuscuMin = semaines.reduce((acc, s) => acc + (s.muscu_min || 0), 0);
  const nbFaites = seances.filter((s) => (s.statut_excel || "").toLowerCase() === "fait").length;
  const nbActives = seances.filter((s) => !correspondDisciplineExcel(s.discipline, "repos")).length;

  document.getElementById("excel-kpi-grid").innerHTML = `
    <div class="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
      <span class="text-[11px] text-slate-400">Macro-cycle</span>
      <p class="text-lg font-bold text-white mt-0.5">${semaines.length} semaines</p>
      <p class="text-[11px] text-slate-400 truncate mt-0.5">${semaines[0]?.semaine_code || "S01"} → ${semaines[semaines.length - 1]?.semaine_code || "-"}</p>
    </div>
    <div class="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
      <span class="text-[11px] text-slate-400">Séances planifiées</span>
      <p class="text-lg font-bold text-sky-300 mt-0.5">${nbActives} séances</p>
      <p class="text-[11px] text-emerald-400 truncate mt-0.5">${nbFaites} validée(s) « Fait »</p>
    </div>
    <div class="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
      <span class="text-[11px] text-slate-400">Volume Total Plan</span>
      <p class="text-lg font-bold text-emerald-300 mt-0.5">${totHeures} h</p>
      <p class="text-[11px] text-slate-400 truncate mt-0.5">${totMin} minutes cumulées</p>
    </div>
    <div class="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
      <span class="text-[11px] text-slate-400">Natation / Vélo</span>
      <p class="text-sm font-bold text-amber-300 mt-1">${Math.round(totNatMin / 60)}h Nat • ${Math.round(totVeloMin / 60)}h Vélo</p>
      <p class="text-[11px] text-slate-400 truncate mt-0.5">${totNatMin}m • ${totVeloMin}m</p>
    </div>
    <div class="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
      <span class="text-[11px] text-slate-400">CAP / Renfo</span>
      <p class="text-sm font-bold text-purple-300 mt-1">${Math.round(totCapMin / 60)}h CAP • ${Math.round(totMuscuMin / 60)}h Renfo</p>
      <p class="text-[11px] text-slate-400 truncate mt-0.5">${totCapMin}m • ${totMuscuMin}m</p>
    </div>
    <div onclick="allerSemaineCibleExcel()" class="bg-emerald-950/40 border border-emerald-500/30 rounded-xl p-3 cursor-pointer hover:border-emerald-400/60 transition">
      <span class="text-[11px] text-emerald-300 font-semibold">★ Semaine cible IA</span>
      <p class="text-base font-bold text-white mt-0.5 truncate">${escapeHtml(cible.semaine_code || "-")} • ${cible.volume_total_min || 0} min</p>
      <p class="text-[11px] text-emerald-200/80 truncate mt-0.5">${escapeHtml(cible.phase || "-")}</p>
    </div>
  `;

  const selSem = document.getElementById("excel-filter-semaine");
  const prevSem = selSem.value;
  selSem.innerHTML =
    `<option value="all">Toutes les semaines (${semaines.length})</option>` +
    semaines
      .map((s) => {
        const star = s.semaine_code === cible.semaine_code ? "★ " : "";
        return `<option value="${escapeHtml(s.semaine_code)}">${star}${escapeHtml(s.semaine_code)} (${escapeHtml(s.date_debut || "")}) – ${escapeHtml(s.phase)}</option>`;
      })
      .join("");
  if (prevSem && [...selSem.options].some((o) => o.value === prevSem)) {
    selSem.value = prevSem;
  }

  const selPhase = document.getElementById("excel-filter-phase");
  const prevPhase = selPhase.value;
  const phasesUniques = [...new Set(semaines.map((s) => s.phase).filter(Boolean))];
  selPhase.innerHTML =
    `<option value="all">Toutes phases (${phasesUniques.length})</option>` +
    phasesUniques.map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("");
  if (prevPhase && [...selPhase.options].some((o) => o.value === prevPhase)) {
    selPhase.value = prevPhase;
  }

  renderPlanningQuotidienExcel();
  renderVueMacroHebdoExcel();
  renderReperesEtNutritionExcel();
  renderReglesEtFeuillesBrutesExcel();
  majCompteurSousOngletExcel();
}

export function renderPlanningQuotidienExcel() {
  const container = document.getElementById("excel-quotidien-container");
  if (!container || !state.planningExcelActuel || !state.planningExcelActuel.actif) return;

  const filtreSem = document.getElementById("excel-filter-semaine").value;
  const filtreDisc = document.getElementById("excel-filter-discipline").value;
  const filtrePhase = document.getElementById("excel-filter-phase").value;
  const filtreStatut = document.getElementById("excel-filter-statut").value;
  const recherche = (document.getElementById("excel-search-input").value || "")
    .trim()
    .toLowerCase();

  const seances = state.planningExcelActuel.seances || [];
  const semainesMap = Object.fromEntries(
    (state.planningExcelActuel.semaines || []).map((s) => [s.semaine_code, s])
  );
  const cibleCode = state.planningExcelActuel.semaine_a_planifier?.semaine_code;

  const filtrees = seances.filter((s) => {
    if (filtreSem !== "all" && s.semaine_code !== filtreSem) return false;
    if (!correspondDisciplineExcel(s.discipline, filtreDisc)) return false;
    if (filtrePhase !== "all" && s.phase !== filtrePhase) return false;
    if (filtreStatut !== "all" && (s.statut_excel || "À faire") !== filtreStatut) return false;
    if (recherche) {
      const bloc = [
        s.semaine_code,
        s.date_seance,
        s.jour,
        s.moment,
        s.phase,
        s.discipline,
        s.distance_cible,
        s.intensite,
        s.contenu,
        s.nutrition_consigne,
        s.statut_excel,
        s.rpe_reel,
        s.notes
      ]
        .join(" ")
        .toLowerCase();
      if (!bloc.includes(recherche)) return false;
    }
    return true;
  });

  if (state.sousOngletExcelActif === "quotidien") {
    const elCounter = document.getElementById("excel-sub-counter");
    if (elCounter) {
      elCounter.innerText = `${filtrees.length} ligne(s) affichée(s) sur ${seances.length}`;
    }
  }

  if (!filtrees.length) {
    container.innerHTML = `
      <div class="glass-card rounded-xl p-8 text-center space-y-2">
        <p class="text-sm text-slate-300 font-medium">Aucune séance ne correspond à ces filtres.</p>
        <button type="button" onclick="reinitialiserFiltresExcel()" class="px-3 py-1.5 rounded-lg text-xs bg-slate-800 hover:bg-slate-700 text-sky-300">
          Afficher tout le programme
        </button>
      </div>`;
    return;
  }

  if (state.modeVueQuotidienExcel === "flat") {
    container.innerHTML = `
      <div class="glass-card rounded-xl p-4 overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead>
            <tr class="border-b border-slate-800 text-slate-400 uppercase tracking-wider">
              <th class="py-2.5 pr-3">Sem.</th>
              <th class="py-2.5 pr-3">Date / Jour</th>
              <th class="py-2.5 pr-3">Phase</th>
              <th class="py-2.5 pr-3">Discipline</th>
              <th class="py-2.5 pr-3">Durée</th>
              <th class="py-2.5 pr-3">Distance</th>
              <th class="py-2.5 pr-3">Intensité</th>
              <th class="py-2.5 pr-3 min-w-[240px]">Contenu</th>
              <th class="py-2.5 pr-3 min-w-[200px]">Nutrition / Consigne</th>
              <th class="py-2.5 pr-3">Statut</th>
              <th class="py-2.5 text-right">Suivi</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-800/60">
            ${filtrees.map((s) => renderLigneSeanceExcel(s, true, cibleCode)).join("")}
          </tbody>
        </table>
      </div>`;
    return;
  }

  const groupes = [];
  const groupesIndex = {};
  filtrees.forEach((s) => {
    if (!groupesIndex[s.semaine_code]) {
      groupesIndex[s.semaine_code] = [];
      groupes.push({ code: s.semaine_code, items: groupesIndex[s.semaine_code] });
    }
    groupesIndex[s.semaine_code].push(s);
  });

  container.innerHTML = groupes
    .map((g) => {
      const metaSem = semainesMap[g.code] || {};
      const estCible = g.code === cibleCode;
      const estAssim = Boolean(metaSem.est_assimilation);
      const borderClass = estCible
        ? "border-emerald-500/50"
        : estAssim
        ? "border-amber-500/30"
        : "border-slate-800/90";

      const consignesBanner = metaSem.focus_nutrition
        ? `<div class="bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-2 text-xs text-slate-300">
             <span class="font-semibold text-emerald-300">Consignes clés semaine :</span> ${escapeHtml(metaSem.focus_nutrition)}
           </div>`
        : "";

      return `
        <article class="glass-card rounded-xl p-4 space-y-3 border ${borderClass}">
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-2.5">
            <div class="flex flex-wrap items-center gap-2">
              <span class="text-sm sm:text-base font-extrabold text-white">${escapeHtml(g.code)}</span>
              ${estCible ? `<span class="text-[11px] font-bold px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/40">★ Semaine cible IA</span>` : ""}
              ${estAssim ? `<span class="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">${/aff[uû]t|taper/i.test(metaSem.phase || "") ? "Affûtage" : "Assimilation"}</span>` : ""}
              <span class="text-xs text-slate-400">${escapeHtml(metaSem.date_debut || "")} → ${escapeHtml(metaSem.date_fin || "")}</span>
              <span class="text-xs font-medium px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-sky-300">${escapeHtml(metaSem.phase || g.items[0]?.phase || "")}</span>
            </div>

            <div class="flex flex-wrap items-center gap-2 text-xs">
              <span class="font-bold text-white bg-slate-950 border border-slate-800 px-2.5 py-1 rounded-lg">
                ${metaSem.volume_total_min || 0} min (${metaSem.volume_total_heures || 0} h)
              </span>
              <span class="text-emerald-300">Nat ${metaSem.natation_min || 0}m</span>
              <span class="text-amber-300">Vélo ${metaSem.velo_min || 0}m</span>
              <span class="text-sky-300">CAP ${metaSem.course_min || 0}m</span>
              ${(metaSem.muscu_min || 0) > 0 ? `<span class="text-purple-300">Renfo ${metaSem.muscu_min}m</span>` : ""}
            </div>
          </div>

          ${consignesBanner}

          <div class="overflow-x-auto">
            <table class="w-full text-left text-xs">
              <thead>
                <tr class="border-b border-slate-800 text-slate-400 uppercase tracking-wider">
                  <th class="py-2 pr-3">Date / Jour</th>
                  <th class="py-2 pr-3">Discipline</th>
                  <th class="py-2 pr-3">Durée</th>
                  <th class="py-2 pr-3">Distance</th>
                  <th class="py-2 pr-3">Intensité</th>
                  <th class="py-2 pr-3 min-w-[230px]">Contenu</th>
                  <th class="py-2 pr-3 min-w-[190px]">Nutrition / Consigne</th>
                  <th class="py-2 pr-3">Statut</th>
                  <th class="py-2 text-right">Suivi</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-800/60">
                ${g.items.map((s) => renderLigneSeanceExcel(s, false, cibleCode)).join("")}
              </tbody>
            </table>
          </div>
        </article>`;
    })
    .join("");
}

export function renderLigneSeanceExcel(s, inclureSemaine, cibleCode) {
  const isRepos = correspondDisciplineExcel(s.discipline, "repos");
  const rowBg = isRepos ? "bg-slate-950/40 text-slate-400" : "hover:bg-slate-800/40 text-slate-200";
  const statutVal = s.statut_excel || "À faire";
  const noteBadge =
    s.rpe_reel || s.notes
      ? `<div class="mt-1 text-[11px] text-amber-300/90">
           ${s.rpe_reel ? `RPE ${escapeHtml(s.rpe_reel)}` : ""}${s.rpe_reel && s.notes ? " • " : ""}${s.notes ? escapeHtml(s.notes) : ""}
         </div>`
      : "";

  const colSemaine = inclureSemaine
    ? `<td class="py-2.5 pr-3 font-bold whitespace-nowrap ${s.semaine_code === cibleCode ? "text-emerald-300" : "text-white"}">
         ${escapeHtml(s.semaine_code)} ${s.semaine_code === cibleCode ? "★" : ""}
       </td>`
    : "";

  const colPhase = inclureSemaine
    ? `<td class="py-2.5 pr-3 text-slate-400 whitespace-nowrap">${escapeHtml(s.phase)}</td>`
    : "";

  return `
    <tr class="${rowBg} transition align-top">
      ${colSemaine}
      <td class="py-2.5 pr-3 whitespace-nowrap">
        <span class="font-semibold text-slate-100">${escapeHtml(s.jour)}</span>
        <span class="text-slate-400 ml-1">${escapeHtml((s.date_seance || "").slice(5))}</span>
        ${badgeMoment(s.moment)}
      </td>
      ${colPhase}
      <td class="py-2.5 pr-3 whitespace-nowrap">
        <span class="px-2 py-0.5 rounded text-[11px] font-medium border ${styleBadgeDiscipline(s.discipline)}">
          ${escapeHtml(s.discipline)}
        </span>
      </td>
      <td class="py-2.5 pr-3 whitespace-nowrap font-semibold text-slate-200">
        ${s.duree_min > 0 ? `${s.duree_min} min` : "-"}
      </td>
      <td class="py-2.5 pr-3 whitespace-nowrap text-sky-300">
        ${escapeHtml(s.distance_cible || "-")}
      </td>
      <td class="py-2.5 pr-3 whitespace-nowrap text-amber-300/90 font-medium">
        ${escapeHtml(s.intensite || "-")}
      </td>
      <td class="py-2.5 pr-3 leading-relaxed">
        <div>${escapeHtml(s.contenu || "-")}</div>
        ${noteBadge}
      </td>
      <td class="py-2.5 pr-3 text-emerald-300/90 leading-relaxed">
        ${escapeHtml(s.nutrition_consigne || "-")}
      </td>
      <td class="py-2.5 pr-3 whitespace-nowrap">
        <select
          onchange="changerStatutSeanceExcel(${s.id}, this.value)"
          class="rounded-md px-2 py-1 text-[11px] font-semibold border cursor-pointer focus:outline-none ${styleBadgeStatutExcel(statutVal)}"
        >
          <option value="À faire" ${statutVal === "À faire" ? "selected" : ""}>À faire</option>
          <option value="Fait" ${statutVal === "Fait" ? "selected" : ""}>Fait</option>
          <option value="Adapté" ${statutVal === "Adapté" ? "selected" : ""}>Adapté</option>
          <option value="Annulé" ${statutVal === "Annulé" ? "selected" : ""}>Annulé</option>
        </select>
      </td>
      <td class="py-2.5 text-right whitespace-nowrap">
        <button
          type="button"
          onclick="ouvrirModalNoteExcel(${s.id})"
          class="px-2 py-1 rounded text-[11px] bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-700 transition"
          title="Ajouter un RPE réel ou une note sur cette séance"
        >
          Note
        </button>
      </td>
    </tr>`;
}

export async function changerStatutSeanceExcel(seanceId, nouveauStatut) {
  try {
    const data = await api.apiPatchSeanceExcel(seanceId, { statut_excel: nouveauStatut });
    if (data.planning_excel) {
      state.planningExcelActuel = data.planning_excel;
      renderPageProgrammeExcel(state.planningExcelActuel);
    }
    afficherToast(`Statut mis à jour : « ${nouveauStatut} »`, "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

export function ouvrirModalNoteExcel(seanceId) {
  const s = (state.planningExcelActuel?.seances || []).find((item) => item.id === seanceId);
  if (!s) return;
  state.seanceExcelEnEditionId = seanceId;
  document.getElementById("excel-note-title").innerText = `${s.semaine_code} • ${s.jour} (${s.date_seance}) – ${s.discipline}`;
  document.getElementById("excel-note-sub").innerText = s.contenu || "";
  document.getElementById("excel-note-statut").value = s.statut_excel || "À faire";
  document.getElementById("excel-note-rpe").value = s.rpe_reel || "";
  document.getElementById("excel-note-texte").value = s.notes || "";
  document.getElementById("excel-note-modal").classList.remove("hidden");
}

export function fermerModalNoteExcel() {
  state.seanceExcelEnEditionId = null;
  document.getElementById("excel-note-modal").classList.add("hidden");
}

export async function enregistrerNoteSeanceExcel(btn) {
  if (!state.seanceExcelEnEditionId) return;
  const statut = document.getElementById("excel-note-statut").value;
  const rpe = document.getElementById("excel-note-rpe").value;
  const notes = document.getElementById("excel-note-texte").value;

  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Enregistrement...";
  try {
    const data = await api.apiPatchSeanceExcel(state.seanceExcelEnEditionId, {
      statut_excel: statut,
      rpe_reel: rpe,
      notes: notes
    });
    fermerModalNoteExcel();
    if (data.planning_excel) {
      state.planningExcelActuel = data.planning_excel;
      renderPageProgrammeExcel(state.planningExcelActuel);
    }
    afficherToast("Suivi de séance enregistré !", "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

export function renderVueMacroHebdoExcel() {
  const tbody = document.getElementById("excel-hebdo-table-body");
  if (!tbody || !state.planningExcelActuel || !state.planningExcelActuel.actif) return;

  const semaines = state.planningExcelActuel.semaines || [];
  const cibleCode = state.planningExcelActuel.semaine_a_planifier?.semaine_code;
  const maxVol = Math.max(1, ...semaines.map((s) => s.volume_total_min || 0));

  tbody.innerHTML = semaines
    .map((s) => {
      const estCible = s.semaine_code === cibleCode;
      const estAssim = Boolean(s.est_assimilation);
      const pct = Math.min(100, Math.round(((s.volume_total_min || 0) / maxVol) * 100));
      const rowStyle = estCible
        ? "bg-emerald-500/15 text-emerald-100"
        : estAssim
        ? "bg-amber-500/5 text-slate-200"
        : "hover:bg-slate-800/50 text-slate-300";

      return `
        <tr onclick="ouvrirSemaineDansQuotidien('${escapeHtml(s.semaine_code)}')" class="${rowStyle} cursor-pointer transition align-top">
          <td class="py-2.5 pr-3 font-extrabold whitespace-nowrap">
            ${escapeHtml(s.semaine_code)} ${estCible ? "★" : ""}
          </td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-400">
            ${escapeHtml(s.date_debut || "-")} → ${escapeHtml(s.date_fin || "-")}
          </td>
          <td class="py-2.5 pr-3 whitespace-nowrap">
            <span class="px-2 py-0.5 rounded text-[11px] font-medium border ${
              estAssim
                ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
                : "bg-slate-900 text-sky-300 border-slate-700"
            }">
              ${escapeHtml(s.phase)}
            </span>
          </td>
          <td class="py-2.5 pr-3 whitespace-nowrap">
            <div class="font-bold text-white">${s.volume_total_min} min <span class="text-slate-400 font-normal">(${s.volume_total_heures} h)</span></div>
            <div class="w-24 h-1.5 bg-slate-800 rounded-full overflow-hidden mt-1">
              <div class="h-full bg-emerald-400 rounded-full" style="width: ${pct}%"></div>
            </div>
          </td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-emerald-300">${s.natation_min} min</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-amber-300">${s.velo_min} min</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-sky-300">${s.course_min} min</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-purple-300">${s.muscu_min} min</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">${s.nb_seances || "-"}</td>
          <td class="py-2.5 text-slate-300 leading-relaxed min-w-[260px]">
            ${escapeHtml(s.focus_nutrition || "-")}
          </td>
        </tr>`;
    })
    .join("");
}

export function renderReperesEtNutritionExcel() {
  const container = document.getElementById("excel-subpanel-reperes");
  if (!container || !state.planningExcelActuel || !state.planningExcelActuel.actif) return;

  const feuilles = state.planningExcelActuel.feuilles || [];
  const feuilleRep = feuilles.find((f) => {
    const n = (f.nom_feuille || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "");
    return n.includes("repere") || n.includes("nutrition") || n.includes("objectif");
  });

  if (!feuilleRep || !feuilleRep.lignes?.length) {
    container.innerHTML = `
      <div class="glass-card rounded-xl p-6 text-center text-xs text-slate-400">
        Onglet « Repères & Nutrition » non présent dans ce classeur.
      </div>`;
    return;
  }

  const sections = [];
  let sectionCourante = { titre: feuilleRep.nom_feuille, headers: null, rows: [] };

  feuilleRep.lignes.forEach((row) => {
    const nonVides = row.filter((c) => c !== "" && c !== null && c !== undefined);
    if (nonVides.length === 0) return;

    if (nonVides.length === 1) {
      if (sectionCourante.headers || sectionCourante.rows.length > 0) {
        sections.push(sectionCourante);
      }
      sectionCourante = { titre: String(nonVides[0]), headers: null, rows: [] };
    } else if (!sectionCourante.headers) {
      sectionCourante.headers = row;
    } else {
      sectionCourante.rows.push(row);
    }
  });
  if (sectionCourante.headers || sectionCourante.rows.length > 0) {
    sections.push(sectionCourante);
  }

  container.innerHTML = sections
    .map((sec) => {
      const headers = sec.headers || [];
      const colCount = headers.length;
      return `
        <div class="glass-card rounded-xl p-4 sm:p-5 space-y-3">
          <h3 class="text-sm sm:text-base font-bold text-emerald-300 border-b border-slate-800 pb-2.5">
            ${escapeHtml(sec.titre)}
          </h3>
          <div class="overflow-x-auto">
            <table class="w-full text-left text-xs">
              <thead>
                <tr class="border-b border-slate-800 text-slate-400 uppercase tracking-wider">
                  ${headers.map((h) => `<th class="py-2 pr-3">${escapeHtml(h)}</th>`).join("")}
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-800/60">
                ${sec.rows
                  .map(
                    (r) => `
                  <tr class="hover:bg-slate-800/40 transition align-top">
                    ${Array.from({ length: colCount })
                      .map((_, idx) => {
                        const val = r[idx] ?? "";
                        const styleCol =
                          idx === 0
                            ? "font-bold text-white whitespace-nowrap"
                            : idx === 1
                            ? "font-semibold text-sky-300"
                            : idx === 2
                            ? "text-amber-300"
                            : "text-slate-300 leading-relaxed";
                        return `<td class="py-2.5 pr-3 ${styleCol}">${escapeHtml(val)}</td>`;
                      })
                      .join("")}
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>`;
    })
    .join("");
}

export function renderReglesEtFeuillesBrutesExcel() {
  const alireContainer = document.getElementById("excel-alire-container");
  const tabsContainer = document.getElementById("excel-raw-sheet-tabs");
  if (!alireContainer || !tabsContainer || !state.planningExcelActuel || !state.planningExcelActuel.actif) return;

  const feuilles = state.planningExcelActuel.feuilles || [];
  const feuilleALire = feuilles.find((f) => {
    const n = (f.nom_feuille || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "");
    return n.includes("lire") || n.includes("guide") || n.includes("regle");
  });

  if (feuilleALire && feuilleALire.lignes?.length > 1) {
    const cartes = feuilleALire.lignes
      .slice(1)
      .filter((r) => r[0] || r[1])
      .map(
        (r) => `
        <div class="bg-slate-950/75 border border-slate-800 rounded-xl p-3.5 space-y-1">
          <div class="text-xs font-bold text-emerald-300 uppercase tracking-wider">${escapeHtml(r[0] || "Règle")}</div>
          <p class="text-xs sm:text-[13px] text-slate-300 leading-relaxed">${escapeHtml(r[1] || "")}</p>
        </div>`
      )
      .join("");

    alireContainer.innerHTML = `
      <div class="glass-card rounded-xl p-4 sm:p-5 space-y-3">
        <h3 class="text-sm sm:text-base font-bold text-white border-b border-slate-800 pb-2.5">
          Règles & Cadre du Programme (« ${escapeHtml(feuilleALire.nom_feuille)} »)
        </h3>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">${cartes}</div>
      </div>`;
  } else {
    alireContainer.innerHTML = "";
  }

  if (state.ongletBrutExcelActif >= feuilles.length) {
    state.ongletBrutExcelActif = 0;
  }

  tabsContainer.innerHTML = feuilles
    .map((f, idx) => {
      const actif = idx === state.ongletBrutExcelActif;
      return `
        <button
          type="button"
          onclick="selectionnerFeuilleBruteExcel(${idx})"
          class="px-2.5 py-1 rounded-lg text-xs font-semibold border transition ${
            actif
              ? "bg-sky-500 text-slate-950 border-sky-400"
              : "bg-slate-950 text-slate-300 hover:text-white border-slate-700"
          }"
        >
          ${escapeHtml(f.nom_feuille)} (${Math.max(0, (f.lignes?.length || 1) - 1)})
        </button>`;
    })
    .join("");

  renderFeuilleBruteActive();
}

export function selectionnerFeuilleBruteExcel(idx) {
  state.ongletBrutExcelActif = idx;
  renderReglesEtFeuillesBrutesExcel();
}

export function renderFeuilleBruteActive() {
  const tableBox = document.getElementById("excel-raw-sheet-table");
  const feuilles = state.planningExcelActuel?.feuilles || [];
  const feuille = feuilles[state.ongletBrutExcelActif];
  if (!tableBox || !feuille || !feuille.lignes?.length) {
    if (tableBox) tableBox.innerHTML = `<p class="text-xs text-slate-500">Feuille vide.</p>`;
    return;
  }

  const headerRow = feuille.lignes[0] || [];
  const bodyRows = feuille.lignes.slice(1);

  tableBox.innerHTML = `
    <table class="w-full text-left text-xs border-collapse">
      <thead class="sticky top-0 bg-slate-950 z-10">
        <tr class="border-b border-slate-800 text-slate-400">
          <th class="py-2 px-2.5 border-r border-slate-800/70 text-slate-500">#</th>
          ${headerRow
            .map(
              (h, cIdx) =>
                `<th class="py-2 px-2.5 border-r border-slate-800/70 whitespace-nowrap font-semibold text-slate-200">${escapeHtml(
                  h !== "" ? h : `Col ${cIdx + 1}`
                )}</th>`
            )
            .join("")}
        </tr>
      </thead>
      <tbody class="divide-y divide-slate-800/60">
        ${bodyRows
          .map(
            (r, rIdx) => `
          <tr class="hover:bg-slate-800/40 align-top">
            <td class="py-2 px-2.5 border-r border-slate-800/60 text-slate-500 font-mono">${rIdx + 2}</td>
            ${headerRow
              .map(
                (_, cIdx) =>
                  `<td class="py-2 px-2.5 border-r border-slate-800/60 text-slate-300 leading-snug">${escapeHtml(
                    r[cIdx] ?? ""
                  )}</td>`
              )
              .join("")}
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;
}

export async function importerPlanningExcel(event) {
  const file = event.target.files?.[0];
  if (!file) return;

  afficherToast(`Importation du planning macro (${file.name}) en cours...`, "info", true);

  const formData = new FormData();
  formData.append("file", file);

  try {
    const data = await api.apiImporterPlanningExcel(formData);

    afficherToast(data.message || "Planning Excel importé avec succès !", "success");
    await chargerDashboard();
    if (state.planningExcelActuel && state.planningExcelActuel.actif) {
      changerOnglet("excel");
    }
  } catch (e) {
    afficherToast("Erreur import Excel : " + e.message, "error", true);
  } finally {
    event.target.value = "";
  }
}
