// Connexions saisies depuis le site (fenêtre ⚙) : clés API Gemini du coach IA et résumé de la montre connectée.
// Plusieurs clés nommées peuvent être enregistrées ; une seule est utilisée à la fois (« Utiliser » pour passer de
// l'une à l'autre). Chaque clé est vérifiée auprès de Google puis enregistrée sur ce PC, chiffrée avec le compte
// Windows : le serveur ne renvoie jamais une clé, seulement ses 4 derniers caractères. Le compte de la montre se
// connecte dans la fenêtre ⌚.
import { state } from "./state.js";
import * as api from "./api.js";
import { afficherToast, escapeHtml, formaterDateFr } from "./main.js";
import {
  chargerEtatMontre,
  montreAConnecter,
  nomMarqueMontre,
  ouvrirModalMontre,
  rendreEnConservantSaisies
} from "./ui_montre.js";

const LIEN_CLE_GEMINI = "https://aistudio.google.com/apikey";
const CLE_PROPOSITION_SESSION = "connexions-proposees";

const STYLE_BOUTON = "px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition";
const STYLE_PRINCIPAL = "bg-sky-500 hover:bg-sky-400 text-slate-950 border-sky-400";
const STYLE_SECONDAIRE = "bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-600";
const STYLE_DANGER = "bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border-rose-500/40";

export async function chargerConnexions() {
  try {
    state.connexions.etat = await api.apiGetConnexions();
    state.connexions.erreur = null;
  } catch (e) {
    state.connexions.erreur = e.message;
  }
  majAlerteConnexions();
  renderModalConnexions();
  return state.connexions.etat;
}

function clesGemini() {
  return state.connexions.etat?.gemini?.cles || [];
}

function cleParId(idCle) {
  return clesGemini().find((c) => c.id === idCle) || null;
}

function appliquerEtatConnexions(data) {
  if (!data?.gemini) return;
  state.connexions.etat = { gemini: data.gemini };
  state.connexions.erreur = null;
  majAlerteConnexions();
  renderModalConnexions();
}

// Pastille sur le bouton ⚙ tant qu'aucune clé Gemini n'est disponible ; l'infobulle nomme la clé utilisée
function majAlerteConnexions() {
  const g = state.connexions.etat?.gemini;
  const manque = g ? !g.configuree : false;
  document.getElementById("connexions-alerte")?.classList.toggle("hidden", !manque);
  const bouton = document.getElementById("btn-connexions");
  if (!bouton) return;
  const active = clesGemini().find((c) => c.active);
  if (manque) {
    bouton.title = "Clé API Gemini à ajouter pour utiliser le coach IA";
  } else if (active) {
    bouton.title = `Clé API Gemini utilisée : « ${active.nom} » (clés et compte de la montre)`;
  } else if (g?.source === "env") {
    bouton.title = "Clé API Gemini du fichier .env utilisée (clés et compte de la montre)";
  } else {
    bouton.title = "Clés API Gemini du coach IA et compte de la montre";
  }
}

// Premier lancement sans clé : la fenêtre s'ouvre une fois par session du navigateur
export async function initialiserConnexions() {
  const etat = await chargerConnexions();
  if (!etat || etat.gemini?.configuree) return;
  try {
    if (sessionStorage.getItem(CLE_PROPOSITION_SESSION)) return;
    sessionStorage.setItem(CLE_PROPOSITION_SESSION, "1");
  } catch {
    // stockage de session indisponible : la fenêtre s'ouvre quand même
  }
  ouvrirModalConnexions();
}

export async function ouvrirModalConnexions() {
  document.getElementById("connexions-modal")?.classList.remove("hidden");
  renderModalConnexions();
  await Promise.all([chargerConnexions(), chargerEtatMontre()]);
  renderModalConnexions();
}

export function fermerModalConnexions() {
  document.getElementById("connexions-modal")?.classList.add("hidden");
}

// Avant une génération IA : sans clé, la fenêtre ⚙ s'ouvre au lieu d'un appel voué à l'échec
export async function exigerCleGemini() {
  const etat = state.connexions.etat || (await chargerConnexions());
  if (!etat || etat.gemini?.configuree) return true; // état inconnu : le serveur tranchera
  afficherToast("Ajoute ta clé API Gemini pour utiliser le coach IA.", "info");
  ouvrirModalConnexions();
  return false;
}

// Erreur du serveur qui signale une connexion manquante ou refusée : la bonne fenêtre s'ouvre
export function ouvrirFenetreSelonErreur(message = "") {
  const texte = String(message || "");
  if (texte.includes("Clé API Gemini")) {
    ouvrirModalConnexions();
    return true;
  }
  if (texte.includes("fenêtre ⌚")) {
    ouvrirModalMontre();
    return true;
  }
  return false;
}

function ligne(etat, texte) {
  const couleur = { ok: "text-emerald-300", attention: "text-amber-300", info: "text-sky-300" }[etat] || "text-slate-300";
  return `<p class="text-xs ${couleur} flex items-start gap-1.5"><span aria-hidden="true">●</span><span>${texte}</span></p>`;
}

function bouton(action, libelle, style, { idCle = "", titre = "" } = {}) {
  const donnee = idCle ? ` data-id="${escapeHtml(idCle)}"` : "";
  const infobulle = titre ? ` title="${escapeHtml(titre)}"` : "";
  return `<button type="button"${donnee}${infobulle} onclick="${action}" class="${STYLE_BOUTON} ${style}">${libelle}</button>`;
}

function apercuHtml(apercu) {
  return apercu ? ` <span class="font-mono text-slate-400">(${escapeHtml(apercu)})</span>` : "";
}

function etatGemini(g) {
  const active = (g.cles || []).find((c) => c.active);
  if (g.source === "application" && active) {
    return ligne("ok", `Clé utilisée : « ${escapeHtml(active.nom)} »${apercuHtml(active.apercu)}`);
  }
  if (g.source === "env") {
    return ligne("info", `Clé utilisée : celle du fichier .env${apercuHtml(g.apercu)}`);
  }
  return ligne("attention", "Aucune clé : le coach IA ne peut pas générer de plan.");
}

function ligneCle(c) {
  const date = c.ajoutee_le ? ` • ajoutée le ${escapeHtml(formaterDateFr(c.ajoutee_le))}` : "";
  const choix = c.active
    ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/40">Utilisée</span>`
    : bouton("utiliserCleGemini(this.dataset.id, this)", "Utiliser", STYLE_PRINCIPAL, {
        idCle: c.id,
        titre: "Passer sur cette clé pour les prochaines générations"
      });
  return `
    <li class="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 ${c.active ? "border-emerald-500/40 bg-emerald-500/5" : "border-slate-800 bg-slate-900/60"}">
      <div class="min-w-0">
        <p class="text-xs font-semibold text-slate-100 truncate">${escapeHtml(c.nom)}</p>
        <p class="text-[11px] text-slate-500"><span class="font-mono">${escapeHtml(c.apercu)}</span>${date}</p>
      </div>
      <div class="flex flex-wrap items-center gap-1.5">
        ${choix}
        ${bouton("renommerCleGemini(this.dataset.id)", "Renommer", STYLE_SECONDAIRE, { idCle: c.id })}
        ${bouton("supprimerCleGemini(this.dataset.id, this)", "Supprimer", STYLE_DANGER, { idCle: c.id })}
      </div>
    </li>`;
}

// Clé GEMINI_API_KEY d'un fichier .env : la reprendre dans la liste permet de supprimer le fichier
function blocEnv(g) {
  const env = g.env || {};
  if (!env.presente) return "";
  if (env.importee) {
    return `<p class="text-[11px] text-slate-500">La clé du fichier .env${apercuHtml(env.apercu)} est dans la liste : tu peux la retirer du fichier .env.</p>`;
  }
  const texte =
    g.source === "env"
      ? "ajoute-la à la liste pour pouvoir supprimer le fichier .env et passer d'une clé à l'autre."
      : "elle ne sert plus, les clés de la liste passent avant. Ajoute-la à la liste pour pouvoir y revenir, puis retire-la du fichier .env.";
  return `
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-500/30 bg-sky-500/5 px-3 py-2">
      <p class="text-[11px] text-slate-400 flex-1 min-w-[12rem]">Clé du fichier .env${apercuHtml(env.apercu)} : ${texte}</p>
      ${bouton("importerCleEnv(this)", "Ajouter à la liste", STYLE_SECONDAIRE)}
    </div>`;
}

function formulaireAjout(g) {
  const nb = (g.cles || []).length;
  const max = g.nb_cles_max || 10;
  if (nb >= max) {
    return `<p class="text-[11px] text-slate-500">${max} clés au maximum : supprime une clé dont tu ne te sers plus pour en ajouter une autre.</p>`;
  }
  return `
    <form onsubmit="event.preventDefault(); ajouterCleGemini(this)" class="space-y-2" autocomplete="off">
      <p class="text-[11px] text-slate-400">${nb ? "Ajouter une autre clé" : "Colle ta clé API Gemini"}</p>
      <div class="flex flex-col sm:flex-row gap-2">
        <input type="text" id="connexions-nom-cle" maxlength="40" autocomplete="off" spellcheck="false" placeholder="Nom (facultatif)" aria-label="Nom de la clé"
          class="sm:w-40 bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100" />
        <div class="relative flex-1">
          <input type="password" id="connexions-cle-gemini" autocomplete="off" spellcheck="false" autocapitalize="off" placeholder="AIza..." aria-label="Clé API Gemini"
            class="w-full bg-slate-950 border border-slate-700 rounded-lg pl-3 pr-16 py-2 text-xs text-slate-100 font-mono" />
          <button type="button" onclick="basculerAffichageCle(this)" class="absolute right-1.5 top-1/2 -translate-y-1/2 px-2 py-0.5 rounded text-[10px] text-slate-400 hover:text-slate-200 hover:bg-slate-800">Afficher</button>
        </div>
        <button type="submit" class="shrink-0 px-3 py-2 rounded-lg text-xs font-semibold bg-sky-500 hover:bg-sky-400 text-slate-950 transition">${nb ? "Vérifier et ajouter" : "Vérifier et enregistrer"}</button>
      </div>
    </form>`;
}

function carteGemini(g) {
  const cles = g.cles || [];
  const liste = cles.length
    ? `<ul class="space-y-1.5">${cles.map(ligneCle).join("")}</ul>`
    : "";
  return `
    <div class="rounded-xl border ${g.configuree ? "border-slate-800 bg-slate-950/60" : "border-amber-500/40 bg-amber-500/5"} p-4 space-y-3">
      <div class="flex items-center justify-between gap-2">
        <h3 class="text-sm font-bold text-white">Clés API Gemini <span class="text-xs font-normal text-slate-400">• coach IA</span></h3>
        ${g.configuree ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/40">Prête</span>` : ""}
      </div>
      ${etatGemini(g)}
      ${liste}
      ${blocEnv(g)}
      ${formulaireAjout(g)}
      <p class="text-[11px] text-slate-500">Une seule clé sert à la fois : « Utiliser » passe sur une autre dès la génération suivante. Clé gratuite : <a href="${LIEN_CLE_GEMINI}" target="_blank" rel="noopener noreferrer" class="text-sky-400 hover:text-sky-300 underline">Google AI Studio</a>, bouton « Create API key ». Chaque clé est vérifiée auprès de Google sans génération (rien n'est décompté du quota), puis chiffrée avec ton compte Windows. Les quotas gratuits sont comptés par projet Google : deux clés d'un même projet partagent le même quota.</p>
    </div>`;
}

function carteMontre() {
  const etat = state.montre.etat;
  const nom = nomMarqueMontre();
  let lignes;
  if (!etat) {
    lignes = ligne("info", "Chargement...");
  } else if (state.montre.marque === "coros") {
    const c = etat.coros || {};
    lignes = c.connecte ? ligne("ok", "Compte COROS connecté") : ligne("attention", "Compte COROS non connecté");
  } else {
    const g = etat.garmin || {};
    if (g.connecte) {
      lignes = ligne("ok", `Compte Garmin connecté${g.compte ? ` (${escapeHtml(g.compte)})` : ""}`);
    } else if (g.code_en_attente) {
      lignes = ligne("info", "Connexion Garmin en attente du code de validation");
    } else if (g.identifiants_env) {
      lignes = ligne("info", "Connexion par le fichier .env (ancienne méthode) : connecte ton compte dans la fenêtre ⌚.");
    } else {
      lignes = ligne("attention", "Compte Garmin non connecté");
    }
  }
  return `
    <div class="rounded-xl border ${montreAConnecter() ? "border-amber-500/40 bg-amber-500/5" : "border-slate-800 bg-slate-950/60"} p-4 space-y-3">
      <div class="flex items-center justify-between gap-2">
        <h3 class="text-sm font-bold text-white">Montre <span class="text-xs font-normal text-slate-400">• ${escapeHtml(nom)}</span></h3>
        <button type="button" onclick="gererMontreDepuisConnexions()" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-600 transition">Gérer la montre ⌚</button>
      </div>
      ${lignes}
      <p class="text-[11px] text-slate-500">Le compte se connecte dans la fenêtre ⌚ : seule la session est gardée sur ce PC, jamais le mot de passe.</p>
    </div>`;
}

export function renderModalConnexions() {
  const zone = document.getElementById("connexions-contenu");
  if (!zone) return;
  const etat = state.connexions.etat;
  if (!etat) {
    zone.innerHTML = state.connexions.erreur
      ? `<p class="text-xs text-rose-300">Erreur : ${escapeHtml(state.connexions.erreur)}</p>`
      : `<p class="text-xs text-slate-400">Chargement...</p>`;
    return;
  }
  rendreEnConservantSaisies(
    zone,
    `${carteGemini(etat.gemini || {})}
     ${carteMontre()}
     <div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-slate-800 pt-3">
       <p class="text-[11px] text-slate-500">Tout est enregistré sur ce PC, dans des dossiers ignorés par Git. Un fichier .env existant reste lu en secours.</p>
       <button type="button" onclick="ouvrirGuideDemarrage()" class="shrink-0 text-[11px] font-semibold text-sky-400 hover:text-sky-300">Guide de démarrage</button>
     </div>`
  );
}

export function basculerAffichageCle(btn) {
  const champ = document.getElementById("connexions-cle-gemini");
  if (!champ) return;
  const visible = champ.type === "text";
  champ.type = visible ? "password" : "text";
  if (btn) btn.innerText = visible ? "Afficher" : "Masquer";
}

function verrouiller(bouton, libelle) {
  if (!bouton) return "";
  const txtOrig = bouton.innerText;
  bouton.disabled = true;
  bouton.innerText = libelle;
  return txtOrig;
}

function deverrouiller(bouton, txtOrig) {
  if (!bouton || !bouton.isConnected) return; // la fenêtre a déjà été redessinée
  bouton.disabled = false;
  bouton.innerText = txtOrig;
}

export async function ajouterCleGemini(formulaire) {
  const champ = document.getElementById("connexions-cle-gemini");
  const champNom = document.getElementById("connexions-nom-cle");
  const cle = (champ?.value || "").trim();
  if (!cle) {
    afficherToast("Colle d'abord ta clé API Gemini.", "info");
    champ?.focus();
    return;
  }
  const boutonEnvoi = formulaire?.querySelector('button[type="submit"]');
  const txtOrig = verrouiller(boutonEnvoi, "Vérification...");
  try {
    const data = await api.apiAjouterCleGemini(cle, (champNom?.value || "").trim());
    if (champ) champ.value = "";
    if (champNom) champNom.value = "";
    appliquerEtatConnexions(data);
    const nom = data.cle?.nom || "nouvelle clé";
    const suite = data.cle?.active ? " Elle est utilisée dès maintenant." : " Clique « Utiliser » pour passer dessus.";
    // Clé vérifiée : succès ; sinon le message explique pourquoi elle n'a pas pu l'être (réseau, clé Vertex AI)
    if (data.verifiee) {
      afficherToast(`Clé « ${nom} » vérifiée et ajoutée.${suite}`, "success", !data.cle?.active);
    } else {
      afficherToast(`${data.message || `Clé « ${nom} » ajoutée.`}${suite}`, "info", true);
    }
  } catch (e) {
    afficherToast("Clé non ajoutée : " + e.message, "error", true);
  } finally {
    deverrouiller(boutonEnvoi, txtOrig);
  }
}

export async function utiliserCleGemini(idCle, btn) {
  if (btn) btn.disabled = true;
  try {
    const data = await api.apiActiverCleGemini(idCle);
    appliquerEtatConnexions(data);
    afficherToast(`Clé « ${data.cle?.nom} » utilisée pour les prochaines générations.`, "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    await chargerConnexions();
  }
}

export async function renommerCleGemini(idCle) {
  const c = cleParId(idCle);
  if (!c) return;
  const saisie = prompt("Nouveau nom de la clé :", c.nom);
  const nom = (saisie || "").trim();
  if (!nom || nom === c.nom) return;
  try {
    const data = await api.apiRenommerCleGemini(idCle, nom);
    appliquerEtatConnexions(data);
    afficherToast(`Clé renommée en « ${data.cle?.nom} ».`, "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

export async function supprimerCleGemini(idCle, btn) {
  const c = cleParId(idCle);
  const nom = c ? `« ${c.nom} »` : "sélectionnée";
  let suite = "";
  if (c?.active) {
    suite = clesGemini().length > 1
      ? " C'est la clé utilisée : une autre clé de la liste prendra le relais."
      : " C'est la seule clé enregistrée ici.";
  }
  if (!confirm(`Supprimer la clé ${nom} de ce PC ?${suite}`)) return;
  if (btn) btn.disabled = true;
  try {
    const data = await api.apiSupprimerCleGemini(idCle);
    appliquerEtatConnexions(data);
    let message = `Clé ${nom} supprimée.`;
    if (data.relais) message += ` « ${data.relais.nom} » est maintenant utilisée.`;
    else if (c?.active && data.gemini?.source === "env") message += " La clé du fichier .env est de nouveau utilisée.";
    afficherToast(message, "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    if (btn?.isConnected) btn.disabled = false;
  }
}

export async function importerCleEnv(btn) {
  if (btn) btn.disabled = true;
  try {
    const data = await api.apiImporterCleEnv();
    appliquerEtatConnexions(data);
    afficherToast(
      `Clé du fichier .env ajoutée à la liste sous le nom « ${data.cle?.nom} »` +
        (data.cle?.active ? " et utilisée" : "") +
        " : tu peux maintenant la retirer du fichier .env.",
      "success",
      true
    );
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    if (btn?.isConnected) btn.disabled = false;
  }
}

export function gererMontreDepuisConnexions() {
  fermerModalConnexions();
  ouvrirModalMontre();
}
