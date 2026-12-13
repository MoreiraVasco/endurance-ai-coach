export const JOURS_SEMAINE_FR = [
  "Lundi",
  "Mardi",
  "Mercredi",
  "Jeudi",
  "Vendredi",
  "Samedi",
  "Dimanche"
];

// Moments de la journée proposés pour chaque jour fixe (facultatif)
export const MOMENTS_JOURNEE = {
  matin: "Matin",
  midi: "Midi",
  soir: "Soir"
};

export const DISCIPLINES_JOURS_FIXES = [
  { key: "natation", label: "Natation" },
  { key: "velo", label: "Vélo" },
  { key: "course", label: "Course à pied" },
  { key: "renfo", label: "Renforcement" }
];

// État de forme déclaré avant la génération du training hebdomadaire
export const ETATS_FORME = {
  rien: "Rien à signaler",
  bien: "En forme",
  fatigue: "Fatigué(e)",
  malade: "Malade",
  blessure: "Blessé(e)"
};

// Objectifs intermédiaires (courses pendant la préparation) et niveau d'envie de performer
export const NIVEAUX_OBJECTIF = {
  1: "Pour le plaisir",
  2: "Bien performer",
  3: "Performance maximale"
};
export const SPORTS_OBJECTIF = {
  course: "Course à pied",
  velo: "Vélo",
  natation: "Natation",
  triathlon: "Triathlon / multisport"
};

export const state = {
  // Profils & seuils
  profilActuel: null,
  profilEntrainementActif: null,
  profilsEntrainement: [],
  profilObjectifEditionId: null,
  joursFixesTemp: {
    natation: [],
    velo: [],
    course: [],
    renfo: []
  },
  // { natation: { Lundi: "matin" } } : seulement les jours fixes dont le moment est choisi
  momentsFixesTemp: {},
  joursReposTemp: [],
  objectifsIntermediairesTemp: [],

  // Plan IA & activités
  planActuel: [],
  dernierEtatForme: null,
  dateDernierRapport: null,
  toutesActivites: [],
  activitesIgnorees: [],
  filtreHistoriqueActif: "all",
  seanceInspecteeId: null,

  // Musculation
  exercicesMuscu: [],
  muscuEditId: null,

  // Planning Excel
  planningExcelActuel: { actif: false },
  sousOngletExcelActif: "quotidien",
  modeVueQuotidienExcel: "grouped",
  ongletBrutExcelActif: 0,
  seanceExcelEnEditionId: null,

  // Montre synchronisée (garmin ou coros), état des connexions, suivi d'une connexion COROS en cours et
  // formulaire Garmin rouvert pour se reconnecter
  montre: { marque: "garmin", etat: null, erreur: null, suivi: null, formulaireGarmin: false },

  // Connexions saisies sur le site (fenêtre ⚙) : IA du coach (jamais une clé elle-même, seulement sa fin). ajout :
  // fournisseur choisi et modèles obtenus après vérification ; modification : IA dont on change le modèle
  connexions: { etat: null, erreur: null, ajout: { fournisseur: "gemini", liste: null }, modification: null },

  // Graphiques Chart.js & notifications
  chartInstance: null,
  macroVolumeChartInstance: null,
  efChartInstance: null,
  detailChartInstance: null,
  toastTimer: null
};