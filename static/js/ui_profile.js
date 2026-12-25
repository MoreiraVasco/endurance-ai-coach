import { state, JOURS_SEMAINE_FR, DISCIPLINES_JOURS_FIXES, MOMENTS_JOURNEE, NIVEAUX_OBJECTIF, SPORTS_OBJECTIF } from "./state.js";
import * as api from "./api.js";
import {
  escapeHtml,
  afficherToast,
  formaterDateFr,
  changerOnglet,
  chargerDashboard,
  majCompteARebours,
  zoneTexteBouton
} from "./main.js";
import { chargerForcesFaiblesses } from "./ui_coaching.js";
import { ouvrirDetailSeance } from "./ui_detail_seance.js";

export function ouvrirModalObjectif(profilId = null) {
  const modal = document.getElementById("objectif-modal");
  if (!modal) return;
  peuplerSelecteurProfilsObjectif();

  const cibleId =
    profilId !== null
      ? Number(profilId)
      : state.profilEntrainementActif?.id || state.profilsEntrainement[0]?.id || null;

  if (cibleId !== null) {
    const sel = document.getElementById("objectif-select-profil");
    if (sel) sel.value = String(cibleId);
    selectionnerProfilObjectifForm(cibleId);
  } else {
    nouveauProfilObjectif();
  }
  modal.classList.remove("hidden");
}

export function fermerModalObjectif() {
  const modal = document.getElementById("objectif-modal");
  if (!modal || modal.classList.contains("hidden")) return;
  if (!abandonnerModifications()) return;
  modal.classList.add("hidden");
}

// Le plan, la trame et l'activation lisent le profil enregistré, pas le formulaire : une case cochée sans « Enregistrer »
// était ignorée sans prévenir.
let formulaireInitial = null;

function formulaireModifie() {
  return formulaireInitial !== null && JSON.stringify(collecterPayloadProfilObjectif()) !== formulaireInitial;
}

function abandonnerModifications() {
  return !formulaireModifie() || confirm("Ce profil a des modifications non enregistrées. Continuer sans les enregistrer ?");
}

// Enregistre le formulaire s'il a changé. Renvoie false si l'enregistrement a échoué.
export async function enregistrerProfilSiModifie() {
  if (state.profilObjectifEditionId !== null && !formulaireModifie()) return true;
  return enregistrerProfilObjectif(document.getElementById("objectif-btn-save"));
}

export function peuplerSelecteurProfilsObjectif() {
  const sel = document.getElementById("objectif-select-profil");
  if (!sel) return;
  sel.innerHTML = state.profilsEntrainement
    .map((p) => {
      const prefixe = p.est_actif ? "★ [ACTIF] " : "";
      const dateTxt = p.date_competition ? ` (${p.date_competition})` : "";
      return `<option value="${p.id}">${prefixe}${escapeHtml(p.nom_profil)}${escapeHtml(dateTxt)}</option>`;
    })
    .join("");
}

export function selectionnerProfilObjectifForm(val) {
  const id = Number(val);
  const profil = state.profilsEntrainement.find((p) => p.id === id);
  if (!profil) return;
  const modal = document.getElementById("objectif-modal");
  if (modal && !modal.classList.contains("hidden") && !abandonnerModifications()) {
    const sel = document.getElementById("objectif-select-profil");
    if (sel) sel.value = state.profilObjectifEditionId === null ? "__new__" : String(state.profilObjectifEditionId);
    return;
  }
  state.profilObjectifEditionId = profil.id;
  remplirFormulaireObjectif(profil);
}

export function nouveauProfilObjectif() {
  const modal = document.getElementById("objectif-modal");
  if (modal && !modal.classList.contains("hidden") && !abandonnerModifications()) return;
  state.profilObjectifEditionId = null;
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
    format_epreuve: "Triathlon mi-distance (1,9 / 90 / 21,1 km)",
    objectif_principal: "",
    objectif_chrono: "",
    nb_natation: 2,
    nb_velo: 2,
    nb_course: 3,
    nb_renfo: 1,
    quotas_ia_auto: false,
    quotas_ia_auto_natation: false,
    quotas_ia_auto_velo: false,
    quotas_ia_auto_course: false,
    quotas_ia_auto_renfo: false,
    volume_hebdo_cible_h: 8.5,
    montee_volume: "reguliere",
    duree_max_sortie_longue_velo: 180,
    distance_max_sortie_longue_cap: 18.0,
    sortie_longue_ia_auto: false,
    sortie_longue_ia_auto_velo: false,
    sortie_longue_ia_auto_course: false,
    jours_fixes: {},
    jours_repos: ["Vendredi"],
    regles_agencement: [
      "separer_sorties_longues_weekend",
      "pas_intense_veille_sortie_longue",
      "cap_en_kilometres",
      "z2_strict_endurance"
    ],
    materiel_disponible: "Piscine 25 m, home-trainer / vélo route",
    consignes_specifiques: "",
    objectifs_intermediaires: []
  });
  document.getElementById("obj-input-nom-profil")?.focus();
}

export function remplirFormulaireObjectif(p) {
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
    const bloquerSuppr = estNouveau || state.profilsEntrainement.length <= 1;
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
  // Montée du volume jusqu'au pic (structure de saison du macro-planning) : régulière par défaut
  const montee = p.montee_volume === "rapide" ? "rapide" : "reguliere";
  const radioMontee = document.getElementById(`obj-input-montee-${montee}`);
  if (radioMontee) radioMontee.checked = true;
  document.getElementById("obj-input-max-velo").value = p.duree_max_sortie_longue_velo ?? 240;
  document.getElementById("obj-input-max-cap").value = p.distance_max_sortie_longue_cap ?? 24.0;

  const hasPerDiscQ =
    p.quotas_ia_auto_natation !== undefined ||
    p.quotas_ia_auto_velo !== undefined ||
    p.quotas_ia_auto_course !== undefined ||
    p.quotas_ia_auto_renfo !== undefined;

  const qNat = hasPerDiscQ ? Boolean(p.quotas_ia_auto_natation) : Boolean(p.quotas_ia_auto);
  const qVelo = hasPerDiscQ ? Boolean(p.quotas_ia_auto_velo) : Boolean(p.quotas_ia_auto);
  const qCap = hasPerDiscQ ? Boolean(p.quotas_ia_auto_course) : Boolean(p.quotas_ia_auto);
  const qRenfo = hasPerDiscQ ? Boolean(p.quotas_ia_auto_renfo) : Boolean(p.quotas_ia_auto);

  const cbQNat = document.getElementById("obj-input-quotas-ia-nat");
  if (cbQNat) cbQNat.checked = qNat;
  const cbQVelo = document.getElementById("obj-input-quotas-ia-velo");
  if (cbQVelo) cbQVelo.checked = qVelo;
  const cbQCap = document.getElementById("obj-input-quotas-ia-cap");
  if (cbQCap) cbQCap.checked = qCap;
  const cbQRenfo = document.getElementById("obj-input-quotas-ia-renfo");
  if (cbQRenfo) cbQRenfo.checked = qRenfo;

  const hasPerDiscSl =
    p.sortie_longue_ia_auto_velo !== undefined ||
    p.sortie_longue_ia_auto_course !== undefined;
  const slVelo = hasPerDiscSl ? Boolean(p.sortie_longue_ia_auto_velo) : Boolean(p.sortie_longue_ia_auto);
  const slCap = hasPerDiscSl ? Boolean(p.sortie_longue_ia_auto_course) : Boolean(p.sortie_longue_ia_auto);

  const cbSlVelo = document.getElementById("obj-input-sl-ia-velo");
  if (cbSlVelo) cbSlVelo.checked = slVelo;
  const cbSlCap = document.getElementById("obj-input-sl-ia-cap");
  if (cbSlCap) cbSlCap.checked = slCap;

  const jf = p.jours_fixes || {};
  state.joursFixesTemp = {
    natation: Array.isArray(jf.natation) ? [...jf.natation] : [],
    velo: Array.isArray(jf.velo) ? [...jf.velo] : [],
    course: Array.isArray(jf.course) ? [...jf.course] : [],
    renfo: Array.isArray(jf.renfo) ? [...jf.renfo] : []
  };
  state.momentsFixesTemp = Object.fromEntries(
    Object.entries(p.moments_fixes || {}).map(([discipline, moments]) => [discipline, { ...moments }])
  );
  state.joursReposTemp = Array.isArray(p.jours_repos) ? [...p.jours_repos] : [];

  const reglesSet = new Set(Array.isArray(p.regles_agencement) ? p.regles_agencement : []);
  document.querySelectorAll(".obj-regle-cb").forEach((cb) => {
    cb.checked = reglesSet.has(cb.value);
  });

  document.getElementById("obj-input-materiel").value = p.materiel_disponible || "";
  document.getElementById("obj-input-consignes").value = p.consignes_specifiques || "";
  state.objectifsIntermediairesTemp = (p.objectifs_intermediaires || []).map((o) => ({ ...o }));

  renderSelecteursJoursObjectif();
  renderObjectifsIntermediaires();
  toggleModeIaProfilObjectif();
  majApercuEcheanceObjectif();
  formulaireInitial = JSON.stringify(collecterPayloadProfilObjectif());
}

export function toggleModeIaProfilObjectif() {
  const qNat = Boolean(document.getElementById("obj-input-quotas-ia-nat")?.checked);
  const qVelo = Boolean(document.getElementById("obj-input-quotas-ia-velo")?.checked);
  const qCap = Boolean(document.getElementById("obj-input-quotas-ia-cap")?.checked);
  const qRenfo = Boolean(document.getElementById("obj-input-quotas-ia-renfo")?.checked);

  const slVelo = Boolean(document.getElementById("obj-input-sl-ia-velo")?.checked);
  const slCap = Boolean(document.getElementById("obj-input-sl-ia-cap")?.checked);

  const elNat = document.getElementById("obj-input-nb-nat");
  if (elNat) elNat.disabled = qNat;
  const elVelo = document.getElementById("obj-input-nb-velo");
  if (elVelo) elVelo.disabled = qVelo;
  const elCap = document.getElementById("obj-input-nb-cap");
  if (elCap) elCap.disabled = qCap;
  const elRenfo = document.getElementById("obj-input-nb-renfo");
  if (elRenfo) elRenfo.disabled = qRenfo;

  const elMaxVelo = document.getElementById("obj-input-max-velo");
  if (elMaxVelo) elMaxVelo.disabled = slVelo;
  const elMaxCap = document.getElementById("obj-input-max-cap");
  if (elMaxCap) elMaxCap.disabled = slCap;

  const anyQuotasAuto = qNat || qVelo || qCap || qRenfo;
  const cardQuotas = document.getElementById("obj-card-quotas-ia");
  if (cardQuotas) {
    cardQuotas.classList.toggle("border-emerald-500/50", anyQuotasAuto);
    cardQuotas.classList.toggle("bg-emerald-950/15", anyQuotasAuto);
    cardQuotas.classList.toggle("border-slate-800", !anyQuotasAuto);
  }

  const anySlAuto = slVelo || slCap;
  const cardSl = document.getElementById("obj-card-sl-ia");
  if (cardSl) {
    cardSl.classList.toggle("border-cyan-500/50", anySlAuto);
    cardSl.classList.toggle("bg-cyan-950/15", anySlAuto);
    cardSl.classList.toggle("border-slate-800", !anySlAuto);
  }

  majCompteurSeancesObjectif();
}

export function toggleFormatPersonnalise() {
  const sel = document.getElementById("obj-input-format");
  const custom = document.getElementById("obj-input-format-custom");
  if (!sel || !custom) return;
  if (sel.value === "Personnalisé") {
    custom.classList.remove("hidden");
    custom.focus();
  } else {
    custom.classList.add("hidden");
  }
  majAlerteNatation();
}

// Épreuve de course à pied ou de vélo avec des séances de natation imposées : souvent un oubli, on le dit.
export function majAlerteNatation() {
  const alerte = document.getElementById("obj-alerte-natation");
  if (!alerte) return;
  const choix = document.getElementById("obj-input-format")?.value || "";
  const format = (choix === "Personnalisé" ? document.getElementById("obj-input-format-custom")?.value || "" : choix).toLowerCase();
  const sansNatation =
    /marathon|semi|trail|course|cyclo|v[ée]lo|gravel|vtt|\d\s*k(m|\b)/.test(format) && !/triathlon|natation|eau libre|nage|ironman/.test(format);
  const nb = parseInt(document.getElementById("obj-input-nb-nat")?.value || "0", 10) || 0;
  const auto = Boolean(document.getElementById("obj-input-quotas-ia-nat")?.checked);
  alerte.classList.toggle("hidden", !(sansNatation && nb > 0 && !auto));
  alerte.innerText = `Ton épreuve ne contient pas de natation, mais ce profil impose ${nb} séance(s) par semaine. Mets 0 ou coche « Natation » pour les enlever.`;
}

export function majCompteurSeancesObjectif() {
  majAlerteNatation();
  const qNat = Boolean(document.getElementById("obj-input-quotas-ia-nat")?.checked);
  const qVelo = Boolean(document.getElementById("obj-input-quotas-ia-velo")?.checked);
  const qCap = Boolean(document.getElementById("obj-input-quotas-ia-cap")?.checked);
  const qRenfo = Boolean(document.getElementById("obj-input-quotas-ia-renfo")?.checked);

  const slVelo = Boolean(document.getElementById("obj-input-sl-ia-velo")?.checked);
  const slCap = Boolean(document.getElementById("obj-input-sl-ia-cap")?.checked);

  const nNat = parseInt(document.getElementById("obj-input-nb-nat")?.value || "0", 10) || 0;
  const nVelo = parseInt(document.getElementById("obj-input-nb-velo")?.value || "0", 10) || 0;
  const nCap = parseInt(document.getElementById("obj-input-nb-cap")?.value || "0", 10) || 0;
  const nRenfo = parseInt(document.getElementById("obj-input-nb-renfo")?.value || "0", 10) || 0;

  const setIndic = (id, isAuto) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.innerText = isAuto ? "✦ IA Auto" : "Fixe";
    el.classList.toggle("text-emerald-400", isAuto);
    el.classList.toggle("font-semibold", isAuto);
    el.classList.toggle("text-slate-400", !isAuto);
  };
  setIndic("obj-live-nb-nat", qNat);
  setIndic("obj-live-nb-velo", qVelo);
  setIndic("obj-live-nb-cap", qCap);
  setIndic("obj-live-nb-renfo", qRenfo);

  const totFixes =
    (qNat ? 0 : nNat) +
    (qVelo ? 0 : nVelo) +
    (qCap ? 0 : nCap) +
    (qRenfo ? 0 : nRenfo);

  const iaDiscs = [];
  if (qNat) iaDiscs.push("Nat");
  if (qVelo) iaDiscs.push("Vélo");
  if (qCap) iaDiscs.push("CAP");
  if (qRenfo) iaDiscs.push("Renfo");

  const badge = document.getElementById("obj-live-total-seances");
  if (badge) {
    if (iaDiscs.length === 4) {
      badge.innerText = "✦ Toutes les séances optimisées par l'IA";
    } else if (iaDiscs.length === 0) {
      badge.innerText = `${totFixes} séance(s) / semaine`;
    } else {
      badge.innerText = `${totFixes} fixe(s) + IA (${iaDiscs.join(", ")})`;
    }
  }

  const maxVeloMin = parseInt(document.getElementById("obj-input-max-velo")?.value || "0", 10) || 0;
  const lblVeloH = document.getElementById("obj-live-max-velo-h");
  if (lblVeloH) {
    lblVeloH.innerText = slVelo
      ? "✦ Optimisé IA"
      : `soit ${(maxVeloMin / 60).toFixed(1)} h`;
    lblVeloH.classList.toggle("text-cyan-400", slVelo);
    lblVeloH.classList.toggle("font-semibold", slVelo);
    lblVeloH.classList.toggle("text-slate-400", !slVelo);
  }

  const lblCapInfo = document.getElementById("obj-live-max-cap-info");
  if (lblCapInfo) {
    lblCapInfo.innerText = slCap ? "✦ Optimisé IA" : "Plafond fixe";
    lblCapInfo.classList.toggle("text-cyan-400", slCap);
    lblCapInfo.classList.toggle("font-semibold", slCap);
    lblCapInfo.classList.toggle("text-slate-400", !slCap);
  }
}

export function majApercuEcheanceObjectif() {
  majEcheancesObjectifsIntermediaires();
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

// ---------------------------------------------------------------- objectifs intermédiaires du profil
function texteEcheanceObjectifIntermediaire(dateStr) {
  if (!dateStr) return "";
  const datePrincipale = (document.getElementById("obj-input-date-competition")?.value || "").trim();
  if (dateStr === datePrincipale) return "⚠ jour de la compétition principale";
  const aujourdHui = new Date();
  aujourdHui.setHours(12, 0, 0, 0);
  const jours = Math.round((new Date(`${dateStr}T12:00:00`) - aujourdHui) / 86400000);
  if (jours > 0) return `J-${jours}`;
  return jours === 0 ? "aujourd'hui" : "passée";
}

export function majEcheancesObjectifsIntermediaires() {
  state.objectifsIntermediairesTemp.forEach((o, i) => {
    const el = document.getElementById(`obj-inter-echeance-${i}`);
    if (el) el.innerText = texteEcheanceObjectifIntermediaire(o.date);
  });
}

export function renderObjectifsIntermediaires() {
  const conteneur = document.getElementById("obj-objectifs-intermediaires-container");
  if (!conteneur) return;
  const liste = state.objectifsIntermediairesTemp;
  if (!liste.length) {
    conteneur.innerHTML = `<p class="text-slate-500 italic">Aucune course intermédiaire. Exemple : un 10 km pendant ta prépa triathlon.</p>`;
    return;
  }
  const champ = "w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-100";
  const etiquette = "text-[10px] text-slate-500 block mb-0.5 whitespace-nowrap";
  conteneur.innerHTML = liste
    .map((o, i) => {
      const optionsSport = Object.entries(SPORTS_OBJECTIF)
        .map(([cle, lib]) => `<option value="${cle}" ${o.sport === cle ? "selected" : ""}>${lib}</option>`)
        .join("");
      const optionsNiveau = Object.entries(NIVEAUX_OBJECTIF)
        .map(([n, lib]) => `<option value="${n}" ${Number(o.niveau) === Number(n) ? "selected" : ""}>${n} — ${lib}</option>`)
        .join("");
      return `
        <div class="obj-inter-ligne grid grid-cols-2 md:grid-cols-12 gap-2 items-end bg-slate-900/60 border border-slate-800 rounded-lg p-2.5">
          <div class="col-span-2 md:col-span-6">
            <label class="${etiquette}">Course</label>
            <input type="text" maxlength="120" value="${escapeHtml(o.nom)}" placeholder="ex. 10 km de Paris"
              oninput="majObjectifIntermediaire(${i}, 'nom', this.value)" class="${champ}" />
          </div>
          <div class="md:col-span-3">
            <label class="${etiquette}">Date <span id="obj-inter-echeance-${i}" class="text-rose-300 font-semibold"></span></label>
            <input type="date" value="${escapeHtml(o.date)}" onchange="majObjectifIntermediaire(${i}, 'date', this.value)" class="${champ}" />
          </div>
          <div class="md:col-span-3">
            <label class="${etiquette}">Sport</label>
            <select onchange="majObjectifIntermediaire(${i}, 'sport', this.value)" class="${champ}">${optionsSport}</select>
          </div>
          <div class="md:col-span-3">
            <label class="${etiquette}">Distance</label>
            <input type="text" maxlength="60" value="${escapeHtml(o.distance)}" placeholder="10 km"
              oninput="majObjectifIntermediaire(${i}, 'distance', this.value)" class="${champ}" />
          </div>
          <div class="md:col-span-3">
            <label class="${etiquette}">Chrono visé</label>
            <input type="text" maxlength="160" value="${escapeHtml(o.objectif)}" placeholder="40 min"
              oninput="majObjectifIntermediaire(${i}, 'objectif', this.value)" class="${champ}" />
          </div>
          <div class="col-span-2 md:col-span-6 flex items-end gap-1.5">
            <div class="flex-1 min-w-0">
              <label class="${etiquette}">Envie de performer</label>
              <select onchange="majObjectifIntermediaire(${i}, 'niveau', this.value)" class="${champ}">${optionsNiveau}</select>
            </div>
            <button type="button" title="Retirer cette course" onclick="supprimerObjectifIntermediaire(${i})"
              class="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-rose-500/25 text-slate-300 hover:text-rose-200 border border-slate-700 transition">✕</button>
          </div>
        </div>`;
    })
    .join("");
  majEcheancesObjectifsIntermediaires();
}

export function ajouterObjectifIntermediaire() {
  if (state.objectifsIntermediairesTemp.length >= 20) {
    afficherToast("20 courses intermédiaires au maximum par profil.", "error");
    return;
  }
  state.objectifsIntermediairesTemp.push({ nom: "", date: "", sport: "course", distance: "", niveau: 2, objectif: "" });
  renderObjectifsIntermediaires();
  document.querySelector("#obj-objectifs-intermediaires-container .obj-inter-ligne:last-child input")?.focus();
}

export function supprimerObjectifIntermediaire(index) {
  state.objectifsIntermediairesTemp.splice(index, 1);
  renderObjectifsIntermediaires();
}

export function majObjectifIntermediaire(index, champ, valeur) {
  const objectif = state.objectifsIntermediairesTemp[index];
  if (!objectif) return;
  objectif[champ] = champ === "niveau" ? Number(valeur) : valeur;
  if (champ === "date") majEcheancesObjectifsIntermediaires();
}

export function renderSelecteursJoursObjectif() {
  const jfContainer = document.getElementById("obj-jours-fixes-container");
  const jrContainer = document.getElementById("obj-jours-repos-container");

  if (jfContainer) {
    jfContainer.innerHTML = DISCIPLINES_JOURS_FIXES.map((d) => {
      const actifs = new Set(state.joursFixesTemp[d.key] || []);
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

      // Un jour activé propose son moment de la journée ; recliquer sur le moment choisi l'enlève
      const moments = JOURS_SEMAINE_FR.filter((jour) => actifs.has(jour)).map((jour) => {
        const choisi = state.momentsFixesTemp[d.key]?.[jour];
        const boutons = Object.entries(MOMENTS_JOURNEE).map(([cle, libelle]) => {
          const cls = choisi === cle
            ? "bg-amber-400 text-slate-950 font-bold"
            : "bg-slate-900 text-slate-400 hover:text-slate-200";
          return `
            <button type="button" onclick="choisirMomentJourFixe('${d.key}', '${jour}', '${cle}')"
              aria-pressed="${choisi === cle}" aria-label="${d.label}, ${jour}, ${libelle}"
              class="px-1.5 py-0.5 text-[11px] transition ${cls}">
              ${libelle}
            </button>`;
        }).join("");
        return `
          <div class="flex items-center gap-1.5">
            <span class="text-[11px] text-slate-400 w-6">${jour.slice(0, 3)}</span>
            <div class="flex rounded border border-slate-700 divide-x divide-slate-700 overflow-hidden">${boutons}</div>
          </div>`;
      }).join("");

      return `
        <div class="space-y-1.5">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-medium text-slate-300 w-24">${d.label}</span>
            <div class="flex flex-wrap gap-1">${pills}</div>
          </div>
          ${moments ? `<div class="flex flex-wrap justify-end gap-x-3 gap-y-1">${moments}</div>` : ""}
        </div>`;
    }).join("");
  }

  if (jrContainer) {
    const reposSet = new Set(state.joursReposTemp);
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

export function toggleJourFixeObjectif(discipline, jour) {
  const liste = state.joursFixesTemp[discipline] || [];
  const idx = liste.indexOf(jour);
  if (idx >= 0) {
    liste.splice(idx, 1);
    delete state.momentsFixesTemp[discipline]?.[jour];
  } else {
    liste.push(jour);
  }
  state.joursFixesTemp[discipline] = JOURS_SEMAINE_FR.filter((j) => liste.includes(j));
  renderSelecteursJoursObjectif();
}

export function choisirMomentJourFixe(discipline, jour, moment) {
  const moments = (state.momentsFixesTemp[discipline] ||= {});
  if (moments[jour] === moment) {
    delete moments[jour];
  } else {
    moments[jour] = moment;
  }
  renderSelecteursJoursObjectif();
}

export function toggleJourReposObjectif(jour) {
  const idx = state.joursReposTemp.indexOf(jour);
  if (idx >= 0) {
    state.joursReposTemp.splice(idx, 1);
  } else {
    state.joursReposTemp.push(jour);
  }
  state.joursReposTemp = JOURS_SEMAINE_FR.filter((j) => state.joursReposTemp.includes(j));
  renderSelecteursJoursObjectif();
}

export function collecterPayloadProfilObjectif() {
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
    quotas_ia_auto_natation: Boolean(document.getElementById("obj-input-quotas-ia-nat")?.checked),
    quotas_ia_auto_velo: Boolean(document.getElementById("obj-input-quotas-ia-velo")?.checked),
    quotas_ia_auto_course: Boolean(document.getElementById("obj-input-quotas-ia-cap")?.checked),
    quotas_ia_auto_renfo: Boolean(document.getElementById("obj-input-quotas-ia-renfo")?.checked),
    quotas_ia_auto:
      Boolean(document.getElementById("obj-input-quotas-ia-nat")?.checked) &&
      Boolean(document.getElementById("obj-input-quotas-ia-velo")?.checked) &&
      Boolean(document.getElementById("obj-input-quotas-ia-cap")?.checked) &&
      Boolean(document.getElementById("obj-input-quotas-ia-renfo")?.checked),
    volume_hebdo_cible_h: parseFloat(document.getElementById("obj-input-vol-h").value || "10.5"),
    montee_volume: document.getElementById("obj-input-montee-rapide")?.checked ? "rapide" : "reguliere",
    duree_max_sortie_longue_velo: parseInt(
      document.getElementById("obj-input-max-velo").value || "240",
      10
    ),
    distance_max_sortie_longue_cap: parseFloat(
      document.getElementById("obj-input-max-cap").value || "24.0"
    ),
    sortie_longue_ia_auto_velo: Boolean(document.getElementById("obj-input-sl-ia-velo")?.checked),
    sortie_longue_ia_auto_course: Boolean(document.getElementById("obj-input-sl-ia-cap")?.checked),
    sortie_longue_ia_auto:
      Boolean(document.getElementById("obj-input-sl-ia-velo")?.checked) &&
      Boolean(document.getElementById("obj-input-sl-ia-cap")?.checked),
    jours_fixes: state.joursFixesTemp,
    moments_fixes: state.momentsFixesTemp,
    jours_repos: state.joursReposTemp,
    regles_agencement: regles,
    materiel_disponible: document.getElementById("obj-input-materiel").value.trim(),
    consignes_specifiques: document.getElementById("obj-input-consignes").value.trim(),
    objectifs_intermediaires: state.objectifsIntermediairesTemp
      .filter((o) => (o.nom || "").trim() || o.date)
      .map((o) => ({
        nom: (o.nom || "").trim(),
        date: o.date || "",
        sport: o.sport || "course",
        distance: (o.distance || "").trim(),
        niveau: Number(o.niveau) || 2,
        objectif: (o.objectif || "").trim()
      })),
    // Un nouveau profil est activé ; modifier un profil existant ne change pas le profil actif
    // (bouton « Activer » dédié), sinon éditer un autre profil basculait le coach sans prévenir.
    activer: state.profilObjectifEditionId === null
  };
}

export async function enregistrerProfilObjectif(btn) {
  const payload = collecterPayloadProfilObjectif();
  if (!payload.nom_profil) {
    afficherToast("Indique un nom pour ce profil d'entraînement.", "error");
    return false;
  }
  const sansDate = payload.objectifs_intermediaires.find((o) => !o.date);
  if (sansDate) {
    afficherToast(`Indique la date de la course intermédiaire « ${sansDate.nom} ».`, "error");
    return false;
  }

  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Enregistrement...";

  try {
    const estCreation = state.profilObjectifEditionId === null;
    const data = await api.apiSaveProfilObjectif(state.profilObjectifEditionId, payload);

    state.profilsEntrainement = data.profils || [];
    state.profilEntrainementActif = data.profil_actif || data.profil;
    state.profilObjectifEditionId = data.profil?.id || state.profilEntrainementActif?.id || null;

    majCompteARebours();
    peuplerSelecteurProfilsObjectif();
    if (state.profilObjectifEditionId !== null) {
      document.getElementById("objectif-select-profil").value = String(state.profilObjectifEditionId);
      remplirFormulaireObjectif(data.profil || state.profilEntrainementActif);
    }

    afficherToast(
      estCreation
        ? `Profil « ${payload.nom_profil} » créé et activé !`
        : `Profil « ${payload.nom_profil} » mis à jour !`,
      "success"
    );
    await chargerDashboard();
    return true;
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    return false;
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

export async function activerProfilObjectifSelectionne(btn) {
  if (!state.profilObjectifEditionId) return;
  if (!(await enregistrerProfilSiModifie())) return;
  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Activation...";

  try {
    const data = await api.apiActiverProfilObjectif(state.profilObjectifEditionId);

    state.profilsEntrainement = data.profils || [];
    state.profilEntrainementActif = data.profil_actif;
    majCompteARebours();
    peuplerSelecteurProfilsObjectif();
    document.getElementById("objectif-select-profil").value = String(state.profilEntrainementActif.id);
    remplirFormulaireObjectif(state.profilEntrainementActif);

    afficherToast(`Profil « ${state.profilEntrainementActif.nom_profil} » activé !`, "success");
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

export async function supprimerProfilObjectifSelectionne(btn) {
  if (!state.profilObjectifEditionId) return;
  const cible = state.profilsEntrainement.find((p) => p.id === state.profilObjectifEditionId);
  if (!confirm(`Supprimer le profil « ${cible?.nom_profil || ""} » ?`)) return;

  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Suppression...";

  try {
    const data = await api.apiSupprimerProfilObjectif(state.profilObjectifEditionId);

    state.profilsEntrainement = data.profils || [];
    state.profilEntrainementActif = data.profil_actif;
    state.profilObjectifEditionId = state.profilEntrainementActif?.id || null;

    majCompteARebours();
    peuplerSelecteurProfilsObjectif();
    if (state.profilEntrainementActif) {
      document.getElementById("objectif-select-profil").value = String(state.profilEntrainementActif.id);
      remplirFormulaireObjectif(state.profilEntrainementActif);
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

export async function genererTrameDepuisProfil(btn) {
  // Depuis la page du plan, la fenêtre du profil n'a peut-être jamais été ouverte : son formulaire vide serait refusé
  if (btn.closest("#objectif-modal") && !(await enregistrerProfilSiModifie())) return;
  const zoneTexte = zoneTexteBouton(btn);
  const txtOrig = zoneTexte.innerText;
  btn.disabled = true;
  zoneTexte.innerText = "Génération trame...";

  try {
    const data = await api.apiGenererTrameProfil();

    fermerModalObjectif();
    afficherToast(data.message || "Trame Excel générée depuis le profil actif !", "success");
    await chargerDashboard();
    changerOnglet("excel");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    zoneTexte.innerText = txtOrig;
  }
}

export function ouvrirModalProfil() {
  document.getElementById("profil-modal").classList.remove("hidden");
  chargerForcesFaiblesses();
  chargerSeuilsAuto();
}

const SEUILS_AUTO = [
  { sport: "course", libelle: "Seuil CAP", case: "profil-input-cap-auto", cle: "seuil_cap_auto" },
  { sport: "velo", libelle: "FTP", case: "profil-input-ftp-auto", cle: "ftp_auto" },
  { sport: "natation", libelle: "CSS", case: "profil-input-css-auto", cle: "css_auto" }
];

let derniersSeuilsAuto = {};

// Valeur au format du champ : « 4:31 », « 238 », « 1:45 »
function valeurChamp(s, e) {
  return s.sport === "velo" ? String(e.valeur) : String(e.texte).split("/")[0];
}

// Champ grisé quand son calcul est automatique, comme le plafond Z2. Cocher montre tout de suite la valeur calculée,
// décocher remet la valeur enregistrée.
export function majChampsSeuilsAuto() {
  const enregistre = state.profilActuel || {};
  const valeursEnregistrees = { course: enregistre.allure_seuil_cap, velo: enregistre.ftp_velo_w, natation: enregistre.css_natation };
  // Plafond Z2 : même comportement, valeur calculée par Karvonen
  const caseZ2 = document.getElementById("profil-input-z2-auto");
  const champZ2 = document.getElementById("profil-input-z2");
  if (caseZ2 && champZ2) {
    champZ2.disabled = caseZ2.checked;
    const calcule = enregistre.estimation_z2_auto?.plafond_z2_bpm;
    if (caseZ2.checked && calcule) champZ2.value = calcule;
    else if (!caseZ2.checked && champZ2.dataset.auto === "1" && enregistre.plafond_z2_bpm) champZ2.value = enregistre.plafond_z2_bpm;
    champZ2.dataset.auto = caseZ2.checked ? "1" : "";
  }
  for (const s of SEUILS_AUTO) {
    const caseAuto = document.getElementById(s.case);
    const champ = caseAuto && document.getElementById(caseAuto.dataset.champ);
    if (!champ) continue;
    champ.disabled = caseAuto.checked;
    const e = derniersSeuilsAuto[s.sport];
    if (caseAuto.checked && e && e.valeur !== null && e.valeur !== undefined) {
      champ.value = valeurChamp(s, e);
    } else if (!caseAuto.checked && valeursEnregistrees[s.sport] !== undefined && champ.dataset.auto === "1") {
      champ.value = valeursEnregistrees[s.sport];
    }
    champ.dataset.auto = caseAuto.checked ? "1" : "";
  }
}

// Ce que donnent les séances pour chaque seuil, coché ou non, avec la preuve ou la raison
export async function chargerSeuilsAuto() {
  const liste = document.getElementById("profil-seuils-auto-info");
  if (!liste) return;
  try {
    const estimations = await api.apiSeuilsAuto();
    derniersSeuilsAuto = estimations;
    majChampsSeuilsAuto();
    liste.innerHTML = SEUILS_AUTO.map((s) => {
      const e = estimations[s.sport] || {};
      const texte = e.valeur !== null && e.valeur !== undefined
        ? `<span class="text-slate-200">${escapeHtml(e.texte)}</span> (${escapeHtml(e.preuve)})`
        : `pas de calcul, ta valeur est gardée : ${escapeHtml(e.motif || "")}`;
      return `<li>${s.libelle} : ${texte}</li>`;
    }).join("");
  } catch (e) {
    liste.innerHTML = `<li class="text-rose-300">${escapeHtml(e.message)}</li>`;
  }
}

export function fermerModalProfil() {
  document.getElementById("profil-modal").classList.add("hidden");
}

export function renderProfilAthlete(profil) {
  if (!profil) return;
  state.profilActuel = profil;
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
  for (const s of SEUILS_AUTO) {
    const caseAuto = document.getElementById(s.case);
    if (caseAuto) caseAuto.checked = Boolean(profil[s.cle]);
  }
  majChampsSeuilsAuto();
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
      <p class="text-slate-400">Z3 Tempo : <span class="text-slate-200">${zVelo.Z3_tempo_longue_distance || "-"}</span></p>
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
      <p class="text-slate-400">Z3 Allure Cible : <span class="text-slate-200">${zNat.Z3_allure_longue_distance || "-"}</span></p>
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

// Enregistre les seuils et les cases « Auto ». `fermer` = false : bouton « Recalculer maintenant », la fenêtre reste
// ouverte avec les valeurs calculées.
export async function enregistrerProfilAthlete(btn, fermer = true) {
  const poids = parseFloat(document.getElementById("profil-input-poids").value);
  const ftp = parseInt(document.getElementById("profil-input-ftp").value, 10);
  const cap = document.getElementById("profil-input-cap").value.trim();
  const css = document.getElementById("profil-input-css").value.trim();
  const z2 = parseInt(document.getElementById("profil-input-z2").value, 10);

  const texteOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = fermer ? "Enregistrement..." : "Calcul...";

  try {
    const data = await api.apiSaveProfilAthlete({
      poids_kg: poids,
      ftp_velo_w: ftp,
      allure_seuil_cap: cap,
      css_natation: css,
      plafond_z2_bpm: z2,
      z2_auto: Boolean(document.getElementById("profil-input-z2-auto")?.checked),
      ...Object.fromEntries(SEUILS_AUTO.map((s) => [s.cle, Boolean(document.getElementById(s.case)?.checked)]))
    });

    if (fermer) fermerModalProfil();
    const p = data.profil;
    const auto = [
      p.z2_auto && `Z2 ≤ ${p.plafond_z2_bpm} BPM`,
      p.seuil_cap_auto && `seuil CAP ${p.allure_seuil_cap}/km`,
      p.ftp_auto && `FTP ${p.ftp_velo_w} W`,
      p.css_auto && `CSS ${p.css_natation}/100 m`
    ].filter(Boolean);
    afficherToast(
      fermer
        ? "Profil physiologique et zones d'entraînement mis à jour !" + (auto.length ? ` Calcul automatique : ${auto.join(", ")}.` : "")
        : auto.length
          ? `Recalculé et enregistré : ${auto.join(", ")}.`
          : "Aucune case « Auto » cochée : rien à recalculer.",
      "success"
    );
    await chargerDashboard();
    if (!fermer) {
      renderProfilAthlete(p);
      chargerSeuilsAuto();
    }
    if (state.seanceInspecteeId) {
      await ouvrirDetailSeance(state.seanceInspecteeId);
    }
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = texteOrig;
  }
}

// « Recalculer maintenant » : enregistre les cases cochées et recalcule tout ce qui est en « Auto »
export async function recalculerZ2AutoSite(btn) {
  return enregistrerProfilAthlete(btn, false);
}
