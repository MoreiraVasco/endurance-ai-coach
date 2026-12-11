// Montre connectée : choix de la marque synchronisée (Garmin ou COROS) et connexion des comptes.
// Garmin se connecte ici : e-mail et mot de passe, puis code de validation si Garmin en envoie un ; seule la session
// est gardée sur le PC, jamais le mot de passe. COROS se connecte par sa page officielle, ouverte dans un nouvel
// onglet : l'application interroge ensuite le serveur jusqu'à ce que l'athlète ait autorisé l'accès.
import { state } from "./state.js";
import * as api from "./api.js";
import { afficherToast, chargerDashboard, escapeHtml, formaterDateFr } from "./main.js";

export const NOMS_MARQUES = { garmin: "Garmin", coros: "COROS" };

export function nomMarqueMontre(marque = state.montre.marque) {
  return NOMS_MARQUES[marque] || NOMS_MARQUES.garmin;
}

// Libellés de l'en-tête et des cartes qui dépendent de la montre choisie
export function appliquerMarqueMontre(marque) {
  if (marque && NOMS_MARQUES[marque]) state.montre.marque = marque;
  const nom = nomMarqueMontre();
  const coros = state.montre.marque === "coros";

  // En-tête : nom de la montre sur le bouton ⌚ et en titre de son menu ; le bouton « Sync » garde son libellé
  for (const id of ["btn-montre-label", "menu-montre-marque"]) {
    const element = document.getElementById(id);
    if (element) element.innerText = nom;
  }
  const btnSync = document.getElementById("btn-sync-montre");
  if (btnSync) btnSync.title = `Importer les séances et la récupération depuis ${nom}`;

  const trTitre = document.getElementById("physio-tr-titre");
  if (trTitre) trTitre.innerText = coros ? "Récupération" : "Training Readiness";
  const trSub = document.getElementById("physio-tr-sub");
  if (trSub) trSub.innerText = coros ? "État COROS" : "Score Garmin";
}

// Valeur de la carte « Training Readiness » (COROS : état de récupération en %)
export function formaterScoreRecuperation(valeur) {
  if (!valeur) return "-";
  return state.montre.marque === "coros" ? `${valeur} %` : `${valeur}/100`;
}

// Vrai si le compte de la montre choisie n'est pas connecté (pastille sur le bouton ⌚ de l'en-tête)
export function montreAConnecter(etat = state.montre.etat) {
  if (!etat) return false;
  if (etat.marque === "coros") return !etat.coros?.connecte;
  const g = etat.garmin || {};
  return !(g.connecte || g.identifiants_env);
}

function majAlerteMontre() {
  const aConnecter = montreAConnecter();
  document.getElementById("montre-alerte")?.classList.toggle("hidden", !aConnecter);
  const bouton = document.getElementById("btn-montre");
  if (bouton) {
    bouton.title = aConnecter
      ? `Compte ${nomMarqueMontre()} à connecter`
      : "Montre synchronisée : enrichir les séances, changer de montre ou de compte";
  }
  // Menu ⌚ : l'entrée qui ouvre la fenêtre Montre dit ce qu'il reste à faire
  const entreeGerer = document.getElementById("menu-montre-gerer");
  if (entreeGerer) entreeGerer.innerText = aConnecter ? `Connecter le compte ${nomMarqueMontre()}` : "Montre et compte";
}

// Un nouveau rendu (suivi COROS, rechargement de l'état) ne doit pas effacer une saisie en cours
export function rendreEnConservantSaisies(zone, html) {
  const saisies = new Map();
  zone.querySelectorAll("input[id]").forEach((champ) => saisies.set(champ.id, champ.value));
  const actif = zone.contains(document.activeElement) ? document.activeElement : null;
  const idActif = actif?.id || null;
  const selection =
    idActif && typeof actif.selectionStart === "number" ? [actif.selectionStart, actif.selectionEnd] : null;
  zone.innerHTML = html;
  saisies.forEach((valeur, id) => {
    const champ = document.getElementById(id);
    if (champ && valeur && zone.contains(champ)) champ.value = valeur;
  });
  const champActif = idActif ? document.getElementById(idActif) : null;
  if (champActif && zone.contains(champActif)) {
    champActif.focus();
    if (selection) {
      try {
        champActif.setSelectionRange(...selection);
      } catch {
        // champ sans sélection de texte (e-mail) : le curseur reste à la fin
      }
    }
  }
}

function appliquerEtatMontre(etat) {
  if (!etat) return;
  state.montre.etat = etat;
  state.montre.erreur = null;
  state.montre.formulaireGarmin = false;
  appliquerMarqueMontre(etat.marque);
  renderModalMontre();
}

export async function chargerEtatMontre() {
  try {
    const etat = await api.apiGetMontre();
    state.montre.etat = etat;
    state.montre.erreur = null;
    appliquerMarqueMontre(etat.marque);
    // Page rechargée pendant une connexion COROS : le suivi reprend
    if (etat.coros?.connexion_en_attente && !state.montre.suivi) {
      suivreConnexionCoros(etat.coros.intervalle_s);
    }
  } catch (e) {
    state.montre.erreur = e.message;
  }
  renderModalMontre();
}

export async function ouvrirModalMontre() {
  document.getElementById("montre-modal").classList.remove("hidden");
  renderModalMontre();
  await chargerEtatMontre();
}

export function fermerModalMontre() {
  document.getElementById("montre-modal")?.classList.add("hidden");
  if (state.montre.formulaireGarmin) {
    state.montre.formulaireGarmin = false;
    renderModalMontre();
  }
}

function boutonChoix(marque, active) {
  if (active) {
    return `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-sky-500/20 text-sky-200 border border-sky-500/50">Montre synchronisée</span>`;
  }
  return `<button type="button" onclick="choisirMarqueMontre('${marque}', this)" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-600 transition">
            Choisir ${NOMS_MARQUES[marque]}
          </button>`;
}

function ligneEtat(ok, texte, enCours = false) {
  const couleur = ok ? "text-emerald-300" : enCours ? "text-sky-300" : "text-amber-300";
  return `<p class="text-xs ${couleur} flex items-start gap-1.5"><span aria-hidden="true">●</span><span>${texte}</span></p>`;
}

function carteMarque(marque, active, contenu) {
  const cadre = active ? "border-sky-500/60 bg-sky-500/5" : "border-slate-800 bg-slate-950/60";
  return `
    <div class="rounded-xl border ${cadre} p-4 space-y-3 flex flex-col">
      <div class="flex items-center justify-between gap-2">
        <h3 class="text-sm font-bold text-white">${NOMS_MARQUES[marque]}</h3>
        ${boutonChoix(marque, active)}
      </div>
      ${contenu}
    </div>`;
}

function actionsCoros(c) {
  const bouton = (action, libelle, style, titre = "") =>
    `<button type="button" onclick="${action}" title="${escapeHtml(titre)}" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition ${style}">${libelle}</button>`;

  if (c.connecte) {
    const lignes = [
      `Fichiers détaillés disponibles : <b class="text-slate-200">${c.quota_fit_restant ?? "-"}/${c.quota_fit_24h ?? 50}</b> sur 24 h`,
      c.seances_a_enrichir
        ? `Séances en résumé à compléter : <b class="text-amber-300">${c.seances_a_enrichir}</b> (« Enrichir les séances », menu ⌚ de l'en-tête)`
        : "",
      c.a_renouveler_avant
        ? `Connexion valable jusqu'au ${escapeHtml(formaterDateFr(c.a_renouveler_avant))}, prolongée à chaque synchro`
        : ""
    ].filter(Boolean);
    return `
      <ul class="text-[11px] text-slate-400 space-y-1">${lignes.map((l) => `<li>${l}</li>`).join("")}</ul>
      <div class="flex flex-wrap gap-2 pt-1 mt-auto">
        ${bouton(
          "lancerDiagnosticCoros(this)",
          "Diagnostic",
          "bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-600",
          "Enregistre les réponses brutes de COROS (sans mot de passe ni jeton) dans data/diagnostic_coros.json, pour adapter la lecture si une donnée manque"
        )}
        ${bouton("deconnecterCoros(this)", "Déconnecter", "bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border-rose-500/40")}
      </div>`;
  }

  if (c.connexion_en_attente) {
    const lien = c.login_url
      ? `<a href="${escapeHtml(c.login_url)}" target="_blank" rel="noopener noreferrer" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/40 transition">Ouvrir la page COROS</a>`
      : "";
    return `
      <p class="text-[11px] text-slate-400">Connecte-toi sur la page COROS ouverte dans un nouvel onglet et autorise l'accès : cette fenêtre se met à jour toute seule.</p>
      <div class="flex flex-wrap gap-2 pt-1 mt-auto">
        ${lien}
        ${bouton("annulerConnexionCoros(this)", "Annuler", "bg-slate-800 hover:bg-slate-700 text-slate-300 border-slate-600")}
      </div>`;
  }

  return `
    <p class="text-[11px] text-slate-400">La page officielle COROS s'ouvre dans un nouvel onglet : connecte-toi et autorise l'accès. Ton mot de passe COROS ne passe jamais par l'application.</p>
    <div class="flex flex-wrap gap-2 pt-1 mt-auto">
      ${bouton("connecterCoros(this)", "Connecter mon compte COROS", "bg-sky-500 hover:bg-sky-400 text-slate-950 border-sky-400")}
    </div>`;
}

const CLASSE_CHAMP = "w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100";
const STYLE_BOUTON_PRINCIPAL = "bg-sky-500 hover:bg-sky-400 text-slate-950 border-sky-400";
const STYLE_BOUTON_SECONDAIRE = "bg-slate-800 hover:bg-slate-700 text-slate-300 border-slate-600";
const STYLE_BOUTON_DANGER = "bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border-rose-500/40";

function boutonAction(action, libelle, style, titre = "") {
  return `<button type="button" onclick="${action}" title="${escapeHtml(titre)}" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition ${style}">${libelle}</button>`;
}

function formulaireGarmin(reconnexion) {
  return `
    <form onsubmit="event.preventDefault(); connecterGarmin(this)" class="space-y-2 pt-1 mt-auto">
      <input type="email" id="garmin-email" autocomplete="username" spellcheck="false" autocapitalize="off" placeholder="E-mail du compte Garmin Connect" class="${CLASSE_CHAMP}" />
      <input type="password" id="garmin-mot-de-passe" autocomplete="current-password" placeholder="Mot de passe Garmin Connect" class="${CLASSE_CHAMP}" />
      <div class="flex flex-wrap gap-2">
        <button type="submit" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition ${STYLE_BOUTON_PRINCIPAL}">Connecter mon compte Garmin</button>
        ${reconnexion ? boutonAction("masquerFormulaireGarmin()", "Annuler", STYLE_BOUTON_SECONDAIRE) : ""}
      </div>
      <p class="text-[11px] text-slate-500">Le mot de passe sert seulement à ouvrir la session : il n'est jamais enregistré. Si Garmin envoie un code de validation (e-mail ou SMS), il te sera demandé ici.</p>
    </form>`;
}

function formulaireCodeGarmin(g) {
  const compte = g.compte_en_attente ? ` à ${escapeHtml(g.compte_en_attente)}` : "";
  return `
    <form onsubmit="event.preventDefault(); validerCodeGarmin(this)" class="space-y-2 pt-1 mt-auto">
      <p class="text-[11px] text-slate-400">Garmin vient d'envoyer un code de validation${compte} (e-mail ou SMS) : saisis-le pour terminer. Il reste valable 10 minutes.</p>
      <div class="flex flex-wrap items-center gap-2">
        <input type="text" id="garmin-code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="6 chiffres" aria-label="Code de validation Garmin" class="${CLASSE_CHAMP} !w-32 font-mono tracking-widest" />
        <button type="submit" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition ${STYLE_BOUTON_PRINCIPAL}">Valider</button>
        ${boutonAction("annulerConnexionGarmin(this)", "Annuler", STYLE_BOUTON_SECONDAIRE)}
      </div>
    </form>`;
}

function contenuGarmin(g) {
  if (g.code_en_attente) {
    return {
      etat: ligneEtat(false, "Connexion en cours : code de validation attendu", true),
      actions: formulaireCodeGarmin(g)
    };
  }
  if (g.connecte) {
    const compte = g.compte ? ` (${escapeHtml(g.compte)})` : "";
    const depuis = g.connecte_le ? ` depuis le ${escapeHtml(formaterDateFr(g.connecte_le))}` : "";
    const envInutile = g.identifiants_env
      ? `<p class="text-[11px] text-slate-500">Les identifiants GARMIN_EMAIL et GARMIN_PASSWORD du fichier .env ne servent plus : tu peux les retirer.</p>`
      : "";
    const actions = state.montre.formulaireGarmin
      ? formulaireGarmin(true)
      : `<div class="flex flex-wrap gap-2 pt-1 mt-auto">
          ${boutonAction("afficherFormulaireGarmin()", "Reconnecter", STYLE_BOUTON_SECONDAIRE, "Session expirée ou autre compte : se connecter à nouveau")}
          ${boutonAction("deconnecterGarmin(this)", "Déconnecter", STYLE_BOUTON_DANGER)}
        </div>`;
    return { etat: ligneEtat(true, `Compte connecté${compte}${depuis}`) + envInutile, actions };
  }
  return {
    etat: g.identifiants_env
      ? ligneEtat(false, "Connexion par le fichier .env (ancienne méthode) : connecte ton compte ici pour ne plus en avoir besoin.", true)
      : ligneEtat(false, "Compte Garmin non connecté"),
    actions: formulaireGarmin(false)
  };
}

export function renderModalMontre() {
  majAlerteMontre();
  const zone = document.getElementById("montre-contenu");
  if (!zone) return;
  const etat = state.montre.etat;
  if (!etat) {
    zone.innerHTML = state.montre.erreur
      ? `<p class="text-xs text-rose-300">Erreur : ${escapeHtml(state.montre.erreur)}</p>`
      : `<p class="text-xs text-slate-400">Chargement...</p>`;
    return;
  }

  const g = etat.garmin || {};
  const c = etat.coros || {};

  const garmin = contenuGarmin(g);
  const carteGarmin = carteMarque(
    "garmin",
    etat.marque === "garmin",
    `${garmin.etat}
     <ul class="text-[11px] text-slate-400 space-y-1 list-disc pl-4">
       <li>Séances détaillées (courbes, tours, zones cardiaques)</li>
       <li>HRV, FC de repos, sommeil, Training Readiness</li>
       <li>Envoi des séances du plan vers la montre</li>
     </ul>
     ${garmin.actions}`
  );

  const etatCoros = c.connecte
    ? ligneEtat(true, `Compte connecté${c.region ? ` (serveur ${escapeHtml(c.region)})` : ""}${c.connecte_le ? ` depuis le ${escapeHtml(formaterDateFr(c.connecte_le))}` : ""}`)
    : c.connexion_en_attente
    ? ligneEtat(false, "Connexion en cours sur la page COROS...", true)
    : ligneEtat(false, "Compte COROS non connecté");

  const carteCoros = carteMarque(
    "coros",
    etat.marque === "coros",
    `${etatCoros}
     <ul class="text-[11px] text-slate-400 space-y-1 list-disc pl-4">
       <li>Séances détaillées par fichier FIT (courbes, tours, zones cardiaques)</li>
       <li>HRV, FC de repos, sommeil, état de récupération</li>
       <li class="text-slate-500">Envoi des séances vers la montre : pas encore disponible</li>
     </ul>
     ${actionsCoros(c)}`
  );

  rendreEnConservantSaisies(
    zone,
    `
    <div class="grid sm:grid-cols-2 gap-3">${carteGarmin}${carteCoros}</div>
    <div class="text-[11px] text-slate-500 space-y-1 border-t border-slate-800 pt-3">
      <p>« Sync » et « Enrichir les séances » (menu ⌚ de l'en-tête) utilisent la montre synchronisée. Changer de montre ne supprime rien : les séances déjà importées restent dans l'historique.</p>
      <p>COROS limite les fichiers détaillés à ${c.quota_fit_24h ?? 50} par 24 h : au-delà, les séances arrivent en résumé (durée, distance, FC) et « Enrichir les séances » les complète plus tard.</p>
    </div>`
  );
}

function messageGarminConnecte() {
  return state.montre.marque === "garmin"
    ? "Compte Garmin connecté ! Lance « Sync » (en haut de la page) pour importer tes séances."
    : "Compte Garmin connecté ! Choisis Garmin comme montre synchronisée pour l'utiliser.";
}

function verrouillerBouton(bouton, libelle) {
  if (!bouton) return "";
  const txtOrig = bouton.innerText;
  bouton.disabled = true;
  bouton.innerText = libelle;
  return txtOrig;
}

function deverrouillerBouton(bouton, txtOrig) {
  if (!bouton || !bouton.isConnected) return; // le formulaire a déjà été remplacé
  bouton.disabled = false;
  bouton.innerText = txtOrig;
}

export function afficherFormulaireGarmin() {
  state.montre.formulaireGarmin = true;
  renderModalMontre();
  document.getElementById("garmin-email")?.focus();
}

export function masquerFormulaireGarmin() {
  state.montre.formulaireGarmin = false;
  renderModalMontre();
}

export async function connecterGarmin(formulaire) {
  const email = (document.getElementById("garmin-email")?.value || "").trim();
  const champMotDePasse = document.getElementById("garmin-mot-de-passe");
  const motDePasse = champMotDePasse?.value || "";
  if (!email || !motDePasse) {
    afficherToast("Saisis l'e-mail et le mot de passe de ton compte Garmin Connect.", "info");
    return;
  }
  const bouton = formulaire?.querySelector('button[type="submit"]');
  const txtOrig = verrouillerBouton(bouton, "Connexion à Garmin...");
  afficherToast("Connexion à Garmin Connect en cours (jusqu'à une minute)...", "info", true);
  try {
    const data = await api.apiConnecterGarmin(email, motDePasse);
    if (champMotDePasse) champMotDePasse.value = "";
    appliquerEtatMontre(data.etat);
    if (data.statut === "code_requis") {
      afficherToast(data.message || "Saisis le code de validation envoyé par Garmin.", "info", true);
      document.getElementById("garmin-code")?.focus();
    } else {
      afficherToast(messageGarminConnecte(), "success", true);
    }
  } catch (e) {
    afficherToast("Connexion Garmin impossible : " + e.message, "error", true);
  } finally {
    deverrouillerBouton(bouton, txtOrig);
  }
}

export async function validerCodeGarmin(formulaire) {
  const champ = document.getElementById("garmin-code");
  const code = (champ?.value || "").replace(/\s+/g, "");
  if (!/^\d{4,8}$/.test(code)) {
    afficherToast("Saisis le code à 6 chiffres envoyé par Garmin.", "info");
    champ?.focus();
    return;
  }
  const bouton = formulaire?.querySelector('button[type="submit"]');
  const txtOrig = verrouillerBouton(bouton, "Vérification...");
  try {
    const data = await api.apiValiderCodeGarmin(code);
    appliquerEtatMontre(data.etat);
    afficherToast(messageGarminConnecte(), "success", true);
  } catch (e) {
    afficherToast("Code Garmin : " + e.message, "error", true);
    // Après trois codes refusés ou un code expiré, le formulaire de connexion revient
    await chargerEtatMontre();
  } finally {
    deverrouillerBouton(bouton, txtOrig);
  }
}

export async function annulerConnexionGarmin(btn) {
  if (btn) btn.disabled = true;
  try {
    appliquerEtatMontre(await api.apiAnnulerConnexionGarmin());
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    await chargerEtatMontre();
  }
}

export async function deconnecterGarmin(btn) {
  const g = state.montre.etat?.garmin || {};
  const avertissement = g.identifiants_env
    ? " Les identifiants du fichier .env seront encore utilisés à la prochaine synchro : retire-les pour une déconnexion complète."
    : "";
  if (!confirm(`Déconnecter le compte Garmin de cette application ? Les séances déjà importées sont conservées.${avertissement}`)) return;
  if (btn) btn.disabled = true;
  try {
    appliquerEtatMontre(await api.apiDeconnecterGarmin());
    afficherToast("Compte Garmin déconnecté de ce PC.", "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    await chargerEtatMontre();
  }
}

export async function choisirMarqueMontre(marque, btn) {
  if (btn) btn.disabled = true;
  try {
    const etat = await api.apiChoisirMarqueMontre(marque);
    state.montre.etat = etat;
    appliquerMarqueMontre(etat.marque);
    renderModalMontre();
    const aConnecter = etat.marque === "coros" && !etat.coros?.connecte;
    afficherToast(
      `Montre synchronisée : ${nomMarqueMontre(etat.marque)}.` +
        (aConnecter ? " Connecte ton compte COROS pour lancer la synchro." : ""),
      aConnecter ? "info" : "success"
    );
    // Le plan affiché (bouton d'envoi vers la montre) et les libellés suivent la nouvelle montre
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
    if (btn) btn.disabled = false;
  }
}

function arreterSuiviCoros() {
  if (state.montre.suivi) clearTimeout(state.montre.suivi);
  state.montre.suivi = null;
}

// Interroge le serveur jusqu'à ce que l'athlète ait fini sur la page COROS (connecté, expiré ou refusé)
function suivreConnexionCoros(intervalleS) {
  arreterSuiviCoros();
  const delai = Math.max(2, Number(intervalleS) || 3) * 1000;
  const tour = async () => {
    let reponse;
    try {
      reponse = await api.apiVerifierConnexionCoros();
    } catch {
      state.montre.suivi = setTimeout(tour, delai); // serveur local momentanément indisponible
      return;
    }
    if (reponse.statut === "en_attente") {
      state.montre.suivi = setTimeout(tour, delai);
      return;
    }
    state.montre.suivi = null;
    if (reponse.statut === "connecte") {
      afficherToast(
        state.montre.marque === "coros"
          ? "Compte COROS connecté ! Lance « Sync » (en haut de la page) pour importer tes séances."
          : "Compte COROS connecté ! Choisis COROS comme montre synchronisée pour l'utiliser.",
        "success",
        true
      );
    } else if (reponse.statut === "expire" || reponse.statut === "echec") {
      afficherToast(reponse.message || "La connexion COROS n'a pas abouti : relance-la.", "error", true);
    }
    await chargerEtatMontre();
  };
  state.montre.suivi = setTimeout(tour, delai);
}

export async function connecterCoros(btn) {
  // Application Windows (fenêtre dédiée) : la page COROS s'ouvre dans le navigateur de l'ordinateur dès que son
  // adresse est connue. Dans un navigateur : onglet ouvert pendant le clic (sinon il est bloqué), puis dirigé vers COROS.
  const ouvrirLien = window.pywebview?.api?.ouvrir_lien;
  const onglet = ouvrirLien ? null : window.open("about:blank", "_blank");
  if (onglet) {
    try {
      onglet.opener = null;
    } catch {
      // sans effet si le navigateur l'interdit
    }
  }
  if (btn) {
    btn.disabled = true;
    btn.innerText = "Ouverture...";
  }
  try {
    const data = await api.apiDemarrerConnexionCoros();
    let ouvert;
    if (ouvrirLien) {
      ouvert = Boolean(await window.pywebview.api.ouvrir_lien(data.login_url).catch(() => false));
    } else {
      ouvert = Boolean(onglet && !onglet.closed);
      if (ouvert) onglet.location.href = data.login_url;
    }
    const coros = { ...(state.montre.etat?.coros || {}) };
    Object.assign(coros, { connexion_en_attente: true, login_url: data.login_url, intervalle_s: data.intervalle_s });
    state.montre.etat = { ...(state.montre.etat || {}), coros };
    renderModalMontre();
    suivreConnexionCoros(data.intervalle_s);
    afficherToast(
      ouvert
        ? `Connecte-toi sur la page COROS ouverte dans ${ouvrirLien ? "ton navigateur" : "le nouvel onglet"}.`
        : "Le navigateur a bloqué l'onglet : clique sur « Ouvrir la page COROS ».",
      "info"
    );
  } catch (e) {
    if (onglet && !onglet.closed) onglet.close();
    afficherToast("Erreur COROS : " + e.message, "error", true);
    renderModalMontre();
  }
}

export async function annulerConnexionCoros(btn) {
  if (btn) btn.disabled = true;
  arreterSuiviCoros();
  try {
    await api.apiDeconnecterCoros();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
  await chargerEtatMontre();
}

export async function deconnecterCoros(btn) {
  if (!confirm("Déconnecter le compte COROS de cette application ? Les séances déjà importées sont conservées.")) return;
  if (btn) btn.disabled = true;
  arreterSuiviCoros();
  try {
    await api.apiDeconnecterCoros();
    afficherToast("Compte COROS déconnecté.", "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
  await chargerEtatMontre();
}

export async function lancerDiagnosticCoros(btn) {
  const txtOrig = btn ? btn.innerText : "";
  if (btn) {
    btn.disabled = true;
    btn.innerText = "Diagnostic...";
  }
  try {
    const r = await api.apiDiagnosticCoros();
    afficherToast(
      `Diagnostic enregistré dans ${r.chemin} (${r.nb_outils} outils COROS, ${r.activites_reconnues} activité(s) reconnue(s)). Aucun mot de passe ni jeton n'y figure.`,
      "success",
      true
    );
  } catch (e) {
    afficherToast("Erreur du diagnostic COROS : " + e.message, "error", true);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerText = txtOrig;
    }
  }
}
