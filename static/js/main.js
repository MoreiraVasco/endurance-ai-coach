import { ETATS_FORME, NIVEAUX_OBJECTIF, state } from "./state.js";
import * as api from "./api.js";
import { genererMacroPlanningExcelIA } from "./macroPlanExport.js";
import { demarrerSuivi } from "./ui_progression.js";

import {
  ouvrirModalObjectif,
  fermerModalObjectif,
  peuplerSelecteurProfilsObjectif,
  selectionnerProfilObjectifForm,
  nouveauProfilObjectif,
  remplirFormulaireObjectif,
  toggleModeIaProfilObjectif,
  toggleFormatPersonnalise,
  majAlerteNatation,
  majCompteurSeancesObjectif,
  majApercuEcheanceObjectif,
  renderSelecteursJoursObjectif,
  toggleJourFixeObjectif,
  choisirMomentJourFixe,
  toggleJourReposObjectif,
  collecterPayloadProfilObjectif,
  enregistrerProfilObjectif,
  activerProfilObjectifSelectionne,
  ajouterObjectifIntermediaire,
  majObjectifIntermediaire,
  renderObjectifsIntermediaires,
  supprimerObjectifIntermediaire,
  supprimerProfilObjectifSelectionne,
  genererTrameDepuisProfil,
  ouvrirModalProfil,
  fermerModalProfil,
  majChampsSeuilsAuto,
  renderProfilAthlete,
  enregistrerProfilAthlete,
  recalculerZ2AutoSite
} from "./ui_profile.js";
import { chargerThemesBlocs, enregistrerForcesFaiblesses, proposerSeuilEstime } from "./ui_coaching.js";
import {
  styleBadgeDiscipline,
  changerSousOngletExcel,
  allerSemaineCibleExcel,
  ouvrirSemaineDansCalendrier,
  voirSeanceDansCalendrier,
  filtrerSeancesExcel,
  reinitialiserFiltresExcel,
  afficherPlusDeSeances,
  styleBadgeStatutExcel,
  correspondDisciplineExcel,
  renderPageProgrammeExcel,
  changerStatutSeanceExcel,
  basculerSeanceFaite,
  ouvrirModalNoteExcel,
  fermerModalNoteExcel,
  enregistrerNoteSeanceExcel,
  renderReperesEtNutritionExcel,
  renderReglesEtFeuillesBrutesExcel,
  selectionnerFeuilleBruteExcel,
  renderFeuilleBruteActive,
  importerPlanningExcel
} from "./ui_planning.js";
import {
  basculerConsignesSemaine,
  centrerFriseExcel,
  naviguerSemaineExcel,
  ouvrirSeanceExcel,
  ouvrirSemaineExcel,
  revenirSemaineEnCours
} from "./ui_calendrier.js";
import { jourAfficheDepasse, memoriserJoursPasses, renderAujourdhui } from "./ui_aujourdhui.js";
import { memoriserDepliage } from "./ui_seance.js";
import { dateCourte, dateLongue } from "./formats.js";
import {
  ouvrirModalMuscu,
  fermerModalMuscu,
  genererOptionsExercices,
  renderExercicesMuscu,
  ajouterExerciceMuscu,
  supprimerExerciceMuscu,
  ajouterSerieMuscu,
  supprimerSerieMuscu,
  ajusterSerieMuscu,
  definirSerieMuscu,
  choisirExerciceMuscu,
  dupliquerSeanceMuscu,
  enregistrerMusculation,
  ouvrirEditionMusculation
} from "./ui_musculation.js";
import {
  renderPlanIA,
  filtrerHistorique,
  renderActivites,
  supprimerSeance,
  ouvrirModalCorbeille,
  fermerModalCorbeille,
  restaurerSeance,
  renderGraphiques
} from "./ui_dashboard.js";
import {
  formaterDureeMin,
  ouvrirDetailSeance,
  renderDetailMusculation,
  renderDetailTelemetryChart,
  renderDetailZonesFC,
  renderDetailLaps,
  fermerDetailDrawer
} from "./ui_detail_seance.js";
import {
  NOMS_MARQUES,
  afficherFormulaireGarmin,
  annulerConnexionCoros,
  annulerConnexionGarmin,
  appliquerMarqueMontre,
  chargerEtatMontre,
  choisirMarqueMontre,
  connecterCoros,
  connecterGarmin,
  deconnecterCoros,
  deconnecterGarmin,
  fermerModalMontre,
  formaterScoreRecuperation,
  lancerDiagnosticCoros,
  masquerFormulaireGarmin,
  ouvrirModalMontre,
  validerCodeGarmin
} from "./ui_montre.js";
import {
  ajouterIA,
  annulerModeleIA,
  basculerAffichageCle,
  changerModeleIA,
  chargerConnexions,
  choisirFournisseurIA,
  choisirSecoursIA,
  enregistrerModeleIA,
  essayerIA,
  exigerIA,
  fermerModalConnexions,
  filtrerModelesIA,
  gererMontreDepuisConnexions,
  importerCleEnv,
  initialiserConnexions,
  oublierModelesIA,
  ouvrirFenetreSelonErreur,
  ouvrirModalConnexions,
  renommerIA,
  supprimerIA,
  utiliserIA
} from "./ui_connexions.js";
import { initialiserMenusEntete } from "./ui_entete.js";
import {
  fermerGuideDemarrage,
  initialiserAccueil,
  ouvrirEtapeGuide,
  ouvrirGuideDemarrage,
  terminerGuideDemarrage
} from "./ui_accueil.js";
import { installerMiseAJour, masquerMiseAJour, verifierMiseAJour } from "./ui_mise_a_jour.js";

export { api };

export function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

export function afficherToast(message, type = "info", persistant = false) {
  const el = document.getElementById("toast-container");
  if (!el) return;
  if (state.toastTimer) clearTimeout(state.toastTimer);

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
    state.toastTimer = setTimeout(() => el.classList.add("hidden"), 6000);
  }
}

export function formaterDateFr(dateIso) {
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

// Puces de la saison (en-tête) : course principale (drapeau) et prochaine course intermédiaire (fanion)
const ICONE_COURSE_PRINCIPALE =
  '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><path d="M4 22v-7"/></svg>';
const ICONE_COURSE_INTERMEDIAIRE =
  '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 22V2l10 5-10 5"/></svg>';

const compteDeJours = (jours) => (jours > 0 ? `J-${jours}` : jours < 0 ? `J+${-jours}` : "Jour J");

function htmlPuceSaison(icone, nom, precision = "", jours = null) {
  let compte = "";
  if (Number.isFinite(jours)) {
    compte = `<span class="-mr-1 ml-0.5 shrink-0 rounded-full bg-white/10 px-1.5 py-px font-bold tabular-nums text-white">${compteDeJours(jours)}</span>`;
  }
  const detail = precision ? `<span class="shrink-0 opacity-70">${escapeHtml(precision)}</span>` : "";
  return `${icone}<span class="truncate font-semibold">${escapeHtml(nom)}</span>${detail}${compte}`;
}

// En-tête du téléphone : la course visée et son compte à rebours, puis la prochaine étape de la saison
function majEnteteTelephone(nom, detail) {
  const zoneNom = document.getElementById("entete-course-nom");
  const zoneDetail = document.getElementById("entete-course-detail");
  if (zoneNom) zoneNom.innerText = nom;
  if (zoneDetail) zoneDetail.innerText = detail;
}

export function majCompteARebours() {
  const badge = document.getElementById("countdown-badge");
  const headerLabel = document.getElementById("header-profil-actif-label");
  const menuProfil = document.getElementById("menu-profil-actif");
  const subHeader = document.getElementById("header-subtitle");
  if (!badge) return;

  const p = state.profilEntrainementActif;
  if (!p) {
    badge.innerHTML = htmlPuceSaison(ICONE_COURSE_PRINCIPALE, "Aucun objectif configuré");
    badge.title = "Créer un profil d'entraînement et son objectif";
    if (menuProfil) menuProfil.innerText = "Aucun profil actif";
    majEnteteTelephone("Aucun objectif", "Touche ici pour en créer un");
    return;
  }

  const nomProfil = p.nom_profil || "Profil actif";
  if (headerLabel) headerLabel.innerText = nomProfil;
  if (menuProfil) menuProfil.innerText = nomProfil;

  // Prochain objectif intermédiaire (course pendant la prépa)
  let prochaineEtape = "";
  const badgeInter = document.getElementById("objectif-intermediaire-badge");
  if (badgeInter) {
    const d = new Date();
    const aujourdHui = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const prochain = (p.objectifs_intermediaires || []).find(
      (o) => o.date >= aujourdHui && o.date !== p.date_competition
    );
    if (prochain) {
      const jours = Math.round(
        (new Date(`${prochain.date}T12:00:00`) - new Date(`${aujourdHui}T12:00:00`)) / 86400000
      );
      prochaineEtape = `${prochain.nom} • ${compteDeJours(jours)}`;
      badgeInter.innerHTML = htmlPuceSaison(ICONE_COURSE_INTERMEDIAIRE, prochain.nom, formaterDateFr(prochain.date), jours);
      badgeInter.title = `Objectif intermédiaire — envie de performer : ${NIVEAUX_OBJECTIF[prochain.niveau] || ""}`;
      badgeInter.classList.remove("hidden");
    } else {
      badgeInter.classList.add("hidden");
    }
  }

  const nomComp = p.nom_competition || p.nom_profil || "Objectif";
  const quotasResume = p.quotas_ia_auto
    ? "Séances optimisées par l'IA"
    : [
        `${p.quotas_ia_auto_natation ? "IA" : p.nb_natation} Nat`,
        `${p.quotas_ia_auto_velo ? "IA" : p.nb_velo} Vélo`,
        `${p.quotas_ia_auto_course ? "IA" : p.nb_course} CAP`,
        `${p.quotas_ia_auto_renfo ? "IA" : p.nb_renfo} Renfo`
      ].join(", ");
  const ech = p.echeance || {};
  const echeanceConnue = ech.valide && ech.jours_restants !== null && ech.jours_restants !== undefined;
  majEnteteTelephone(
    echeanceConnue ? `${nomComp} • ${compteDeJours(ech.jours_restants)}` : nomComp,
    prochaineEtape || ech.phase_periodisation || p.format_epreuve || ""
  );
  if (echeanceConnue) {
    badge.innerHTML = htmlPuceSaison(
      ICONE_COURSE_PRINCIPALE,
      nomComp,
      formaterDateFr(p.date_competition),
      ech.jours_restants
    );
    badge.title = `${ech.phase_periodisation || ""} (${ech.semaines_restantes} semaines) : clique pour modifier l'objectif`;
    if (subHeader) {
      subHeader.innerText = `${ech.phase_periodisation || "Préparation"} • Cible ${p.volume_hebdo_cible_h} h/sem. (${quotasResume})`;
    }
  } else {
    badge.innerHTML = htmlPuceSaison(ICONE_COURSE_PRINCIPALE, nomComp, p.format_epreuve || "Profil actif");
    badge.title = "Clique pour modifier l'objectif";
    if (subHeader) {
      subHeader.innerText = `Cible ${p.volume_hebdo_cible_h} h/sem. (${quotasResume})`;
    }
  }
}

const TELEPHONE = window.matchMedia("(max-width: 767px)");

export function changerOnglet(nom) {
  const onglets = ["plan", "excel", "charts", "history"];
  onglets.forEach((key) => {
    document.getElementById(`tab-panel-${key}`)?.classList.toggle("hidden", key !== nom);
    // Deux barres d'onglets : en haut de la page sur ordinateur, en bas de l'écran sur téléphone
    for (const id of [`tab-btn-${key}`, `tab-nav-${key}`]) {
      const btn = document.getElementById(id);
      if (key === nom) btn?.setAttribute("aria-current", "page");
      else btn?.removeAttribute("aria-current");
    }
  });
  document.getElementById("aujourdhui")?.classList.toggle("hidden", nom !== "plan");
  // Indicateurs : masqués sur le plan Excel, qui a besoin de la hauteur, et sur l'historique du téléphone
  const indicateurs = document.getElementById("indicateurs");
  indicateurs?.classList.toggle("hidden", nom === "excel");
  indicateurs?.classList.toggle("max-md:hidden", nom === "history");
  // La barre du bas reste sous le pouce tout au long d'une page : le nouvel onglet s'ouvre à son début
  if (TELEPHONE.matches) window.scrollTo(0, 0);

  if (window.location.hash !== `#${nom}`) {
    history.replaceState(null, "", `#${nom}`);
  }

  if (nom === "excel") centrerFriseExcel();
  if (nom === "charts") {
    if (state.macroVolumeChartInstance) state.macroVolumeChartInstance.resize();
    if (state.efChartInstance) state.efChartInstance.resize();
    if (state.chartInstance) state.chartInstance.resize();
  }
}

// ---------------------------------------------------------------------------
// État de forme déclaré avant la génération du training hebdomadaire
// ---------------------------------------------------------------------------
const AIDES_ETAT_FORME = {
  rien: "Le coach suit ton profil et le macro-planning.",
  bien: "Le coach suit le macro-planning, sans charge supplémentaire.",
  fatigue: "Semaine allégée : volume réduit et pas d'intensité en début de semaine.",
  malade: "Priorité à la guérison : repos ou séances très légères, puis reprise progressive.",
  blessure: "Coche les sports qui font mal : leurs séances seront retirées et le coach pourra les remplacer par un sport sans douleur. Décris la blessure ci-dessous."
};
const EXEMPLES_ETAT_FORME = {
  rien: "ex. déplacement mercredi, pas de piscine possible",
  bien: "ex. bien récupéré de la sortie longue",
  fatigue: "ex. grosse semaine de travail, mal dormi",
  malade: "ex. rhume sans fièvre depuis lundi",
  blessure: "ex. douleur au genou droit en descente depuis jeudi (4/10), vélo sans douleur"
};
// Un état déclaré il y a moins de 14 jours (ex. blessure en cours) est proposé à nouveau
const DUREE_RAPPEL_ETAT_MS = 14 * 24 * 3600 * 1000;

export async function ouvrirModalEtatForme() {
  // Sans IA connectée, la fenêtre ⚙ Connexions s'ouvre à la place
  if (!(await exigerIA())) return;
  const dateRapport = state.dateDernierRapport ? new Date(state.dateDernierRapport.replace(" ", "T")) : null;
  const recent = state.dernierEtatForme && dateRapport && Date.now() - dateRapport.getTime() < DUREE_RAPPEL_ETAT_MS;
  const etat = recent ? state.dernierEtatForme : { etat: "rien", precisions: "", disciplines_a_eviter: [] };

  document.getElementById("etat-forme-select").value = ETATS_FORME[etat.etat] ? etat.etat : "rien";
  document.getElementById("etat-forme-precisions").value = etat.precisions || "";
  document.querySelectorAll('input[name="etat-forme-discipline"]').forEach((cb) => {
    cb.checked = (etat.disciplines_a_eviter || []).includes(cb.value);
  });
  majChampsEtatForme();
  document.getElementById("etat-forme-modal").classList.remove("hidden");
}

export function fermerModalEtatForme() {
  document.getElementById("etat-forme-modal").classList.add("hidden");
}

export function majChampsEtatForme() {
  const etat = document.getElementById("etat-forme-select").value;
  document.getElementById("etat-forme-aide").innerText = AIDES_ETAT_FORME[etat] || "";
  document.getElementById("etat-forme-precisions").placeholder = EXEMPLES_ETAT_FORME[etat] || EXEMPLES_ETAT_FORME.rien;
  document.getElementById("etat-forme-disciplines-bloc").classList.toggle("hidden", etat !== "blessure");
}

function lireEtatFormeSaisi() {
  const etat = document.getElementById("etat-forme-select").value;
  return {
    etat,
    precisions: document.getElementById("etat-forme-precisions").value.trim().slice(0, 500),
    disciplines_a_eviter:
      etat === "blessure"
        ? [...document.querySelectorAll('input[name="etat-forme-discipline"]:checked')].map((cb) => cb.value)
        : []
  };
}

export async function confirmerGenerationTraining() {
  const etatForme = lireEtatFormeSaisi();
  fermerModalEtatForme();
  await lancerAction("/api/generer-training", document.getElementById("btn-generer-training"), etatForme);
}

// Texte d'un bouton d'action : son élément [data-texte] s'il en a un (l'icône reste en place), sinon tout le bouton
export function zoneTexteBouton(btn) {
  return btn.querySelector("[data-texte]") || btn;
}

export async function lancerAction(url, btn, corps = null) {
  const zoneTexte = zoneTexteBouton(btn);
  const contenuOrig = zoneTexte.innerHTML;
  btn.disabled = true;
  zoneTexte.innerText = "En cours...";
  // Programme de la semaine : panneau d'avancement, relu sur le serveur pendant l'attente
  let suivi = null;
  if (url.includes("generer-training")) {
    const etatTxt = corps && corps.etat && corps.etat !== "rien" ? `, état : ${ETATS_FORME[corps.etat] || corps.etat}` : "";
    suivi = demarrerSuivi(
      "Programme de la semaine",
      `Profil « ${state.profilEntrainementActif?.nom_profil || "actif"} »${etatTxt}.`
    );
  }

  try {
    const data = await api.apiPostAction(suivi ? `${url}?suivi=${encodeURIComponent(suivi.id)}` : url, corps);
    if (suivi) await suivi.terminer(true);

    if (url.includes("sync-montre")) {
      const nomMarque = NOMS_MARQUES[data.marque] || NOMS_MARQUES.garmin;
      const recup = data.recuperation || {};
      const nbJours = recup.jours || 0;
      const morceaux = [`${data.nouvelles_seances ?? 0} nouvelle(s) séance(s)`];
      if (data.seances_remplacees) {
        morceaux.push(`${data.seances_remplacees} séance(s) remplacée(s) par leur version réimportée`);
      }
      if (data.seances_validees) {
        morceaux.push(`${data.seances_validees} séance(s) du planning validée(s) automatiquement`);
      }
      if (nbJours) {
        morceaux.push(`récupération : HRV ${recup.hrv}/${nbJours} j, sommeil ${recup.sommeil}/${nbJours} j`);
      }
      const erreursRecup = Object.keys(recup.erreurs || {});
      // COROS : au-delà de 50 fichiers détaillés par 24 h, les séances arrivent en résumé
      const enResume = data.seances_en_resume || 0;
      afficherToast(
        `Synchronisation ${nomMarque} terminée : ${morceaux.join(" • ")}.` +
          (enResume
            ? ` ${enResume} séance(s) en résumé (limite COROS de 50 fichiers détaillés par 24 h) : « Enrichir les séances » (menu ⌚ de l'en-tête) les complétera.`
            : "") +
          (erreursRecup.length ? ` Données ${nomMarque} indisponibles : ${erreursRecup.join(", ")} (détail dans la console du serveur).` : ""),
        erreursRecup.length || enResume ? "info" : "success",
        erreursRecup.length > 0 || enResume > 0
      );
    } else if (url.includes("enrichir-activites")) {
      if (data.marque === "coros") {
        let message = `${data.seances_enrichies} séance(s) COROS complétée(s)`;
        if (data.a_enrichir) message += `, ${data.a_enrichir} encore en résumé`;
        message += ".";
        if (data.quota_fit_atteint) message += " Limite COROS de 50 fichiers détaillés par 24 h atteinte : réessaie plus tard.";
        afficherToast(message, data.quota_fit_atteint ? "info" : "success", Boolean(data.quota_fit_atteint));
      } else {
        afficherToast(`${data.seances_enrichies} activité(s) enrichie(s).`, "success");
      }
    } else if (url.includes("generer-training")) {
      afficherToast("Nouveau programme hebdomadaire généré par le Coach IA !", "success");
    }
    await chargerDashboard();
  } catch (e) {
    if (suivi) await suivi.terminer(false, e.message);
    afficherToast("Erreur : " + e.message, "error", true);
    // IA ou compte de la montre à connecter : la fenêtre concernée s'ouvre
    ouvrirFenetreSelonErreur(e.message);
  } finally {
    btn.disabled = false;
    zoneTexte.innerHTML = contenuOrig;
  }
}

// « Enrichir les séances » (menu ⌚ de l'en-tête) : le bouton Sync montre l'avancement ; jamais pendant une synchro
export async function enrichirSeances() {
  const btn = document.getElementById("btn-sync-montre");
  if (!btn) return;
  if (btn.disabled) {
    afficherToast("Une synchronisation est en cours : réessaie quand elle sera terminée.", "info");
    return;
  }
  afficherToast("Enrichissement des séances en cours (courbes, tours et zones)...", "info", true);
  await lancerAction("/api/enrichir-activites", btn);
}

const MESSAGES_ENVOI_COROS = {
  creee: (jour) => `Séance ajoutée à ton calendrier COROS pour le ${jour}. Synchronise ta montre avec l'app COROS pour la récupérer.`,
  mise_a_jour: (jour) => `Séance du ${jour} mise à jour dans ton calendrier COROS.`,
  inchangee: () => "Cette séance est déjà dans ton calendrier COROS, à jour."
};

// Bouton « Envoyer » d'une séance du plan : Garmin Connect ou calendrier COROS, selon la montre choisie
export async function envoyerVersMontre(idx, btn) {
  const seance = state.planActuel[idx];
  if (!seance) return;
  const marque = state.montre.marque === "coros" ? "COROS" : "Garmin";
  // Rang de la séance parmi celles du même jour : deux séances du même sport restent distinctes chez COROS
  const jourSeance = seance.date_iso || seance.jour;
  const disciplinesAvant = state.planActuel
    .slice(0, idx)
    .filter((s) => (s.date_iso || s.jour) === jourSeance)
    .map((s) => s.discipline || "");
  const zoneTexte = zoneTexteBouton(btn);
  const txtOrig = zoneTexte.innerText;
  btn.disabled = true;
  zoneTexte.innerText = "Envoi...";

  try {
    const data = await api.apiEnvoyerSeanceMontre(seance, disciplinesAvant);
    if (data.marque !== "coros") {
      zoneTexte.innerText = `Planifié (${dateCourte(data.date_planifiee) || data.date_planifiee})`;
      afficherToast(`Séance envoyée sur Garmin Connect pour le ${dateLongue(data.date_planifiee) || data.date_planifiee} !`, "success");
      return;
    }
    const jour = formaterDateFr(data.date_planifiee);
    let message = (MESSAGES_ENVOI_COROS[data.action] || MESSAGES_ENVOI_COROS.creee)(jour);
    if (data.autres_seances?.length) message += ` Déjà prévu ce jour-là : ${data.autres_seances.join(", ")}.`;
    if (data.remarque) message += ` ${data.remarque}`;
    zoneTexte.innerText = data.action === "inchangee" ? "Déjà à jour" : `Planifié (${seance.date_fr || jour})`;
    afficherToast(message, "success");
  } catch (e) {
    btn.disabled = false;
    zoneTexte.innerText = txtOrig;
    afficherToast(`Erreur ${marque} : ` + e.message, "error");
    ouvrirFenetreSelonErreur(e.message);
  }
}

export async function chargerDashboard() {
  try {
    const data = await api.apiFetchDashboard();

    state.profilEntrainementActif = data.profil_entrainement || null;
    state.profilsEntrainement = data.profils_entrainement || [];
    appliquerMarqueMontre(data.montre?.marque);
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
    // Sous-titre : FC de repos de référence (nuits mesurées en priorité) et origine du dernier relevé
    const rhrSub = document.getElementById("physio-rhr-sub");
    if (rhrSub) {
      const reference = physio.fc_repos_reference ? `Réf. ${physio.fc_repos_reference} bpm` : "Réf. -";
      const origine = physio.fc_repos ? (physio.fc_repos_de_nuit ? " · nuit" : " · relevé de jour") : "";
      rhrSub.innerText = `${reference}${origine}`;
      rhrSub.title = physio.fc_repos_reference_methode
        ? `Référence : ${physio.fc_repos_reference_methode}. Sans port de la montre la nuit, la FC de repos est relevée en journée (valeur surestimée).`
        : "";
    }
    document.getElementById("physio-tr").innerText = formaterScoreRecuperation(physio.training_readiness);
    document.getElementById("physio-sleep").innerText = physio.score_sommeil ? `${physio.score_sommeil}/100` : "-";

    state.planningExcelActuel = data.planning_excel || { actif: false };
    const macroVal = document.getElementById("excel-macro-val");
    const macroSub = document.getElementById("excel-macro-sub");
    if (state.planningExcelActuel.actif && state.planningExcelActuel.semaine_a_planifier) {
      const c = state.planningExcelActuel.semaine_a_planifier;
      macroVal.innerText = `${c.semaine_code} • ${c.volume_total_min} min`;
      macroSub.innerText = c.phase || "Plan actif";
    } else {
      macroVal.innerText = "Non importé";
      macroSub.innerText = "Importer ou générer trame";
    }
    renderPageProgrammeExcel(state.planningExcelActuel);
    chargerThemesBlocs();

    renderPlanIA(data.rapport);
    renderAujourdhui();

    state.toutesActivites = data.activites || [];
    renderActivites();

    state.activitesIgnorees = data.ignorees || [];
    const btnIgn = document.getElementById("ignorees-btn");
    const cntIgn = document.getElementById("ignorees-count");
    if (btnIgn && cntIgn) {
      if (state.activitesIgnorees.length > 0) {
        cntIgn.innerText = `${state.activitesIgnorees.length}`;
        btnIgn.classList.remove("hidden");
      } else {
        btnIgn.classList.add("hidden");
      }
    }

    renderGraphiques(data.macro, state.toutesActivites);
  } catch (e) {
    console.error("Erreur chargement dashboard:", e);
    afficherToast("Erreur de chargement du tableau de bord : " + e.message, "error");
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
    fermerModalMontre();
    fermerModalConnexions();
  }
});

// Page restée ouverte depuis la veille (onglet du téléphone en arrière-plan) : « Aujourd'hui » doit rester vrai au retour
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && jourAfficheDepasse()) chargerDashboard();
});

// Exposition globale pour les attributs HTML (onclick, onchange, oninput) en mode ES Module
Object.assign(window, {
  fermerGuideDemarrage,
  ouvrirEtapeGuide,
  ouvrirGuideDemarrage,
  terminerGuideDemarrage,
  installerMiseAJour,
  masquerMiseAJour,
  activerProfilObjectifSelectionne,
  afficherToast,
  annulerConnexionCoros,
  choisirMarqueMontre,
  connecterCoros,
  deconnecterCoros,
  fermerModalMontre,
  lancerDiagnosticCoros,
  ouvrirModalMontre,
  afficherFormulaireGarmin,
  annulerConnexionGarmin,
  connecterGarmin,
  deconnecterGarmin,
  masquerFormulaireGarmin,
  validerCodeGarmin,
  enrichirSeances,
  ajouterIA,
  annulerModeleIA,
  changerModeleIA,
  choisirFournisseurIA,
  choisirSecoursIA,
  enregistrerModeleIA,
  essayerIA,
  filtrerModelesIA,
  oublierModelesIA,
  basculerAffichageCle,
  fermerModalConnexions,
  gererMontreDepuisConnexions,
  importerCleEnv,
  ouvrirModalConnexions,
  renommerIA,
  supprimerIA,
  utiliserIA,
  ajouterExerciceMuscu,
  ajouterObjectifIntermediaire,
  ajouterSerieMuscu,
  ajusterSerieMuscu,
  afficherPlusDeSeances,
  allerSemaineCibleExcel,
  basculerConsignesSemaine,
  basculerSeanceFaite,
  changerOnglet,
  changerSousOngletExcel,
  changerStatutSeanceExcel,
  chargerDashboard,
  choisirExerciceMuscu,
  collecterPayloadProfilObjectif,
  correspondDisciplineExcel,
  definirSerieMuscu,
  dupliquerSeanceMuscu,
  enregistrerForcesFaiblesses,
  enregistrerMusculation,
  enregistrerNoteSeanceExcel,
  enregistrerProfilAthlete,
  enregistrerProfilObjectif,
  envoyerVersMontre,
  escapeHtml,
  fermerDetailDrawer,
  confirmerGenerationTraining,
  fermerModalCorbeille,
  fermerModalEtatForme,
  fermerModalMuscu,
  fermerModalNoteExcel,
  fermerModalObjectif,
  majChampsSeuilsAuto,
  fermerModalProfil,
  filtrerHistorique,
  filtrerSeancesExcel,
  formaterDateFr,
  formaterDureeMin,
  genererMacroPlanningExcelIA,
  genererOptionsExercices,
  genererTrameDepuisProfil,
  importerPlanningExcel,
  lancerAction,
  majApercuEcheanceObjectif,
  majChampsEtatForme,
  majCompteARebours,
  majAlerteNatation,
  majCompteurSeancesObjectif,
  majObjectifIntermediaire,
  memoriserDepliage,
  memoriserJoursPasses,
  naviguerSemaineExcel,
  nouveauProfilObjectif,
  ouvrirDetailSeance,
  ouvrirEditionMusculation,
  ouvrirModalCorbeille,
  ouvrirModalEtatForme,
  ouvrirModalMuscu,
  ouvrirModalNoteExcel,
  ouvrirModalObjectif,
  ouvrirModalProfil,
  ouvrirSeanceExcel,
  ouvrirSemaineDansCalendrier,
  ouvrirSemaineExcel,
  peuplerSelecteurProfilsObjectif,
  proposerSeuilEstime,
  recalculerZ2AutoSite,
  reinitialiserFiltresExcel,
  remplirFormulaireObjectif,
  renderActivites,
  renderDetailLaps,
  renderDetailMusculation,
  renderDetailTelemetryChart,
  renderDetailZonesFC,
  renderExercicesMuscu,
  renderFeuilleBruteActive,
  renderGraphiques,
  renderObjectifsIntermediaires,
  renderPageProgrammeExcel,
  renderPlanIA,
  renderProfilAthlete,
  renderReglesEtFeuillesBrutesExcel,
  renderReperesEtNutritionExcel,
  renderSelecteursJoursObjectif,
  restaurerSeance,
  revenirSemaineEnCours,
  selectionnerFeuilleBruteExcel,
  selectionnerProfilObjectifForm,
  styleBadgeDiscipline,
  styleBadgeStatutExcel,
  supprimerExerciceMuscu,
  supprimerObjectifIntermediaire,
  supprimerProfilObjectifSelectionne,
  supprimerSeance,
  supprimerSerieMuscu,
  toggleFormatPersonnalise,
  toggleJourFixeObjectif,
  choisirMomentJourFixe,
  toggleJourReposObjectif,
  toggleModeIaProfilObjectif,
  voirSeanceDansCalendrier
});

document.addEventListener("DOMContentLoaded", () => {
  const hash = (window.location.hash || "").replace("#", "");
  if (["plan", "excel", "charts", "history"].includes(hash)) {
    changerOnglet(hash);
  }
  initialiserMenusEntete();
  chargerDashboard();
  // État des connexions de la montre (reprend le suivi d'une connexion COROS en cours)
  chargerEtatMontre();
  // Premier lancement d'une installation : guide de démarrage. Sinon, sans IA connectée, la fenêtre ⚙ Connexions
  // s'ouvre une fois par session
  initialiserAccueil().then((guideOuvert) => (guideOuvert ? chargerConnexions() : initialiserConnexions()));
  // Programme Windows installé : bandeau si une version plus récente est publiée
  verifierMiseAJour();
});