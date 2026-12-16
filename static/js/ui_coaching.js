// Forces et faiblesses de l'athlète (fenêtre « Seuils & Zones ») et thème de chaque bloc du macro-planning
import * as api from "./api.js";
import { state } from "./state.js";
import { afficherToast, escapeHtml } from "./main.js";

const SPORTS = { course: "Course à pied", velo: "Vélo", natation: "Natation" };
const COULEURS_SPORT = { course: "text-sky-300", velo: "text-amber-300", natation: "text-emerald-300" };
const LIBELLES = { fort: "Point fort", moyen: "Correct", faible: "À travailler", inconnu: "Non mesuré" };
const STYLES = {
  fort: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  moyen: "bg-slate-800 text-slate-200 border-slate-700",
  faible: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  inconnu: "bg-slate-900 text-slate-400 border-slate-700"
};

const dateFr = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

const paragraphePreuve = (preuve) =>
  `<p class="text-slate-400">${escapeHtml(preuve.charAt(0).toUpperCase() + preuve.slice(1))}.</p>`;

function ligneQualite(sport, q, avecPreuve) {
  const cle = `${sport}.${q.qualite}`;
  const auto = `Selon la montre (${LIBELLES[q.niveau_montre].toLowerCase()})`;
  const choisi = q.source === "athlete" ? q.niveau : "";
  const options = [["", auto], ["fort", LIBELLES.fort], ["moyen", LIBELLES.moyen], ["faible", LIBELLES.faible]]
    .map(([v, t]) => `<option value="${v}" ${v === choisi ? "selected" : ""}>${t}</option>`)
    .join("");
  return `
    <div class="space-y-1 border-t border-slate-800/80 pt-2">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="font-semibold text-slate-100">${escapeHtml(q.libelle)}</span>
        <span class="px-2 py-0.5 rounded border text-[11px] font-medium ${STYLES[q.niveau]}">${LIBELLES[q.niveau]}</span>
      </div>
      ${avecPreuve ? paragraphePreuve(q.preuve) : ""}
      <select data-qualite="${cle}" onchange="enregistrerForcesFaiblesses()" aria-label="${escapeHtml(`${SPORTS[sport]}, ${q.libelle} : ton avis`)}"
        class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2 py-1.5 text-slate-200">${options}</select>
    </div>`;
}

function renderForcesFaiblesses(evaluation) {
  const grille = document.getElementById("forces-faiblesses-grid");
  if (!grille) return;
  grille.innerHTML = Object.entries(evaluation.sports)
    .map(([sport, qualites]) => {
      // Même explication pour toutes les qualités du sport (rien de mesurable) : écrite une seule fois
      const commune = qualites.every((q) => q.preuve === qualites[0].preuve);
      return `
      <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-3 space-y-2">
        <p class="font-bold ${COULEURS_SPORT[sport]}">${SPORTS[sport]}</p>
        ${commune ? paragraphePreuve(qualites[0].preuve) : ""}
        ${qualites.map((q) => ligneQualite(sport, q, !commune)).join("")}
      </div>`;
    })
    .join("");

  const avis = [];
  const course = evaluation.estimations.course;
  // Seuil en calcul automatique : l'application le tient à jour, pas besoin de le proposer
  const auto = state.profilActuel || {};
  if (course?.a_verifier && !auto.seuil_cap_auto) {
    avis.push(`
      <p>Tes séances donnent une allure seuil vers <strong class="text-white">${escapeHtml(course.allure)}/km</strong>
      (${escapeHtml(course.preuve)}), différente de celle enregistrée. Un test de 20 min le confirmera.
      <button type="button" onclick="proposerSeuilEstime('${escapeHtml(course.allure)}')" class="underline text-sky-300 hover:text-sky-200">Mettre ${escapeHtml(course.allure)} dans « Seuil CAP »</button></p>`);
  }
  const velo = evaluation.estimations.velo;
  if (velo?.a_verifier && !auto.ftp_auto) {
    avis.push(`<p>Tes sorties donnent une FTP vers <strong class="text-white">${velo.watts} W</strong> (${escapeHtml(velo.preuve)}), différente de celle enregistrée. Un test de 20 min le confirmera.</p>`);
  }
  for (const c of evaluation.avis_chronos) {
    if (!c.realiste) {
      avis.push(`<p>« ${escapeHtml(c.nom)} » : tu vises ${c.vise_min} min, tes séances actuelles donnent environ <strong class="text-white">${c.estime_min} min</strong>.</p>`);
    }
  }
  const boite = document.getElementById("forces-faiblesses-avis");
  boite.innerHTML = avis.join("");
  boite.classList.toggle("hidden", !avis.length);
}

export async function chargerForcesFaiblesses() {
  try {
    renderForcesFaiblesses(await api.apiForcesFaiblesses());
  } catch (e) {
    const grille = document.getElementById("forces-faiblesses-grid");
    if (grille) grille.innerHTML = `<p class="text-rose-300">${escapeHtml(e.message)}</p>`;
  }
}

export async function enregistrerForcesFaiblesses() {
  const avis = {};
  document.querySelectorAll("#forces-faiblesses-grid select[data-qualite]").forEach((s) => {
    if (s.value) avis[s.dataset.qualite] = s.value;
  });
  try {
    renderForcesFaiblesses(await api.apiEnregistrerForcesFaiblesses(avis));
    afficherToast("Avis enregistré. Le coach en tiendra compte à la prochaine génération.", "success");
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error");
  }
}

export function proposerSeuilEstime(allure) {
  const champ = document.getElementById("profil-input-cap");
  champ.value = allure;
  champ.scrollIntoView({ block: "center" });
  champ.focus();
}

function ligneSemaine(s) {
  const seances = s.seances.map(
    (x) => `<span class="text-slate-100">${escapeHtml(x.nom)}${x.rappel ? " (version courte)" : ""}</span> : ${x.sortie_longue ? "dont " : ""}${escapeHtml(x.corps)}`
  );
  if (s.course) seances.push(`<span class="text-rose-300">Course : ${escapeHtml(s.course)}</span>`);
  if (s.type === "course") seances.push('<span class="text-rose-300">Semaine de course</span>');
  const code = `S${String(s.semaine).padStart(2, "0")}`;
  return `<li class="flex gap-2"><span class="shrink-0 font-bold text-slate-300">${code}</span><span>${seances.join("<br>") || "Endurance, sans séance clé"}</span></li>`;
}

export async function chargerThemesBlocs() {
  const zone = document.getElementById("blocs-themes");
  const enCours = document.getElementById("bloc-en-cours");
  if (!zone) return;
  let data = { actif: false, blocs: [] };
  try {
    data = await api.apiThemesBlocs();
  } catch {
    // Sans thèmes, la page du planning reste celle d'avant
  }
  zone.classList.toggle("hidden", !data.actif);
  const actuel = data.blocs.find((b) => b.en_cours) || data.blocs.find((b) => b.lundi_debut > new Date().toISOString().slice(0, 10));
  enCours.classList.toggle("hidden", !actuel);
  if (actuel) {
    enCours.innerText = `Bloc ${actuel.en_cours ? "en cours" : "à venir"} : ${actuel.libelle} (${dateFr(actuel.lundi_debut)} au ${dateFr(actuel.dimanche_fin)})`;
  }
  if (!data.actif) return;
  const codes = (b) => `S${String(b.semaine_debut).padStart(2, "0")} à S${String(b.semaine_fin).padStart(2, "0")}`;
  zone.innerHTML = `
    <div>
      <h3 class="text-sm font-bold text-white">Thème de chaque bloc</h3>
      ${data.vision ? `<p class="text-xs text-slate-300 mt-1">${escapeHtml(data.vision)}</p>` : ""}
      ${data.source === "application" ? '<p class="text-xs text-amber-300 mt-1">L\'IA n\'a pas proposé de thèmes : l\'application les a choisis d\'après ton profil.</p>' : ""}
    </div>
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-3">
      ${data.blocs
        .map(
          (b) => `
        <div class="bg-slate-950/70 border ${b.en_cours ? "border-emerald-500/60" : "border-slate-800"} rounded-xl p-3 space-y-2 text-xs">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <p class="font-bold ${COULEURS_SPORT[b.sport]}">${escapeHtml(b.libelle)}</p>
            <span class="text-slate-400">${codes(b)} • ${escapeHtml(b.phase)}${b.en_cours ? " • en cours" : ""}</span>
          </div>
          <p class="text-slate-200">${escapeHtml(b.justification)}</p>
          ${b.apport ? `<p class="text-slate-300">Pour l'objectif : ${escapeHtml(b.apport)}</p>` : ""}
          ${b.secondaire ? `<p class="text-slate-300">Deuxième séance clé : ${escapeHtml(b.secondaire)}</p>` : ""}
          ${b.fil_conducteur ? `<p class="text-slate-400">${escapeHtml(b.fil_conducteur)}</p>` : ""}
          <ul class="space-y-1 text-slate-400">${b.semaines.map(ligneSemaine).join("")}</ul>
          ${b.entretien.length ? `<p class="text-slate-400">En entretien : ${escapeHtml(b.entretien.join(", "))}.</p>` : ""}
          ${b.corrections.map((c) => `<p class="text-amber-300/90">Ajusté par l'application : ${escapeHtml(c)}</p>`).join("")}
        </div>`
        )
        .join("")}
    </div>`;
}
