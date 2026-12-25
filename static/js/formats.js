// Mise en forme des dates, des durées, des sports et des consignes. Aucun accès à la page : ces fonctions servent au
// calendrier du plan Excel (ui_calendrier.js), à l'écran du jour (ui_aujourdhui.js) et aux séances (ui_seance.js).

const INSECABLE = "\u00a0";
const JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];
const MOIS = [
  "janvier", "février", "mars", "avril", "mai", "juin",
  "juillet", "août", "septembre", "octobre", "novembre", "décembre"
];
const MOIS_COURTS = [
  "janv.", "févr.", "mars", "avr.", "mai", "juin",
  "juil.", "août", "sept.", "oct.", "nov.", "déc."
];

// ---------------------------------------------------------------------------
// Dates : « AAAA-MM-JJ », comprises comme des jours locaux (jamais en heure universelle, qui décalerait d'un jour)
// ---------------------------------------------------------------------------
/** Date à midi, heure locale ; null si le texte n'est pas une date. */
function versDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ""));
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12);
  return Number.isNaN(d.getTime()) ? null : d;
}

function versIso(date) {
  const deux = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${deux(date.getMonth() + 1)}-${deux(date.getDate())}`;
}

export function aujourdHuiIso() {
  return versIso(new Date());
}

export function ajouterJours(iso, nombre) {
  const d = versDate(iso);
  if (!d) return "";
  d.setDate(d.getDate() + nombre);
  return versIso(d);
}

/** Rang du jour dans la semaine : 0 pour lundi, 6 pour dimanche, -1 si la date est illisible. */
function indexJour(iso) {
  const d = versDate(iso);
  return d ? (d.getDay() + 6) % 7 : -1;
}

export function lundiDe(iso) {
  const rang = indexJour(iso);
  return rang < 0 ? "" : ajouterJours(iso, -rang);
}

const jourDuMois = (d) => (d.getDate() === 1 ? "1er" : String(d.getDate()));

/** « vendredi 25 décembre » */
export function dateLongue(iso) {
  const d = versDate(iso);
  return d ? `${JOURS[indexJour(iso)]} ${jourDuMois(d)} ${MOIS[d.getMonth()]}` : "";
}

/** « 25 déc. » */
export function dateCourte(iso) {
  const d = versDate(iso);
  return d ? `${jourDuMois(d)} ${MOIS_COURTS[d.getMonth()]}` : "";
}

/** « Ven » */
export function jourCourt(iso) {
  const rang = indexJour(iso);
  return rang < 0 ? "" : JOURS[rang].charAt(0).toUpperCase() + JOURS[rang].slice(1, 3);
}

/** « 25 » */
export function numeroJour(iso) {
  const d = versDate(iso);
  return d ? String(d.getDate()) : "";
}

/** « 21 – 27 décembre », ou « 28 déc. – 3 janv. » à cheval sur deux mois */
export function periode(debut, fin) {
  const a = versDate(debut);
  const b = versDate(fin);
  if (!a || !b) return [debut, fin].filter(Boolean).join(" – ");
  if (a.getMonth() === b.getMonth() && a.getFullYear() === b.getFullYear()) {
    return `${jourDuMois(a)} – ${jourDuMois(b)} ${MOIS[b.getMonth()]}`;
  }
  return `${dateCourte(debut)} – ${dateCourte(fin)}`;
}

// ---------------------------------------------------------------------------
// Durées
// ---------------------------------------------------------------------------
/** « 55 min », « 1 h 35 », « 2 h » ; texte vide si la durée manque ou vaut zéro. */
export function duree(minutes) {
  const total = Math.round(Number(minutes) || 0);
  if (total <= 0) return "";
  if (total < 60) return `${total}${INSECABLE}min`;
  const reste = total % 60;
  const heures = `${Math.floor(total / 60)}${INSECABLE}h`;
  return reste ? `${heures}${INSECABLE}${String(reste).padStart(2, "0")}` : heures;
}

// ---------------------------------------------------------------------------
// Sports : mêmes clés et mêmes règles que canoniser_discipline (core/utils.py), qui relie les séances côté serveur
// ---------------------------------------------------------------------------
export function sansAccents(texte) {
  return String(texte || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
}

export function sportDe(discipline) {
  const s = sansAccents(discipline);
  const contient = (...mots) => mots.some((m) => s.includes(m));
  if (s.includes("repos") || s === "off") return "repos";
  if (contient("competition", "course objectif")) return "competition";
  if (contient("brick", "enchainement") || (s.includes("velo") && contient("course", "cap"))) return "brick";
  if (contient("nat", "swim", "piscine", "eau")) return "natation";
  if (contient("velo", "cycl", "bike", "ride", "home")) return "velo";
  if (contient("cap", "course", "run", "trail", "tapis", "footing")) return "course";
  if (contient("musc", "renf", "strength", "ppg", "gainage")) return "renfo";
  return "autre";
}

/** Vrai le jour d'une course visée : la compétition principale ou un objectif intermédiaire. */
export function estJourDeCourse(discipline) {
  return /objectif|competition/.test(sansAccents(discipline));
}

// Nom court et couleur de chaque sport ; ce sont les couleurs des pastilles de l'application (styleBadgeDiscipline)
export const SPORTS = {
  natation: { nom: "Natation", trait: "bg-emerald-400" },
  velo: { nom: "Vélo", trait: "bg-amber-400" },
  course: { nom: "Course à pied", trait: "bg-sky-400" },
  renfo: { nom: "Renfo", trait: "bg-purple-400" },
  brick: { nom: "Enchaînement", trait: "bg-amber-400" },
  competition: { nom: "Compétition", trait: "bg-rose-400" },
  repos: { nom: "Repos", trait: "bg-slate-600" },
  autre: { nom: "", trait: "bg-slate-400" }
};

/**
 * Nom à afficher : « Compétition (Triathlon longue distance…) » devient « Compétition ». `court` : pour les cartes du
 * calendrier, où « Course à pied » ne laisse pas de place à la durée.
 */
export function nomSport(discipline, court = false) {
  const sport = sportDe(discipline);
  if (sport === "course" && estJourDeCourse(discipline)) return "Course objectif";
  if (sport === "course" && court) return "Course";
  return SPORTS[sport].nom || String(discipline || "Séance");
}

export function traitSport(discipline) {
  return estJourDeCourse(discipline) ? SPORTS.competition.trait : SPORTS[sportDe(discipline)].trait;
}

// ---------------------------------------------------------------------------
// Phases du plan : regroupées par grande période pour la frise des semaines
// ---------------------------------------------------------------------------
/** « Base », « Développement »… ; texte vide pour une semaine allégée, qui appartient à la période où elle tombe. */
export function periodeDePhase(phase) {
  const p = sansAccents(phase);
  if (/affut|taper/.test(p)) return "Affûtage et course";
  if (/spec/.test(p)) return "Spécifique";
  if (/compet|course/.test(p)) return "Affûtage et course";
  if (/transition/.test(p)) return "Transition";
  if (/assim|recup|allege|decharge/.test(p)) return "";
  if (/dev|build/.test(p)) return "Développement";
  if (/base/.test(p)) return "Base";
  return String(phase || "").trim();
}

// ---------------------------------------------------------------------------
// Consignes d'une séance : une ligne par étape
// ---------------------------------------------------------------------------
// Un point suivi d'une majuscule ou d'un chiffre termine une étape, sauf après une abréviation : « env. 148 bpm »
// partout, « FC max. 150 » seulement devant un chiffre (« 90 % FC max. Puis… » termine bien une étape)
const ABREVIATION = /(?:^|[\s(])(?:env|moy|approx|ex|cf|vs)\.$/i;
const ABREVIATION_AVANT_CHIFFRE = /(?:^|[\s(])(?:max|etc|n|p)\.$/i;

// Textes entre crochets écrits en tête des consignes par le serveur : une note quand un garde-fou a changé la durée
// (garde_fous.py, garde_fous_charge.py), puis le titre de la séance (strategie_blocs.py)
const NOTE_GARDE_FOU = /^\[(?:Volume de la semaine|Plafond profil)\]\s*(.+?\.)(?:\s+|$)/;
const TITRE_SEANCE = /^\[((?:Séance clé|Entretien|Test|Veille|Lendemain)[^\]]*)\]\s*/;

/**
 * Découpe « Échauffement 400 m souple. Corps : 3 x 400 m. Retour au calme. » en étapes, comme les puces « • » de la
 * trame sans IA. Le texte n'est pas modifié : seuls des retours à la ligne sont ajoutés.
 */
export function etapes(contenu) {
  const texte = String(contenu || "").trim();
  if (!texte) return [];
  const morceaux = [];
  for (const ligne of texte.split(/\r?\n|\s+•\s+/)) {
    let debut = 0;
    const fin = /[.!?]\s+(?=[A-ZÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŒ0-9])/g;
    let trouve;
    while ((trouve = fin.exec(ligne)) !== null) {
      const jusquIci = ligne.slice(debut, trouve.index + 1);
      if (ABREVIATION.test(jusquIci)) continue;
      if (/[0-9]/.test(ligne[fin.lastIndex]) && ABREVIATION_AVANT_CHIFFRE.test(jusquIci)) continue;
      morceaux.push(jusquIci);
      debut = fin.lastIndex;
    }
    morceaux.push(ligne.slice(debut));
  }
  return morceaux.map((m) => m.trim()).filter(Boolean);
}

/**
 * Consignes prêtes à lire : le titre (« Séance clé — Seuil »), les changements de durée décidés par les garde-fous, puis
 * le déroulé, d'un bloc (`texte`) et étape par étape. Titre et ajustements sont vides si les consignes n'en donnent pas.
 */
export function lireConsignes(contenu) {
  let texte = String(contenu || "").trim();
  const ajustements = [];
  let note;
  while ((note = NOTE_GARDE_FOU.exec(texte)) !== null) {
    ajustements.push(note[1]);
    texte = texte.slice(note[0].length);
  }
  const titre = TITRE_SEANCE.exec(texte);
  if (titre) texte = texte.slice(titre[0].length);
  return { titre: titre ? titre[1].trim() : "", ajustements, texte, etapes: etapes(texte) };
}
