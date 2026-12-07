export const JOURS_SEMAINE_FR = [
  "Lundi",
  "Mardi",
  "Mercredi",
  "Jeudi",
  "Vendredi",
  "Samedi",
  "Dimanche"
];

export const DISCIPLINES_JOURS_FIXES = [
  { key: "natation", label: "Natation" },
  { key: "velo", label: "Vélo" },
  { key: "course", label: "Course à pied" },
  { key: "renfo", label: "Renforcement" }
];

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
  joursReposTemp: [],

  // Plan IA & activités
  planActuel: [],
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

  // Graphiques Chart.js & notifications
  chartInstance: null,
  macroVolumeChartInstance: null,
  efChartInstance: null,
  detailChartInstance: null,
  toastTimer: null
};