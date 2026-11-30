let chartInstance = null;
let detailChartInstance = null;
let macroVolumeChartInstance = null;
let efChartInstance = null;
let planActuel = [];
let profilActuel = null;
let planningExcelActuel = null;
let toutesActivites = [];
let filtreHistoriqueActif = "all";
let seanceInspecteeId = null;
let exercicesMuscu = [];
let muscuEditId = null;
let toastTimer = null;

// État de la page Programme Excel
let sousOngletExcelActif = "quotidien";
let modeVueQuotidienExcel = "grouped";
let ongletBrutExcelActif = 0;
let seanceExcelEnEditionId = null;

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function afficherToast(message, type = "info", persistant = false) {
  const el = document.getElementById("toast-container");
  if (!el) return;
  if (toastTimer) clearTimeout(toastTimer);

  el.classList.remove(
    "hidden",
    "bg-slate-900/95",
    "border-sky-500/50",
    "text-sky-200",
    "bg-emerald-950/95",
    "border-emerald-500/50",
    "text-emerald-200",
    "bg-rose-950/95",
    "border-rose-500/50",
    "text-rose-200"
  );

  if (type === "success") {
    el.classList.add("bg-emerald-950/95", "border-emerald-500/50", "text-emerald-200");
  } else if (type === "error") {
    el.classList.add("bg-rose-950/95", "border-rose-500/50", "text-rose-200");
  } else {
    el.classList.add("bg-slate-900/95", "border-sky-500/50", "text-sky-200");
  }

  el.innerText = message;
  if (!persistant) {
    toastTimer = setTimeout(() => el.classList.add("hidden"), 6000);
  }
}

function majCompteARebours() {
  const target = new Date("2027-05-08T07:00:00");
  const now = new Date();
  const diffJours = Math.max(0, Math.ceil((target - now) / (1000 * 60 * 60 * 24)));
  const badge = document.getElementById("countdown-badge");
  if (badge) {
    badge.innerText = `8 Mai 2027 • J-${diffJours}`;
  }
}

function changerOnglet(nom) {
  const onglets = ["plan", "excel", "charts", "history"];
  onglets.forEach((key) => {
    const panel = document.getElementById(`tab-panel-${key}`);
    const btn = document.getElementById(`tab-btn-${key}`);
    if (!panel || !btn) return;

    if (key === nom) {
      panel.classList.remove("hidden");
      btn.classList.remove("text-slate-400", "hover:text-slate-200");
      btn.classList.add("bg-sky-500", "text-slate-950");
    } else {
      panel.classList.add("hidden");
      btn.classList.remove("bg-sky-500", "text-slate-950");
      btn.classList.add("text-slate-400", "hover:text-slate-200");
    }
  });

  if (window.location.hash !== `#${nom}`) {
    history.replaceState(null, "", `#${nom}`);
  }

  if (nom === "charts") {
    if (macroVolumeChartInstance) macroVolumeChartInstance.resize();
    if (efChartInstance) efChartInstance.resize();
    if (chartInstance) chartInstance.resize();
  }
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    fermerDetailDrawer();
    fermerModalProfil();
    fermerModalMuscu();
    fermerModalNoteExcel();
    fermerModalCorbeille();
  }
});

const CATALOGUE_EXERCICES = [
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

function ouvrirModalProfil() {
  document.getElementById("profil-modal").classList.remove("hidden");
}

function fermerModalProfil() {
  document.getElementById("profil-modal").classList.add("hidden");
}

/* ========================================================================= */
/* PAGE PROGRAMME EXCEL COMPLET                                              */
/* ========================================================================= */

function changerSousOngletExcel(nom) {
  sousOngletExcelActif = nom;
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

function majCompteurSousOngletExcel() {
  const el = document.getElementById("excel-sub-counter");
  if (!el || !planningExcelActuel || !planningExcelActuel.actif) return;
  if (sousOngletExcelActif === "hebdo") {
    el.innerText = `${(planningExcelActuel.semaines || []).length} semaine(s) programmée(s)`;
  } else if (sousOngletExcelActif === "reperes") {
    el.innerText = "Repères chronométriques & protocoles nutritionnels";
  } else if (sousOngletExcelActif === "regles") {
    el.innerText = `${(planningExcelActuel.feuilles || []).length} onglet(s) dans le classeur`;
  }
}

function changerModeVueQuotidien(mode) {
  modeVueQuotidienExcel = mode;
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

function allerSemaineCibleExcel() {
  if (!planningExcelActuel || !planningExcelActuel.actif) return;
  changerOnglet("excel");
  changerSousOngletExcel("quotidien");
  const cibleCode = planningExcelActuel.semaine_a_planifier?.semaine_code;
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

function ouvrirSemaineDansQuotidien(semaineCode) {
  changerSousOngletExcel("quotidien");
  const selSem = document.getElementById("excel-filter-semaine");
  if (selSem) selSem.value = semaineCode;
  renderPlanningQuotidienExcel();
}

function naviguerSemaineExcel(delta) {
  if (!planningExcelActuel || !planningExcelActuel.semaines?.length) return;
  const selSem = document.getElementById("excel-filter-semaine");
  const codes = planningExcelActuel.semaines.map((s) => s.semaine_code);
  const valActuelle = selSem.value;

  if (valActuelle === "all") {
    const cible = planningExcelActuel.semaine_a_planifier?.semaine_code || codes[0];
    selSem.value = cible;
  } else {
    const idx = codes.indexOf(valActuelle);
    const nouvelIdx = Math.max(0, Math.min(codes.length - 1, (idx === -1 ? 0 : idx) + delta));
    selSem.value = codes[nouvelIdx];
  }
  renderPlanningQuotidienExcel();
}

function reinitialiserFiltresExcel() {
  document.getElementById("excel-filter-semaine").value = "all";
  document.getElementById("excel-filter-discipline").value = "all";
  document.getElementById("excel-filter-phase").value = "all";
  document.getElementById("excel-filter-statut").value = "all";
  document.getElementById("excel-search-input").value = "";
  renderPlanningQuotidienExcel();
}

function styleBadgeStatutExcel(statut) {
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

function correspondDisciplineExcel(discipline, filtre) {
  if (filtre === "all") return true;
  const d = (discipline || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
  if (filtre === "natation") return d.includes("nat") || d.includes("swim");
  if (filtre === "velo") return d.includes("velo") || d.includes("cycl") || d.includes("bike");
  if (filtre === "cap") return d.includes("cap") || d.includes("course") || d.includes("run");
  if (filtre === "muscu") return d.includes("musc") || d.includes("renf") || d.includes("ppg");
  if (filtre === "repos") return d.includes("repos") || d.includes("off");
  return true;
}

function renderPageProgrammeExcel(planning) {
  const emptyBox = document.getElementById("excel-page-empty");
  const contentBox = document.getElementById("excel-page-content");
  const navBadge = document.getElementById("tab-excel-badge");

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

  // Calcul des totaux globaux sur l'ensemble du plan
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
      <p class="text-[11px] text-slate-400 truncate mt-0.5">${semaines[0]?.semaine_code || "S01"} → ${semaines[semaines.length - 1]?.semaine_code || "S31"}</p>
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
      <span class="text-[11px] text-slate-400">CAP / Muscu</span>
      <p class="text-sm font-bold text-purple-300 mt-1">${Math.round(totCapMin / 60)}h CAP • ${Math.round(totMuscuMin / 60)}h Muscu</p>
      <p class="text-[11px] text-slate-400 truncate mt-0.5">${totCapMin}m • ${totMuscuMin}m</p>
    </div>
    <div onclick="allerSemaineCibleExcel()" class="bg-emerald-950/40 border border-emerald-500/30 rounded-xl p-3 cursor-pointer hover:border-emerald-400/60 transition">
      <span class="text-[11px] text-emerald-300 font-semibold">★ Semaine cible IA</span>
      <p class="text-base font-bold text-white mt-0.5 truncate">${escapeHtml(cible.semaine_code || "-")} • ${cible.volume_total_min || 0} min</p>
      <p class="text-[11px] text-emerald-200/80 truncate mt-0.5">${escapeHtml(cible.phase || "-")}</p>
    </div>
  `;

  // Peupler les filtres Semaine et Phase en conservant la sélection en cours si possible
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

function renderPlanningQuotidienExcel() {
  const container = document.getElementById("excel-quotidien-container");
  if (!container || !planningExcelActuel || !planningExcelActuel.actif) return;

  const filtreSem = document.getElementById("excel-filter-semaine").value;
  const filtreDisc = document.getElementById("excel-filter-discipline").value;
  const filtrePhase = document.getElementById("excel-filter-phase").value;
  const filtreStatut = document.getElementById("excel-filter-statut").value;
  const recherche = (document.getElementById("excel-search-input").value || "")
    .trim()
    .toLowerCase();

  const seances = planningExcelActuel.seances || [];
  const semainesMap = Object.fromEntries(
    (planningExcelActuel.semaines || []).map((s) => [s.semaine_code, s])
  );
  const cibleCode = planningExcelActuel.semaine_a_planifier?.semaine_code;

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

  if (sousOngletExcelActif === "quotidien") {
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

  if (modeVueQuotidienExcel === "flat") {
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

  // Mode Groupé par semaine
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
              ${estAssim ? `<span class="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">Assimilation</span>` : ""}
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
              ${(metaSem.muscu_min || 0) > 0 ? `<span class="text-purple-300">Muscu ${metaSem.muscu_min}m</span>` : ""}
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

function renderLigneSeanceExcel(s, inclureSemaine, cibleCode) {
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

async function changerStatutSeanceExcel(seanceId, nouveauStatut) {
  try {
    const res = await fetch(`/api/planning-excel/seance/${seanceId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ statut_excel: nouveauStatut })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur mise à jour statut");
    if (data.planning_excel) {
      planningExcelActuel = data.planning_excel;
      renderPageProgrammeExcel(planningExcelActuel);
    }
    afficherToast(`Statut mis à jour : « ${nouveauStatut} »`, "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

function ouvrirModalNoteExcel(seanceId) {
  const s = (planningExcelActuel?.seances || []).find((item) => item.id === seanceId);
  if (!s) return;
  seanceExcelEnEditionId = seanceId;
  document.getElementById("excel-note-title").innerText = `${s.semaine_code} • ${s.jour} (${s.date_seance}) – ${s.discipline}`;
  document.getElementById("excel-note-sub").innerText = s.contenu || "";
  document.getElementById("excel-note-statut").value = s.statut_excel || "À faire";
  document.getElementById("excel-note-rpe").value = s.rpe_reel || "";
  document.getElementById("excel-note-texte").value = s.notes || "";
  document.getElementById("excel-note-modal").classList.remove("hidden");
}

function fermerModalNoteExcel() {
  seanceExcelEnEditionId = null;
  document.getElementById("excel-note-modal").classList.add("hidden");
}

async function enregistrerNoteSeanceExcel(btn) {
  if (!seanceExcelEnEditionId) return;
  const statut = document.getElementById("excel-note-statut").value;
  const rpe = document.getElementById("excel-note-rpe").value;
  const notes = document.getElementById("excel-note-texte").value;

  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Enregistrement...";
  try {
    const res = await fetch(`/api/planning-excel/seance/${seanceExcelEnEditionId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        statut_excel: statut,
        rpe_reel: rpe,
        notes: notes
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur sauvegarde note");
    fermerModalNoteExcel();
    if (data.planning_excel) {
      planningExcelActuel = data.planning_excel;
      renderPageProgrammeExcel(planningExcelActuel);
    }
    afficherToast("Suivi de séance enregistré !", "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

function renderVueMacroHebdoExcel() {
  const tbody = document.getElementById("excel-hebdo-table-body");
  if (!tbody || !planningExcelActuel || !planningExcelActuel.actif) return;

  const semaines = planningExcelActuel.semaines || [];
  const cibleCode = planningExcelActuel.semaine_a_planifier?.semaine_code;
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

function renderReperesEtNutritionExcel() {
  const container = document.getElementById("excel-subpanel-reperes");
  if (!container || !planningExcelActuel || !planningExcelActuel.actif) return;

  const feuilles = planningExcelActuel.feuilles || [];
  const feuilleRep = feuilles.find((f) => {
    const n = (f.nom_feuille || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
    return n.includes("repere") || n.includes("nutrition");
  });

  if (!feuilleRep || !feuilleRep.lignes?.length) {
    container.innerHTML = `
      <div class="glass-card rounded-xl p-6 text-center text-xs text-slate-400">
        Onglet « Repères & Nutrition » non présent dans ce classeur.
      </div>`;
    return;
  }

  // Découper dynamiquement les sous-sections de la feuille Repères & Nutrition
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

function renderReglesEtFeuillesBrutesExcel() {
  const alireContainer = document.getElementById("excel-alire-container");
  const tabsContainer = document.getElementById("excel-raw-sheet-tabs");
  if (!alireContainer || !tabsContainer || !planningExcelActuel || !planningExcelActuel.actif) return;

  const feuilles = planningExcelActuel.feuilles || [];
  const feuilleALire = feuilles.find((f) => {
    const n = (f.nom_feuille || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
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

  if (ongletBrutExcelActif >= feuilles.length) {
    ongletBrutExcelActif = 0;
  }

  tabsContainer.innerHTML = feuilles
    .map((f, idx) => {
      const actif = idx === ongletBrutExcelActif;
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

function selectionnerFeuilleBruteExcel(idx) {
  ongletBrutExcelActif = idx;
  renderReglesEtFeuillesBrutesExcel();
}

function renderFeuilleBruteActive() {
  const tableBox = document.getElementById("excel-raw-sheet-table");
  const feuilles = planningExcelActuel?.feuilles || [];
  const feuille = feuilles[ongletBrutExcelActif];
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

function renderProfilAthlete(profil) {
  if (!profil) return;
  profilActuel = profil;
  const zones = profil.zones_calculees || {};
  const wKg = zones.w_par_kg ? ` (${zones.w_par_kg} W/kg)` : "";

  document.getElementById("profil-badge-poids").innerText = `${profil.poids_kg} kg`;
  document.getElementById("profil-badge-ftp").innerText = `${profil.ftp_velo_w} W${wKg}`;
  document.getElementById("profil-badge-cap").innerText = `${profil.allure_seuil_cap}/km`;
  document.getElementById("profil-badge-css").innerText = `${profil.css_natation}/100m`;
  document.getElementById("profil-badge-z2").innerText = `≤ ${profil.plafond_z2_bpm} BPM`;

  document.getElementById("profil-input-poids").value = profil.poids_kg;
  document.getElementById("profil-input-ftp").value = profil.ftp_velo_w;
  document.getElementById("profil-input-cap").value = profil.allure_seuil_cap;
  document.getElementById("profil-input-css").value = profil.css_natation;
  document.getElementById("profil-input-z2").value = profil.plafond_z2_bpm;

  const z2AutoCheck = document.getElementById("profil-input-z2-auto");
  const z2Input = document.getElementById("profil-input-z2");
  if (z2AutoCheck && z2Input) {
    z2AutoCheck.checked = Boolean(profil.z2_auto);
    z2Input.disabled = Boolean(profil.z2_auto);
  }
  const z2Info = document.getElementById("profil-z2-auto-info");
  if (z2Info && profil.estimation_z2_auto) {
    z2Info.innerText = profil.estimation_z2_auto.detail_calcul;
  }

  const z2Cap = profil.plafond_z2_bpm;
  const z2Min = Math.min(115, Math.max(90, z2Cap - 10));
  document.getElementById("ef-subtitle").innerText =
    `Segments Z2 (${z2Min}–${z2Cap} BPM, hors 10' échauff.) : Vitesse/FC (CAP) & Puissance/FC (Vélo)`;
  document.getElementById("hr-chart-title").innerText =
    `Répartition Cardiaque (Z2 ≤ ${z2Cap} BPM vs > ${z2Cap} BPM)`;
  document.getElementById("th-z2-in").innerText = `≤ ${z2Cap} BPM`;
  document.getElementById("th-z2-out").innerText = `> ${z2Cap} BPM`;

  const zVelo = zones.zones_velo_watts || {};
  const zCap = zones.zones_course_allure || {};
  const zNat = zones.zones_natation_css || {};
  const zHr = zones.zones_cardio_bpm || {};

  document.getElementById("profil-zones-grid").innerHTML = `
    <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-3 space-y-1">
      <p class="font-bold text-amber-400">Zones Vélo (${profil.ftp_velo_w} W • ${zones.w_par_kg || 0} W/kg)</p>
      <p class="text-slate-400">Z1 Récup : <span class="text-slate-200">${zVelo.Z1_recuperation || "-"}</span></p>
      <p class="text-slate-400">Z2 Endurance : <span class="text-emerald-300 font-semibold">${zVelo.Z2_endurance || "-"}</span></p>
      <p class="text-slate-400">Z3 Tempo IM : <span class="text-slate-200">${zVelo.Z3_tempo_ironman || "-"}</span></p>
      <p class="text-slate-400">Z4 Seuil : <span class="text-amber-300">${zVelo.Z4_seuil || "-"}</span></p>
    </div>
    <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-3 space-y-1">
      <p class="font-bold text-sky-400">Zones Course (Seuil ${profil.allure_seuil_cap}/km)</p>
      <p class="text-slate-400">Z1 Récup : <span class="text-slate-200">${zCap.Z1_recuperation || "-"}</span></p>
      <p class="text-slate-400">Z2 Fondamentale : <span class="text-emerald-300 font-semibold">${zCap.Z2_endurance_fondamentale || "-"}</span></p>
      <p class="text-slate-400">Z3 Tempo : <span class="text-slate-200">${zCap.Z3_tempo_marathon || "-"}</span></p>
      <p class="text-slate-400">Z4 Seuil : <span class="text-sky-300">${zCap.Z4_seuil_lactique || "-"}</span></p>
    </div>
    <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-3 space-y-1">
      <p class="font-bold text-emerald-400">Zones Natation (CSS ${profil.css_natation}/100m)</p>
      <p class="text-slate-400">Z1 Échauff. : <span class="text-slate-200">${zNat.Z1_technique_echauffement || "-"}</span></p>
      <p class="text-slate-400">Z2 Endurance : <span class="text-emerald-300 font-semibold">${zNat.Z2_endurance_aerobie || "-"}</span></p>
      <p class="text-slate-400">Z3 Allure IM : <span class="text-slate-200">${zNat.Z3_allure_ironman || "-"}</span></p>
      <p class="text-slate-400">Z4 Seuil CSS : <span class="text-amber-300">${zNat.Z4_seuil_css || "-"}</span></p>
    </div>
    <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-3 space-y-1">
      <p class="font-bold text-rose-400">Zones Cardiaques (Plafond Z2 : ${z2Cap} BPM)</p>
      <p class="text-slate-400">Z1 Récup : <span class="text-slate-200">${zHr.Z1_recuperation || "-"}</span></p>
      <p class="text-slate-400">Z2 Stricte : <span class="text-emerald-300 font-semibold">${zHr.Z2_endurance_strict || "-"}</span></p>
      <p class="text-slate-400">Z3 Tempo : <span class="text-slate-200">${zHr.Z3_tempo || "-"}</span></p>
      <p class="text-slate-400">Z4 Seuil+ : <span class="text-rose-300">${zHr.Z4_seuil_plus || "-"}</span></p>
    </div>
  `;
}

async function enregistrerProfilAthlete(btn) {
  const poids = parseFloat(document.getElementById("profil-input-poids").value);
  const ftp = parseInt(document.getElementById("profil-input-ftp").value, 10);
  const cap = document.getElementById("profil-input-cap").value.trim();
  const css = document.getElementById("profil-input-css").value.trim();
  const z2 = parseInt(document.getElementById("profil-input-z2").value, 10);

  const texteOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Enregistrement...";

  try {
    const res = await fetch("/api/profil", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        poids_kg: poids,
        ftp_velo_w: ftp,
        allure_seuil_cap: cap,
        css_natation: css,
        plafond_z2_bpm: z2,
        z2_auto: Boolean(document.getElementById("profil-input-z2-auto")?.checked)
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur lors de la mise à jour du profil");

    fermerModalProfil();
    afficherToast("Profil physiologique et zones d'entraînement mis à jour !", "success");
    await chargerDashboard();
    if (seanceInspecteeId) {
      await ouvrirDetailSeance(seanceInspecteeId);
    }
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = texteOrig;
  }
}

async function recalculerZ2AutoSite(btn) {
  const texteOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Calcul...";

  try {
    const res = await fetch("/api/profil/recalculer-z2-auto", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur lors du calcul Z2 automatique");

    afficherToast(
      `Zone 2 mise à jour sur le site : ≤ ${data.calcul.plafond_z2_bpm} BPM (${data.seances_recalculees} séances recalculées).`,
      "success"
    );
    await chargerDashboard();
    if (seanceInspecteeId) {
      await ouvrirDetailSeance(seanceInspecteeId);
    }
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = texteOrig;
  }
}

async function importerPlanningExcel(event) {
  const file = event.target.files?.[0];
  if (!file) return;

  afficherToast(`Importation du planning macro (${file.name}) en cours...`, "info", true);

  const formData = new FormData();
  formData.append("file", file);

  try {
    const res = await fetch("/api/importer-planning-excel", {
      method: "POST",
      body: formData
    });

    const rawText = await res.text();
    let data = {};
    try {
      data = JSON.parse(rawText);
    } catch {
      throw new Error(rawText.slice(0, 180) || `Erreur serveur HTTP ${res.status}`);
    }

    if (!res.ok) {
      const detail = Array.isArray(data.detail)
        ? data.detail.map(e => `${e.loc?.join(".")}: ${e.msg}`).join(" | ")
        : (data.detail || `Erreur HTTP ${res.status}`);
      throw new Error(detail);
    }

    afficherToast(data.message || "Planning Excel importé avec succès !", "success");
    await chargerDashboard();
    if (planningExcelActuel && planningExcelActuel.actif) {
      changerOnglet("excel");
    }
  } catch (e) {
    afficherToast("Erreur import Excel : " + e.message, "error", true);
  } finally {
    event.target.value = "";
  }
}

function genererOptionsExercices(selectedNom) {
  return CATALOGUE_EXERCICES.map(cat => `
    <optgroup label="${cat.groupe}">
      ${cat.items.map(nom => `<option value="${nom}" ${nom === selectedNom ? "selected" : ""}>${nom}</option>`).join("")}
    </optgroup>
  `).join("");
}

function renderExercicesMuscu() {
  const container = document.getElementById("muscu-exercices-container");
  const recap = document.getElementById("muscu-recap-live");

  if (exercicesMuscu.length === 0) {
    container.innerHTML = `<p class="text-xs text-slate-500 italic">Aucun exercice ajouté. Clique sur « + Ajouter un exercice ».</p>`;
    recap.innerText = "";
    return;
  }

  let totalSeries = 0;
  let totalTonnage = 0;

  container.innerHTML = exercicesMuscu.map((exo, exoIdx) => {
    const seriesHtml = exo.series.map((s, sIdx) => {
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
            <input type="number" min="0" max="500" step="0.5" value="${s.poids}" onchange="definirSerieMuscu(${exoIdx}, ${sIdx}, 'poids', this.value)" class="w-16 text-center bg-slate-900 border border-slate-700 rounded py-0.5 text-sky-300 font-semibold" />
            <button type="button" onclick="ajusterSerieMuscu(${exoIdx}, ${sIdx}, 'poids', 2.5)" class="px-1.5 h-6 bg-slate-800 hover:bg-slate-700 rounded text-slate-200 font-bold">+2.5</button>
          </div>

          ${exo.series.length > 1 ? `
            <button type="button" onclick="supprimerSerieMuscu(${exoIdx}, ${sIdx})" title="Supprimer cette série" class="ml-auto text-slate-500 hover:text-rose-400 px-1.5 py-0.5 rounded">
              ✕
            </button>
          ` : ""}
        </div>
      `;
    }).join("");

    return `
      <div class="bg-slate-950/70 border border-slate-800 rounded-xl p-3 space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 flex-1 min-w-[220px]">
            <span class="text-xs font-bold text-slate-400">#${exoIdx + 1}</span>
            <select onchange="changerNomExerciceMuscu(${exoIdx}, this.value)" class="flex-1 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-100">
              ${genererOptionsExercices(exo.nom)}
            </select>
          </div>
          <div class="flex items-center gap-2">
            <button type="button" onclick="ajouterSerieMuscu(${exoIdx})" class="bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/40 px-2.5 py-1 rounded text-xs font-semibold transition">
              + Série
            </button>
            <button type="button" onclick="supprimerExerciceMuscu(${exoIdx})" class="bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/40 px-2 py-1 rounded text-xs transition">
              Supprimer
            </button>
          </div>
        </div>
        <div class="space-y-1.5 pl-2 border-l-2 border-slate-800">
          ${seriesHtml}
        </div>
      </div>
    `;
  }).join("");

  recap.innerText = `${exercicesMuscu.length} exo(s) • ${totalSeries} série(s) • Tonnage : ${Math.round(totalTonnage)} kg`;
}

function fermerModalMuscu() {
  muscuEditId = null;
  exercicesMuscu = [];
  document.getElementById("muscu-modal").classList.add("hidden");
}

function ouvrirModalMuscu() {
  muscuEditId = null;
  document.getElementById("muscu-panel-title").innerText = "Nouvelle séance de musculation";
  document.getElementById("muscu-submit-btn").innerText = "Enregistrer la séance";

  document.getElementById("muscu-date").value = new Date().toISOString().slice(0, 10);
  document.getElementById("muscu-groupe").value = "Full Body / Gainage Triathlon";
  document.getElementById("muscu-duree").value = 45;
  document.getElementById("muscu-rpe").value = "7";
  document.getElementById("muscu-bpm-moy").value = "";
  document.getElementById("muscu-bpm-max").value = "";

  exercicesMuscu = [
    {
      nom: "Squat barre",
      series: [{ reps: 10, poids: 40 }]
    }
  ];

  renderExercicesMuscu();
  document.getElementById("muscu-modal").classList.remove("hidden");
}

async function chargerSeanceMuscuDansFormulaire(event, activityId, mode) {
  if (event) event.stopPropagation();
  if (!activityId) return;

  const res = await fetch(`/api/activite/${activityId}`);
  if (!res.ok) {
    afficherToast("Impossible de charger cette séance de musculation.", "error");
    return;
  }
  const d = await res.json();
  const dyn = d.dynamiques || {};

  if (mode === "edit") {
    muscuEditId = activityId;
    document.getElementById("muscu-panel-title").innerText = "Modifier la séance de musculation";
    document.getElementById("muscu-submit-btn").innerText = "Mettre à jour la séance";
    document.getElementById("muscu-date").value = (d.date || "").slice(0, 10) || new Date().toISOString().slice(0, 10);
    document.getElementById("muscu-bpm-moy").value = d.bpm_moy > 0 ? d.bpm_moy : "";
    document.getElementById("muscu-bpm-max").value = d.bpm_max > 0 ? d.bpm_max : "";
  } else {
    muscuEditId = null;
    document.getElementById("muscu-panel-title").innerText = "Dupliquer la séance de musculation";
    document.getElementById("muscu-submit-btn").innerText = "Enregistrer la copie";
    document.getElementById("muscu-date").value = new Date().toISOString().slice(0, 10);
    document.getElementById("muscu-bpm-moy").value = "";
    document.getElementById("muscu-bpm-max").value = "";
  }

  const groupeSelect = document.getElementById("muscu-groupe");
  if (dyn.groupe_musculaire && [...groupeSelect.options].some(o => o.value === dyn.groupe_musculaire)) {
    groupeSelect.value = dyn.groupe_musculaire;
  } else {
    groupeSelect.value = "Full Body / Gainage Triathlon";
  }

  document.getElementById("muscu-duree").value = d.duree_min || 45;

  const rpeMatch = (dyn.rpe_effort || "").match(/^(\d+)/);
  document.getElementById("muscu-rpe").value = rpeMatch ? rpeMatch[1] : "7";

  const exosSource = dyn.exercices_liste || [];
  if (exosSource.length > 0) {
    exercicesMuscu = exosSource.map(ex => ({
      nom: ex.nom,
      series: (ex.series || []).map(s => ({
        reps: Number(s.reps) || 10,
        poids: Number(s.poids_kg) || 0
      }))
    }));
  } else {
    exercicesMuscu = [{ nom: "Squat barre", series: [{ reps: 10, poids: 40 }] }];
  }

  renderExercicesMuscu();
  document.getElementById("muscu-modal").classList.remove("hidden");
}

function ajouterExerciceMuscu() {
  const dejaPris = new Set(exercicesMuscu.map(e => e.nom));
  let prochainExo = "Squat barre";
  for (const cat of CATALOGUE_EXERCICES) {
    const candidat = cat.items.find(n => !dejaPris.has(n));
    if (candidat) {
      prochainExo = candidat;
      break;
    }
  }
  exercicesMuscu.push({
    nom: prochainExo,
    series: [{ reps: 10, poids: 20 }]
  });
  renderExercicesMuscu();
}

function supprimerExerciceMuscu(exoIdx) {
  exercicesMuscu.splice(exoIdx, 1);
  renderExercicesMuscu();
}

function changerNomExerciceMuscu(exoIdx, nom) {
  if (exercicesMuscu[exoIdx]) {
    exercicesMuscu[exoIdx].nom = nom;
  }
}

function ajouterSerieMuscu(exoIdx) {
  const exo = exercicesMuscu[exoIdx];
  if (!exo) return;
  const derniere = exo.series[exo.series.length - 1] || { reps: 10, poids: 20 };
  exo.series.push({ reps: derniere.reps, poids: derniere.poids });
  renderExercicesMuscu();
}

function supprimerSerieMuscu(exoIdx, serieIdx) {
  const exo = exercicesMuscu[exoIdx];
  if (!exo || exo.series.length <= 1) return;
  exo.series.splice(serieIdx, 1);
  renderExercicesMuscu();
}

function ajusterSerieMuscu(exoIdx, serieIdx, champ, delta) {
  const serie = exercicesMuscu[exoIdx]?.series[serieIdx];
  if (!serie) return;
  if (champ === "reps") {
    serie.reps = Math.max(1, (Number(serie.reps) || 1) + delta);
  } else {
    serie.poids = Math.max(0, Math.round(((Number(serie.poids) || 0) + delta) * 10) / 10);
  }
  renderExercicesMuscu();
}

function definirSerieMuscu(exoIdx, serieIdx, champ, val) {
  const serie = exercicesMuscu[exoIdx]?.series[serieIdx];
  if (!serie) return;
  if (champ === "reps") {
    serie.reps = Math.max(1, parseInt(val, 10) || 1);
  } else {
    serie.poids = Math.max(0, Math.round((parseFloat(val) || 0) * 10) / 10);
  }
  renderExercicesMuscu();
}

async function enregistrerMusculation(btn) {
  const dateAct = document.getElementById("muscu-date").value;
  const groupe = document.getElementById("muscu-groupe").value;
  const duree = parseFloat(document.getElementById("muscu-duree").value);
  const rpeVal = document.getElementById("muscu-rpe").value;
  const bpmMoyVal = document.getElementById("muscu-bpm-moy").value;
  const bpmMaxVal = document.getElementById("muscu-bpm-max").value;

  if (!dateAct || !duree || duree <= 0) {
    afficherToast("Renseigne une date et une durée valide en minutes.", "error");
    return;
  }
  if (exercicesMuscu.length === 0) {
    afficherToast("Ajoute au moins un exercice avant d'enregistrer la séance.", "error");
    return;
  }

  const texteOrig = btn.innerText;
  const estEdition = Boolean(muscuEditId);
  const idCible = muscuEditId;

  btn.disabled = true;
  btn.innerText = estEdition ? "Mise à jour..." : "Enregistrement...";

  try {
    const url = estEdition ? `/api/musculation/${idCible}` : "/api/musculation";
    const method = estEdition ? "PUT" : "POST";

    const res = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        date_act: dateAct,
        groupe_musculaire: groupe,
        duree_min: duree,
        rpe: rpeVal ? parseInt(rpeVal, 10) : null,
        bpm_moy: bpmMoyVal ? parseInt(bpmMoyVal, 10) : 0,
        bpm_max: bpmMaxVal ? parseInt(bpmMaxVal, 10) : 0,
        exercices: exercicesMuscu
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur lors de l'enregistrement");

    fermerModalMuscu();
    afficherToast(
      estEdition
        ? "Séance de musculation mise à jour avec succès !"
        : "Séance de musculation enregistrée et transmise au suivi du coach IA !",
      "success"
    );
    await chargerDashboard();

    if (estEdition && seanceInspecteeId === idCible) {
      await ouvrirDetailSeance(idCible);
    }
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = texteOrig;
  }
}

async function supprimerSeance(event, activityId, info) {
  event.stopPropagation();
  if (!activityId) return;
  if (!confirm(`Supprimer définitivement la séance « ${info} » ?`)) return;

  afficherToast("Suppression de la séance en cours...", "info", true);

  try {
    const res = await fetch(`/api/activite/${activityId}`, { method: "DELETE" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur lors de la suppression");

    if (seanceInspecteeId === activityId) {
      fermerDetailDrawer();
    }
    if (muscuEditId === activityId) {
      fermerModalMuscu();
    }
    afficherToast(
      activityId.startsWith("manual_")
        ? "Séance de musculation supprimée."
        : "Séance masquée (ignorée lors des prochains Sync Garmin).",
      "info"
    );
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

function ouvrirModalCorbeille() {
  document.getElementById("ignorees-modal").classList.remove("hidden");
}

function fermerModalCorbeille() {
  document.getElementById("ignorees-modal").classList.add("hidden");
}

async function restaurerSeance(activityId, btn) {
  if (!activityId) return;
  const texteOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Restauration...";
  afficherToast("Restauration et réimportation depuis Garmin Connect...", "info", true);

  try {
    const res = await fetch(`/api/activite/${activityId}/restaurer`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur lors de la restauration");

    fermerModalCorbeille();
    afficherToast("Séance restaurée avec succès !", "success");
    await chargerDashboard();
  } catch (e) {
    btn.disabled = false;
    btn.innerText = texteOrig;
    afficherToast("Erreur : " + e.message, "error");
  }
}

async function envoyerSurGarmin(index, btn) {
  const seance = planActuel[index];
  if (!seance) return;
  const texteOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Envoi...";
  afficherToast(`Planification de « ${seance.discipline} (${seance.jour}) » sur Garmin Connect...`, "info", true);

  try {
    const res = await fetch("/api/envoyer-workout-garmin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seance })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Échec envoi Garmin");

    btn.innerText = "Planifié ✓";
    btn.classList.remove("bg-sky-500/20", "text-sky-300", "border-sky-500/40");
    btn.classList.add("bg-emerald-500/20", "text-emerald-300", "border-emerald-500/40");
    afficherToast(`Séance planifiée sur ton calendrier Garmin le ${data.date_planifiee} !`, "success");
  } catch (e) {
    btn.disabled = false;
    btn.innerText = texteOrig;
    afficherToast("Erreur Garmin : " + e.message, "error");
  }
}

async function lancerAction(endpoint, btn) {
  const texteOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "En cours...";
  afficherToast("Extraction et traitement en cours (15 à 30 s)...", "info", true);

  try {
    const res = await fetch(endpoint, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Erreur serveur (${res.status})`);
    if (data.nouvelles_seances !== undefined) {
      afficherToast(`Synchronisation terminée : ${data.nouvelles_seances} nouvelle(s) séance(s).`, "success");
    } else if (data.seances_enrichies !== undefined) {
      afficherToast(`Enrichissement terminé : ${data.seances_enrichies} séance(s) mise(s) à jour.`, "success");
    } else {
      afficherToast("Nouveau bilan physiologique et programme hebdomadaire générés !", "success");
      changerOnglet("plan");
    }
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = texteOrig;
  }
}

function renderGraphiquesMacro(macro) {
  if (!macro) return;

  const semaines = macro.semaines || [];
  const semActuelle = semaines[semaines.length - 1];
  const badgeVol = document.getElementById("macro-volume-badge");
  if (semActuelle) {
    badgeVol.innerText = `Semaine en cours : ${semActuelle.duree_totale_heures} h • Load ${semActuelle.charge_totale}`;
  }

  if (macroVolumeChartInstance) macroVolumeChartInstance.destroy();
  macroVolumeChartInstance = new Chart(document.getElementById("macroVolumeChart"), {
    type: "bar",
    data: {
      labels: semaines.map(s => s.label),
      datasets: [
        {
          label: "Course (km)",
          data: semaines.map(s => s.course_km),
          backgroundColor: "#38bdf8",
          borderRadius: 4,
          yAxisID: "y"
        },
        {
          label: "Vélo (heures)",
          data: semaines.map(s => s.velo_heures),
          backgroundColor: "#f59e0b",
          borderRadius: 4,
          yAxisID: "y"
        },
        {
          label: "Natation (km)",
          data: semaines.map(s => s.natation_km),
          backgroundColor: "#10b981",
          borderRadius: 4,
          yAxisID: "y"
        },
        {
          type: "line",
          label: "Charge (Load)",
          data: semaines.map(s => s.charge_totale),
          borderColor: "#f43f5e",
          backgroundColor: "#f43f5e",
          borderWidth: 2,
          pointRadius: 3,
          tension: 0.25,
          yAxisID: "y1"
        }
      ]
    },
    options: {
      responsive: true,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: "#cbd5e1", font: { size: 11 } } },
        tooltip: {
          callbacks: {
            afterBody: (items) => {
              const idx = items[0]?.dataIndex;
              if (idx === undefined || !semaines[idx]) return "";
              const s = semaines[idx];
              return `Détail : ${s.velo_km} km vélo • ${s.muscu_min} min muscu • ${s.nb_seances} séance(s)`;
            }
          }
        }
      },
      scales: {
        x: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { display: false } },
        y: {
          type: "linear",
          position: "left",
          beginAtZero: true,
          ticks: { color: "#94a3b8", font: { size: 10 } },
          grid: { color: "#1e293b" },
          title: { display: true, text: "km / heures", color: "#94a3b8", font: { size: 10 } }
        },
        y1: {
          type: "linear",
          position: "right",
          beginAtZero: true,
          ticks: { color: "#f43f5e", font: { size: 10 } },
          grid: { drawOnChartArea: false },
          title: { display: true, text: "Charge", color: "#f43f5e", font: { size: 10 } }
        }
      }
    }
  });

  const efCourse = macro.ef_course_z2 || [];
  const efVelo = macro.ef_velo_z2 || [];
  const efBadges = document.getElementById("ef-badges");
  const efCanvas = document.getElementById("efChart");
  const efEmpty = document.getElementById("ef-empty-msg");

  let badgesHtml = "";
  if (efCourse.length > 0) {
    const dernierCap = efCourse[efCourse.length - 1].ef;
    const evoCap = macro.ef_course_evolution_pct;
    const evoTxt = evoCap !== null ? ` (${evoCap > 0 ? "+" : ""}${evoCap}%)` : "";
    badgesHtml += `<span class="bg-sky-500/15 text-sky-300 border border-sky-500/40 px-2 py-0.5 rounded">CAP EF : <strong>${dernierCap}</strong>${evoTxt}</span>`;
  }
  if (efVelo.length > 0) {
    const dernierVelo = efVelo[efVelo.length - 1].ef;
    const evoVelo = macro.ef_velo_evolution_pct;
    const evoTxt = evoVelo !== null ? ` (${evoVelo > 0 ? "+" : ""}${evoVelo}%)` : "";
    badgesHtml += `<span class="bg-amber-500/15 text-amber-300 border border-amber-500/40 px-2 py-0.5 rounded">Vélo EF : <strong>${dernierVelo}</strong>${evoTxt}</span>`;
  }
  efBadges.innerHTML = badgesHtml;

  if (efCourse.length === 0 && efVelo.length === 0) {
    efCanvas.classList.add("hidden");
    efEmpty.classList.remove("hidden");
    return;
  }

  efCanvas.classList.remove("hidden");
  efEmpty.classList.add("hidden");

  const toutesDates = [...new Set([...efCourse.map(p => p.date), ...efVelo.map(p => p.date)])].sort();
  const mapCap = Object.fromEntries(efCourse.map(p => [p.date, p]));
  const mapVelo = Object.fromEntries(efVelo.map(p => [p.date, p]));

  if (efChartInstance) efChartInstance.destroy();
  efChartInstance = new Chart(efCanvas, {
    type: "line",
    data: {
      labels: toutesDates.map(d => d.slice(5)),
      datasets: [
        {
          label: "EF Course (m/min ÷ BPM)",
          data: toutesDates.map(d => mapCap[d] ? mapCap[d].ef : null),
          borderColor: "#38bdf8",
          backgroundColor: "#38bdf8",
          borderWidth: 2,
          pointRadius: 4,
          spanGaps: true,
          tension: 0.2,
          yAxisID: "y"
        },
        {
          label: "EF Vélo (W ÷ BPM)",
          data: toutesDates.map(d => mapVelo[d] ? mapVelo[d].ef : null),
          borderColor: "#f59e0b",
          backgroundColor: "#f59e0b",
          borderWidth: 2,
          pointRadius: 4,
          spanGaps: true,
          tension: 0.2,
          yAxisID: "y1"
        }
      ]
    },
    options: {
      responsive: true,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: "#cbd5e1", font: { size: 11 } } },
        tooltip: {
          callbacks: {
            afterLabel: (ctx) => {
              const dateIso = toutesDates[ctx.dataIndex];
              if (ctx.datasetIndex === 0 && mapCap[dateIso]) {
                const p = mapCap[dateIso];
                const bpmInfo = p.bpm_moy_z2 || p.bpm_moy;
                const segInfo = p.duree_z2_retenue_min ? ` • ${p.duree_z2_retenue_min} min en Z2 pure` : "";
                return `  → ${p.vitesse_kmh} km/h à ${bpmInfo} BPM (${p.distance_km} km${segInfo})`;
              }
              if (ctx.datasetIndex === 1 && mapVelo[dateIso]) {
                const p = mapVelo[dateIso];
                const bpmInfo = p.bpm_moy_z2 || p.bpm_moy;
                const segInfo = p.duree_z2_retenue_min ? ` • ${p.duree_z2_retenue_min} min en Z2 pure` : "";
                return `  → ${p.np_w} W à ${bpmInfo} BPM (${p.duree_min} min${segInfo})`;
              }
              return "";
            }
          }
        }
      },
      scales: {
        x: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { display: false } },
        y: {
          type: "linear",
          position: "left",
          ticks: { color: "#94a3b8", font: { size: 10 } },
          grid: { color: "#1e293b" },
          title: { display: true, text: "EF Course", color: "#94a3b8", font: { size: 10 } }
        },
        y1: {
          type: "linear",
          position: "right",
          ticks: { color: "#94a3b8", font: { size: 10 } },
          grid: { drawOnChartArea: false },
          title: { display: true, text: "EF Vélo", color: "#94a3b8", font: { size: 10 } }
        }
      }
    }
  });
}

function fermerDetailDrawer() {
  document.getElementById("detail-drawer").classList.add("hidden");
  seanceInspecteeId = null;
}

async function ouvrirDetailSeance(activityId) {
  if (!activityId) return;
  const res = await fetch(`/api/activite/${activityId}`);
  if (!res.ok) {
    afficherToast("Impossible de charger le détail de la séance.", "error");
    return;
  }
  const d = await res.json();
  seanceInspecteeId = activityId;

  const drawer = document.getElementById("detail-drawer");
  drawer.classList.remove("hidden");

  const isMuscu = d.sport === "strength_training";
  const sportTitre = isMuscu ? "Musculation (local)" : d.sport;
  document.getElementById("detail-titre").innerText = `${d.nom_seance} (${sportTitre})`;
  document.getElementById("detail-sous-titre").innerText =
    `Date : ${d.date} • ${d.distance_km > 0 ? d.distance_km + " km en " : ""}${d.duree_min} min${d.denivele_pos ? " • D+ : " + d.denivele_pos + " m" : ""}`;

  const detailMuscuActions = document.getElementById("detail-muscu-actions");
  if (isMuscu) {
    detailMuscuActions.classList.remove("hidden");
    detailMuscuActions.innerHTML = `
      <button type="button" onclick="chargerSeanceMuscuDansFormulaire(event, '${activityId}', 'edit')" class="bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/40 px-3 py-1.5 rounded-lg text-xs font-semibold transition">
        Modifier
      </button>
      <button type="button" onclick="chargerSeanceMuscuDansFormulaire(event, '${activityId}', 'duplicate')" class="bg-sky-500/20 hover:bg-sky-500/30 text-sky-300 border border-sky-500/40 px-3 py-1.5 rounded-lg text-xs font-semibold transition">
        Dupliquer
      </button>
    `;
  } else {
    detailMuscuActions.classList.add("hidden");
    detailMuscuActions.innerHTML = "";
  }

  const cartes = [
    { label: "Training Load", val: d.training_load || "-" },
    { label: "TE Aéro / Anaéro", val: `${d.te_aerobie || 0} / ${d.te_anaerobie || 0}` },
    { label: "Puissance Moy / NP", val: d.puissance_moy ? `${d.puissance_moy}W / ${d.np_watts}W` : "-" },
    { label: "Variability Index", val: d.variability_index || "-" },
    { label: "Cadence Moy", val: d.cadence_moy ? `${d.cadence_moy}` : "-" },
    { label: "Découplage Brut", val: `${d.decouplage_pct} %` },
  ];

  const decIso = d.decouplage_isole;
  if (decIso && decIso.disponible) {
    const signe = decIso.decouplage_isole_pct > 0 ? "+" : "";
    const seuilRef = decIso.plafond_z2_reference_bpm || profilActuel?.plafond_z2_bpm || 149;
    const alerteZ2 = decIso.franchissement_plafond_z2 ? ` • ⚠ >${seuilRef} bpm M2` : "";
    cartes.push({
      label: "Découplage Isolé (hors 10')",
      val: `${signe}${decIso.decouplage_isole_pct} %`,
      sub: `FC M1→M2 : ${decIso.bpm_moy_moitie_1}→${decIso.bpm_moy_moitie_2} bpm${alerteZ2}`,
      accent: decIso.decouplage_isole_pct > 8 ? "text-rose-400" : (decIso.decouplage_isole_pct >= 5 ? "text-amber-400" : "text-emerald-400")
    });
  }

  const efZ2 = d.ef_segments_z2;
  if (efZ2 && efZ2.ef) {
    const uniteEf = d.sport && d.sport.toLowerCase().includes("run") ? "(m/min)/bpm" : "W/bpm";
    cartes.push({
      label: "EF Z2 (segments purs)",
      val: `${efZ2.ef} ${uniteEf}`,
      sub: `${efZ2.duree_z2_retenue_min} min en Z2 (${efZ2.bpm_moy_z2} bpm moy)`,
      accent: "text-sky-300"
    });
  }

  const dyn = d.dynamiques || {};
  if (dyn.groupe_musculaire) cartes.push({ label: "Focus Muscu", val: dyn.groupe_musculaire });
  if (dyn.rpe_effort) cartes.push({ label: "Difficulté (RPE)", val: dyn.rpe_effort });
  if (dyn.total_series) cartes.push({ label: "Séries / Reps", val: `${dyn.total_series} séries / ${dyn.total_repetitions || 0} reps` });
  if (dyn.tonnage_total_kg !== undefined) cartes.push({ label: "Tonnage total", val: `${dyn.tonnage_total_kg} kg` });
  if (dyn.temps_contact_sol_ms) cartes.push({ label: "Contact Sol", val: `${dyn.temps_contact_sol_ms} ms` });
  if (dyn.derive_contact_sol_ms !== undefined) cartes.push({ label: "Dérive GCT", val: `${dyn.derive_contact_sol_ms > 0 ? "+" : ""}${dyn.derive_contact_sol_ms} ms` });
  if (dyn.oscillation_verticale_cm) cartes.push({ label: "Oscillation Vert.", val: `${dyn.oscillation_verticale_cm} cm` });
  if (dyn.longueur_foulee_m) cartes.push({ label: "Longueur Foulée", val: `${dyn.longueur_foulee_m} m` });
  if (dyn.respiration_rpm) cartes.push({ label: "Respiration", val: `${dyn.respiration_rpm} rpm` });
  if (d.swolf) cartes.push({ label: "SWOLF", val: `${d.swolf}` });

  document.getElementById("detail-metrics-grid").innerHTML = cartes.map(c => `
    <div class="bg-slate-900 border border-slate-800 rounded-xl p-3">
      <p class="text-[11px] text-slate-400">${c.label}</p>
      <p class="text-sm font-bold ${c.accent || "text-slate-100"} mt-0.5">${c.val}</p>
      ${c.sub ? `<p class="text-[10px] text-slate-400 mt-0.5">${c.sub}</p>` : ""}
    </div>
  `).join("");

  const muscuBox = document.getElementById("detail-muscu-box");
  const muscuList = document.getElementById("detail-muscu-list");
  const exosListe = dyn.exercices_liste || [];
  if (exosListe.length > 0) {
    muscuBox.classList.remove("hidden");
    muscuList.innerHTML = exosListe.map((ex, i) => {
      const lignesSeries = (ex.series || []).map((s, idx) => {
        const p = s.poids_kg > 0 ? `${s.poids_kg} kg` : "Poids du corps";
        return `<li class="text-slate-300">Série ${idx + 1} : <strong class="text-sky-300">${s.reps} reps</strong> @ <strong class="text-purple-300">${p}</strong></li>`;
      }).join("");
      return `
        <div class="bg-slate-950 border border-slate-800 rounded-lg p-2.5">
          <p class="font-bold text-slate-100 mb-1">${i + 1}. ${escapeHtml(ex.nom)}</p>
          <ul class="space-y-0.5 pl-2 border-l border-purple-500/40">${lignesSeries}</ul>
        </div>
      `;
    }).join("");
  } else {
    muscuBox.classList.add("hidden");
    muscuList.innerHTML = "";
  }

  document.getElementById("detail-zones").innerHTML = (d.zones_fc || []).map(z => `
    <span class="text-xs bg-slate-900 border border-slate-800 px-2.5 py-1 rounded-lg text-slate-300">
      <strong class="text-sky-400">${z.zone}</strong> (≥${z.seuil_bas} bpm) : ${z.minutes} min
    </span>
  `).join("");

  const lapsBox = document.getElementById("detail-laps-box");
  const lapsBody = document.getElementById("detail-laps-body");
  if ((d.laps || []).length > 0) {
    lapsBox.classList.remove("hidden");
    lapsBody.innerHTML = d.laps.map(l => `
      <tr>
        <td class="py-1.5 pr-3 font-semibold">${l.tour}</td>
        <td class="py-1.5 pr-3 text-slate-400">${l.type}</td>
        <td class="py-1.5 pr-3">${l.distance_km} km</td>
        <td class="py-1.5 pr-3">${l.duree_min} min</td>
        <td class="py-1.5 pr-3 text-sky-300">${l.allure}</td>
        <td class="py-1.5 pr-3">${l.bpm_moy} / ${l.bpm_max}</td>
        <td class="py-1.5 pr-3">${l.puissance_w ? l.puissance_w + " W" : "-"}</td>
        <td class="py-1.5 pr-3">${l.cadence || "-"}</td>
        <td class="py-1.5">${l.gct_ms ? l.gct_ms + " ms" : "-"}</td>
      </tr>
    `).join("");
  } else {
    lapsBox.classList.add("hidden");
    lapsBody.innerHTML = "";
  }

  const chartBox = document.getElementById("detail-chart-box");
  const courbe = d.courbe || [];
  if (courbe.length > 0) {
    chartBox.classList.remove("hidden");
    const hasPower = courbe.some(p => p.pwr && p.pwr > 0);
    if (detailChartInstance) detailChartInstance.destroy();
    detailChartInstance = new Chart(document.getElementById("detailChart"), {
      type: "line",
      data: {
        labels: courbe.map(p => `${p.t}m`),
        datasets: [
          {
            label: "FC (BPM)",
            data: courbe.map(p => p.hr),
            borderColor: "#f43f5e",
            borderWidth: 1.5,
            pointRadius: 0,
            yAxisID: "y",
          },
          {
            label: hasPower ? "Puissance (W)" : "Vitesse (km/h)",
            data: courbe.map(p => hasPower ? p.pwr : p.vit_kmh),
            borderColor: "#38bdf8",
            borderWidth: 1.5,
            pointRadius: 0,
            yAxisID: "y1",
          },
          {
            label: "Altitude (m)",
            data: courbe.map(p => p.ele),
            borderColor: "#64748b",
            backgroundColor: "rgba(100, 116, 139, 0.12)",
            fill: true,
            borderWidth: 1,
            pointRadius: 0,
            yAxisID: "y2",
          }
        ]
      },
      options: {
        responsive: true,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: "#cbd5e1", font: { size: 11 } } } },
        scales: {
          x: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { display: false } },
          y: { type: "linear", position: "left", ticks: { color: "#f43f5e", font: { size: 10 } }, grid: { color: "#1e293b" }, title: { display: true, text: "BPM", color: "#f43f5e", font: { size: 10 } } },
          y1: { type: "linear", position: "right", ticks: { color: "#38bdf8", font: { size: 10 } }, grid: { drawOnChartArea: false }, title: { display: true, text: hasPower ? "Watts" : "km/h", color: "#38bdf8", font: { size: 10 } } },
          y2: { display: false }
        }
      }
    });
  } else {
    chartBox.classList.add("hidden");
  }
}

function styleBadgeDiscipline(disc) {
  const d = (disc || "").toLowerCase();
  if (d.includes("nat") || d.includes("swim")) {
    return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
  }
  if (d.includes("vélo") || d.includes("velo") || d.includes("cycl")) {
    return "bg-amber-500/15 text-amber-300 border-amber-500/30";
  }
  if (d.includes("musc") || d.includes("strength") || d.includes("renf")) {
    return "bg-purple-500/15 text-purple-300 border-purple-500/30";
  }
  if (d.includes("repos")) {
    return "bg-slate-800 text-slate-400 border-slate-700";
  }
  return "bg-sky-500/15 text-sky-300 border-sky-500/30";
}

function filtrerHistorique(filtre, btnEl) {
  filtreHistoriqueActif = filtre;
  document.querySelectorAll(".hist-filter-btn").forEach((b) => {
    b.classList.remove("bg-slate-800", "text-white", "font-semibold");
    b.classList.add("text-slate-400", "font-medium");
  });
  if (btnEl) {
    btnEl.classList.remove("text-slate-400", "font-medium");
    btnEl.classList.add("bg-slate-800", "text-white", "font-semibold");
  }
  renderTableauHistorique();
}

function renderTableauHistorique() {
  const actBody = document.getElementById("activites-body");
  const countBadge = document.getElementById("history-count-badge");
  if (!actBody) return;

  const filtrees = toutesActivites.filter((a) => {
    if (filtreHistoriqueActif === "all") return true;
    const sport = (a[1] || "").toLowerCase();
    return sport.includes(filtreHistoriqueActif);
  });

  if (countBadge) countBadge.innerText = filtrees.length;

  if (!filtrees.length) {
    actBody.innerHTML = `<tr><td colspan="9" class="py-8 text-center text-slate-500">Aucune séance dans cette catégorie.</td></tr>`;
    return;
  }

  actBody.innerHTML = filtrees.map((a) => {
    const actId = a[12];
    const isMuscu = a[1] === "strength_training";
    const sportLabel = isMuscu ? "Musculation" : a[1];
    const distDurLabel = a[2] > 0 ? `${a[2]} km • ${a[3]} min` : `${a[3]} min`;
    const load = a[13] ? `Load ${a[13]}` : "";
    const np = a[14] ? ` • NP ${a[14]}W` : "";
    const dplus = a[15] ? ` • +${a[15]}m` : "";
    const decVal = Number(a[8] || 0);
    const decColor = decVal > 5 ? "text-amber-400" : "text-slate-300";

    const boutonsMuscu = isMuscu
      ? `
        <button onclick="chargerSeanceMuscuDansFormulaire(event, '${actId}', 'edit')" class="bg-amber-500/15 hover:bg-amber-500/30 text-amber-300 border border-amber-500/40 px-2 py-0.5 rounded text-xs font-medium transition">
          Modifier
        </button>
        <button onclick="chargerSeanceMuscuDansFormulaire(event, '${actId}', 'duplicate')" class="bg-sky-500/15 hover:bg-sky-500/30 text-sky-300 border border-sky-500/40 px-2 py-0.5 rounded text-xs font-medium transition">
          Dupliquer
        </button>
      `
      : "";

    return `
      <tr onclick="ouvrirDetailSeance('${actId}')" class="hover:bg-slate-800/50 cursor-pointer transition">
        <td class="py-2.5 pr-3 font-medium text-slate-200 whitespace-nowrap">${escapeHtml(a[0])}</td>
        <td class="py-2.5 pr-3 whitespace-nowrap">
          <span class="px-2 py-0.5 rounded text-[11px] font-medium border ${styleBadgeDiscipline(a[1])}">
            ${escapeHtml(sportLabel)}
          </span>
        </td>
        <td class="py-2.5 pr-3 text-slate-300 whitespace-nowrap">${distDurLabel}</td>
        <td class="py-2.5 pr-3 text-slate-300 whitespace-nowrap">${a[4]} / ${a[5]} bpm</td>
        <td class="py-2.5 pr-3 text-emerald-400 font-medium">${a[6]} min</td>
        <td class="py-2.5 pr-3 text-rose-400">${a[7]} min</td>
        <td class="py-2.5 pr-3 font-medium ${decColor}">${isMuscu ? "-" : decVal + " %"}</td>
        <td class="py-2.5 pr-3 text-xs text-slate-300">${load}${np}${dplus || "-"}</td>
        <td class="py-2.5 text-right whitespace-nowrap">
          <div class="inline-flex items-center gap-1.5">
            ${boutonsMuscu}
            <button onclick="supprimerSeance(event, '${actId}', '${a[0]} - ${sportLabel}')" class="bg-rose-500/15 hover:bg-rose-500/30 text-rose-300 border border-rose-500/40 px-2 py-0.5 rounded text-xs font-medium transition">
              Supprimer
            </button>
          </div>
        </td>
      </tr>`;
  }).join("");
}

async function chargerDashboard() {
  majCompteARebours();
  const res = await fetch("/api/dashboard");
  const data = await res.json();

  if (data.profil) {
    renderProfilAthlete(data.profil);
  }
  const plafondZ2 = data.profil?.plafond_z2_bpm || 149;

  // KPIs Physio & ACWR
  const acwrObj = data.macro?.acwr;
  const acwrEl = document.getElementById("physio-acwr");
  const acwrSubEl = document.getElementById("physio-acwr-sub");
  if (acwrObj && acwrObj.disponible) {
    acwrEl.innerText = acwrObj.acwr.toFixed(2);
    acwrEl.className = "text-xl font-bold mt-1 " + (
      acwrObj.niveau_alerte === "optimal" ? "text-emerald-400" :
      acwrObj.niveau_alerte === "danger" ? "text-rose-400" :
      "text-amber-400"
    );
    acwrSubEl.innerText = `${acwrObj.charge_aigue_7j} / ${acwrObj.charge_chronique_hebdo_28j} hebdo`;
  } else {
    acwrEl.innerText = "-";
    acwrSubEl.innerText = "28j requis";
  }

  if (data.physio) {
    document.getElementById("physio-hrv").innerText = data.physio.hrv_nuit ? `${data.physio.hrv_nuit} ms` : "-";
    document.getElementById("physio-rhr").innerText = data.physio.fc_repos ? `${data.physio.fc_repos} bpm` : "-";
    document.getElementById("physio-tr").innerText = data.physio.training_readiness ? `${data.physio.training_readiness} / 100` : "-";
    document.getElementById("physio-sleep").innerText = data.physio.score_sommeil ? `${data.physio.score_sommeil} / 100` : "-";
    document.getElementById("physio-date").innerText = data.physio.date || "-";
  }

  // KPI Cap Macro Excel & Rendu page Programme Excel complet
  planningExcelActuel = data.planning_excel || null;
  const excelVal = document.getElementById("excel-macro-val");
  const excelSub = document.getElementById("excel-macro-sub");
  const excelBadge = document.getElementById("excel-macro-badge");
  if (planningExcelActuel && planningExcelActuel.actif && planningExcelActuel.semaine_a_planifier) {
    const sc = planningExcelActuel.semaine_a_planifier;
    excelVal.innerText = `${sc.semaine_code} • ${sc.volume_total_min} min`;
    excelSub.innerText = sc.phase;
    if (excelBadge) excelBadge.innerText = "Ouvrir →";
  } else {
    excelVal.innerText = "Non importé";
    excelSub.innerText = "Importer .xlsx";
    if (excelBadge) excelBadge.innerText = "";
  }
  renderPageProgrammeExcel(planningExcelActuel);

  renderGraphiquesMacro(data.macro);

  // Historique
  toutesActivites = data.activites || [];
  renderTableauHistorique();

  // Graphique Z2 vs >Z2
  const rev = [...toutesActivites].reverse();
  if (chartInstance) chartInstance.destroy();
  chartInstance = new Chart(document.getElementById("hrChart"), {
    type: "bar",
    data: {
      labels: rev.map(a => `${a[0]} (${a[1] === "strength_training" ? "Musculation" : a[1]})`),
      datasets: [
        { label: `Temps ≤ ${plafondZ2} BPM (min)`, data: rev.map(a => a[6]), backgroundColor: "#10b981", borderRadius: 3 },
        { label: `Temps > ${plafondZ2} BPM (min)`, data: rev.map(a => a[7]), backgroundColor: "#f43f5e", borderRadius: 3 }
      ]
    },
    options: {
      responsive: true,
      plugins: { legend: { labels: { color: "#cbd5e1", font: { size: 11 } } } },
      scales: {
        x: { stacked: true, ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { display: false } },
        y: { stacked: true, ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "#1e293b" } }
      }
    }
  });

  // Plan du Coach IA (Cartes par jour)
  const grid = document.getElementById("training-grid");
  if (data.rapport) {
    document.getElementById("rapport-date").innerText = "Généré le " + data.rapport.date;
    const badge = document.getElementById("semaine-badge");
    if (data.rapport.numero_semaine) {
      badge.innerText = `Semaine ${data.rapport.numero_semaine} • ${data.rapport.periode_semaine}`;
      badge.classList.remove("hidden");
    }
    const plan = JSON.parse(data.rapport.contenu);
    document.getElementById("bilan-texte").innerText = plan.bilan_semaine || "";

    const alertesHtml = (plan.alertes_fatigue || []).map(
      item => `<li class="text-rose-300 font-medium">⚠ ${escapeHtml(item)}</li>`
    );
    const ajustementsHtml = (plan.ajustements_cles || []).map(
      item => `<li>${escapeHtml(item)}</li>`
    );
    const listeCompletes = [...alertesHtml, ...ajustementsHtml];
    document.getElementById("ajustements-liste").innerHTML = listeCompletes.length
      ? listeCompletes.join("")
      : `<li class="text-slate-500 italic list-none">Aucun ajustement particulier.</li>`;

    planActuel = plan.programme_semaine_suivante || [];
    if (!planActuel.length) {
      grid.innerHTML = `<div class="col-span-full glass-card rounded-xl p-8 text-center text-sm text-slate-400">Aucune séance générée.</div>`;
    } else {
      grid.innerHTML = planActuel.map((s, idx) => {
        const dateLabel = (s.date_fr && !s.jour.includes("/")) ? escapeHtml(s.date_fr) : "";
        const discLow = (s.discipline || "").toLowerCase();
        const isMuscu = discLow.includes("musc") || discLow.includes("renf");
        const isRepos = discLow.includes("repos");

        const btnGarmin = (isMuscu || isRepos)
          ? `<span class="text-[11px] text-slate-500 px-2 py-0.5 rounded bg-slate-900 border border-slate-800">Local</span>`
          : `<button onclick="envoyerSurGarmin(${idx}, this)" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-sky-500/20 hover:bg-sky-500/30 text-sky-300 border border-sky-500/40 transition">+ Garmin</button>`;

        const nutritionHtml = s.nutrition
          ? `<div class="text-xs text-emerald-300/95 bg-emerald-500/10 border border-emerald-500/20 rounded-lg px-2.5 py-1.5 leading-snug">
               <span class="font-semibold">Nutrition :</span> ${escapeHtml(s.nutrition)}
             </div>`
          : "";

        const arbitrageHtml = s.justification_ecart_excel
          ? `<div class="text-xs text-slate-200 bg-sky-500/10 border-l-2 border-sky-400 rounded-r-lg px-2.5 py-1.5 leading-snug">
               <span class="font-semibold text-sky-300">Arbitrage vs Excel :</span> ${escapeHtml(s.justification_ecart_excel)}
             </div>`
          : "";

        return `
          <article class="glass-card rounded-xl p-4 flex flex-col justify-between space-y-3 hover:border-slate-700 transition">
            <div class="space-y-2.5">
              <div class="flex items-center justify-between gap-2">
                <div>
                  <span class="text-sm font-bold text-white">${escapeHtml(s.jour)}</span>
                  ${dateLabel ? `<span class="text-xs text-slate-400 ml-1.5">${dateLabel}</span>` : ""}
                </div>
                <div class="flex items-center gap-1.5">
                  <span class="px-2 py-0.5 rounded-md text-[11px] font-semibold border ${styleBadgeDiscipline(s.discipline)}">
                    ${escapeHtml(s.discipline)}
                  </span>
                  ${btnGarmin}
                </div>
              </div>

              <div class="bg-slate-950/70 border border-slate-800/80 rounded-lg p-2.5 space-y-1">
                <div class="flex items-baseline justify-between gap-2">
                  <span class="text-sm font-bold text-sky-300">${escapeHtml(s.volume)}</span>
                  <span class="text-[11px] font-medium text-slate-400">${escapeHtml(s.intensite)}</span>
                </div>
                <div class="text-xs font-medium text-amber-300/90">${escapeHtml(s.cible_cardio_allure)}</div>
              </div>

              <p class="text-xs sm:text-[13px] text-slate-300 leading-relaxed">
                ${escapeHtml(s.consignes)}
              </p>
            </div>

            <div class="space-y-2 pt-1">
              ${nutritionHtml}
              ${arbitrageHtml}
            </div>
          </article>
        `;
      }).join("");
    }
  } else {
    grid.innerHTML = `
      <div class="col-span-full glass-card rounded-xl p-8 text-center space-y-2">
        <p class="text-sm text-slate-300 font-medium">Aucun programme généré pour cette semaine.</p>
        <p class="text-xs text-slate-500">Synchronise ta montre Garmin puis clique sur « Générer Training IA ».</p>
      </div>`;
  }

  // Corbeille
  const ignorees = data.ignorees || [];
  const ignBtn = document.getElementById("ignorees-btn");
  const ignCount = document.getElementById("ignorees-count");
  const ignList = document.getElementById("ignorees-list");

  if (ignorees.length > 0) {
    ignBtn.classList.remove("hidden");
    ignCount.innerText = ignorees.length;
    ignList.innerHTML = ignorees.map(item => {
      const titre = (item.date_act && item.sport)
        ? `${item.date_act} • ${item.sport} (${item.distance_km || 0} km / ${item.duree_min || 0} min)`
        : `Activité Garmin #${item.activity_id}`;
      return `
        <div class="flex flex-wrap items-center justify-between gap-2 bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs">
          <div>
            <div class="font-medium text-slate-200">${escapeHtml(titre)}</div>
            <div class="text-slate-500">Masquée le ${escapeHtml(item.date_suppression)}</div>
          </div>
          <button onclick="restaurerSeance('${item.activity_id}', this)" class="bg-sky-500/15 hover:bg-sky-500/30 text-sky-300 border border-sky-500/40 px-3 py-1 rounded-lg font-medium transition">
            Restaurer
          </button>
        </div>`;
    }).join("");
  } else {
    ignBtn.classList.add("hidden");
  }

  // Ouvrir l'onglet demandé dans l'URL (#excel, #charts, #history) si présent
  const hashOnglet = (window.location.hash || "").replace("#", "");
  if (["plan", "excel", "charts", "history"].includes(hashOnglet)) {
    changerOnglet(hashOnglet);
  }
}

chargerDashboard();