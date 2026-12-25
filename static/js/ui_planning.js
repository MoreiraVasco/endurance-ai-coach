// Page du plan Excel : ses vues (semaine, toutes les séances, vue d'ensemble, repères, onglets bruts), le suivi des
// séances et l'import d'un fichier. Le calendrier de la semaine est dans ui_calendrier.js.
import { MOMENTS_JOURNEE, state } from "./state.js";
import * as api from "./api.js";
import {
  escapeHtml,
  afficherToast,
  formaterDateFr,
  changerOnglet,
  chargerDashboard
} from "./main.js";
import { dateCourte, dateLongue, duree, jourCourt, lireConsignes, nomSport, periode } from "./formats.js";
import { renderAujourdhui } from "./ui_aujourdhui.js";
import { renderCalendrierExcel } from "./ui_calendrier.js";
import { STATUTS, etatSeance, ficheExcel, htmlAgenda, texteAjustement, texteMoment } from "./ui_seance.js";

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

// ---------------------------------------------------------------------------
// Vues de la page : seule celle qui est ouverte est affichée (une feuille brute compte des milliers de cases)
// ---------------------------------------------------------------------------
const VUES_EXCEL = {
  semaine: renderCalendrierExcel,
  liste: renderListeSeancesExcel,
  ensemble: renderVueEnsembleExcel,
  reperes: renderReperesEtNutritionExcel,
  regles: renderReglesEtFeuillesBrutesExcel
};

export function changerSousOngletExcel(nom) {
  state.sousOngletExcelActif = nom;
  Object.keys(VUES_EXCEL).forEach((cle) => {
    document.getElementById(`excel-subpanel-${cle}`)?.classList.toggle("hidden", cle !== nom);
    const bouton = document.getElementById(`excel-subbtn-${cle}`);
    if (!bouton) return;
    bouton.setAttribute("aria-pressed", String(cle === nom));
    // Téléphone : la rangée des vues défile, celle qu'on ouvre reste visible
    if (cle === nom) bouton.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
  VUES_EXCEL[nom]?.();
}

export function allerSemaineCibleExcel() {
  const planning = state.planningExcelActuel;
  if (!planning?.actif) return;
  changerOnglet("excel");
  state.semaineExcel = planning.semaine_a_planifier?.semaine_code || null;
  state.seanceExcel = null;
  changerSousOngletExcel("semaine");
}

export function ouvrirSemaineDansCalendrier(rang) {
  state.semaineExcel = state.planningExcelActuel?.semaines?.[rang]?.semaine_code || null;
  state.seanceExcel = null;
  changerSousOngletExcel("semaine");
  document.getElementById("tab-panel-excel")?.scrollIntoView({ block: "nearest" });
}

export function voirSeanceDansCalendrier(id) {
  const seance = state.planningExcelActuel?.seances?.find((s) => s.id === id);
  if (!seance) return;
  state.semaineExcel = seance.semaine_code;
  state.seanceExcel = id;
  changerSousOngletExcel("semaine");
  document.getElementById("tab-panel-excel")?.scrollIntoView({ block: "nearest" });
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
  const actif = Boolean(planning?.actif && planning.semaines?.length);
  document.getElementById("excel-page-empty").classList.toggle("hidden", actif);
  document.getElementById("excel-page-content").classList.toggle("hidden", !actif);
  const badge = document.getElementById("tab-excel-badge");
  if (badge) {
    badge.classList.toggle("hidden", !actif);
    badge.innerText = actif ? `${planning.semaines.length} sem.` : "";
  }
  if (!actif) return;

  // Nouveau fichier ou nouveau plan : la semaine et la séance ouvertes dans l'ancien ne veulent plus rien dire
  const planAffiche = `${planning.fichier}|${planning.date_import}`;
  if (state.planExcelAffiche !== planAffiche) {
    state.planExcelAffiche = planAffiche;
    state.semaineExcel = null;
    state.seanceExcel = null;
  }

  document.getElementById("excel-page-filename").innerText = planning.fichier || "Planning.xlsx";
  remplirFiltresExcel(planning);
  VUES_EXCEL[state.sousOngletExcelActif]?.();
}

// ---------------------------------------------------------------------------
// Toutes les séances : recherche et filtres. Tableau sur ordinateur, liste par jour sur téléphone
// ---------------------------------------------------------------------------
const GRAND_ECRAN = window.matchMedia("(min-width: 1024px)");
GRAND_ECRAN.addEventListener?.("change", () => {
  if (state.sousOngletExcelActif === "liste") renderListeSeancesExcel();
});
const TAILLE_LISTE_TELEPHONE = 40;

function remplirFiltresExcel(planning) {
  const remplir = (id, tous, options) => {
    const select = document.getElementById(id);
    const choix = select.value;
    select.innerHTML = [`<option value="all">${tous}</option>`]
      .concat(options.map(([v, texte]) => `<option value="${escapeHtml(v)}">${escapeHtml(texte)}</option>`))
      .join("");
    if ([...select.options].some((o) => o.value === choix)) select.value = choix;
  };
  const { semaines } = planning;
  remplir(
    "excel-filter-semaine",
    `Semaines (${semaines.length})`,
    semaines.map((s) => [s.semaine_code, `${s.semaine_code} • ${periode(s.date_debut, s.date_fin)}`])
  );
  const phases = [...new Set(semaines.map((s) => s.phase).filter(Boolean))];
  remplir("excel-filter-phase", `Phases (${phases.length})`, phases.map((p) => [p, p]));
}

export function reinitialiserFiltresExcel() {
  ["semaine", "discipline", "phase", "statut"].forEach((f) => {
    document.getElementById(`excel-filter-${f}`).value = "all";
  });
  document.getElementById("excel-search-input").value = "";
  filtrerSeancesExcel();
}

/** Un filtre ou la recherche a changé : la liste repart du début. */
export function filtrerSeancesExcel() {
  state.nbSeancesListe = TAILLE_LISTE_TELEPHONE;
  renderListeSeancesExcel();
}

export function afficherPlusDeSeances() {
  state.nbSeancesListe += TAILLE_LISTE_TELEPHONE;
  renderListeSeancesExcel();
}

function seancesFiltreesExcel(planning) {
  const choix = (nom) => document.getElementById(`excel-filter-${nom}`).value;
  const [semaine, discipline, phase, statut] = [choix("semaine"), choix("discipline"), choix("phase"), choix("statut")];
  const recherche = document.getElementById("excel-search-input").value.trim().toLowerCase();
  return planning.seances.filter((s) => {
    if (semaine !== "all" && s.semaine_code !== semaine) return false;
    if (!correspondDisciplineExcel(s.discipline, discipline)) return false;
    if (phase !== "all" && s.phase !== phase) return false;
    if (statut !== "all" && (s.statut_excel || "À faire") !== statut) return false;
    if (!recherche) return true;
    return [
      s.semaine_code, s.date_seance, dateLongue(s.date_seance), s.moment, s.phase, s.discipline, s.distance_cible,
      s.intensite, s.contenu, s.nutrition_consigne, s.statut_excel, s.rpe_reel, s.notes
    ].join(" ").toLowerCase().includes(recherche);
  });
}

function renderListeSeancesExcel() {
  const zone = document.getElementById("excel-liste-container");
  const planning = state.planningExcelActuel;
  if (!zone || !planning?.actif) return;

  const filtrees = seancesFiltreesExcel(planning);
  const nb = filtrees.filter((s) => !correspondDisciplineExcel(s.discipline, "repos")).length;
  document.getElementById("excel-sub-counter").innerText =
    filtrees.length === planning.seances.length ? `${nb} séances` : `${nb} séance(s) trouvée(s)`;
  // « Réinitialiser » n'apparaît que s'il y a quelque chose à effacer ; sur ordinateur sa place reste réservée
  const filtre = ["search-input", "filter-semaine", "filter-discipline", "filter-phase", "filter-statut"].some(
    (id) => !["", "all"].includes(document.getElementById(`excel-${id}`).value)
  );
  const effacer = document.getElementById("excel-filtres-effacer");
  effacer.classList.toggle("max-lg:hidden", !filtre);
  effacer.classList.toggle("lg:invisible", !filtre);

  if (!filtrees.length) {
    zone.innerHTML = `
      <div class="glass-card space-y-3 rounded-xl p-8 text-center">
        <p class="text-sm text-slate-300">Aucune séance ne correspond à ces filtres.</p>
        <button type="button" onclick="reinitialiserFiltresExcel()" class="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:bg-slate-800">
          Afficher toutes les séances
        </button>
      </div>`;
    return;
  }
  zone.innerHTML = GRAND_ECRAN.matches ? htmlTableauSeances(filtrees) : htmlListeSeances(planning, filtrees);
}

function htmlListeSeances(planning, filtrees) {
  const visibles = filtrees.slice(0, state.nbSeancesListe);
  const semaines = [];
  visibles.forEach((s) => {
    let semaine = semaines[semaines.length - 1];
    if (!semaine || semaine.code !== s.semaine_code) {
      semaine = { code: s.semaine_code, jours: [] };
      semaines.push(semaine);
    }
    const jour = semaine.jours[semaine.jours.length - 1];
    if (jour && jour.date === s.date_seance) jour.fiches.push(ficheExcel(s));
    else semaine.jours.push({ date: s.date_seance, fiches: [ficheExcel(s)] });
  });
  const reste = filtrees.length - visibles.length;
  return `
    ${semaines
      .map(({ code, jours }) => {
        const infos = planning.semaines.find((s) => s.semaine_code === code) || {};
        return `
        <section class="glass-card rounded-xl px-3.5 py-3">
          <h3 class="flex items-baseline justify-between gap-2 text-sm font-bold text-white">${escapeHtml(code)} • ${escapeHtml(periode(infos.date_debut, infos.date_fin))}<span class="truncate text-xs font-normal text-slate-400">${escapeHtml(infos.phase || "")}</span></h3>
          ${htmlAgenda(jours)}
        </section>`;
      })
      .join("")}
    ${reste > 0 ? `<button type="button" onclick="afficherPlusDeSeances()" class="min-h-[2.75rem] w-full rounded-xl border border-slate-700 bg-slate-900 text-sm font-semibold text-slate-200">Afficher la suite (${reste})</button>` : ""}`;
}

function htmlTableauSeances(filtrees) {
  return `
    <div class="glass-card overflow-x-auto rounded-xl p-4">
      <table class="w-full text-left text-xs">
        <thead>
          <tr class="border-b border-slate-800 text-slate-400">
            <th class="py-2.5 pr-4 font-semibold">Sem.</th>
            <th class="py-2.5 pr-4 font-semibold">Jour</th>
            <th class="py-2.5 pr-4 font-semibold">Discipline</th>
            <th class="py-2.5 pr-4 font-semibold">Durée</th>
            <th class="py-2.5 pr-4 font-semibold">Distance</th>
            <th class="py-2.5 pr-4 font-semibold">Intensité</th>
            <th class="w-1/2 min-w-[16rem] py-2.5 pr-4 font-semibold">Contenu</th>
            <th class="w-1/4 min-w-[10rem] py-2.5 pr-4 font-semibold">Nutrition et consignes</th>
            <th class="py-2.5 font-semibold">Suivi</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-slate-800/60">${filtrees.map(htmlLigneTableau).join("")}</tbody>
      </table>
    </div>`;
}

function htmlLigneTableau(s) {
  const repos = correspondDisciplineExcel(s.discipline, "repos");
  const statut = s.statut_excel || "À faire";
  const note = [s.rpe_reel ? `RPE ${s.rpe_reel}` : "", s.notes].filter(Boolean).join(" • ");
  const moment = texteMoment(s.moment);
  const { titre, ajustements, texte } = lireConsignes(s.contenu);
  return `
    <tr class="align-top transition ${repos ? "text-slate-400" : "text-slate-200 hover:bg-slate-800/40"}">
      <td class="whitespace-nowrap py-2.5 pr-4 font-bold text-white" title="${escapeHtml(s.phase)}">${escapeHtml(s.semaine_code)}</td>
      <td class="whitespace-nowrap py-2.5 pr-4">
        <button type="button" onclick="voirSeanceDansCalendrier(${s.id})" title="Voir dans le calendrier" class="font-semibold text-sky-300 hover:text-sky-200 hover:underline">${jourCourt(s.date_seance)} ${dateCourte(s.date_seance)}</button>
        ${moment ? `<span class="mt-0.5 block text-[11px] text-slate-400">${escapeHtml(moment)}</span>` : ""}
      </td>
      <td class="whitespace-nowrap py-2.5 pr-4"><span title="${escapeHtml(s.discipline)}" class="rounded border px-2 py-0.5 text-[11px] font-medium ${styleBadgeDiscipline(s.discipline)}">${escapeHtml(nomSport(s.discipline))}</span></td>
      <td class="whitespace-nowrap py-2.5 pr-4 font-semibold">${duree(s.duree_min) || "-"}</td>
      <td class="max-w-[9rem] py-2.5 pr-4">${escapeHtml(s.distance_cible || "-")}</td>
      <td class="min-w-[8rem] max-w-[12rem] py-2.5 pr-4">${escapeHtml(s.intensite || "-")}</td>
      <td class="py-2.5 pr-4 leading-relaxed">
        ${titre ? `<strong class="block font-semibold text-white">${escapeHtml(titre)}</strong>` : ""}
        ${escapeHtml(texte || (titre ? "" : "-"))}
        ${ajustements.map((a) => `<span class="mt-1 block text-[11px] text-violet-300">${escapeHtml(texteAjustement(a))}</span>`).join("")}
        ${note ? `<span class="mt-1 block text-[11px] text-amber-200">${escapeHtml(note)}</span>` : ""}
      </td>
      <td class="py-2.5 pr-4 leading-relaxed text-slate-300">${escapeHtml(s.nutrition_consigne || "-")}</td>
      <td class="whitespace-nowrap py-2.5">
        <span class="flex flex-col gap-1.5">
        <select aria-label="Statut" onchange="changerStatutSeanceExcel(${s.id}, this.value)" class="cursor-pointer rounded-md border px-2 py-1 text-[11px] font-semibold focus:outline-none ${styleBadgeStatutExcel(statut)}">
          ${(STATUTS.includes(statut) ? STATUTS : [statut, ...STATUTS])
            .map((v) => `<option value="${escapeHtml(v)}" ${v === statut ? "selected" : ""}>${escapeHtml(v)}</option>`)
            .join("")}
        </select>
        <button type="button" onclick="ouvrirModalNoteExcel(${s.id})" class="rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 transition hover:bg-slate-800" title="Ajouter un RPE réel ou une note sur cette séance">Note</button>
        </span>
      </td>
    </tr>`;
}

// ---------------------------------------------------------------------------
// Suivi d'une séance : statut, RPE et note
// ---------------------------------------------------------------------------
/** Plan renvoyé par le serveur après une modification : la page Excel et l'écran du jour suivent. */
function appliquerPlanningExcel(planning) {
  state.planningExcelActuel = planning;
  renderPageProgrammeExcel(planning);
  renderAujourdhui();
}

/** `discret` : pas de message en cas de succès, quand l'élément touché montre déjà le résultat. */
export async function changerStatutSeanceExcel(seanceId, nouveauStatut, { discret = false } = {}) {
  try {
    const data = await api.apiPatchSeanceExcel(seanceId, { statut_excel: nouveauStatut });
    if (data.planning_excel) appliquerPlanningExcel(data.planning_excel);
    if (!discret) afficherToast(`Statut mis à jour : « ${nouveauStatut} »`, "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    // Rien n'a été enregistré : l'écran revient au statut connu du serveur
    appliquerPlanningExcel(state.planningExcelActuel);
  }
}

/** Téléphone : « Fait » d'un appui, un second appui annule. */
export async function basculerSeanceFaite(seanceId, btn) {
  const seance = state.planningExcelActuel?.seances?.find((s) => s.id === seanceId);
  if (!seance) return;
  if (btn) btn.disabled = true; // un double appui validerait puis annulerait ; le réaffichage remplace le bouton
  // Le bouton se remplit et la séance se marque « Fait » : un message par-dessus la page cacherait la suite pour rien
  await changerStatutSeanceExcel(seanceId, etatSeance(seance.statut_excel) === "fait" ? "À faire" : "Fait", { discret: true });
}

export function ouvrirModalNoteExcel(seanceId) {
  const s = (state.planningExcelActuel?.seances || []).find((item) => item.id === seanceId);
  if (!s) return;
  state.seanceExcelEnEditionId = seanceId;
  document.getElementById("excel-note-title").innerText = `${nomSport(s.discipline)}, ${dateLongue(s.date_seance)}`;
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
    if (data.planning_excel) appliquerPlanningExcel(data.planning_excel);
    afficherToast("Suivi de séance enregistré !", "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

// ---------------------------------------------------------------------------
// Vue d'ensemble : totaux du plan, puis une ligne par semaine
// ---------------------------------------------------------------------------
function htmlTuile(nom, valeur, precision = "", { action = "" } = {}) {
  const contenu = `
    <span class="block text-xs text-slate-400">${nom}</span>
    <span class="mt-1 block text-lg font-bold leading-tight text-white">${valeur}</span>
    ${precision ? `<span class="mt-0.5 block text-xs text-slate-400">${precision}</span>` : ""}`;
  const style = "rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-left";
  return action
    ? `<button type="button" onclick="${action}" class="${style} transition hover:border-slate-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60">${contenu}</button>`
    : `<div class="${style}">${contenu}</div>`;
}

function renderVueEnsembleExcel() {
  const planning = state.planningExcelActuel;
  if (!planning?.actif) return;
  const { semaines, seances } = planning;
  const cible = planning.semaine_a_planifier || {};
  const total = (cle) => semaines.reduce((somme, s) => somme + (s[cle] || 0), 0);
  const volume = total("volume_total_min");
  const actives = seances.filter((s) => !correspondDisciplineExcel(s.discipline, "repos"));
  const faites = actives.filter((s) => etatSeance(s.statut_excel) === "fait").length;
  const part = (minutes) => (volume ? `${Math.round((minutes / volume) * 100)} % du volume` : "");
  const heures = (minutes) => duree(Math.round(minutes / 60) * 60) || "0 h";

  const objectif = planning.en_tete_objectif?.titre_objectif || state.profilEntrainementActif?.nom_competition || "";
  document.getElementById("excel-objectif-banner").innerText = objectif;
  const importe = planning.date_import
    ? `importé le ${formaterDateFr(planning.date_import)} à ${planning.date_import.slice(11, 16)}`
    : "";
  document.getElementById("excel-page-meta").innerText = [planning.fichier, importe, `${planning.feuilles?.length || 0} onglets`]
    .filter(Boolean)
    .join(" • ");

  document.getElementById("excel-kpi-grid").innerHTML = [
    htmlTuile("Durée du plan", `${semaines.length} semaines`, escapeHtml(periode(semaines[0].date_debut, semaines[semaines.length - 1].date_fin))),
    htmlTuile("Séances", String(actives.length), `${faites} faite${faites > 1 ? "s" : ""}`),
    htmlTuile("Volume total", heures(volume), `${duree(volume / semaines.length)} par semaine en moyenne`),
    htmlTuile("★ Semaine du coach", `${escapeHtml(cible.semaine_code || "-")} • ${duree(cible.volume_total_min) || "-"}`, escapeHtml(cible.phase || ""), { action: "allerSemaineCibleExcel()" }),
    htmlTuile("Natation", heures(total("natation_min")), part(total("natation_min"))),
    htmlTuile("Vélo", heures(total("velo_min")), part(total("velo_min"))),
    htmlTuile("Course à pied", heures(total("course_min")), part(total("course_min"))),
    htmlTuile("Renfo", heures(total("muscu_min")), part(total("muscu_min")))
  ].join("");

  const volumeMax = Math.max(1, ...semaines.map((s) => s.volume_total_min || 0));
  const jauge = (s) => `
    <span class="mt-1.5 block h-1.5 overflow-hidden rounded-full bg-slate-800" aria-hidden="true"><span class="block h-full rounded-full ${s.est_assimilation ? "bg-slate-600" : "bg-slate-400"}" style="width: ${Math.round(((s.volume_total_min || 0) / volumeMax) * 100)}%"></span></span>`;
  const fondCible = (s) => (s.semaine_code === cible.semaine_code ? "bg-emerald-500/10" : "");

  document.getElementById("excel-hebdo-table-body").innerHTML = semaines
    .map(
      (s, rang) => `
      <tr onclick="ouvrirSemaineDansCalendrier(${rang})" class="cursor-pointer align-top text-slate-300 transition hover:bg-slate-800/50 ${fondCible(s)}">
        <td class="whitespace-nowrap py-2.5 pl-2 pr-4"><button type="button" class="font-bold text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60">${escapeHtml(s.semaine_code)}${s.semaine_code === cible.semaine_code ? " ★" : ""}</button></td>
        <td class="whitespace-nowrap py-2.5 pr-4">${escapeHtml(periode(s.date_debut, s.date_fin))}</td>
        <td class="py-2.5 pr-4">${escapeHtml(s.phase)}</td>
        <td class="whitespace-nowrap py-2.5 pr-4 font-bold text-white">${duree(s.volume_total_min) || "-"}${jauge(s)}</td>
        <td class="whitespace-nowrap py-2.5 pr-4">${duree(s.natation_min) || "-"}</td>
        <td class="whitespace-nowrap py-2.5 pr-4">${duree(s.velo_min) || "-"}</td>
        <td class="whitespace-nowrap py-2.5 pr-4">${duree(s.course_min) || "-"}</td>
        <td class="whitespace-nowrap py-2.5 pr-4">${duree(s.muscu_min) || "-"}</td>
        <td class="py-2.5 pr-4">${s.nb_seances || "-"}</td>
        <td class="min-w-[260px] py-2.5 pr-2 leading-relaxed"><span class="line-clamp-2" title="${escapeHtml(s.focus_nutrition)}">${escapeHtml(s.focus_nutrition || "-")}</span></td>
      </tr>`
    )
    .join("");

  document.getElementById("excel-hebdo-cartes").innerHTML = semaines
    .map(
      (s, rang) => `
      <li><button type="button" onclick="ouvrirSemaineDansCalendrier(${rang})" class="block w-full px-3.5 py-3 text-left ${fondCible(s)}">
        <span class="flex items-baseline justify-between gap-2 text-sm">
          <span class="min-w-0 truncate text-slate-300"><strong class="font-bold text-white">${escapeHtml(s.semaine_code)}${s.semaine_code === cible.semaine_code ? " ★" : ""}</strong> ${escapeHtml(periode(s.date_debut, s.date_fin))}</span>
          <strong class="shrink-0 font-bold text-white">${duree(s.volume_total_min) || "-"}</strong>
        </span>
        ${jauge(s)}
        <span class="mt-1.5 flex justify-between gap-2 text-xs text-slate-400"><span class="truncate">${escapeHtml(s.phase)}</span><span class="shrink-0">${s.nb_seances || 0} séances</span></span>
      </button></li>`
    )
    .join("");
}

/** Téléphone : une ligne du tableau en fiche, sans défilement sur le côté ; chaque valeur suit le nom de sa colonne. */
function htmlFicheRepere(colonnes, ligne) {
  const valeurs = colonnes
    .map((nom, i) => ({ nom, valeur: String(ligne[i] ?? "").trim() }))
    .slice(1)
    .filter(({ valeur }) => valeur && valeur !== "-");
  return `
    <li class="py-3">
      <p class="text-sm font-semibold text-white">${escapeHtml(ligne[0] ?? "")}</p>
      <dl class="mt-1 space-y-1 text-sm leading-relaxed">${valeurs
        .map(
          ({ nom, valeur }) =>
            `<div><dt class="inline text-xs text-slate-400">${escapeHtml(nom)} : </dt><dd class="inline text-slate-200">${escapeHtml(valeur)}</dd></div>`
        )
        .join("") || '<div class="text-slate-500">-</div>'}</dl>
    </li>`;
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
          <ul class="!mt-0 divide-y divide-slate-800/60 md:hidden">${sec.rows.map((r) => htmlFicheRepere(headers, r)).join("")}</ul>
          <div class="hidden overflow-x-auto md:block">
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
          class="min-h-[2.5rem] px-2.5 py-1 rounded-lg text-xs font-semibold border transition md:min-h-0 ${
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

  // Feuille coiffée d'un titre sur toute la largeur : il passe au-dessus du tableau, la ligne suivante nomme les colonnes
  const remplies = (ligne) => (ligne || []).filter((v) => v !== "" && v !== null && v !== undefined);
  const titre = remplies(feuille.lignes[0]).length === 1 && remplies(feuille.lignes[1]).length > 1 ? remplies(feuille.lignes[0])[0] : "";
  const rangEntete = titre ? 1 : 0;
  const headerRow = feuille.lignes[rangEntete] || [];
  const bodyRows = feuille.lignes.slice(rangEntete + 1);
  // Un long texte garde une colonne large, une date ou un nombre tient sur une ligne
  const largeur = (v) => {
    const longueur = String(v ?? "").length;
    return longueur > 60 ? "min-w-[20rem]" : longueur > 16 ? "min-w-[9rem]" : "whitespace-nowrap";
  };

  tableBox.innerHTML = `
    ${titre ? `<p class="sticky left-0 pb-2.5 text-xs font-semibold text-slate-200">${escapeHtml(titre)}</p>` : ""}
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
            <td class="py-2 px-2.5 border-r border-slate-800/60 text-slate-500 font-mono">${rIdx + rangEntete + 2}</td>
            ${headerRow
              .map(
                (_, cIdx) =>
                  `<td class="py-2 px-2.5 border-r border-slate-800/60 text-slate-300 leading-snug ${largeur(r[cIdx])}">${escapeHtml(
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
