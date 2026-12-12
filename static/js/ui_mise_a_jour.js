// Avertissement de mise à jour du programme Windows installé : une version plus récente est publiée sur GitHub.
// « Mettre à jour » télécharge l'installateur puis ferme l'application, qui se rouvre une fois la mise à jour faite.
// Ailleurs (mode développement, serveur Linux), le serveur ne vérifie rien : aucun bandeau.
import * as api from "./api.js";
import { afficherToast, escapeHtml } from "./main.js";

const CLE_MASQUEE = "mise-a-jour-masquee";
let nouvelle = null;

const svg = (chemins, classe = "h-4 w-4") =>
  `<svg class="${classe}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${chemins}</svg>`;

export async function verifierMiseAJour() {
  let etat;
  try {
    etat = await api.apiLireMiseAJour();
  } catch {
    return; // vérification facultative : jamais d'erreur affichée
  }
  if (!etat?.disponible || !etat.nouvelle) return;
  nouvelle = etat.nouvelle;
  try {
    if (sessionStorage.getItem(CLE_MASQUEE) === nouvelle.version) return;
  } catch {
    // stockage de session indisponible : le bandeau s'affiche
  }
  renderBandeau(etat.version_actuelle);
}

function renderBandeau(versionActuelle) {
  const zone = document.getElementById("maj-bandeau");
  if (!zone || !nouvelle) return;
  const nouveautes = nouvelle.page
    ? ` · <a href="${escapeHtml(nouvelle.page)}" target="_blank" rel="noopener noreferrer" class="underline decoration-sky-400/50 underline-offset-2 hover:text-white">Nouveautés</a>`
    : "";
  zone.innerHTML = `
    <div class="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-sky-500/30 bg-sky-500/10 px-3.5 py-2.5">
      <span class="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-sky-500/15 text-sky-300">${svg('<path d="M12 17V3"/><path d="m6 11 6 6 6-6"/><path d="M19 21H5"/>')}</span>
      <p id="maj-texte" class="min-w-0 flex-1 text-xs text-sky-100"><span class="font-semibold">Nouvelle version ${escapeHtml(nouvelle.version)} disponible</span> <span class="text-sky-200/70">(tu as la ${escapeHtml(versionActuelle)})</span>${nouveautes}</p>
      <div id="maj-actions" class="ml-auto flex items-center gap-1.5">
        <button type="button" onclick="installerMiseAJour(this)" class="inline-flex h-8 items-center rounded-lg bg-sky-500 px-3 text-xs font-bold text-slate-950 transition hover:bg-sky-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:opacity-60">Mettre à jour</button>
        <button type="button" onclick="masquerMiseAJour()" aria-label="Plus tard" title="Plus tard : le bandeau reviendra au prochain lancement" class="rounded-lg p-1.5 text-sky-200/70 transition hover:bg-sky-500/15 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-300">${svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>')}</button>
      </div>
    </div>`;
  zone.hidden = false;
}

export async function installerMiseAJour(btn) {
  if (!nouvelle) return;
  const pont = window.pywebview?.api;
  if (!pont?.installer_mise_a_jour || !nouvelle.telechargement) {
    // Sans fenêtre dédiée (navigateur) ou sans installateur joint : page de la nouvelle version
    if (!nouvelle.page) return;
    if (pont?.ouvrir_lien) pont.ouvrir_lien(nouvelle.page).catch(() => {});
    else window.open(nouvelle.page, "_blank", "noopener");
    return;
  }
  if (btn) {
    btn.disabled = true;
    btn.innerText = "Téléchargement...";
  }
  let reponse;
  try {
    reponse = await window.pywebview.api.installer_mise_a_jour();
  } catch (e) {
    reponse = { ok: false, message: `Mise à jour impossible : ${e?.message || e}` };
  }
  if (reponse?.ok) {
    const texte = document.getElementById("maj-texte");
    if (texte) {
      texte.textContent = `Installation de la version ${nouvelle.version} : l'application se ferme puis se rouvre toute seule.`;
    }
    document.getElementById("maj-actions")?.remove();
    return;
  }
  afficherToast(reponse?.message || "Mise à jour impossible : réessaie plus tard.", "error", true);
  if (btn) {
    btn.disabled = false;
    btn.innerText = "Mettre à jour";
  }
}

export function masquerMiseAJour() {
  try {
    if (nouvelle) sessionStorage.setItem(CLE_MASQUEE, nouvelle.version);
  } catch {
    // sans stockage de session, le bandeau reviendra au prochain chargement
  }
  const zone = document.getElementById("maj-bandeau");
  if (zone) zone.hidden = true;
}
