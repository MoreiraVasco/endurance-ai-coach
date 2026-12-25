// Panneau d'avancement d'une génération du coach (macro-planning, programme de la semaine). Le serveur décrit ses
// étapes en phrases simples (services/progression.py) ; le panneau les relit chaque seconde sur
// /api/progression/{identifiant} jusqu'à la fin. « Plus de détails » montre les lignes techniques de la console.
//
//   const suivi = demarrerSuivi("Macro-planning IA", "Indication facultative");
//   fetch(`/api/...?suivi=${suivi.id}`) ...
//   await suivi.terminer(true);            // ou suivi.terminer(false, message d'erreur)

const INTERVALLE_MS = 1000;
const FERMETURE_AUTO_MS = 15000;

const STYLES_ETAPE = {
  fait: { icone: "✓", couleur: "text-emerald-400" },
  en_cours: { icone: null, couleur: "text-sky-200" },
  alerte: { icone: "⚠", couleur: "text-amber-300" },
  echec: { icone: "✕", couleur: "text-rose-400" }
};

function nouvelIdentifiant() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export function formaterDuree(secondes) {
  const s = Math.max(0, Math.round(Number(secondes) || 0));
  if (s < 60) return `${s} s`;
  return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")}`;
}

function element(balise, classes = "", texte = "") {
  const el = document.createElement(balise);
  if (classes) el.className = classes;
  if (texte) el.textContent = texte;
  return el;
}

function roue() {
  return element("span", "inline-block h-3 w-3 shrink-0 rounded-full border-2 border-sky-400 border-t-transparent animate-spin");
}

// En haut de l'écran sur téléphone, dont le bas est pris par la barre d'onglets ; en bas à gauche sur ordinateur
function conteneur() {
  let zone = document.getElementById("progression-panneaux");
  if (!zone) {
    zone = element(
      "div",
      "fixed z-50 left-3 right-3 top-[calc(0.75rem+env(safe-area-inset-top))] flex flex-col gap-2 md:left-5 md:right-auto md:top-auto md:bottom-5 md:w-[26rem]"
    );
    zone.id = "progression-panneaux";
    document.body.appendChild(zone);
  }
  return zone;
}

function ligneEtape(etape) {
  const style = STYLES_ETAPE[etape.etat] || STYLES_ETAPE.fait;
  const li = element("li", "flex items-start gap-2");
  const icone = style.icone ? element("span", `w-3 shrink-0 text-center font-bold ${style.couleur}`, style.icone) : roue();
  if (!style.icone) icone.classList.add("mt-0.5");
  li.appendChild(icone);

  const corps = element("div", "min-w-0 flex-1");
  const haut = element("div", "flex items-baseline justify-between gap-2");
  haut.appendChild(element("span", style.couleur, etape.texte));
  // Durée d'une étape qui a pris du temps (les étapes instantanées n'en affichent pas)
  if (etape.etat === "en_cours" || (etape.etat !== "alerte" && etape.duree_sec >= 2)) {
    haut.appendChild(element("span", "shrink-0 tabular-nums text-slate-500", formaterDuree(etape.duree_sec)));
  }
  corps.appendChild(haut);

  let precision = etape.precision || "";
  if (etape.reste_sec) {
    precision = etape.etat === "alerte" ? `Dans ${formaterDuree(etape.reste_sec)}` : `${precision} (encore ${formaterDuree(etape.reste_sec)})`;
  }
  if (precision) corps.appendChild(element("div", "text-slate-400", precision));
  // Imprévus pendant l'étape (IA saturée, relance, IA de secours), avec leur compte à rebours
  (etape.alertes || []).forEach((a) => {
    const texte = a.reste_sec ? `${a.texte} (dans ${formaterDuree(a.reste_sec)})` : a.texte;
    corps.appendChild(element("div", "text-amber-300", `⚠ ${texte}`));
  });
  li.appendChild(corps);
  return li;
}

function dessiner(suivi) {
  const etat = suivi.dernier;
  const carte = suivi.carte;
  carte.replaceChildren();

  const fini = suivi.fin !== null;
  const echec = fini && !suivi.fin.ok;

  // En-tête : état, titre, durée totale, fermeture
  const entete = element("div", "flex items-center gap-2");
  if (!fini) entete.appendChild(roue());
  else entete.appendChild(element("span", `font-bold ${echec ? "text-rose-400" : "text-emerald-400"}`, echec ? "✕" : "✓"));
  entete.appendChild(element("span", "flex-1 font-bold text-white", suivi.titre));
  if (etat) entete.appendChild(element("span", "tabular-nums text-slate-400", formaterDuree(etat.duree_sec)));
  const fermer = element("button", "rounded-md px-1.5 text-slate-400 hover:bg-slate-800 hover:text-white", "✕");
  fermer.type = "button";
  fermer.title = fini ? "Fermer" : "Masquer (la génération continue)";
  fermer.setAttribute("aria-label", fermer.title);
  fermer.addEventListener("click", () => fermerSuivi(suivi));
  entete.appendChild(fermer);
  carte.appendChild(entete);

  if (suivi.sousTitre && !fini) carte.appendChild(element("p", "text-slate-400", suivi.sousTitre));

  // Barre d'avancement (macro-planning : semaines obtenues)
  const av = etat?.avancement;
  if (av && av.total > 0) {
    const bloc = element("div", "space-y-1");
    const libelle = element("div", "flex justify-between text-slate-400");
    libelle.appendChild(element("span", "", "Avancement"));
    libelle.appendChild(element("span", "tabular-nums", `${av.fait} / ${av.total} ${av.unite}`));
    bloc.appendChild(libelle);
    const fond = element("div", "h-1.5 overflow-hidden rounded-full bg-slate-800");
    const barre = element("div", `h-full rounded-full transition-all ${echec ? "bg-rose-500" : "bg-sky-500"}`);
    barre.style.width = `${Math.min(100, Math.round((100 * av.fait) / av.total))}%`;
    fond.appendChild(barre);
    bloc.appendChild(fond);
    carte.appendChild(bloc);
  }

  // Étapes
  const etapes = etat?.etapes || [];
  if (etapes.length) {
    const liste = element("ul", "space-y-1.5");
    etapes.forEach((e) => liste.appendChild(ligneEtape(e)));
    carte.appendChild(liste);
  } else if (!fini) {
    carte.appendChild(element("p", "text-slate-400", "Démarrage..."));
  }

  // Résultat
  if (fini) {
    const message = suivi.fin.message || etat?.message || "";
    if (echec) {
      carte.appendChild(element("p", "rounded-lg border border-rose-500/40 bg-rose-950/60 p-2 text-rose-200", message || "Échec de la génération."));
    } else {
      carte.appendChild(element("p", "text-emerald-300", `Terminé${etat ? ` en ${formaterDuree(etat.duree_sec)}` : ""}.`));
    }
  }

  // Détail technique : lignes de la console du serveur
  const lignes = etat?.detail || [];
  if (lignes.length) {
    const bouton = element("button", "self-start text-sky-300 underline-offset-2 hover:underline", suivi.detailOuvert ? "Masquer les détails" : "Plus de détails");
    bouton.type = "button";
    bouton.addEventListener("click", () => {
      suivi.detailOuvert = !suivi.detailOuvert;
      if (suivi.detailOuvert) clearTimeout(suivi.fermetureAuto);  // on lit : le panneau reste ouvert
      dessiner(suivi);
    });
    carte.appendChild(bouton);
    if (suivi.detailOuvert) {
      const pre = element(
        "pre",
        "max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-950 p-2 font-mono text-[11px] leading-snug text-slate-300"
      );
      pre.textContent = lignes.join("\n");
      carte.appendChild(pre);
      // Reste en bas tant que l'utilisateur n'est pas remonté lire plus haut
      if (suivi.detailEnBas !== false) pre.scrollTop = pre.scrollHeight;
      else pre.scrollTop = suivi.detailDefilement || 0;
      pre.addEventListener("scroll", () => {
        suivi.detailDefilement = pre.scrollTop;
        suivi.detailEnBas = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 4;
      });
    }
  }
}

async function relire(suivi) {
  try {
    const res = await fetch(`/api/progression/${encodeURIComponent(suivi.id)}`, { cache: "no-store" });
    if (!res.ok) return;
    const data = await res.json();
    if (data?.connu) suivi.dernier = data;
  } catch {
    // Serveur occupé ou coupure brève : l'avancement sera relu à la prochaine seconde
  }
}

function fermerSuivi(suivi) {
  suivi.actif = false;
  suivi.ferme = true;
  clearTimeout(suivi.minuteur);
  clearTimeout(suivi.fermetureAuto);
  suivi.carte.remove();
}

export function demarrerSuivi(titre, sousTitre = "") {
  const suivi = {
    id: nouvelIdentifiant(),
    titre,
    sousTitre,
    actif: true,
    ferme: false,
    fin: null,
    dernier: null,
    detailOuvert: false,
    minuteur: null,
    fermetureAuto: null,
    carte: element(
      "div",
      "flex max-h-[75vh] flex-col gap-2 overflow-y-auto rounded-xl border border-sky-500/40 bg-slate-900/95 p-3 text-xs text-slate-200 shadow-2xl backdrop-blur-md"
    )
  };
  suivi.carte.setAttribute("role", "status");
  suivi.carte.setAttribute("aria-live", "polite");
  conteneur().appendChild(suivi.carte);
  dessiner(suivi);

  const tourner = async () => {
    if (!suivi.actif) return;
    await relire(suivi);
    if (!suivi.actif) return;
    dessiner(suivi);
    suivi.minuteur = setTimeout(tourner, INTERVALLE_MS);
  };
  suivi.minuteur = setTimeout(tourner, 300);

  return {
    id: suivi.id,
    // Fin de la génération (réponse reçue) : dernière lecture, résultat affiché ; le succès se ferme tout seul
    async terminer(ok, message = "") {
      suivi.actif = false;
      clearTimeout(suivi.minuteur);
      if (suivi.ferme) return;
      await relire(suivi);
      suivi.fin = { ok: Boolean(ok), message: ok ? "" : message };
      if (suivi.ferme) return;
      dessiner(suivi);
      suivi.carte.classList.remove("border-sky-500/40");
      suivi.carte.classList.add(ok ? "border-emerald-500/40" : "border-rose-500/50");
      if (ok && !suivi.detailOuvert) suivi.fermetureAuto = setTimeout(() => fermerSuivi(suivi), FERMETURE_AUTO_MS);
    }
  };
}
