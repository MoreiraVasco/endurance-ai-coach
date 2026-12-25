// Téléphone : premier écran de l'application. La séance du jour d'abord, puis les prochains jours.
// Le programme de la semaine écrit par le coach passe avant le plan Excel, qu'il a déjà pris en compte ; le plan Excel
// prend le relais pour les jours que le coach n'a pas encore planifiés.
import { state } from "./state.js";
import { escapeHtml } from "./main.js";
import { estRepos, etatSeance, ficheCoach, ficheExcel, htmlAgenda, htmlLigneSeance } from "./ui_seance.js";
import { ajouterJours, aujourdHuiIso, dateLongue, duree, lundiDe, nomSport, sportDe } from "./formats.js";

const NB_JOURS_SUIVANTS = 6; // avec aujourd'hui, une semaine complète

function seancesExcel() {
  return state.planningExcelActuel?.actif ? state.planningExcelActuel.seances || [] : [];
}

/** Séances d'un jour, repos compris. Les séances du coach portent le suivi (statut, note) de leur jumelle du plan Excel. */
function fichesDuJour(date) {
  const excel = seancesExcel().filter((s) => s.date_seance === date);
  const coach = state.planActuel
    .map((s, rang) => ({ s, rang }))
    .filter(({ s }) => s.date_iso === date && sportDe(s.discipline) !== "repos");
  if (!coach.length) return excel.map(ficheExcel);

  const libres = excel.filter((s) => sportDe(s.discipline) !== "repos");
  const fiches = coach.map(({ s, rang }) => {
    const i = libres.findIndex((e) => sportDe(e.discipline) === sportDe(s.discipline));
    return ficheCoach(s, rang, i >= 0 ? libres.splice(i, 1)[0] : null);
  });
  // Une séance déjà suivie (faite, adaptée, annulée) reste affichée même si le coach ne l'a pas reprise
  return [...libres.filter((s) => etatSeance(s.statut_excel) !== "a_faire").map(ficheExcel), ...fiches];
}

/** Premier et dernier jour planifiés, coach et plan Excel réunis ; null si rien n'est planifié. */
function joursPlanifies() {
  const dates = [
    ...state.planActuel.filter((s) => sportDe(s.discipline) !== "repos").map((s) => s.date_iso),
    ...seancesExcel().filter((s) => sportDe(s.discipline) !== "repos").map((s) => s.date_seance)
  ].filter(Boolean).sort();
  return dates.length ? { premier: dates[0], dernier: dates[dates.length - 1] } : null;
}

function prochaineSeance(apres, dernier) {
  for (let date = ajouterJours(apres, 1); date && date <= dernier; date = ajouterJours(date, 1)) {
    const fiche = fichesDuJour(date).find((f) => !estRepos(f));
    if (fiche) return fiche;
  }
  return null;
}

const enTete = (jour) => `
  <div class="flex items-baseline justify-between gap-3">
    <h2 class="text-base font-bold text-white">Aujourd'hui</h2>
    <p class="text-xs text-slate-400">${escapeHtml(dateLongue(jour))}</p>
  </div>`;

const boutonGenerer = (texte) => `
  <button type="button" onclick="ouvrirModalEtatForme()" class="mt-3 inline-flex min-h-[2.75rem] w-full items-center justify-center rounded-xl border border-sky-500/50 bg-sky-500/10 px-4 text-sm font-semibold text-sky-300 transition active:scale-[0.98]">${texte}</button>`;

function htmlSansSeance(jour, bornes) {
  if (!bornes) {
    return `
      <p class="mt-2 text-sm leading-relaxed text-slate-300">Aucun programme pour le moment. Le coach peut écrire ta semaine d'après ton profil et tes dernières séances.</p>
      ${boutonGenerer("Générer ma semaine")}`;
  }
  if (jour > bornes.dernier) {
    return `
      <p class="mt-2 text-sm leading-relaxed text-slate-300">Le programme s'est terminé le ${escapeHtml(dateLongue(bornes.dernier))}.</p>
      ${boutonGenerer("Générer ma semaine")}`;
  }
  const consigne = fichesDuJour(jour).filter(estRepos).map((f) => f.contenu).filter(Boolean).join(" ");
  const suivante = prochaineSeance(jour, bornes.dernier);
  return `
    <p class="mt-1.5 text-2xl font-bold text-white">${jour < bornes.premier ? "Le plan n'a pas commencé" : "Repos"}</p>
    ${consigne ? `<p class="mt-1 text-sm leading-relaxed text-slate-300">${escapeHtml(consigne)}</p>` : ""}
    ${
      suivante
        ? `<p class="mt-2 text-sm text-slate-300">Prochaine séance : <strong class="font-semibold text-white">${escapeHtml(nomSport(suivante.discipline))}${suivante.dureeMin ? `, ${duree(suivante.dureeMin)}` : ""}</strong>, ${escapeHtml(dateLongue(suivante.date))}.</p>`
        : ""
    }`;
}

function htmlSeancesDuJour(fiches) {
  // Une seule séance dépliée : la première qui reste à faire
  const aFaire = fiches.find((f) => etatSeance(f.statut) === "a_faire");
  const duPlan = fiches.every((f) => f.rangCoach === null);
  return `
    <div class="mt-1 divide-y divide-slate-800">${fiches.map((f) => htmlLigneSeance(f, { ouverte: f === aFaire, grande: true })).join("")}</div>
    ${duPlan && aFaire ? '<p class="border-t border-slate-800 pt-3 text-xs leading-relaxed text-slate-400">Séance du plan Excel, pas encore ajustée par le coach. Génère ta semaine pour pouvoir l\'envoyer sur ta montre.</p>' : ""}`;
}

function renderCarteDuJour(jour, bornes) {
  const zone = document.getElementById("aujourdhui");
  if (!zone) return;
  const seances = fichesDuJour(jour).filter((f) => !estRepos(f));
  zone.innerHTML = enTete(jour) + (seances.length ? htmlSeancesDuJour(seances) : htmlSansSeance(jour, bornes));
}

function renderProchainsJours(jour, bornes) {
  const zone = document.getElementById("prochains-jours");
  if (!zone) return;
  const jours = [];
  for (let i = 1; bornes && i <= NB_JOURS_SUIVANTS; i++) {
    const date = ajouterJours(jour, i);
    if (date > bornes.dernier) break;
    if (date >= bornes.premier) jours.push({ date, fiches: fichesDuJour(date) });
  }
  const passes = [];
  for (let date = lundiDe(jour); bornes && date < jour; date = ajouterJours(date, 1)) {
    if (date >= bornes.premier && date <= bornes.dernier) passes.push({ date, fiches: fichesDuJour(date) });
  }
  zone.classList.toggle("hidden", !jours.length && !passes.length);
  zone.innerHTML = `
    ${jours.length ? `<h2 class="text-base font-bold text-white">Les prochains jours</h2>${htmlAgenda(jours)}` : ""}
    ${
      passes.length
        ? `<details class="group/passes ${jours.length ? "border-t border-slate-800" : ""}" ${state.joursPassesDeplies ? "open" : ""}>
             <summary onclick="memoriserJoursPasses(this)" class="flex min-h-[2.75rem] cursor-pointer list-none items-center justify-between gap-3 text-sm font-semibold text-slate-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 [&::-webkit-details-marker]:hidden">
               Plus tôt cette semaine
               <svg class="h-4 w-4 shrink-0 text-slate-500 transition-transform group-open/passes:rotate-180" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
             </summary>
             ${htmlAgenda(passes)}
           </details>`
        : ""
    }`;
}

export function memoriserJoursPasses(entete) {
  state.joursPassesDeplies = !entete.parentElement.open;
}

export function renderAujourdhui() {
  const jour = aujourdHuiIso();
  const bornes = joursPlanifies();
  state.jourAffiche = jour;
  renderCarteDuJour(jour, bornes);
  renderProchainsJours(jour, bornes);
}

/** Page restée ouverte (onglet du téléphone en arrière-plan) : vrai si « aujourd'hui » n'est plus le jour affiché. */
export function jourAfficheDepasse() {
  return Boolean(state.jourAffiche) && state.jourAffiche !== aujourdHuiIso();
}
