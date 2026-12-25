// Calendrier du plan Excel : frise des semaines, puis une seule semaine à la fois.
// Ordinateur : sept colonnes, du lundi au dimanche, et le détail de la séance choisie en dessous.
// Téléphone : la même semaine en liste, chaque séance se déplie (htmlAgenda, ui_seance.js).
import { state } from "./state.js";
import { escapeHtml } from "./main.js";
import { rendreEnConservantSaisies } from "./ui_montre.js";
import { etatSeance, estRepos, ficheExcel, htmlAgenda, htmlCarteSeance, htmlDetailSeance } from "./ui_seance.js";
import {
  ajouterJours,
  aujourdHuiIso,
  dateCourte,
  duree,
  estJourDeCourse,
  jourCourt,
  lundiDe,
  numeroJour,
  periode,
  periodeDePhase,
  sportDe
} from "./formats.js";

const HAUTEUR_BARRE_MAX_PX = 38;

const SPORTS_SEMAINE = [
  { cle: "natation_min", nom: "Natation", point: "bg-emerald-400" },
  { cle: "velo_min", nom: "Vélo", point: "bg-amber-400" },
  { cle: "course_min", nom: "Course", point: "bg-sky-400" },
  { cle: "muscu_min", nom: "Renfo", point: "bg-purple-400" }
];

const ICONE_DRAPEAU = '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><path d="M4 22v-7"/>';
const ICONE_FANION = '<path d="M7 22V2l10 5-10 5"/>';
const svgCourse = (principale) =>
  `<svg class="h-3 w-3 shrink-0 text-rose-300" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${principale ? ICONE_DRAPEAU : ICONE_FANION}</svg>`;

// ---------------------------------------------------------------------------
// Semaine et séance affichées
// ---------------------------------------------------------------------------
const contientLe = (semaine, date) => semaine.date_debut <= date && date <= semaine.date_fin;

/** Semaine choisie ; à défaut celle d'aujourd'hui, sinon celle que le coach doit planifier (la plus proche). */
function semaineOuverte(planning) {
  const { semaines } = planning;
  const auj = aujourdHuiIso();
  return (
    semaines.find((s) => s.semaine_code === state.semaineExcel) ||
    semaines.find((s) => contientLe(s, auj)) ||
    semaines.find((s) => s.semaine_code === planning.semaine_a_planifier?.semaine_code) ||
    semaines[0]
  );
}

function fichesDeLaSemaine(planning, semaine) {
  return planning.seances.filter((s) => s.semaine_code === semaine.semaine_code).map(ficheExcel);
}

/** Séance choisie ; à défaut la prochaine à partir d'aujourd'hui, sinon la première de la semaine. */
function seanceOuverte(fiches) {
  const auj = aujourdHuiIso();
  const seances = fiches.filter((f) => !estRepos(f));
  return (
    fiches.find((f) => f.idExcel === state.seanceExcel) ||
    seances.find((f) => f.date >= auj && etatSeance(f.statut) === "a_faire") ||
    seances.find((f) => f.date >= auj) ||
    seances[0] ||
    fiches[0]
  );
}

export function ouvrirSemaineExcel(rang) {
  const semaine = state.planningExcelActuel?.semaines?.[rang];
  if (!semaine) return;
  state.semaineExcel = semaine.semaine_code;
  state.seanceExcel = null;
  renderCalendrierExcel();
}

export function naviguerSemaineExcel(delta) {
  const planning = state.planningExcelActuel;
  if (!planning?.actif) return;
  const rang = planning.semaines.indexOf(semaineOuverte(planning)) + delta;
  ouvrirSemaineExcel(Math.max(0, Math.min(planning.semaines.length - 1, rang)));
}

/** Retour à la semaine en cours (ou à la plus proche si le plan n'a pas commencé). */
export function revenirSemaineEnCours() {
  state.semaineExcel = null;
  state.seanceExcel = null;
  renderCalendrierExcel();
}

export function ouvrirSeanceExcel(id) {
  state.seanceExcel = id;
  renderSemaine(state.planningExcelActuel);
  // Petit écran d'ordinateur : le détail remonte juste assez pour être lu en entier
  document.getElementById("plan-detail")?.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

// ---------------------------------------------------------------------------
// Frise : le volume de chaque semaine, un clic l'ouvre
// ---------------------------------------------------------------------------
function htmlInfobulle(semaine, rang, total) {
  // Près des bords, l'infobulle s'aligne sur sa barre au lieu de sortir de la page
  const cote = rang < 2 ? "left-0" : rang > total - 3 ? "right-0" : "left-1/2 -translate-x-1/2";
  const sports = SPORTS_SEMAINE.filter((s) => semaine[s.cle] > 0)
    .map((s) => `${s.nom} ${duree(semaine[s.cle])}`)
    .join(" • ");
  return `
    <span aria-hidden="true" class="pointer-events-none absolute bottom-full z-20 mb-1 hidden w-max max-w-[18rem] rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-left shadow-xl lg:group-hover:block lg:group-focus-visible:block ${cote}">
      <span class="block text-sm font-bold text-white">${duree(semaine.volume_total_min) || "Aucun volume"}</span>
      <span class="block text-xs text-slate-300">${escapeHtml(semaine.semaine_code)} • ${escapeHtml(periode(semaine.date_debut, semaine.date_fin))}</span>
      <span class="block text-xs text-slate-400">${escapeHtml(semaine.phase || "")}</span>
      ${sports ? `<span class="mt-1 block text-[11px] text-slate-400">${sports}</span>` : ""}
    </span>`;
}

/** Grandes périodes sous les barres (base, développement…) : une semaine allégée reste dans la période où elle tombe. */
function htmlPeriodes(semaines) {
  const noms = semaines.map((s) => periodeDePhase(s.phase));
  for (let i = 1; i < noms.length; i++) noms[i] = noms[i] || noms[i - 1];
  for (let i = noms.length - 2; i >= 0; i--) noms[i] = noms[i] || noms[i + 1];
  const segments = [];
  noms.forEach((nom) => {
    const dernier = segments[segments.length - 1];
    if (dernier && dernier.nom === nom) dernier.nb += 1;
    else segments.push({ nom, nb: 1 });
  });
  return `<div class="mt-1 flex">${segments
    .map(
      ({ nom, nb }) =>
        `<span style="flex: ${nb} 1 0" class="min-w-0 px-0.5"><span title="${escapeHtml(nom)}" class="block truncate border-t border-slate-600 pt-1 text-center text-[11px] text-slate-400">${escapeHtml(nom)}</span></span>`
    )
    .join("")}</div>`;
}

function renderFrise(planning, ouverte) {
  const zone = document.getElementById("plan-frise");
  if (!zone) return;
  const { semaines, seances } = planning;
  const auj = aujourdHuiIso();
  const volumeMax = Math.max(1, ...semaines.map((s) => s.volume_total_min || 0));
  const courses = new Map(); // code de semaine → vrai si c'est la compétition principale
  seances.filter((s) => estJourDeCourse(s.discipline)).forEach((s) => {
    courses.set(s.semaine_code, courses.get(s.semaine_code) || sportDe(s.discipline) === "competition");
  });

  const barres = semaines
    .map((s, rang) => {
      const choisie = s === ouverte;
      const enCours = contientLe(s, auj);
      const hauteur = Math.max(3, Math.round(((s.volume_total_min || 0) / volumeMax) * HAUTEUR_BARRE_MAX_PX));
      const couleur = choisie ? "bg-sky-400" : s.est_assimilation ? "bg-slate-600" : "bg-slate-400";
      const description = [
        `Semaine ${s.semaine_code}`,
        periode(s.date_debut, s.date_fin),
        s.phase,
        duree(s.volume_total_min),
        enCours ? "semaine en cours" : "",
        courses.has(s.semaine_code) ? "course" : ""
      ].filter(Boolean).join(", ");
      return `
        <button type="button" id="frise-${rang}" onclick="ouvrirSemaineExcel(${rang})" aria-pressed="${choisie}" aria-label="${escapeHtml(description)}"
          class="frise-semaine group relative flex flex-col items-center rounded-t-lg pb-1 transition hover:bg-slate-800/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 ${choisie ? "bg-slate-800/70" : ""}">
          <span class="flex h-[3.25rem] w-full flex-col items-center justify-end gap-0.5 border-b border-slate-700">
            ${courses.has(s.semaine_code) ? svgCourse(courses.get(s.semaine_code)) : ""}
            <span class="w-5 max-w-[70%] rounded-t ${couleur}" style="height: ${hauteur}px"></span>
          </span>
          <span class="mt-1 text-[11px] font-semibold ${choisie ? "text-sky-300" : enCours ? "text-white" : "text-slate-400"}">${escapeHtml(s.semaine_code)}</span>
          <span class="mt-0.5 h-1 w-1 rounded-full ${enCours ? "bg-emerald-400" : ""}"></span>
          ${htmlInfobulle(s, rang, semaines.length)}
        </button>`;
    })
    .join("");

  const cle = (symbole, texte) => `<span class="inline-flex items-center gap-1.5">${symbole}${texte}</span>`;
  rendreEnConservantSaisies(
    zone,
    `<div class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-[11px] text-slate-400">
      <h3 class="text-xs font-semibold text-slate-200">Volume de chaque semaine</h3>
      <p class="flex flex-wrap items-center gap-x-3 gap-y-1">
        ${cle('<span class="h-2 w-2 rounded-sm bg-slate-400"></span>', "Charge")}
        ${cle('<span class="h-2 w-2 rounded-sm bg-slate-600"></span>', "Allégée")}
        ${courses.size ? cle(svgCourse(true), "Course") : ""}
        ${cle('<span class="h-1.5 w-1.5 rounded-full bg-emerald-400"></span>', "En cours")}
      </p>
    </div>
    <div class="frise-defile">
      <div class="frise-largeur">
        <div class="flex">${barres}</div>
        ${htmlPeriodes(semaines)}
      </div>
    </div>`
  );
  centrerFriseExcel();
}

/** Téléphone : la frise défile, la semaine ouverte est ramenée au milieu (sans effet quand la page est masquée). */
export function centrerFriseExcel() {
  const defile = document.querySelector("#plan-frise .frise-defile");
  const barre = defile?.querySelector('[aria-pressed="true"]');
  if (!barre || !defile.clientWidth) return;
  // offsetLeft est compté depuis la frise, qui est le parent positionné (style.css)
  defile.scrollLeft = barre.offsetLeft - (defile.clientWidth - barre.offsetWidth) / 2;
}

// ---------------------------------------------------------------------------
// Semaine ouverte
// ---------------------------------------------------------------------------
const FLECHE =
  "inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-950 text-slate-200 transition hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 disabled:opacity-40 lg:h-9 lg:w-9";
const svgFleche = (trace) =>
  `<svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${trace}"/></svg>`;

function htmlEnteteSemaine(planning, semaine) {
  const rang = planning.semaines.indexOf(semaine);
  const auj = aujourdHuiIso();
  const enCours = contientLe(semaine, auj);
  const planEnCours = planning.semaines.some((s) => contientLe(s, auj));
  const cible = semaine.semaine_code === planning.semaine_a_planifier?.semaine_code;
  const pastille = "inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold";
  const sports = SPORTS_SEMAINE.filter((s) => semaine[s.cle] > 0)
    .map(
      (s) =>
        `<span class="inline-flex items-center gap-1.5 whitespace-nowrap"><span class="h-2 w-2 rounded-full ${s.point}" aria-hidden="true"></span>${s.nom} ${duree(semaine[s.cle])}</span>`
    )
    .join("");
  return `
    <div class="flex flex-wrap items-center gap-x-4 gap-y-2.5">
      <div class="flex w-full items-center justify-between gap-2 lg:w-auto lg:justify-start">
        <button type="button" id="semaine-precedente" onclick="naviguerSemaineExcel(-1)" aria-label="Semaine précédente" class="${FLECHE}" ${rang === 0 ? "disabled" : ""}>${svgFleche("m15 18-6-6 6-6")}</button>
        <h2 class="text-center text-base font-bold text-white lg:min-w-[13.5rem]">${escapeHtml(semaine.semaine_code)} • ${escapeHtml(periode(semaine.date_debut, semaine.date_fin))}</h2>
        <button type="button" id="semaine-suivante" onclick="naviguerSemaineExcel(1)" aria-label="Semaine suivante" class="${FLECHE}" ${rang === planning.semaines.length - 1 ? "disabled" : ""}>${svgFleche("m9 18 6-6-6-6")}</button>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <span class="${pastille} border-slate-700 bg-slate-950 text-slate-200">${escapeHtml(semaine.phase || "Sans phase")}</span>
        ${enCours ? `<span class="${pastille} border-emerald-500/40 bg-emerald-500/10 text-emerald-300">Semaine en cours</span>` : ""}
        ${cible && !enCours ? `<span class="${pastille} border-emerald-500/40 bg-emerald-500/10 text-emerald-300" title="Semaine que le coach ajustera à la prochaine génération">★ Prochaine semaine du coach</span>` : ""}
        ${
          !enCours && planEnCours
            ? '<button type="button" id="semaine-en-cours" onclick="revenirSemaineEnCours()" class="inline-flex min-h-[2.5rem] items-center rounded-lg px-2 text-xs font-semibold text-sky-300 hover:text-sky-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 lg:min-h-0 lg:py-1">Revenir à cette semaine</button>'
            : ""
        }
      </div>
      <p class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-300 xl:ml-auto">
        <strong class="text-base font-bold text-white">${duree(semaine.volume_total_min) || "0 h"}</strong>
        ${sports}
      </p>
    </div>
    ${htmlConsignesSemaine(semaine.focus_nutrition)}`;
}

// Consignes de la semaine : parfois plusieurs phrases ; repliées au-delà de deux lignes, pour garder le calendrier en vue
function htmlConsignesSemaine(texte) {
  if (!texte) return "";
  const replie = !state.consignesSemaineDepliees;
  const long = texte.length > 110;
  return `
    <div class="flex flex-col items-start gap-x-3 lg:flex-row lg:items-end">
      <p class="text-xs leading-relaxed text-slate-300 ${long && replie ? "line-clamp-3 lg:line-clamp-2" : ""}"><strong class="font-semibold text-slate-100">Consignes de la semaine :</strong> ${escapeHtml(texte)}</p>
      ${long ? `<button type="button" id="consignes-semaine" onclick="basculerConsignesSemaine()" aria-expanded="${!replie}" class="min-h-[2.5rem] shrink-0 text-xs font-semibold text-sky-300 hover:text-sky-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 lg:min-h-0 ${texte.length > 330 ? "" : "lg:hidden"}">${replie ? "Lire la suite" : "Réduire"}</button>` : ""}
    </div>`;
}

export function basculerConsignesSemaine() {
  state.consignesSemaineDepliees = !state.consignesSemaineDepliees;
  renderSemaine(state.planningExcelActuel);
}

function htmlGrille(jours, choisie) {
  const auj = aujourdHuiIso();
  return jours
    .map(({ date, fiches, horsSemaine }) => {
      const cEstAujourdhui = date === auj;
      return `
      <div class="min-h-[9rem] rounded-xl border p-1.5 ${cEstAujourdhui ? "border-sky-500/50 bg-sky-500/5" : "border-slate-800/80 bg-slate-950/40"}">
        <p class="flex items-baseline justify-between px-1.5 pb-1.5 pt-0.5 text-xs font-semibold ${cEstAujourdhui ? "text-sky-300" : "text-slate-300"}">
          <span>${jourCourt(date)} ${horsSemaine ? dateCourte(date) : numeroJour(date)}</span>${cEstAujourdhui ? '<span class="text-[11px]">Aujourd\'hui</span>' : ""}
        </p>
        <div class="space-y-1.5">
          ${fiches.length ? fiches.map((f) => htmlCarteSeance(f, f === choisie)).join("") : '<p class="px-1.5 pt-1 text-xs text-slate-500">Repos</p>'}
        </div>
      </div>`;
    })
    .join("");
}

function renderSemaine(planning) {
  const zone = document.getElementById("plan-semaine");
  const detail = document.getElementById("plan-detail");
  if (!zone || !detail || !planning?.actif) return;
  const semaine = semaineOuverte(planning);
  const fiches = fichesDeLaSemaine(planning, semaine);
  const lundi = lundiDe(semaine.date_debut) || lundiDe(fiches[0]?.date);
  const jours = Array.from({ length: 7 }, (_, i) => ajouterJours(lundi, i)).map((date) => ({
    date,
    fiches: fiches.filter((f) => f.date === date)
  }));
  // Fichier importé dont une séance porte une date hors de sa semaine : elle reste visible, à la suite
  const autres = [...new Set(fiches.map((f) => f.date))]
    .filter((date) => !jours.some((j) => j.date === date))
    .map((date) => ({ date, horsSemaine: true, fiches: fiches.filter((f) => f.date === date) }));
  const choisie = seanceOuverte(fiches);

  rendreEnConservantSaisies(
    zone,
    `<div class="space-y-2.5">${htmlEnteteSemaine(planning, semaine)}</div>
     <div class="mt-3 hidden grid-cols-7 gap-2 lg:grid">${htmlGrille([...jours, ...autres], choisie)}</div>
     <div class="mt-1 lg:hidden">${htmlAgenda([...jours, ...autres])}</div>`
  );
  detail.classList.toggle("lg:block", Boolean(choisie));
  rendreEnConservantSaisies(detail, choisie ? `<div class="space-y-4">${htmlDetailSeance(choisie)}</div>` : "");
}

export function renderCalendrierExcel() {
  const planning = state.planningExcelActuel;
  if (!planning?.actif || !planning.semaines?.length) return;
  renderFrise(planning, semaineOuverte(planning));
  renderSemaine(planning);
}
