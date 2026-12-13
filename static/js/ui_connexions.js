// Connexions saisies depuis le site (fenêtre ⚙) : IA du coach et résumé de la montre connectée.
// Gemini, GPT, Claude, Mistral, OpenRouter, tout service compatible OpenAI ou une IA locale : on choisit le fournisseur,
// on vérifie la clé ou l'adresse, puis on choisit un modèle. Plusieurs IA peuvent être enregistrées ; une seule sert à la
// fois, et une autre peut être désignée en secours. Les clés restent sur ce PC, chiffrées avec le compte Windows : le
// serveur n'en renvoie que les 4 derniers caractères. Le compte de la montre se connecte dans la fenêtre ⌚.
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

const CLE_PROPOSITION_SESSION = "connexions-proposees";

const STYLE_BOUTON = "px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition";
const STYLE_PRINCIPAL = "bg-sky-500 hover:bg-sky-400 text-slate-950 border-sky-400";
const STYLE_SECONDAIRE = "bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-600";
const STYLE_DANGER = "bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border-rose-500/40";
const STYLE_CHAMP = "w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100";
const NB_MODELES_SANS_FILTRE = 30;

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

function listeIA() {
  return state.connexions.etat?.ia?.cles || [];
}

function iaParId(idCle) {
  return listeIA().find((c) => c.id === idCle) || null;
}

function fournisseur(id) {
  return (state.connexions.etat?.ia?.fournisseurs || []).find((f) => f.id === id) || null;
}

function libelleFournisseur(id) {
  return (fournisseur(id)?.libelle || id).split(" (")[0];
}

function libelleModele(c) {
  return c.modele || `automatique (${state.connexions.etat?.ia?.modele_gemini || "Gemini"})`;
}

function appliquerEtatConnexions(data) {
  if (!data?.ia) return;
  state.connexions.etat = { ia: data.ia };
  state.connexions.erreur = null;
  majAlerteConnexions();
  renderModalConnexions();
}

// Pastille sur le bouton ⚙ tant qu'aucune IA n'est disponible ; l'infobulle nomme l'IA utilisée
function majAlerteConnexions() {
  const ia = state.connexions.etat?.ia;
  const manque = ia ? !ia.configuree : false;
  document.getElementById("connexions-alerte")?.classList.toggle("hidden", !manque);
  const bouton = document.getElementById("btn-connexions");
  if (!bouton) return;
  const active = listeIA().find((c) => c.active);
  if (manque) {
    bouton.title = "IA à connecter pour utiliser le coach";
  } else if (active) {
    bouton.title = `IA utilisée : « ${active.nom} » (IA du coach et compte de la montre)`;
  } else if (ia?.source === "env") {
    bouton.title = "Clé API Gemini du fichier .env utilisée (IA du coach et compte de la montre)";
  } else {
    bouton.title = "IA du coach et compte de la montre";
  }
}

// Premier lancement sans clé : la fenêtre s'ouvre une fois par session du navigateur
export async function initialiserConnexions() {
  const etat = await chargerConnexions();
  if (!etat || etat.ia?.configuree) return;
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

// Avant une génération : sans IA connectée, la fenêtre ⚙ s'ouvre au lieu d'un appel voué à l'échec
export async function exigerIA() {
  const etat = state.connexions.etat || (await chargerConnexions());
  if (!etat || etat.ia?.configuree) return true; // état inconnu : le serveur tranchera
  afficherToast("Connecte une IA pour utiliser le coach.", "info");
  ouvrirModalConnexions();
  return false;
}

// Erreur du serveur qui signale une connexion manquante ou refusée : la bonne fenêtre s'ouvre
export function ouvrirFenetreSelonErreur(message = "") {
  const texte = String(message || "");
  if (texte.includes("fenêtre « Connexions »")) {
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

function etatIA(ia) {
  const active = listeIA().find((c) => c.active);
  const secours = listeIA().find((c) => c.secours);
  if (active) {
    return (
      ligne("ok", `IA utilisée : « ${escapeHtml(active.nom)} » • ${escapeHtml(libelleModele(active))}`) +
      (secours
        ? ligne("info", `En cas de panne ou de quota épuisé : « ${escapeHtml(secours.nom)} » prend le relais.`)
        : listeIA().length > 1
          ? ligne("info", "Aucun secours : choisis-en un pour qu'une autre IA prenne le relais en cas de panne.")
          : "")
    );
  }
  if (ia.source === "env") {
    return ligne("info", `IA utilisée : Gemini, avec la clé du fichier .env${apercuHtml(ia.env?.apercu)}`);
  }
  return ligne("attention", "Aucune IA connectée : le coach ne peut pas générer de plan.");
}

function pastille(texte, couleurs) {
  return `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full border ${couleurs}">${texte}</span>`;
}

function ligneIA(c) {
  const details = [c.adresse, c.apercu].filter(Boolean).map((d) => `<span class="font-mono">${escapeHtml(d)}</span>`);
  if (c.ajoutee_le) details.push(`ajoutée le ${escapeHtml(formaterDateFr(c.ajoutee_le))}`);
  const id = { idCle: c.id };
  let choix;
  if (c.active) {
    choix = pastille("Utilisée", "bg-emerald-500/15 text-emerald-300 border-emerald-500/40");
  } else {
    choix =
      bouton("utiliserIA(this.dataset.id, this)", "Utiliser", STYLE_PRINCIPAL, {
        ...id,
        titre: "Passer sur cette IA pour les prochaines générations"
      }) +
      (c.secours
        ? bouton("choisirSecoursIA(null, this)", "Secours ✓", "bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border-sky-500/40", {
            titre: "Cette IA prend le relais en cas de panne. Cliquer pour retirer ce rôle."
          })
        : bouton("choisirSecoursIA(this.dataset.id, this)", "Secours", STYLE_SECONDAIRE, {
            ...id,
            titre: "Prendre le relais quand l'IA utilisée est en panne, saturée ou à court de quota"
          }));
  }
  const bordure = c.active ? "border-emerald-500/40 bg-emerald-500/5" : c.secours ? "border-sky-500/30 bg-sky-500/5" : "border-slate-800 bg-slate-900/60";
  return `
    <li class="rounded-lg border px-3 py-2 space-y-2 ${bordure}">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="min-w-0">
          <p class="text-xs font-semibold text-slate-100 break-words">${escapeHtml(c.nom)}</p>
          <p class="text-[11px] text-slate-300 break-all">${escapeHtml(libelleFournisseur(c.fournisseur))} • ${escapeHtml(libelleModele(c))}</p>
          <p class="text-[11px] text-slate-500 break-all">${details.join(" • ")}</p>
        </div>
        <div class="flex flex-wrap items-center gap-1.5">${choix}</div>
      </div>
      <div class="flex flex-wrap items-center gap-1.5">
        ${bouton("essayerIA(this.dataset.id, this)", "Essayer", STYLE_SECONDAIRE, { ...id, titre: "Petite génération réelle : vérifie que l'IA répond au bon format (compte pour une requête)" })}
        ${bouton("changerModeleIA(this.dataset.id, this)", "Modèle", STYLE_SECONDAIRE, { ...id, titre: "Choisir un autre modèle" })}
        ${bouton("renommerIA(this.dataset.id)", "Renommer", STYLE_SECONDAIRE, id)}
        ${bouton("supprimerIA(this.dataset.id, this)", "Supprimer", STYLE_DANGER, id)}
      </div>
      ${formulaireModele(c)}
    </li>`;
}

// Choix d'un modèle : liste renvoyée par le service, ou nom à saisir quand elle n'est pas disponible
function champModele(prefixe, liste, choisi, automatique) {
  const modeles = liste.modeles || [];
  if (!modeles.length && !automatique) {
    return `<input type="text" id="${prefixe}-modele" autocomplete="off" spellcheck="false" autocapitalize="off" value="${escapeHtml(choisi || "")}" placeholder="Nom exact du modèle" aria-label="Nom du modèle" class="${STYLE_CHAMP}" />`;
  }
  const connus = modeles.some((m) => m.id === choisi) || !choisi ? modeles : [{ id: choisi, libelle: choisi }, ...modeles];
  const options = [
    automatique
      ? `<option value="">Automatique (${escapeHtml(state.connexions.etat?.ia?.modele_gemini || "Gemini")})</option>`
      : `<option value="" disabled ${choisi ? "" : "selected"}>Choisis un modèle</option>`,
    ...connus.map((m) => `<option value="${escapeHtml(m.id)}" ${m.id === choisi ? "selected" : ""}>${escapeHtml(m.libelle)}</option>`)
  ];
  const filtre =
    modeles.length > NB_MODELES_SANS_FILTRE
      ? `<input type="search" oninput="filtrerModelesIA('${prefixe}', this.value)" autocomplete="off" placeholder="Filtrer les ${modeles.length} modèles" aria-label="Filtrer les modèles" class="${STYLE_CHAMP}" />`
      : "";
  return `${filtre}<select id="${prefixe}-modele" aria-label="Modèle" class="${STYLE_CHAMP}">${options.join("")}</select>`;
}

export function filtrerModelesIA(prefixe, texte) {
  const choix = document.getElementById(`${prefixe}-modele`);
  if (!choix) return;
  const mots = texte.toLowerCase().split(/\s+/).filter(Boolean);
  let premiere = null;
  [...choix.options].forEach((o) => {
    if (!o.value) return;
    const cible = `${o.value} ${o.text}`.toLowerCase();
    o.hidden = !mots.every((m) => cible.includes(m));
    if (!o.hidden && !premiere) premiere = o;
  });
  // Le modèle choisi ne doit pas rester caché par le filtre
  if (mots.length && premiere && choix.selectedOptions[0]?.hidden !== false) choix.value = premiere.value;
  else if (mots.length && premiere && !choix.value) choix.value = premiere.value;
}

function formulaireModele(c) {
  const modif = state.connexions.modification;
  if (modif?.id !== c.id) return "";
  return `
    <form onsubmit="event.preventDefault(); enregistrerModeleIA(this)" class="space-y-2 border-t border-slate-800 pt-2" autocomplete="off">
      ${champModele("modif-ia", modif.liste, c.modele, c.fournisseur === "gemini")}
      ${modif.liste.verifiee ? "" : `<p class="text-[11px] text-amber-300">${escapeHtml(modif.liste.message)}</p>`}
      <div class="flex flex-wrap gap-1.5">
        <button type="submit" class="${STYLE_BOUTON} ${STYLE_PRINCIPAL}">Enregistrer</button>
        ${bouton("annulerModeleIA()", "Annuler", STYLE_SECONDAIRE)}
      </div>
    </form>`;
}

// Clé GEMINI_API_KEY d'un fichier .env : la reprendre dans la liste permet de supprimer le fichier
function blocEnv(ia) {
  const env = ia.env || {};
  if (!env.presente) return "";
  if (env.importee) {
    return `<p class="text-[11px] text-slate-500">La clé Gemini du fichier .env${apercuHtml(env.apercu)} est dans la liste : tu peux la retirer du fichier .env.</p>`;
  }
  const texte =
    ia.source === "env"
      ? "ajoute-la à la liste pour pouvoir supprimer le fichier .env et passer d'une IA à l'autre."
      : "elle ne sert plus, les IA de la liste passent avant. Ajoute-la à la liste pour pouvoir y revenir, puis retire-la du fichier .env.";
  return `
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-500/30 bg-sky-500/5 px-3 py-2">
      <p class="text-[11px] text-slate-400 flex-1 min-w-[12rem]">Clé Gemini du fichier .env${apercuHtml(env.apercu)} : ${texte}</p>
      ${bouton("importerCleEnv(this)", "Ajouter à la liste", STYLE_SECONDAIRE)}
    </div>`;
}

// Ajout en deux temps : fournisseur et clé (ou adresse), puis modèle une fois la clé vérifiée
function formulaireAjout(ia) {
  const max = ia.nb_cles_max || 10;
  if (listeIA().length >= max) {
    return `<p class="text-[11px] text-slate-500">${max} IA au maximum : supprimes-en une dont tu ne te sers plus pour en ajouter une autre.</p>`;
  }
  const ajout = state.connexions.ajout;
  const f = fournisseur(ajout.fournisseur) || (ia.fournisseurs || [])[0];
  if (!f) return "";
  const lien = f.lien_cle
    ? ` <a href="${escapeHtml(f.lien_cle)}" target="_blank" rel="noopener noreferrer" class="text-sky-400 hover:text-sky-300 underline">Créer une clé</a>`
    : "";
  const donnees = f.destinataire
    ? `À chaque génération, ton profil, tes séances et ta récupération seront envoyés à ${escapeHtml(f.destinataire)}.`
    : "Tes données restent sur ton réseau : rien n'est envoyé sur Internet.";
  const champAdresse = f.adresse_requise
    ? `<input type="text" id="ajout-ia-adresse" oninput="oublierModelesIA()" autocomplete="off" spellcheck="false" autocapitalize="off" placeholder="${escapeHtml(f.exemple_adresse)}" aria-label="Adresse du service" class="${STYLE_CHAMP} font-mono" />`
    : "";
  const libelleCle = f.cle_facultative ? "Clé (facultative)" : f.exemple_cle || "Clé API";
  const suite = ajout.liste
    ? `
      <p class="text-[11px] ${ajout.liste.verifiee ? "text-emerald-300" : "text-amber-300"}">${escapeHtml(ajout.liste.message)}${ajout.liste.verifiee ? "" : " Tu peux quand même l'enregistrer."}</p>
      <div class="grid sm:grid-cols-2 gap-2">
        <div class="space-y-2">${champModele("ajout-ia", ajout.liste, ajout.liste.conseille, f.id === "gemini")}</div>
        <input type="text" id="ajout-ia-nom" maxlength="40" autocomplete="off" spellcheck="false" placeholder="Nom (facultatif)" aria-label="Nom de l'IA" class="${STYLE_CHAMP} self-end" />
      </div>`
    : "";
  return `
    <form id="ajout-ia" onsubmit="event.preventDefault(); ajouterIA(this)" class="space-y-2 border-t border-slate-800 pt-3" autocomplete="off">
      <p class="text-xs font-semibold text-slate-200">${listeIA().length ? "Ajouter une autre IA" : "Connecter une IA"}</p>
      <select onchange="choisirFournisseurIA(this.value)" aria-label="Fournisseur d'IA" class="${STYLE_CHAMP}">
        ${(ia.fournisseurs || []).map((x) => `<option value="${escapeHtml(x.id)}" ${x.id === f.id ? "selected" : ""}>${escapeHtml(x.libelle)}</option>`).join("")}
      </select>
      ${champAdresse}
      <div class="relative">
        <input type="password" id="ajout-ia-cle" oninput="oublierModelesIA()" autocomplete="off" spellcheck="false" autocapitalize="off" placeholder="${escapeHtml(libelleCle)}" aria-label="Clé API" class="${STYLE_CHAMP} pr-16 font-mono" />
        <button type="button" onclick="basculerAffichageCle(this)" class="absolute right-1.5 top-1/2 -translate-y-1/2 px-2 py-0.5 rounded text-[10px] text-slate-400 hover:text-slate-200 hover:bg-slate-800">Afficher</button>
      </div>
      ${suite}
      <button type="submit" class="px-3 py-2 rounded-lg text-xs font-semibold bg-sky-500 hover:bg-sky-400 text-slate-950 transition">${ajout.liste ? "Ajouter cette IA" : "Vérifier et choisir le modèle"}</button>
      <p class="text-[11px] text-slate-500">${escapeHtml(f.note)}${lien}</p>
      <p class="text-[11px] text-slate-500">${donnees}</p>
    </form>`;
}

function carteIA(ia) {
  return `
    <div class="rounded-xl border ${ia.configuree ? "border-slate-800 bg-slate-950/60" : "border-amber-500/40 bg-amber-500/5"} p-4 space-y-3">
      <div class="flex items-center justify-between gap-2">
        <h3 class="text-sm font-bold text-white">IA du coach</h3>
        ${ia.configuree ? pastille("Prête", "bg-emerald-500/15 text-emerald-300 border-emerald-500/40") : ""}
      </div>
      ${etatIA(ia)}
      ${listeIA().length ? `<ul class="space-y-1.5">${listeIA().map(ligneIA).join("")}</ul>` : ""}
      ${blocEnv(ia)}
      ${formulaireAjout(ia)}
      <p class="text-[11px] text-slate-500">Vérifier une clé ne demande aucune génération. Les clés sont chiffrées avec ton compte Windows et restent sur ce PC.</p>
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
    `${carteIA(etat.ia || {})}
     ${carteMontre()}
     <div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-slate-800 pt-3">
       <p class="text-[11px] text-slate-500">Tout est enregistré sur ce PC, dans des dossiers ignorés par Git. Un fichier .env existant reste lu en secours.</p>
       <button type="button" onclick="ouvrirGuideDemarrage()" class="shrink-0 text-[11px] font-semibold text-sky-400 hover:text-sky-300">Guide de démarrage</button>
     </div>`
  );
}

export function basculerAffichageCle(btn) {
  const champ = document.getElementById("ajout-ia-cle");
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

function valeurChamp(id) {
  return (document.getElementById(id)?.value || "").trim();
}

export function choisirFournisseurIA(id) {
  // Une clé saisie pour un fournisseur ne doit pas partir chez un autre
  ["ajout-ia-cle", "ajout-ia-adresse", "ajout-ia-nom", "ajout-ia-modele"].forEach((champ) => {
    const el = document.getElementById(champ);
    if (el) el.value = "";
  });
  state.connexions.ajout = { fournisseur: id, liste: null };
  renderModalConnexions();
}

// Clé ou adresse modifiée après la vérification : elle est à refaire
export function oublierModelesIA() {
  if (!state.connexions.ajout.liste) return;
  state.connexions.ajout.liste = null;
  renderModalConnexions();
}

// Premier envoi : vérification et liste des modèles ; second envoi : enregistrement
export async function ajouterIA(formulaire) {
  const ajout = state.connexions.ajout;
  const f = fournisseur(ajout.fournisseur);
  const saisie = { fournisseur: ajout.fournisseur, cle: valeurChamp("ajout-ia-cle"), adresse: valeurChamp("ajout-ia-adresse") };
  if (f?.adresse_requise && !saisie.adresse) {
    afficherToast("Indique d'abord l'adresse du service.", "info");
    document.getElementById("ajout-ia-adresse")?.focus();
    return;
  }
  if (!f?.cle_facultative && !saisie.cle) {
    afficherToast("Colle d'abord ta clé API.", "info");
    document.getElementById("ajout-ia-cle")?.focus();
    return;
  }
  const boutonEnvoi = formulaire?.querySelector('button[type="submit"]');
  const txtOrig = verrouiller(boutonEnvoi, "Vérification...");
  try {
    if (!ajout.liste) {
      const liste = await api.apiListerModelesIA(saisie);
      if (state.connexions.ajout !== ajout) return; // autre fournisseur choisi entre-temps
      ajout.liste = liste;
      renderModalConnexions();
      return;
    }
    const modele = valeurChamp("ajout-ia-modele");
    if (!modele && ajout.fournisseur !== "gemini") {
      afficherToast("Choisis d'abord un modèle.", "info");
      return;
    }
    const data = await api.apiAjouterIA({ ...saisie, modele, nom: valeurChamp("ajout-ia-nom") });
    choisirFournisseurIA(ajout.fournisseur);
    appliquerEtatConnexions(data);
    const suite = data.cle?.active ? " Elle est utilisée dès maintenant." : " Clique « Utiliser » ou « Secours » pour t'en servir.";
    if (data.avertissement) {
      afficherToast(`« ${data.cle?.nom} » ajoutée. ${data.avertissement}`, "info", true);
    } else if (data.verifiee) {
      afficherToast(`« ${data.cle?.nom} » vérifiée et ajoutée.${suite}`, "success", !data.cle?.active);
    } else {
      afficherToast(`« ${data.cle?.nom} » ajoutée. ${data.message || ""}${suite}`, "info", true);
    }
  } catch (e) {
    afficherToast("IA non ajoutée : " + e.message, "error", true);
  } finally {
    deverrouiller(boutonEnvoi, txtOrig);
  }
}

export async function utiliserIA(idCle, btn) {
  if (btn) btn.disabled = true;
  try {
    const data = await api.apiActiverIA(idCle);
    appliquerEtatConnexions(data);
    afficherToast(`« ${data.cle?.nom} » utilisée pour les prochaines générations.`, "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    await chargerConnexions();
  }
}

export async function choisirSecoursIA(idCle, btn) {
  if (btn) btn.disabled = true;
  try {
    appliquerEtatConnexions(await api.apiDefinirSecoursIA(idCle));
    const nom = iaParId(idCle)?.nom;
    afficherToast(
      nom ? `« ${nom} » prendra le relais si l'IA utilisée est en panne ou à court de quota.` : "Plus d'IA de secours.",
      "success"
    );
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    await chargerConnexions();
  }
}

export async function essayerIA(idCle, btn) {
  const c = iaParId(idCle);
  const txtOrig = verrouiller(btn, "Essai...");
  if (c?.fournisseur === "locale") {
    afficherToast("Essai en cours : une IA locale peut mettre plusieurs minutes à charger son modèle.", "info", true);
  }
  try {
    const data = await api.apiEssayerIA(idCle);
    afficherToast(data.message, "success", true);
  } catch (e) {
    afficherToast(e.message, "error", true);
  } finally {
    deverrouiller(btn, txtOrig);
  }
}

export async function changerModeleIA(idCle, btn) {
  if (state.connexions.modification?.id === idCle) {
    annulerModeleIA();
    return;
  }
  const txtOrig = verrouiller(btn, "Modèles...");
  try {
    state.connexions.modification = { id: idCle, liste: await api.apiModelesIAEnregistree(idCle) };
    renderModalConnexions();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error", true);
  } finally {
    deverrouiller(btn, txtOrig);
  }
}

export function annulerModeleIA() {
  state.connexions.modification = null;
  renderModalConnexions();
}

export async function enregistrerModeleIA(formulaire) {
  const idCle = state.connexions.modification?.id;
  if (!idCle) return;
  const boutonEnvoi = formulaire?.querySelector('button[type="submit"]');
  const txtOrig = verrouiller(boutonEnvoi, "Enregistrement...");
  try {
    const data = await api.apiModifierIA(idCle, { modele: valeurChamp("modif-ia-modele") });
    state.connexions.modification = null;
    appliquerEtatConnexions(data);
    afficherToast(
      data.avertissement || `« ${data.cle?.nom} » utilise maintenant le modèle ${libelleModele(data.cle)}.`,
      data.avertissement ? "info" : "success",
      Boolean(data.avertissement)
    );
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error", true);
  } finally {
    deverrouiller(boutonEnvoi, txtOrig);
  }
}

export async function renommerIA(idCle) {
  const c = iaParId(idCle);
  if (!c) return;
  const saisie = prompt("Nouveau nom :", c.nom);
  const nom = (saisie || "").trim();
  if (!nom || nom === c.nom) return;
  try {
    const data = await api.apiModifierIA(idCle, { nom });
    appliquerEtatConnexions(data);
    afficherToast(`IA renommée en « ${data.cle?.nom} ».`, "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

export async function supprimerIA(idCle, btn) {
  const c = iaParId(idCle);
  const nom = c ? `« ${c.nom} »` : "sélectionnée";
  let suite = "";
  if (c?.active) {
    const suivante = listeIA().find((x) => x.secours) || listeIA().find((x) => x.id !== idCle);
    suite = suivante
      ? ` C'est l'IA utilisée : « ${suivante.nom} » prendra sa place.`
      : " C'est la seule IA enregistrée ici.";
  }
  if (!confirm(`Supprimer l'IA ${nom} de ce PC ?${suite}`)) return;
  if (btn) btn.disabled = true;
  try {
    const data = await api.apiSupprimerIA(idCle);
    if (state.connexions.modification?.id === idCle) state.connexions.modification = null;
    appliquerEtatConnexions(data);
    let message = `IA ${nom} supprimée.`;
    if (data.relais) message += ` « ${data.relais.nom} » est maintenant utilisée.`;
    else if (c?.active && data.ia?.source === "env") message += " La clé Gemini du fichier .env est de nouveau utilisée.";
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
