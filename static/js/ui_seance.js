// Une séance à l'écran : carte du calendrier et détail (ordinateur), ligne qui se déplie et boutons (téléphone).
// Elle vient du plan Excel, du programme de la semaine écrit par le coach, ou des deux quand ils se correspondent :
// ficheExcel et ficheCoach lui donnent la même forme, tout le reste de ce fichier ne connaît que cette « fiche ».
import { MOMENTS_JOURNEE, state } from "./state.js";
import { escapeHtml } from "./main.js";
import {
  aujourdHuiIso,
  dateCourte,
  dateLongue,
  duree,
  jourCourt,
  lireConsignes,
  nomSport,
  numeroJour,
  sansAccents,
  sportDe,
  traitSport
} from "./formats.js";

export const STATUTS = ["À faire", "Fait", "Adapté", "Annulé"];

const ICONE_FAIT =
  '<svg class="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>';
const ICONE_MONTRE =
  '<svg class="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="6"/><path d="M12 10v2l1 1"/><path d="m16.13 7.66-.81-4.05a2 2 0 0 0-2-1.61h-2.68a2 2 0 0 0-2 1.61l-.78 4.05"/><path d="m7.88 16.36.8 4a2 2 0 0 0 2 1.61h2.72a2 2 0 0 0 2-1.61l.81-4.05"/></svg>';
const ICONE_NOTE =
  '<svg class="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>';
const ICONE_CHEVRON =
  '<svg class="h-4 w-4 shrink-0 text-slate-500 transition-transform group-open:rotate-180" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

// ---------------------------------------------------------------------------
// Fiches
// ---------------------------------------------------------------------------
// Le plan Excel écrit « - » dans une case vide
const valeur = (v) => (/^[-–—]?$/.test(String(v ?? "").trim()) ? "" : String(v).trim());

export function ficheExcel(s) {
  return {
    cle: `e${s.id}`,
    idExcel: s.id,
    rangCoach: null,
    date: s.date_seance,
    discipline: s.discipline || "",
    dureeMin: s.duree_min || 0,
    distance: valeur(s.distance_cible),
    intensite: valeur(s.intensite),
    cible: "",
    moment: s.moment || "",
    contenu: s.contenu || "",
    nutrition: valeur(s.nutrition_consigne),
    arbitrage: "",
    statut: s.statut_excel || "À faire",
    rpe: s.rpe_reel || "",
    notes: s.notes || ""
  };
}

/** Séance du programme du coach (rang : sa place dans state.planActuel) et la même dans le plan Excel, pour son suivi. */
export function ficheCoach(s, rang, jumelle = null) {
  // Les anciens programmes n'ont que « volume », qui peut répéter la durée (« 3h ») : gardé s'il donne une distance
  const volume = valeur(s.volume);
  return {
    // Avec la date : après une nouvelle génération, le même rang désigne une autre séance
    cle: jumelle ? `e${jumelle.id}` : `c${rang}-${s.date_iso}`,
    idExcel: jumelle ? jumelle.id : null,
    rangCoach: rang,
    date: s.date_iso,
    discipline: s.discipline || "",
    dureeMin: s.duree_min || 0,
    distance: valeur(s.distance_cible) || (/\d\s*k?m\b/i.test(volume) || !s.duree_min ? volume : ""),
    intensite: valeur(s.intensite),
    cible: valeur(s.cible_cardio_allure),
    moment: s.moment || "",
    contenu: s.consignes || "",
    nutrition: valeur(s.nutrition),
    arbitrage: valeur(s.justification_ecart_excel),
    statut: jumelle?.statut_excel || "À faire",
    rpe: jumelle?.rpe_reel || "",
    notes: jumelle?.notes || ""
  };
}

export function estRepos(fiche) {
  return sportDe(fiche.discipline) === "repos";
}

/** « a_faire », « fait », « adapte », « annule », ou « autre » pour un statut inconnu écrit dans le fichier importé. */
export function etatSeance(statut) {
  const s = sansAccents(statut).trim();
  if (s === "" || s === "a faire") return "a_faire";
  if (s === "fait") return "fait";
  if (s.includes("adapt")) return "adapte";
  if (s.includes("annul")) return "annule";
  return "autre";
}

/** « Matin », « Soir, à la suite », ou texte vide si le moment est libre. */
export function texteMoment(moment) {
  const libelle = MOMENTS_JOURNEE[(moment || "").split(" ")[0]] || "";
  return libelle && moment.includes("à la suite") ? `${libelle}, à la suite` : libelle;
}

// ---------------------------------------------------------------------------
// Morceaux partagés
// ---------------------------------------------------------------------------
const MARQUES_STATUT = {
  fait: { texte: "✓ Fait", couleur: "text-emerald-300" },
  adapte: { texte: "Adapté", couleur: "text-amber-300" },
  annule: { texte: "Annulé", couleur: "text-rose-300" }
};

function htmlStatut(statut) {
  const etat = etatSeance(statut);
  if (etat === "a_faire") return "";
  const marque = MARQUES_STATUT[etat] || { texte: statut, couleur: "text-slate-300" };
  return `<span class="shrink-0 whitespace-nowrap text-[11px] font-semibold ${marque.couleur}">${escapeHtml(marque.texte)}</span>`;
}

function htmlChiffres(paires) {
  const lignes = paires.filter(([, v]) => v);
  if (!lignes.length) return "";
  return `<dl class="flex flex-wrap gap-x-8 gap-y-2.5">${lignes
    .map(
      ([nom, v]) =>
        `<div class="min-w-0"><dt class="text-[11px] text-slate-400">${nom}</dt><dd class="mt-0.5 text-sm font-semibold text-white">${escapeHtml(v)}</dd></div>`
    )
    .join("")}</dl>`;
}

// Repères de la séance mis en avant : l'œil retrouve l'échauffement, le corps et le retour au calme
const REPERE_ETAPE = /^([ÉE]chauffement|Corps(?: de (?:la )?séance)?|Retour au calme)(?=[\s:.,]|$)/i;

function htmlEtapes(lignes) {
  const texte = (l) => escapeHtml(l).replace(REPERE_ETAPE, '<strong class="font-semibold text-white">$1</strong>');
  if (lignes.length < 2) return `<p class="text-sm leading-relaxed text-slate-300">${lignes.map(texte).join("")}</p>`;
  return `<ul class="space-y-1.5 text-sm leading-relaxed text-slate-300">${lignes
    .map(
      (l) =>
        `<li class="flex gap-2.5"><span class="mt-[0.6rem] h-1 w-1 shrink-0 rounded-full bg-slate-500" aria-hidden="true"></span><span class="min-w-0">${texte(l)}</span></li>`
    )
    .join("")}</ul>`;
}

function htmlBloc(titre, contenu) {
  return `<section class="min-w-0"><h4 class="mb-1.5 text-[11px] font-semibold text-slate-400">${titre}</h4>${contenu}</section>`;
}

/** Durée changée par un garde-fou, après l'écriture de la séance. */
export const texteAjustement = (ajustement) => `Ajusté par l'application : ${ajustement}`;

/** Ce qui décrit la séance : chiffres (`chiffres`, choisis par l'appelant), déroulé, nutrition, ajustements, note. */
function htmlContenu(f, chiffres = []) {
  const { ajustements, etapes } = lireConsignes(f.contenu);
  const deroule = etapes.length ? htmlBloc("Déroulé", htmlEtapes(etapes)) : "";
  const nutrition = f.nutrition
    ? htmlBloc("Nutrition et consignes", `<p class="text-sm leading-relaxed text-slate-300">${escapeHtml(f.nutrition)}</p>`)
    : "";
  const changements = [...ajustements.map(texteAjustement), ...(f.arbitrage ? [`Arbitrage du coach : ${f.arbitrage}`] : [])];
  const suivi = [f.rpe ? `RPE ${f.rpe}` : "", f.notes].filter(Boolean).join(" • ");
  return `
    ${htmlChiffres(chiffres)}
    ${deroule && nutrition ? `<div class="grid gap-4 lg:grid-cols-[3fr_2fr] lg:gap-8">${deroule}${nutrition}</div>` : deroule || nutrition}
    ${changements.map((c) => `<p class="text-xs leading-relaxed text-violet-300">${escapeHtml(c)}</p>`).join("")}
    ${suivi ? `<p class="whitespace-pre-line text-xs leading-relaxed text-amber-200"><strong class="font-semibold">Ta note :</strong> ${escapeHtml(suivi)}</p>` : ""}`;
}

// ---------------------------------------------------------------------------
// Ordinateur : carte d'une séance dans le calendrier, puis son détail
// ---------------------------------------------------------------------------
// Carte étroite : « Séance clé — Seuil en 1 000 m » s'y lit « Clé Seuil en 1 000 m » ; le titre complet est dans le détail
function htmlTitreCourt(titre) {
  const cle = titre.startsWith("Séance clé")
    ? '<span class="mr-1 rounded bg-sky-500/15 px-1 text-[10px] font-semibold text-sky-300">Clé</span>'
    : "";
  return cle + escapeHtml(titre.split(" — ").slice(1).join(" — ") || titre);
}

export function htmlCarteSeance(f, choisie) {
  const { titre } = lireConsignes(f.contenu);
  const repos = estRepos(f);
  const annulee = etatSeance(f.statut) === "annule";
  const moment = texteMoment(f.moment);
  const statut = htmlStatut(f.statut);
  const sousTitre = repos ? "" : titre ? htmlTitreCourt(titre) : escapeHtml(f.intensite);
  return `
    <button type="button" id="seance-${f.idExcel}" onclick="ouvrirSeanceExcel(${f.idExcel})" aria-pressed="${choisie}"
      class="relative block w-full rounded-lg border py-2 pl-[0.8rem] pr-1.5 text-left transition hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 ${
        choisie ? "border-sky-400 bg-slate-800" : "border-slate-800 bg-slate-900"
      }">
      <span class="absolute bottom-2 left-[0.3rem] top-2 w-1 rounded-full ${traitSport(f.discipline)}" aria-hidden="true"></span>
      <span class="flex items-baseline justify-between gap-1.5 text-xs">
        <span class="truncate font-semibold ${repos ? "text-slate-400" : "text-white"} ${annulee ? "line-through opacity-60" : ""}">${escapeHtml(nomSport(f.discipline, true))}</span>
        <span class="shrink-0 font-semibold text-slate-200">${duree(f.dureeMin)}</span>
      </span>
      ${sousTitre ? `<span class="mt-0.5 line-clamp-2 text-[11px] leading-snug text-slate-400">${sousTitre}</span>` : ""}
      ${
        moment || statut
          ? `<span class="mt-0.5 flex items-baseline justify-between gap-1.5 text-[11px] text-slate-400"><span class="truncate">${escapeHtml(moment)}</span>${statut}</span>`
          : ""
      }
    </button>`;
}

function htmlChoixStatut(f) {
  const connu = STATUTS.includes(f.statut);
  const teintes = {
    fait: "border-emerald-500/50 text-emerald-300",
    adapte: "border-amber-500/50 text-amber-300",
    annule: "border-rose-500/50 text-rose-300"
  };
  return `
    <select id="statut-seance" aria-label="Statut de la séance" onchange="changerStatutSeanceExcel(${f.idExcel}, this.value)"
      class="h-9 cursor-pointer rounded-lg border bg-slate-950 px-2.5 text-xs font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 ${
        teintes[etatSeance(f.statut)] || "border-slate-700 text-slate-200"
      }">
      ${(connu ? STATUTS : [f.statut, ...STATUTS])
        .map((s) => `<option value="${escapeHtml(s)}" ${s === f.statut ? "selected" : ""}>${escapeHtml(s)}</option>`)
        .join("")}
    </select>`;
}

export function htmlDetailSeance(f) {
  const { titre } = lireConsignes(f.contenu);
  const moment = texteMoment(f.moment);
  return `
    <div class="flex items-start justify-between gap-6">
      <div class="flex min-w-0 flex-wrap items-start gap-x-10 gap-y-3">
      <div class="flex min-w-0 gap-3">
        <span class="w-1 shrink-0 self-stretch rounded-full ${traitSport(f.discipline)}" aria-hidden="true"></span>
        <div class="min-w-0">
          <p class="text-xs text-slate-400"><span class="inline-block first-letter:uppercase">${escapeHtml(dateLongue(f.date))}</span>${moment ? ` • ${escapeHtml(moment)}` : ""}</p>
          <h3 class="mt-0.5 text-base font-bold text-white">${escapeHtml(f.discipline)}${titre ? `<span class="ml-2 font-medium text-slate-300">${escapeHtml(titre)}</span>` : ""}</h3>
        </div>
      </div>
      ${htmlChiffres([["Durée", duree(f.dureeMin)], ["Distance", f.distance], ["Intensité", f.intensite]])}
      </div>
      <div class="flex shrink-0 items-center gap-2">
        ${htmlChoixStatut(f)}
        <button type="button" onclick="ouvrirModalNoteExcel(${f.idExcel})" class="inline-flex h-9 items-center gap-2 rounded-lg border border-slate-700 bg-slate-950 px-3 text-xs font-semibold text-slate-200 transition hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60">
          ${ICONE_NOTE}${f.rpe || f.notes ? "Modifier la note" : "Ajouter une note"}
        </button>
      </div>
    </div>
    ${htmlContenu(f)}`;
}

// ---------------------------------------------------------------------------
// Téléphone : ligne qui se déplie, boutons, liste par jour
// ---------------------------------------------------------------------------
/** Envoi vers la montre : possible pour une séance du coach qui a des étapes ; sinon la raison donnée par le serveur. */
export function envoiMontre(seance) {
  const sansEtapes = !seance || sportDe(seance.discipline) === "repos" || !seance.etapes_garmin?.length;
  if (sansEtapes) return { possible: false, raison: "" };
  // COROS ne reçoit que course, vélo et trail, d'aujourd'hui à J+90
  if (state.montre.marque === "coros" && seance.envoi_coros) return { possible: false, raison: seance.envoi_coros };
  return { possible: true, raison: "" };
}

const BOUTON =
  "inline-flex min-h-[2.75rem] flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-xl border px-2 text-sm font-semibold transition active:scale-[0.98] disabled:opacity-70";

function htmlActions(f) {
  const boutons = [];
  if (f.idExcel !== null) {
    const faite = etatSeance(f.statut) === "fait";
    boutons.push(`
      <button type="button" aria-pressed="${faite}" onclick="basculerSeanceFaite(${f.idExcel}, this)" class="${BOUTON} ${
        faite ? "border-emerald-400 bg-emerald-500 text-slate-950" : "border-emerald-500/50 bg-emerald-500/10 text-emerald-300"
      }">${ICONE_FAIT}Fait</button>`);
  }
  const envoi = envoiMontre(f.rangCoach === null ? null : state.planActuel[f.rangCoach]);
  if (envoi.possible) {
    boutons.push(`
      <button type="button" onclick="envoyerVersMontre(${f.rangCoach}, this)" class="${BOUTON} border-sky-500/50 bg-sky-500/10 text-sky-300">${ICONE_MONTRE}<span data-texte>Montre</span></button>`);
  }
  if (f.idExcel !== null) {
    boutons.push(`
      <button type="button" onclick="ouvrirModalNoteExcel(${f.idExcel})" class="${BOUTON} border-slate-700 bg-slate-950 text-slate-200">${ICONE_NOTE}Note</button>`);
  }
  if (!boutons.length && !envoi.raison) return "";
  return `
    ${boutons.length ? `<div class="flex flex-wrap gap-2 pt-1">${boutons.join("")}</div>` : ""}
    ${envoi.raison ? `<p class="text-xs text-slate-400">${escapeHtml(envoi.raison)}</p>` : ""}`;
}

/**
 * Ligne d'une séance : sport, durée et titre ; un appui montre le reste. `grande` : séance du jour, en gros.
 * Un choix de l'athlète (déplier, replier) l'emporte sur `ouverte` et survit au réaffichage.
 */
export function htmlLigneSeance(f, { ouverte = false, grande = false } = {}) {
  const { titre } = lireConsignes(f.contenu);
  const deplie = state.seancesDepliees.has(f.cle) ? state.seancesDepliees.get(f.cle) : ouverte;
  const annulee = etatSeance(f.statut) === "annule" ? "line-through opacity-60" : "";
  const temps = duree(f.dureeMin) || f.distance;
  const resume = [texteMoment(f.moment), titre || f.intensite].filter(Boolean).join(" • ");
  // Ce que la ligne dit déjà n'est pas répété une fois dépliée
  const distance = f.distance === temps ? "" : f.distance;
  const chiffres = [
    ["Distance", grande ? "" : distance],
    ["Intensité", titre ? f.intensite : ""],
    ["Cible", f.cible]
  ];
  const tete = grande
    ? `<span class="flex items-baseline justify-between gap-2"><span class="truncate text-sm font-semibold text-slate-200 ${annulee}">${escapeHtml(nomSport(f.discipline))}</span>${htmlStatut(f.statut)}</span>
       <span class="mt-0.5 flex flex-wrap items-baseline gap-x-3 text-2xl font-bold leading-tight text-white">${escapeHtml(temps)}${distance ? `<span class="text-base font-semibold text-slate-300">${escapeHtml(distance)}</span>` : ""}</span>`
    : `<span class="flex items-baseline gap-2"><span class="truncate text-sm font-semibold text-white ${annulee}">${escapeHtml(nomSport(f.discipline))}</span><span class="shrink-0 text-sm text-slate-300">${escapeHtml(temps)}</span><span class="ml-auto">${htmlStatut(f.statut)}</span></span>`;
  return `
    <details class="group" ${deplie ? "open" : ""}>
      <summary data-cle="${escapeHtml(f.cle)}" onclick="memoriserDepliage(this)" class="flex min-h-[3.25rem] cursor-pointer list-none items-center gap-3 py-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60 [&::-webkit-details-marker]:hidden">
        <span class="w-1 shrink-0 self-stretch rounded-full ${traitSport(f.discipline)}" aria-hidden="true"></span>
        <span class="min-w-0 flex-1">
          ${tete}
          ${resume ? `<span class="mt-0.5 block text-xs text-slate-400 ${grande ? "" : "truncate group-open:whitespace-normal"}">${escapeHtml(resume)}</span>` : ""}
        </span>
        ${ICONE_CHEVRON}
      </summary>
      <div class="space-y-3 pb-3 pl-4 pt-1">
        ${htmlContenu(f, chiffres)}
        ${htmlActions(f)}
      </div>
    </details>`;
}

/** Retient l'état choisi (au moment du clic, « open » vaut encore l'état d'avant). */
export function memoriserDepliage(entete) {
  state.seancesDepliees.set(entete.dataset.cle, !entete.parentElement.open);
}

/** Liste par jour : `jours` = [{ date, fiches, horsSemaine }] ; un jour sans séance s'affiche en repos. */
export function htmlAgenda(jours) {
  const auj = aujourdHuiIso();
  return `<ol class="divide-y divide-slate-800">${jours
    .map(({ date, fiches, horsSemaine }) => {
      const seances = fiches.filter((f) => !estRepos(f));
      const repos = fiches.filter(estRepos).map((f) => f.contenu).filter(Boolean).join(" ");
      const cEstAujourdhui = date === auj;
      return `
      <li class="flex gap-3 py-1.5">
        <div class="w-9 shrink-0 pt-2 text-center" title="${escapeHtml(dateLongue(date))}">
          <p class="text-[11px] ${cEstAujourdhui ? "font-semibold text-sky-300" : "text-slate-400"}">${jourCourt(date)}</p>
          <p class="text-lg font-bold leading-tight ${cEstAujourdhui ? "text-sky-300" : "text-white"}">${numeroJour(date)}</p>
          ${horsSemaine ? `<p class="text-[11px] text-slate-400">${dateCourte(date).split(" ")[1] || ""}</p>` : ""}
        </div>
        <div class="min-w-0 flex-1 divide-y divide-slate-800/60">
          ${
            seances.length
              ? seances.map((f) => htmlLigneSeance(f)).join("")
              : `<p class="flex min-h-[3.25rem] flex-col justify-center py-2 text-sm text-slate-400">Repos${repos ? `<span class="text-xs text-slate-500">${escapeHtml(repos)}</span>` : ""}</p>`
          }
        </div>
      </li>`;
    })
    .join("")}</ol>`;
}
