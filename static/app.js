let chartInstance = null;
let detailChartInstance = null;
let macroVolumeChartInstance = null;
let efChartInstance = null;
let planActuel = [];
let profilActuel = null;
let profilsEntrainement = [];
let profilEntrainementActif = null;
let profilObjectifEditionId = null;
let joursFixesTemp = { natation: [], velo: [], course: [], renfo: [] };
let joursReposTemp = [];
let planningExcelActuel = null;
let toutesActivites = [];
let activitesIgnorees = [];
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

const JOURS_SEMAINE_FR = [
  "Lundi",
  "Mardi",
  "Mercredi",
  "Jeudi",
  "Vendredi",
  "Samedi",
  "Dimanche"
];

const DISCIPLINES_JOURS_FIXES = [
  { key: "natation", label: "Natation", color: "emerald" },
  { key: "velo", label: "Vélo", color: "amber" },
  { key: "course", label: "Course à pied", color: "sky" },
  { key: "renfo", label: "Renforcement", color: "purple" }
];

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

function formaterDateFr(dateIso) {
  if (!dateIso || dateIso.length < 10) return "";
  const [y, m, d] = dateIso.slice(0, 10).split("-");
  const mois = [
    "",
    "Jan",
    "Fév",
    "Mar",
    "Avr",
    "Mai",
    "Juin",
    "Juil",
    "Août",
    "Sep",
    "Oct",
    "Nov",
    "Déc"
  ];
  return `${parseInt(d, 10)} ${mois[parseInt(m, 10)] || m} ${y}`;
}

function majCompteARebours() {
  const badge = document.getElementById("countdown-badge");
  const headerLabel = document.getElementById("header-profil-actif-label");
  const subHeader = document.getElementById("header-subtitle");
  if (!badge) return;

  const p = profilEntrainementActif;
  if (!p) {
    badge.innerText = "Aucun objectif configuré";
    return;
  }

  if (headerLabel) {
    headerLabel.innerText = p.nom_profil || "Profil actif";
  }

  const nomComp = p.nom_competition || p.nom_profil || "Objectif";
  const quotasResume = p.quotas_ia_auto
    ? "Séances optimisées par l'IA"
    : `${p.nb_natation} Nat, ${p.nb_velo} Vélo, ${p.nb_course} CAP, ${p.nb_renfo} Renfo`;
  const ech = p.echeance || {};
  if (ech.valide && ech.jours_restants !== null && ech.jours_restants !== undefined) {
    const signe = ech.jours_restants >= 0 ? `J-${ech.jours_restants}` : `J+${Math.abs(ech.jours_restants)}`;
    badge.innerText = `${nomComp} • ${formaterDateFr(p.date_competition)} • ${signe}`;
    badge.title = `${ech.phase_periodisation || ""} (${ech.semaines_restantes} semaines)`;
    if (subHeader) {
      subHeader.innerText = `${ech.phase_periodisation || "Préparation"} • Cible ${p.volume_hebdo_cible_h} h/sem. (${quotasResume})`;
    }
  } else {
    badge.innerText = `${nomComp} • ${p.format_epreuve || "Profil actif"}`;
    if (subHeader) {
      subHeader.innerText = `Cible ${p.volume_hebdo_cible_h} h/sem. (${quotasResume})`;
    }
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
    fermerModalObjectif();
    fermerModalProfil();
    fermerModalMuscu();
    fermerModalNoteExcel();
    fermerModalCorbeille();
  }
});

/* ========================================================================= */
/* MODALE MULTI-PROFILS D'ENTRAÎNEMENT & OBJECTIFS                           */
/* ========================================================================= */

function ouvrirModalObjectif(profilId = null) {
  const modal = document.getElementById("objectif-modal");
  if (!modal) return;
  peuplerSelecteurProfilsObjectif();

  const cibleId =
    profilId !== null
      ? Number(profilId)
      : profilEntrainementActif?.id || profilsEntrainement[0]?.id || null;

  if (cibleId !== null) {
    const sel = document.getElementById("objectif-select-profil");
    if (sel) sel.value = String(cibleId);
    selectionnerProfilObjectifForm(cibleId);
  } else {
    nouveauProfilObjectif();
  }
  modal.classList.remove("hidden");
}

function fermerModalObjectif() {
  const modal = document.getElementById("objectif-modal");
  if (modal) modal.classList.add("hidden");
}

function peuplerSelecteurProfilsObjectif() {
  const sel = document.getElementById("objectif-select-profil");
  if (!sel) return;
  sel.innerHTML = profilsEntrainement
    .map((p) => {
      const prefixe = p.est_actif ? "★ [ACTIF] " : "";
      const dateTxt = p.date_competition ? ` (${p.date_competition})` : "";
      return `<option value="${p.id}">${prefixe}${escapeHtml(p.nom_profil)}${escapeHtml(dateTxt)}</option>`;
    })
    .join("");
}

function selectionnerProfilObjectifForm(val) {
  const id = Number(val);
  const profil = profilsEntrainement.find((p) => p.id === id);
  if (!profil) return;
  profilObjectifEditionId = profil.id;
  remplirFormulaireObjectif(profil);
}

function nouveauProfilObjectif() {
  profilObjectifEditionId = null;
  const sel = document.getElementById("objectif-select-profil");
  if (sel) {
    const optNew = document.createElement("option");
    optNew.value = "__new__";
    optNew.text = "+ Nouveau profil (non enregistré)";
    sel.appendChild(optNew);
    sel.value = "__new__";
  }

  remplirFormulaireObjectif({
    id: null,
    est_actif: false,
    nom_profil: "",
    nom_competition: "",
    date_competition: "",
    format_epreuve: "Half Ironman / 70.3 (1,9 / 90 / 21,1 km)",
    objectif_principal: "",
    objectif_chrono: "",
    nb_natation: 2,
    nb_velo: 2,
    nb_course: 3,
    nb_renfo: 1,
    quotas_ia_auto: false,
    volume_hebdo_cible_h: 8.5,
    duree_max_sortie_longue_velo: 180,
    distance_max_sortie_longue_cap: 18.0,
    sortie_longue_ia_auto: false,
    jours_fixes: { natation: ["Lundi", "Jeudi"] },
    jours_repos: ["Vendredi"],
    regles_agencement: [
      "separer_sorties_longues_weekend",
      "pas_intense_veille_sortie_longue",
      "cap_en_kilometres",
      "z2_strict_endurance"
    ],
    materiel_disponible: "Piscine 25 m, home-trainer / vélo route",
    consignes_specifiques: ""
  });
  document.getElementById("obj-input-nom-profil")?.focus();
}

function remplirFormulaireObjectif(p) {
  const estNouveau = p.id === null || p.id === undefined;
  const estActif = Boolean(p.est_actif);

  const badgeStatus = document.getElementById("objectif-modal-status-badge");
  const btnActiver = document.getElementById("objectif-btn-activer");
  const btnSupprimer = document.getElementById("objectif-btn-supprimer");
  const btnSave = document.getElementById("objectif-btn-save");

  if (badgeStatus) {
    if (estNouveau) {
      badgeStatus.innerText = "Création nouveau profil";
      badgeStatus.className =
        "text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-500/40";
    } else if (estActif) {
      badgeStatus.innerText = "★ Profil actif";
      badgeStatus.className =
        "text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/40";
    } else {
      badgeStatus.innerText = "Profil en réserve (inactif)";
      badgeStatus.className =
        "text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-slate-800 text-slate-300 border border-slate-700";
    }
  }

  if (btnActiver) {
    btnActiver.disabled = estNouveau || estActif;
    btnActiver.innerText = estActif ? "Profil actif ✓" : "Activer ce profil";
    btnActiver.classList.toggle("opacity-50", estNouveau || estActif);
  }

  if (btnSupprimer) {
    const bloquerSuppr = estNouveau || profilsEntrainement.length <= 1;
    btnSupprimer.disabled = bloquerSuppr;
    btnSupprimer.classList.toggle("opacity-40", bloquerSuppr);
  }

  if (btnSave) {
    btnSave.innerText = estNouveau ? "Créer & Activer ce profil" : "Enregistrer les modifications";
  }

  document.getElementById("obj-input-nom-profil").value = p.nom_profil || "";
  document.getElementById("obj-input-nom-competition").value = p.nom_competition || "";
  document.getElementById("obj-input-date-competition").value = p.date_competition || "";

  const selFormat = document.getElementById("obj-input-format");
  const customFormat = document.getElementById("obj-input-format-custom");
  const optionsFormats = [...selFormat.options].map((o) => o.value);
  if (optionsFormats.includes(p.format_epreuve)) {
    selFormat.value = p.format_epreuve;
    customFormat.classList.add("hidden");
    customFormat.value = "";
  } else {
    selFormat.value = "Personnalisé";
    customFormat.classList.remove("hidden");
    customFormat.value = p.format_epreuve || "";
  }

  document.getElementById("obj-input-objectif-principal").value = p.objectif_principal || "";
  document.getElementById("obj-input-objectif-chrono").value = p.objectif_chrono || "";

  document.getElementById("obj-input-nb-nat").value = p.nb_natation ?? 2;
  document.getElementById("obj-input-nb-velo").value = p.nb_velo ?? 3;
  document.getElementById("obj-input-nb-cap").value = p.nb_course ?? 3;
  document.getElementById("obj-input-nb-renfo").value = p.nb_renfo ?? 1;
  document.getElementById("obj-input-vol-h").value = p.volume_hebdo_cible_h ?? 10.5;
  document.getElementById("obj-input-max-velo").value = p.duree_max_sortie_longue_velo ?? 240;
  document.getElementById("obj-input-max-cap").value = p.distance_max_sortie_longue_cap ?? 24.0;

  const cbQuotasAuto = document.getElementById("obj-input-quotas-ia-auto");
  if (cbQuotasAuto) cbQuotasAuto.checked = Boolean(p.quotas_ia_auto);
  const cbSlAuto = document.getElementById("obj-input-sl-ia-auto");
  if (cbSlAuto) cbSlAuto.checked = Boolean(p.sortie_longue_ia_auto);

  const jf = p.jours_fixes || {};
  joursFixesTemp = {
    natation: Array.isArray(jf.natation) ? [...jf.natation] : [],
    velo: Array.isArray(jf.velo) ? [...jf.velo] : [],
    course: Array.isArray(jf.course) ? [...jf.course] : [],
    renfo: Array.isArray(jf.renfo) ? [...jf.renfo] : []
  };
  joursReposTemp = Array.isArray(p.jours_repos) ? [...p.jours_repos] : [];

  const reglesSet = new Set(Array.isArray(p.regles_agencement) ? p.regles_agencement : []);
  document.querySelectorAll(".obj-regle-cb").forEach((cb) => {
    cb.checked = reglesSet.has(cb.value);
  });

  document.getElementById("obj-input-materiel").value = p.materiel_disponible || "";
  document.getElementById("obj-input-consignes").value = p.consignes_specifiques || "";

  renderSelecteursJoursObjectif();
  toggleModeIaProfilObjectif();
  majApercuEcheanceObjectif();
}

function toggleModeIaProfilObjectif() {
  const quotasAuto = Boolean(document.getElementById("obj-input-quotas-ia-auto")?.checked);
  const slAuto = Boolean(document.getElementById("obj-input-sl-ia-auto")?.checked);

  ["obj-input-nb-nat", "obj-input-nb-velo", "obj-input-nb-cap", "obj-input-nb-renfo"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.disabled = quotasAuto;
  });

  ["obj-input-max-velo", "obj-input-max-cap"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.disabled = slAuto;
  });

  const cardQuotas = document.getElementById("obj-card-quotas-ia");
  if (cardQuotas) {
    cardQuotas.classList.toggle("border-emerald-500/50", quotasAuto);
    cardQuotas.classList.toggle("bg-emerald-950/15", quotasAuto);
    cardQuotas.classList.toggle("border-slate-800", !quotasAuto);
  }

  const cardSl = document.getElementById("obj-card-sl-ia");
  if (cardSl) {
    cardSl.classList.toggle("border-cyan-500/50", slAuto);
    cardSl.classList.toggle("bg-cyan-950/15", slAuto);
    cardSl.classList.toggle("border-slate-800", !slAuto);
  }

  majCompteurSeancesObjectif();
}

function toggleFormatPersonnalise() {
  const sel = document.getElementById("obj-input-format");
  const custom = document.getElementById("obj-input-format-custom");
  if (!sel || !custom) return;
  if (sel.value === "Personnalisé") {
    custom.classList.remove("hidden");
    custom.focus();
  } else {
    custom.classList.add("hidden");
  }
}

function majCompteurSeancesObjectif() {
  const quotasAuto = Boolean(document.getElementById("obj-input-quotas-ia-auto")?.checked);
  const slAuto = Boolean(document.getElementById("obj-input-sl-ia-auto")?.checked);

  const nNat = parseInt(document.getElementById("obj-input-nb-nat")?.value || "0", 10) || 0;
  const nVelo = parseInt(document.getElementById("obj-input-nb-velo")?.value || "0", 10) || 0;
  const nCap = parseInt(document.getElementById("obj-input-nb-cap")?.value || "0", 10) || 0;
  const nRenfo = parseInt(document.getElementById("obj-input-nb-renfo")?.value || "0", 10) || 0;
  const tot = nNat + nVelo + nCap + nRenfo;

  const badge = document.getElementById("obj-live-total-seances");
  if (badge) {
    badge.innerText = quotasAuto
      ? "✦ Nombre de séances optimisé par l'IA"
      : `${tot} séance(s) / semaine`;
  }

  const maxVeloMin = parseInt(document.getElementById("obj-input-max-velo")?.value || "0", 10) || 0;
  const lblVeloH = document.getElementById("obj-live-max-velo-h");
  if (lblVeloH) {
    lblVeloH.innerText = slAuto
      ? "Optimisé par l'IA"
      : `soit ${(maxVeloMin / 60).toFixed(1)} h`;
  }
}

function majApercuEcheanceObjectif() {
  const dateStr = (document.getElementById("obj-input-date-competition")?.value || "").trim();
  const nomComp =
    (document.getElementById("obj-input-nom-competition")?.value || "").trim() ||
    (document.getElementById("obj-input-nom-profil")?.value || "").trim() ||
    "Objectif";
  const txtEl = document.getElementById("objectif-live-echeance-texte");
  const phaseEl = document.getElementById("objectif-live-phase-badge");
  if (!txtEl || !phaseEl) return;

  if (!dateStr) {
    txtEl.innerText = `${nomComp} • Aucune date fixe définie`;
    phaseEl.innerText = "Phase : Entretien / Développement général";
    return;
  }

  const target = new Date(`${dateStr}T07:00:00`);
  const now = new Date();
  const diffJours = Math.ceil((target - now) / (1000 * 60 * 60 * 24));
  const semRestantes = (diffJours / 7).toFixed(1);

  let phase = "Base Aérobie";
  if (diffJours < 0) phase = "Transition / Récupération";
  else if (diffJours / 7 <= 3) phase = "Affûtage (Taper)";
  else if (diffJours / 7 <= 10) phase = "Spécifique Compétition";
  else if (diffJours / 7 <= 20) phase = "Développement (Build)";

  const signe = diffJours >= 0 ? `J-${diffJours} jours` : `J+${Math.abs(diffJours)} jours`;
  txtEl.innerText = `${nomComp} (${formaterDateFr(dateStr)}) • ${signe} (${semRestantes} sem.)`;
  phaseEl.innerText = `Phase : ${phase}`;
}

function renderSelecteursJoursObjectif() {
  const jfContainer = document.getElementById("obj-jours-fixes-container");
  const jrContainer = document.getElementById("obj-jours-repos-container");

  if (jfContainer) {
    jfContainer.innerHTML = DISCIPLINES_JOURS_FIXES.map((d) => {
      const actifs = new Set(joursFixesTemp[d.key] || []);
      const pills = JOURS_SEMAINE_FR.map((jour) => {
        const isSel = actifs.has(jour);
        const cls = isSel
          ? "bg-cyan-500 text-slate-950 font-bold border-cyan-400"
          : "bg-slate-900 text-slate-400 hover:text-slate-200 border-slate-700";
        return `
          <button type="button" onclick="toggleJourFixeObjectif('${d.key}', '${jour}')"
            class="px-2 py-0.5 rounded text-[11px] border transition ${cls}">
            ${jour.slice(0, 3)}
          </button>`;
      }).join("");

      return `
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-medium text-slate-300 w-24">${d.label}</span>
          <div class="flex flex-wrap gap-1">${pills}</div>
        </div>`;
    }).join("");
  }

  if (jrContainer) {
    const reposSet = new Set(joursReposTemp);
    jrContainer.innerHTML = JOURS_SEMAINE_FR.map((jour) => {
      const isOff = reposSet.has(jour);
      const cls = isOff
        ? "bg-rose-500 text-white font-bold border-rose-400"
        : "bg-slate-900 text-slate-400 hover:text-slate-200 border-slate-700";
      return `
        <button type="button" onclick="toggleJourReposObjectif('${jour}')"
          class="px-2.5 py-1 rounded text-[11px] border transition ${cls}">
          ${jour.slice(0, 3)}
        </button>`;
    }).join("");
  }
}

function toggleJourFixeObjectif(discipline, jour) {
  const liste = joursFixesTemp[discipline] || [];
  const idx = liste.indexOf(jour);
  if (idx >= 0) {
    liste.splice(idx, 1);
  } else {
    liste.push(jour);
  }
  joursFixesTemp[discipline] = JOURS_SEMAINE_FR.filter((j) => liste.includes(j));
  renderSelecteursJoursObjectif();
}

function toggleJourReposObjectif(jour) {
  const idx = joursReposTemp.indexOf(jour);
  if (idx >= 0) {
    joursReposTemp.splice(idx, 1);
  } else {
    joursReposTemp.push(jour);
  }
  joursReposTemp = JOURS_SEMAINE_FR.filter((j) => joursReposTemp.includes(j));
  renderSelecteursJoursObjectif();
}

function collecterPayloadProfilObjectif() {
  const selFormat = document.getElementById("obj-input-format").value;
  const formatFinal =
    selFormat === "Personnalisé"
      ? document.getElementById("obj-input-format-custom").value.trim() || "Personnalisé"
      : selFormat;

  const regles = [...document.querySelectorAll(".obj-regle-cb:checked")].map((cb) => cb.value);

  return {
    nom_profil: document.getElementById("obj-input-nom-profil").value.trim(),
    nom_competition: document.getElementById("obj-input-nom-competition").value.trim(),
    date_competition: document.getElementById("obj-input-date-competition").value.trim(),
    format_epreuve: formatFinal,
    objectif_principal: document.getElementById("obj-input-objectif-principal").value.trim(),
    objectif_chrono: document.getElementById("obj-input-objectif-chrono").value.trim(),
    nb_natation: parseInt(document.getElementById("obj-input-nb-nat").value || "0", 10),
    nb_velo: parseInt(document.getElementById("obj-input-nb-velo").value || "0", 10),
    nb_course: parseInt(document.getElementById("obj-input-nb-cap").value || "0", 10),
    nb_renfo: parseInt(document.getElementById("obj-input-nb-renfo").value || "0", 10),
    quotas_ia_auto: Boolean(document.getElementById("obj-input-quotas-ia-auto")?.checked),
    volume_hebdo_cible_h: parseFloat(document.getElementById("obj-input-vol-h").value || "10.5"),
    duree_max_sortie_longue_velo: parseInt(
      document.getElementById("obj-input-max-velo").value || "240",
      10
    ),
    distance_max_sortie_longue_cap: parseFloat(
      document.getElementById("obj-input-max-cap").value || "24.0"
    ),
    sortie_longue_ia_auto: Boolean(document.getElementById("obj-input-sl-ia-auto")?.checked),
    jours_fixes: joursFixesTemp,
    jours_repos: joursReposTemp,
    regles_agencement: regles,
    materiel_disponible: document.getElementById("obj-input-materiel").value.trim(),
    consignes_specifiques: document.getElementById("obj-input-consignes").value.trim(),
    activer: true
  };
}

async function enregistrerProfilObjectif(btn) {
  const payload = collecterPayloadProfilObjectif();
  if (!payload.nom_profil) {
    afficherToast("Indique un nom pour ce profil d'entraînement.", "error");
    return;
  }

  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Enregistrement...";

  try {
    const estCreation = profilObjectifEditionId === null;
    const url = estCreation ? "/api/profils" : `/api/profils/${profilObjectifEditionId}`;
    const method = estCreation ? "POST" : "PUT";

    const res = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur sauvegarde profil");

    profilsEntrainement = data.profils || [];
    profilEntrainementActif = data.profil_actif || data.profil;
    profilObjectifEditionId = data.profil?.id || profilEntrainementActif?.id || null;

    majCompteARebours();
    peuplerSelecteurProfilsObjectif();
    if (profilObjectifEditionId !== null) {
      document.getElementById("objectif-select-profil").value = String(profilObjectifEditionId);
      remplirFormulaireObjectif(data.profil || profilEntrainementActif);
    }

    afficherToast(
      estCreation
        ? `Profil « ${payload.nom_profil} » créé et activé !`
        : `Profil « ${payload.nom_profil} » mis à jour !`,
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

async function activerProfilObjectifSelectionne(btn) {
  if (!profilObjectifEditionId) return;
  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Activation...";

  try {
    const res = await fetch(`/api/profils/${profilObjectifEditionId}/activer`, {
      method: "POST"
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur activation profil");

    profilsEntrainement = data.profils || [];
    profilEntrainementActif = data.profil_actif;
    majCompteARebours();
    peuplerSelecteurProfilsObjectif();
    document.getElementById("objectif-select-profil").value = String(profilEntrainementActif.id);
    remplirFormulaireObjectif(profilEntrainementActif);

    afficherToast(`Profil « ${profilEntrainementActif.nom_profil} » activé !`, "success");
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

async function supprimerProfilObjectifSelectionne(btn) {
  if (!profilObjectifEditionId) return;
  const cible = profilsEntrainement.find((p) => p.id === profilObjectifEditionId);
  if (!confirm(`Supprimer le profil « ${cible?.nom_profil || ""} » ?`)) return;

  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Suppression...";

  try {
    const res = await fetch(`/api/profils/${profilObjectifEditionId}`, {
      method: "DELETE"
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur suppression profil");

    profilsEntrainement = data.profils || [];
    profilEntrainementActif = data.profil_actif;
    profilObjectifEditionId = profilEntrainementActif?.id || null;

    majCompteARebours();
    peuplerSelecteurProfilsObjectif();
    if (profilEntrainementActif) {
      document.getElementById("objectif-select-profil").value = String(profilEntrainementActif.id);
      remplirFormulaireObjectif(profilEntrainementActif);
    }

    afficherToast("Profil supprimé.", "success");
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

async function genererTrameDepuisProfil(btn) {
  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Génération trame...";

  try {
    const res = await fetch("/api/generer-planning-excel-profil", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur génération trame Excel");

    fermerModalObjectif();
    afficherToast(data.message || "Trame Excel générée depuis le profil actif !", "success");
    await chargerDashboard();
    changerOnglet("excel");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

/* ========================================================================= */
/* CATALOGUE MUSCULATION & SEUILS PHYSIOLOGIQUES                             */
/* ========================================================================= */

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

function styleBadgeDiscipline(discipline) {
  const d = (discipline || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "");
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
    .replace(/[̀-ͯ]/g, "");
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
  const objBanner = document.getElementById("excel-objectif-banner");
  const titreObj =
    planning?.en_tete_objectif?.titre_objectif ||
    profilEntrainementActif?.nom_competition ||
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

function renderReglesEtFeuillesBrutesExcel() {
  const alireContainer = document.getElementById("excel-alire-container");
  const tabsContainer = document.getElementById("excel-raw-sheet-tabs");
  if (!alireContainer || !tabsContainer || !planningExcelActuel || !planningExcelActuel.actif) return;

  const feuilles = planningExcelActuel.feuilles || [];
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

/* ========================================================================= */
/* PROFIL PHYSIOLOGIQUE (SEUILS & ZONES)                                     */
/* ========================================================================= */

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
      <p class="text-slate-400">Z3 Tempo : <span class="text-slate-200">${zVelo.Z3_tempo_ironman || "-"}</span></p>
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
      <p class="text-slate-400">Z3 Allure Cible : <span class="text-slate-200">${zNat.Z3_allure_ironman || "-"}</span></p>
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
        ? data.detail.map((e) => `${e.loc?.join(".")}: ${e.msg}`).join(" | ")
        : data.detail || `Erreur HTTP ${res.status}`;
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

/* ========================================================================= */
/* MUSCULATION STRUCTURÉE                                                    */
/* ========================================================================= */

function ouvrirModalMuscu() {
  muscuEditId = null;
  document.getElementById("muscu-panel-title").innerText = "Nouvelle séance de musculation";
  document.getElementById("muscu-submit-btn").innerText = "Enregistrer la séance";
  document.getElementById("muscu-date").value = new Date().toISOString().slice(0, 10);
  document.getElementById("muscu-duree").value = "45";
  document.getElementById("muscu-bpm-moy").value = "";
  document.getElementById("muscu-bpm-max").value = "";
  exercicesMuscu = [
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

function fermerModalMuscu() {
  document.getElementById("muscu-modal").classList.add("hidden");
}

function genererOptionsExercices(selectedNom) {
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

  container.innerHTML = exercicesMuscu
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
          <select onchange="exercicesMuscu[${exoIdx}].nom = this.value" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-white">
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

  recap.innerText = `${exercicesMuscu.length} exercice(s) • ${totalSeries} série(s) • Tonnage : ${Math.round(totalTonnage)} kg`;
}

function ajouterExerciceMuscu() {
  exercicesMuscu.push({
    nom: "Gainage planche (sec)",
    series: [
      { reps: 45, poids: 0 },
      { reps: 45, poids: 0 }
    ]
  });
  renderExercicesMuscu();
}

function supprimerExerciceMuscu(idx) {
  exercicesMuscu.splice(idx, 1);
  renderExercicesMuscu();
}

function ajouterSerieMuscu(exoIdx) {
  const series = exercicesMuscu[exoIdx].series;
  const derniere = series[series.length - 1] || { reps: 10, poids: 0 };
  series.push({ reps: derniere.reps, poids: derniere.poids });
  renderExercicesMuscu();
}

function supprimerSerieMuscu(exoIdx, sIdx) {
  exercicesMuscu[exoIdx].series.splice(sIdx, 1);
  renderExercicesMuscu();
}

function ajusterSerieMuscu(exoIdx, sIdx, champ, delta) {
  const s = exercicesMuscu[exoIdx].series[sIdx];
  const minVal = champ === "reps" ? 1 : 0;
  s[champ] = Math.max(minVal, Math.round((Number(s[champ]) + delta) * 10) / 10);
  renderExercicesMuscu();
}

function definirSerieMuscu(exoIdx, sIdx, champ, val) {
  const s = exercicesMuscu[exoIdx].series[sIdx];
  const minVal = champ === "reps" ? 1 : 0;
  s[champ] = Math.max(minVal, Number(val) || minVal);
  renderExercicesMuscu();
}

async function enregistrerMusculation(btn) {
  const payload = {
    date_act: document.getElementById("muscu-date").value,
    groupe_musculaire: document.getElementById("muscu-groupe").value,
    duree_min: parseFloat(document.getElementById("muscu-duree").value || "45"),
    rpe: parseInt(document.getElementById("muscu-rpe").value || "7", 10),
    bpm_moy: parseInt(document.getElementById("muscu-bpm-moy").value || "0", 10) || 0,
    bpm_max: parseInt(document.getElementById("muscu-bpm-max").value || "0", 10) || 0,
    exercices: exercicesMuscu
  };

  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Enregistrement...";
  try {
    const url = muscuEditId ? `/api/musculation/${muscuEditId}` : "/api/musculation";
    const method = muscuEditId ? "PUT" : "POST";
    const res = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur sauvegarde musculation");
    fermerModalMuscu();
    afficherToast("Séance de musculation enregistrée !", "success");
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

/* ========================================================================= */
/* ACTIONS GLOBALES, PLAN IA, GARMIN, HISTORIQUE & GRAPHIQUES                */
/* ========================================================================= */

async function lancerAction(url, btn) {
  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "En cours...";
  if (url.includes("generer-training")) {
    afficherToast(
      `Génération du plan IA selon le profil « ${profilEntrainementActif?.nom_profil || "actif"} »...`,
      "info",
      true
    );
  }

  try {
    const res = await fetch(url, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Erreur HTTP ${res.status}`);

    if (url.includes("sync-garmin")) {
      afficherToast(`Synchronisation terminée : ${data.nouvelles_seances} nouvelle(s) séance(s).`, "success");
    } else if (url.includes("enrichir-activites")) {
      afficherToast(`${data.seances_enrichies} activité(s) enrichie(s).`, "success");
    } else if (url.includes("generer-training")) {
      afficherToast("Nouveau programme hebdomadaire généré par le Coach IA !", "success");
    }
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error", true);
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

async function envoyerVersGarmin(idx, btn) {
  const seance = planActuel[idx];
  if (!seance) return;
  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Envoi...";

  try {
    const res = await fetch("/api/envoyer-workout-garmin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seance })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Erreur envoi Garmin");
    btn.innerText = `Planifié (${data.date_planifiee})`;
    afficherToast(`Séance envoyée sur Garmin Connect pour le ${data.date_planifiee} !`, "success");
  } catch (e) {
    btn.disabled = false;
    btn.innerText = txtOrig;
    afficherToast("Erreur Garmin : " + e.message, "error");
  }
}

function renderPlanIA(rapport) {
  const grid = document.getElementById("training-grid");
  const bilanEl = document.getElementById("bilan-texte");
  const ajustEl = document.getElementById("ajustements-liste");
  const semBadge = document.getElementById("semaine-badge");
  const dateEl = document.getElementById("rapport-date");

  if (!rapport) {
    planActuel = [];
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
  const items = [
    ...(obj.alertes_fatigue || []).map((a) => ({ txt: a, type: "alert" })),
    ...(obj.ajustements_cles || []).map((a) => ({ txt: a, type: "adj" })),
    ...(obj.points_forts || []).map((p) => ({ txt: p, type: "ok" }))
  ];
  ajustEl.innerHTML = items.length
    ? items
        .map((it) => {
          const col =
            it.type === "alert"
              ? "text-amber-300"
              : it.type === "adj"
              ? "text-sky-300"
              : "text-emerald-300";
          return `<li class="${col}">${escapeHtml(it.txt)}</li>`;
        })
        .join("")
    : `<li class="text-slate-500 italic list-none">Aucun point particulier.</li>`;

  planActuel = obj.programme_semaine_suivante || [];
  grid.innerHTML = planActuel
    .map((s, idx) => {
      const isRepos = (s.discipline || "").toLowerCase().includes("repos");
      const btnGarmin =
        !isRepos && s.etapes_garmin && s.etapes_garmin.length > 0
          ? `<button type="button" onclick="envoyerVersGarmin(${idx}, this)" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/40 transition">
               Envoyer Garmin
             </button>`
          : "";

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
            ${btnGarmin}
          </div>
        </article>`;
    })
    .join("");
}

function filtrerHistorique(filtre, btn) {
  filtreHistoriqueActif = filtre;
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

function renderActivites() {
  const tbody = document.getElementById("activites-body");
  const badge = document.getElementById("history-count-badge");
  if (!tbody) return;

  const filtrees = toutesActivites.filter((a) => {
    if (filtreHistoriqueActif === "all") return true;
    const sp = (a[1] || "").toLowerCase();
    return sp.includes(filtreHistoriqueActif);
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
      return `
        <tr onclick="ouvrirDetailSeance('${escapeHtml(actId)}')" class="hover:bg-slate-800/40 cursor-pointer transition">
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">${escapeHtml(dateAct)}</td>
          <td class="py-2.5 pr-3 whitespace-nowrap">
            <span class="px-2 py-0.5 rounded text-[11px] font-medium border ${styleBadgeDiscipline(sport)}">${escapeHtml(sport)}</span>
          </td>
          <td class="py-2.5 pr-3 whitespace-nowrap font-semibold text-white">${volTxt}</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">${bpmMoy || "-"} / ${bpmMax || "-"}</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-emerald-400 font-semibold">${Math.round(z2Min || 0)}m</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-rose-400">${Math.round(z3Min || 0)}m</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">${decoup ? `${decoup}%` : "-"}</td>
          <td class="py-2.5 pr-3 whitespace-nowrap text-slate-300">Load ${Math.round(load || 0)} • ${pwrTxt}</td>
          <td class="py-2.5 text-right whitespace-nowrap">
            <button type="button" onclick="supprimerSeance('${escapeHtml(actId)}', event)" class="px-2 py-1 rounded text-[11px] bg-rose-500/15 hover:bg-rose-500/25 text-rose-300">
              Suppr.
            </button>
          </td>
        </tr>`;
    })
    .join("");
}

async function supprimerSeance(actId, event) {
  if (event) event.stopPropagation();
  if (!confirm("Supprimer cette séance ?")) return;
  try {
    const res = await fetch(`/api/activite/${encodeURIComponent(actId)}`, { method: "DELETE" });
    if (!res.ok) throw new Error("Suppression impossible");
    afficherToast("Séance supprimée.", "success");
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

function ouvrirModalCorbeille() {
  const list = document.getElementById("ignorees-list");
  list.innerHTML = activitesIgnorees.length
    ? activitesIgnorees
        .map(
          (it) => `
      <div class="flex items-center justify-between bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs">
        <div>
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

function fermerModalCorbeille() {
  document.getElementById("ignorees-modal").classList.add("hidden");
}

async function restaurerSeance(actId, btn) {
  btn.disabled = true;
  btn.innerText = "...";
  try {
    const res = await fetch(`/api/activite/${encodeURIComponent(actId)}/restaurer`, { method: "POST" });
    if (!res.ok) throw new Error("Restauration impossible");
    fermerModalCorbeille();
    afficherToast("Séance restaurée depuis Garmin !", "success");
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

/* ========================================================================= */
/* TIROIR DÉTAIL TÉLÉMÉTRIQUE, ÉDITION MUSCU & GRAPHIQUES                    */
/* ========================================================================= */

function formaterDureeMin(minVal) {
  const totSec = Math.max(0, Math.round((Number(minVal) || 0) * 60));
  const h = Math.floor(totSec / 3600);
  const m = Math.floor((totSec % 3600) / 60);
  const s = totSec % 60;
  if (h > 0) return `${h}h${String(m).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

async function ouvrirDetailSeance(actId) {
  if (!actId) return;
  seanceInspecteeId = String(actId);

  try {
    const resp = await fetch(`/api/activite/${encodeURIComponent(actId)}`);
    if (!resp.ok) {
      throw new Error(`Impossible de charger la séance (HTTP ${resp.status})`);
    }
    const act = await resp.json();

    document.getElementById("detail-titre").innerText = act.nom_seance || act.sport || "Séance";
    document.getElementById("detail-sous-titre").innerText = `${act.date || "-"} • ${act.sport || "-"}`;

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

function renderDetailMusculation(act) {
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
  if (String(act.activity_id || "").startsWith("manual_")) {
    actions.classList.remove("hidden");
    actions.innerHTML = `
      <button type="button" id="btn-edit-muscu-detail" class="px-3 py-1.5 rounded-lg text-xs font-semibold bg-purple-500/20 hover:bg-purple-500/30 text-purple-200 border border-purple-500/40 transition">
        Modifier la séance
      </button>
    `;
    document.getElementById("btn-edit-muscu-detail").onclick = () => ouvrirEditionMusculation(act);
  } else {
    actions.classList.add("hidden");
    actions.innerHTML = "";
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

function ouvrirEditionMusculation(act) {
  muscuEditId = act.activity_id;
  const dyn = act.dynamiques || {};

  document.getElementById("muscu-panel-title").innerText = "Modifier la séance de musculation";
  document.getElementById("muscu-submit-btn").innerText = "Enregistrer les modifications";
  document.getElementById("muscu-date").value = String(act.date || "").slice(0, 10);

  const selGroupe = document.getElementById("muscu-groupe");
  if (selGroupe && dyn.groupe_musculaire) {
    selGroupe.value = dyn.groupe_musculaire;
  }
  document.getElementById("muscu-duree").value = Math.round(Number(act.duree_min) || 45);
  document.getElementById("muscu-rpe").value = String(parseInt(String(dyn.rpe_effort || "7"), 10) || 7);
  document.getElementById("muscu-bpm-moy").value = act.bpm_moy || "";
  document.getElementById("muscu-bpm-max").value = act.bpm_max || "";

  const exosRaw = Array.isArray(dyn.exercices_liste) ? dyn.exercices_liste : [];
  exercicesMuscu = exosRaw.length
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
}

function renderDetailTelemetryChart(act) {
  const box = document.getElementById("detail-chart-box");
  const canvas = document.getElementById("detailChart");
  if (!canvas || !box) return;

  if (detailChartInstance) {
    detailChartInstance.destroy();
    detailChartInstance = null;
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

  detailChartInstance = new Chart(canvas.getContext("2d"), {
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

function renderDetailZonesFC(act) {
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

function renderDetailLaps(act) {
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

function fermerDetailDrawer() {
  seanceInspecteeId = null;
  document.getElementById("detail-drawer")?.classList.add("hidden");
}

function renderGraphiques(macro, activites) {
  const semaines = macro?.semaines || [];

  // 1. Volume & Charge Hebdomadaire (8 sem.)
  const macroBadge = document.getElementById("macro-volume-badge");
  const totHeures8s = semaines.reduce((acc, s) => acc + (Number(s.duree_totale_heures) || 0), 0);
  if (macroBadge) {
    macroBadge.innerText = `${totHeures8s.toFixed(1)} h sur 8 sem.`;
  }

  const macroCanvas = document.getElementById("macroVolumeChart");
  if (macroCanvas) {
    if (macroVolumeChartInstance) macroVolumeChartInstance.destroy();
    macroVolumeChartInstance = new Chart(macroCanvas.getContext("2d"), {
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
            label: "Charge Garmin",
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
    if (efChartInstance) {
      efChartInstance.destroy();
      efChartInstance = null;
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

      efChartInstance = new Chart(efCanvas.getContext("2d"), {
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
    if (chartInstance) chartInstance.destroy();
    const recent = [...(activites || [])].reverse();
    chartInstance = new Chart(hrCanvas.getContext("2d"), {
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

async function chargerDashboard() {
  try {
    const res = await fetch("/api/dashboard");
    if (!res.ok) return;
    const data = await res.json();

    profilEntrainementActif = data.profil_entrainement || null;
    profilsEntrainement = data.profils_entrainement || [];
    majCompteARebours();

    if (data.profil) {
      renderProfilAthlete(data.profil);
    }

    const physio = data.physio || {};
    const acwr = data.macro?.acwr || {};
    document.getElementById("physio-acwr").innerText = acwr.disponible ? `${acwr.acwr}` : "-";
    document.getElementById("physio-acwr-sub").innerText = acwr.statut || "Données insuffisantes";
    document.getElementById("physio-hrv").innerText = physio.hrv_nuit ? `${physio.hrv_nuit} ms` : "-";
    document.getElementById("physio-date").innerText = physio.date || "-";
    document.getElementById("physio-rhr").innerText = physio.fc_repos ? `${physio.fc_repos} bpm` : "-";
    document.getElementById("physio-tr").innerText = physio.training_readiness ? `${physio.training_readiness}/100` : "-";
    document.getElementById("physio-sleep").innerText = physio.score_sommeil ? `${physio.score_sommeil}/100` : "-";

    planningExcelActuel = data.planning_excel || { actif: false };
    const macroVal = document.getElementById("excel-macro-val");
    const macroSub = document.getElementById("excel-macro-sub");
    if (planningExcelActuel.actif && planningExcelActuel.semaine_a_planifier) {
      const c = planningExcelActuel.semaine_a_planifier;
      macroVal.innerText = `${c.semaine_code} • ${c.volume_total_min} min`;
      macroSub.innerText = c.phase || "Plan actif";
    } else {
      macroVal.innerText = "Non importé";
      macroSub.innerText = "Importer ou générer trame";
    }
    renderPageProgrammeExcel(planningExcelActuel);

    renderPlanIA(data.rapport);

    toutesActivites = data.activites || [];
    renderActivites();

    activitesIgnorees = data.ignorees || [];
    const btnIgn = document.getElementById("ignorees-btn");
    const cntIgn = document.getElementById("ignorees-count");
    if (btnIgn && cntIgn) {
      if (activitesIgnorees.length > 0) {
        cntIgn.innerText = `${activitesIgnorees.length}`;
        btnIgn.classList.remove("hidden");
      } else {
        btnIgn.classList.add("hidden");
      }
    }

    renderGraphiques(data.macro, toutesActivites);
  } catch (e) {
    console.error("Erreur chargement dashboard:", e);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  const hash = (window.location.hash || "").replace("#", "");
  if (["plan", "excel", "charts", "history"].includes(hash)) {
    changerOnglet(hash);
  }
  chargerDashboard();
});