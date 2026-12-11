// Menus déroulants de l'en-tête (Profil, Ajouter, Montre). Un bouton [data-menu="id"] ouvre le menu [role="menu"]
// de même id ; un seul menu est ouvert à la fois. Il se ferme au choix d'une entrée, par un clic ailleurs, par
// Échap ou quand le focus le quitte. Flèches haut / bas, Début et Fin passent d'une entrée à l'autre.
const MARGE_ECRAN_PX = 8;
const TOUCHES_NAVIGATION = ["ArrowDown", "ArrowUp", "Home", "End"];

function menuOuvert() {
  return document.querySelector('[role="menu"]:not(.hidden)');
}

function declencheurDe(menu) {
  return menu ? document.querySelector(`[data-menu="${menu.id}"]`) : null;
}

function entreesDe(menu) {
  return [...menu.querySelectorAll('[role="menuitem"]:not([disabled])')];
}

export function fermerMenusEntete() {
  document.querySelectorAll('[role="menu"]').forEach((menu) => {
    if (menu.classList.contains("hidden")) return;
    menu.classList.add("hidden");
    declencheurDe(menu)?.setAttribute("aria-expanded", "false");
  });
}

// Petits écrans : le menu est décalé pour rester entièrement visible
function recadrer(menu) {
  menu.style.transform = "";
  const cadre = menu.getBoundingClientRect();
  const largeur = document.documentElement.clientWidth;
  let decalage = 0;
  if (cadre.right > largeur - MARGE_ECRAN_PX) decalage = largeur - MARGE_ECRAN_PX - cadre.right;
  if (cadre.left + decalage < MARGE_ECRAN_PX) decalage = MARGE_ECRAN_PX - cadre.left;
  if (decalage) menu.style.transform = `translateX(${Math.round(decalage)}px)`;
}

function ouvrirMenu(declencheur, focusPremiereEntree) {
  const menu = document.getElementById(declencheur.dataset.menu);
  if (!menu) return;
  fermerMenusEntete();
  menu.classList.remove("hidden");
  declencheur.setAttribute("aria-expanded", "true");
  recadrer(menu);
  if (focusPremiereEntree) entreesDe(menu)[0]?.focus();
}

export function initialiserMenusEntete() {
  document.addEventListener("click", (e) => {
    const declencheur = e.target.closest("[data-menu]");
    if (declencheur) {
      if (declencheur.getAttribute("aria-expanded") === "true") fermerMenusEntete();
      else ouvrirMenu(declencheur, e.detail === 0); // ouvert au clavier (Entrée, Espace) : focus sur la 1re entrée
      return;
    }
    // Entrée choisie (son action est déjà lancée) ou clic hors du menu : fermeture
    if (e.target.closest('[role="menuitem"]') || !e.target.closest('[role="menu"]')) fermerMenusEntete();
  });

  document.addEventListener("keydown", (e) => {
    const menu = menuOuvert();
    if (!menu) return;
    if (e.key === "Escape") {
      fermerMenusEntete();
      declencheurDe(menu)?.focus();
      return;
    }
    if (!TOUCHES_NAVIGATION.includes(e.key)) return;
    const entrees = entreesDe(menu);
    if (!entrees.length) return;
    e.preventDefault();
    const rang = entrees.indexOf(document.activeElement);
    let suivant;
    if (e.key === "Home") suivant = 0;
    else if (e.key === "End") suivant = entrees.length - 1;
    else if (e.key === "ArrowDown") suivant = rang < 0 ? 0 : (rang + 1) % entrees.length;
    else suivant = rang < 0 ? entrees.length - 1 : (rang - 1 + entrees.length) % entrees.length;
    entrees[suivant].focus();
  });

  // Tab vers un autre élément de la page : le menu se ferme
  document.addEventListener("focusin", (e) => {
    const menu = menuOuvert();
    if (menu && !menu.contains(e.target) && e.target !== declencheurDe(menu)) fermerMenusEntete();
  });

  window.addEventListener("resize", () => {
    const menu = menuOuvert();
    if (menu) recadrer(menu);
  });
}
