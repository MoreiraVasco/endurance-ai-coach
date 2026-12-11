// Guide de démarrage d'une nouvelle installation : clé du coach IA (Gemini), montre, objectif et seuils.
// Il s'ouvre au premier lancement tant que l'athlète ne l'a pas terminé. Chaque étape ouvre sa fenêtre de réglage ;
// le guide revient, étapes cochées, quand cette fenêtre se ferme. Il reste accessible depuis la fenêtre ⚙ Connexions.
import * as api from "./api.js";
import { afficherToast } from "./main.js";
import { fermerModalConnexions, ouvrirModalConnexions } from "./ui_connexions.js";
import { ouvrirModalMontre } from "./ui_montre.js";
import { ouvrirModalObjectif, ouvrirModalProfil } from "./ui_profile.js";

const svg = (chemins, classe = "h-4 w-4") =>
  `<svg class="${classe}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${chemins}</svg>`;

const ETAPES = [
  {
    id: "gemini",
    titre: "Clé du coach IA",
    texte: "Gratuite : crée-la sur Google AI Studio, puis colle-la ici.",
    couleur: "border-violet-500/25 bg-violet-500/10 text-violet-300",
    icone: svg('<path d="m15.5 7.5 2.3 2.3a1 1 0 0 0 1.4 0l2.1-2.1a1 1 0 0 0 0-1.4L19 4"/><path d="m21 2-9.6 9.6"/><circle cx="7.5" cy="15.5" r="5.5"/>'),
    ouvrir: () => ouvrirModalConnexions()
  },
  {
    id: "montre",
    titre: "Ta montre",
    texte: "Garmin ou COROS : tes séances, ton sommeil et ta récupération.",
    couleur: "border-sky-500/25 bg-sky-500/10 text-sky-300",
    icone: svg('<circle cx="12" cy="12" r="6"/><path d="M12 10v2l1 1"/><path d="m16.13 7.66-.81-4.05a2 2 0 0 0-2-1.61h-2.68a2 2 0 0 0-2 1.61l-.78 4.05"/><path d="m7.88 16.36.8 4a2 2 0 0 0 2 1.61h2.72a2 2 0 0 0 2-1.61l.81-4.05"/>'),
    ouvrir: () => ouvrirModalMontre()
  },
  {
    id: "objectif",
    titre: "Ton objectif",
    texte: "Course visée, volume par semaine et jours d'entraînement.",
    couleur: "border-cyan-500/25 bg-cyan-500/10 text-cyan-300",
    icone: svg('<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>'),
    ouvrir: () => ouvrirModalObjectif()
  },
  {
    id: "seuils",
    titre: "Tes seuils",
    texte: "FTP, allures et plafond cardiaque, si tu les connais.",
    facultatif: true,
    couleur: "border-amber-500/25 bg-amber-500/10 text-amber-300",
    icone: svg('<path d="m12 14 4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/>'),
    ouvrir: () => ouvrirModalProfil()
  }
];

// Fenêtres de réglage ouvertes depuis le guide (l'une peut en ouvrir une autre, ex. Connexions → Montre)
const FENETRES_REGLAGES = ["connexions-modal", "montre-modal", "objectif-modal", "profil-modal"];

let etapesFaites = {};
let observateur = null;
let verification = null;

// Au chargement : ouvre le guide sur une installation neuve. Renvoie true s'il est affiché.
export async function initialiserAccueil() {
  try {
    const etat = await api.apiLireAccueil();
    etapesFaites = etat.etapes || {};
    if (!etat.afficher) return false;
  } catch {
    return false; // guide indisponible : l'application fonctionne sans
  }
  afficherGuide();
  return true;
}

export async function ouvrirGuideDemarrage() {
  fermerModalConnexions();
  afficherGuide();
  await rafraichirEtapes();
}

export function fermerGuideDemarrage() {
  arreterSurveillance();
  document.getElementById("accueil-modal")?.classList.add("hidden");
}

export async function terminerGuideDemarrage(btn) {
  if (btn) btn.disabled = true;
  try {
    await api.apiTerminerAccueil();
    afficherToast("Le guide reste accessible depuis ⚙ Connexions.", "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
  fermerGuideDemarrage();
}

export function ouvrirEtapeGuide(id) {
  const etape = ETAPES.find((e) => e.id === id);
  if (!etape) return;
  document.getElementById("accueil-modal")?.classList.add("hidden");
  etape.ouvrir();
  surveillerRetour();
}

function afficherGuide() {
  document.getElementById("accueil-modal")?.classList.remove("hidden");
  renderGuide();
}

async function rafraichirEtapes() {
  try {
    etapesFaites = (await api.apiLireAccueil()).etapes || {};
  } catch {
    // garde l'état déjà connu
  }
  renderGuide();
}

// Le guide revient quand plus aucune fenêtre de réglage n'est ouverte
function surveillerRetour() {
  arreterSurveillance();
  const fenetres = FENETRES_REGLAGES.map((id) => document.getElementById(id)).filter(Boolean);
  observateur = new MutationObserver(() => {
    clearTimeout(verification);
    verification = setTimeout(() => {
      if (fenetres.some((f) => !f.classList.contains("hidden"))) return;
      arreterSurveillance();
      afficherGuide();
      rafraichirEtapes();
    }, 80);
  });
  fenetres.forEach((f) => observateur.observe(f, { attributes: true, attributeFilter: ["class"] }));
}

function arreterSurveillance() {
  clearTimeout(verification);
  observateur?.disconnect();
  observateur = null;
}

function ligneEtape(etape) {
  const fait = Boolean(etapesFaites[etape.id]);
  const statut = fait
    ? `<span class="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-300">${svg('<path d="M20 6 9 17l-5-5"/>', "h-3.5 w-3.5")}Fait</span>`
    : etape.facultatif
      ? `<span class="text-[11px] text-slate-500">Facultatif</span>`
      : "";
  return `
    <li>
      <button type="button" onclick="ouvrirEtapeGuide('${etape.id}')" class="group flex w-full items-center gap-3 rounded-xl border ${fait ? "border-emerald-500/25" : "border-slate-800"} bg-slate-950/60 px-3 py-2.5 text-left transition hover:border-slate-600 hover:bg-slate-800/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60">
        <span class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border ${etape.couleur}">${etape.icone}</span>
        <span class="min-w-0 flex-1">
          <span class="block text-sm font-semibold text-slate-100">${etape.titre}</span>
          <span class="block text-[11px] leading-snug text-slate-400">${etape.texte}</span>
        </span>
        ${statut}
        ${svg('<path d="m9 18 6-6-6-6"/>', "h-4 w-4 shrink-0 text-slate-500 transition group-hover:text-slate-300")}
      </button>
    </li>`;
}

function renderGuide() {
  const zone = document.getElementById("accueil-contenu");
  if (!zone) return;
  const essentielles = ETAPES.filter((e) => !e.facultatif);
  const nbFaites = essentielles.filter((e) => etapesFaites[e.id]).length;
  const toutFait = nbFaites === essentielles.length;
  zone.innerHTML = `
    <div class="flex items-start justify-between gap-3">
      <div class="flex min-w-0 items-center gap-3">
        <span class="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-sky-400 to-indigo-500 text-white shadow-lg shadow-sky-500/20 ring-1 ring-inset ring-white/20">${svg('<path d="M2 12h4l3-8 6 16 3-8h4"/>', "h-5 w-5")}</span>
        <div class="min-w-0">
          <h2 id="accueil-titre" class="text-base font-bold text-white">Bienvenue dans Endurance AI Coach</h2>
          <p class="text-xs text-slate-400">${nbFaites} sur ${essentielles.length} étapes faites</p>
        </div>
      </div>
      <button type="button" onclick="fermerGuideDemarrage()" aria-label="Fermer" title="Fermer : le guide reviendra au prochain lancement" class="shrink-0 rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/60">${svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>')}</button>
    </div>
    <p class="text-sm leading-relaxed text-slate-300">Quelques réglages pour que le coach IA prépare des séances à ta mesure. Clique sur une étape pour la faire.</p>
    <ol class="space-y-2">${ETAPES.map(ligneEtape).join("")}</ol>
    <div class="flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 pt-4">
      <p class="text-[11px] text-slate-500">Tu pourras revenir à ce guide depuis ⚙ Connexions.</p>
      <button type="button" onclick="terminerGuideDemarrage(this)" class="ml-auto inline-flex h-9 items-center justify-center rounded-lg bg-gradient-to-b from-sky-400 to-sky-500 px-4 text-xs font-bold text-slate-950 shadow-lg shadow-sky-500/20 transition hover:from-sky-300 hover:to-sky-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:opacity-60">${toutFait ? "C'est parti" : "Terminer"}</button>
    </div>`;
}
