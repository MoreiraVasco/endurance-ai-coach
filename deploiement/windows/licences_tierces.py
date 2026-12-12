"""
Rassemble les licences de tout ce que le programme Windows embarque, dans LICENCES_TIERCES.txt, et y copie la
licence de l'application (LICENSE). Les licences MIT, BSD, Apache et PSF imposent de joindre leur texte à toute copie
distribuée. Lancé par fabriquer_installateur.ps1 avec le Python de l'environnement de fabrication :

    construction\\venv\\Scripts\\python.exe deploiement\\windows\\licences_tierces.py <dossier du programme>

Sont repris :
- Python lui-même, avec les composants qu'il fournit (OpenSSL, SQLite, libffi...) ;
- chaque bibliothèque installée dans l'environnement de fabrication, sauf les outils qui servent seulement à
  fabriquer et ne sont pas distribués ;
- les composants natifs qu'une bibliothèque embarque sans fournir leur texte ;
- les bibliothèques de l'interface (static/vendor/LICENCES.txt).
"""
import shutil
import sys
from importlib import metadata
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent.parent
# Outils de fabrication, absents du programme distribué (le chargeur de PyInstaller est sous GPL avec une exception
# qui laisse libre la licence du programme produit)
OUTILS_DE_FABRICATION = {"pip", "setuptools", "wheel", "pyinstaller", "pyinstaller-hooks-contrib", "altgraph",
                         "pefile", "pywin32-ctypes"}
MOTS_FICHIER_LICENCE = ("LICEN", "COPYING", "NOTICE")
# Composants natifs embarqués par une bibliothèque, dont le paquet ne fournit pas le texte de licence
COMPOSANTS_NATIFS = """\
curl_cffi embarque libcurl-impersonate, construit avec :
- curl : licence curl (dérivée de MIT/X), https://curl.se/docs/copyright.html
- BoringSSL : licences OpenSSL et ISC, https://boringssl.googlesource.com/boringssl/+/HEAD/LICENSE
- nghttp2 (MIT), brotli (MIT), zstd (BSD), zlib (licence zlib)
Le programme embarque aussi le moteur d'exécution Visual C++ de Microsoft (VCRUNTIME140), redistribuable selon les
conditions de licence de Microsoft Visual Studio.
"""


def nom_normalise(nom: str) -> str:
    return nom.lower().replace("_", "-")


def licence_declaree(meta) -> str:
    """Licence annoncée par le paquet : expression SPDX, sinon champ License (1re ligne), sinon classificateurs."""
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    premiere = (meta.get("License") or "").strip().splitlines()
    if premiere and len(premiere[0]) <= 80:
        return premiere[0]
    classes = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    return " ; ".join(classes) or "non précisée"


def textes_licence(dist) -> list[tuple[str, str]]:
    """Fichiers de licence livrés avec le paquet (dossier .dist-info), sinon texte du champ License s'il est long."""
    textes = []
    for fichier in dist.files or []:
        if any(mot in fichier.name.upper() for mot in MOTS_FICHIER_LICENCE) and ".dist-info" in str(fichier):
            try:
                textes.append((fichier.name, Path(dist.locate_file(fichier)).read_text(encoding="utf-8",
                                                                                     errors="replace").strip()))
            except OSError:
                pass
    texte_champ = (dist.metadata.get("License") or "").strip()
    if not textes and len(texte_champ.splitlines()) > 1:
        textes.append(("License", texte_champ))
    return textes


def section(titre: str) -> str:
    return f"\n\n{'=' * 100}\n{titre}\n{'=' * 100}\n"


def main(dossier_programme: Path) -> None:
    morceaux = [
        "Licences des composants tiers embarqués dans Endurance AI Coach.\n"
        "La licence de l'application elle-même est dans le fichier LICENSE (MIT), à côté de celui-ci.\n"
    ]

    licence_python = Path(sys.base_prefix) / "LICENSE.txt"
    morceaux.append(section(f"Python {sys.version.split()[0]} (Python Software Foundation License)"))
    morceaux.append(licence_python.read_text(encoding="utf-8", errors="replace").strip() if licence_python.exists()
                    else "Texte : https://docs.python.org/3/license.html")

    sans_texte = []
    for dist in sorted(metadata.distributions(), key=lambda d: nom_normalise(d.metadata["Name"])):
        nom = dist.metadata["Name"]
        if nom_normalise(nom) in OUTILS_DE_FABRICATION:
            continue
        meta = dist.metadata
        morceaux.append(section(f"{nom} {dist.version} ({licence_declaree(meta)})"))
        url = meta.get("Home-page") or next((u.split(",", 1)[-1].strip() for u in meta.get_all("Project-URL") or []), "")
        if url:
            morceaux.append(f"Source : {url}\n")
        textes = textes_licence(dist)
        if not textes:
            sans_texte.append(nom)
            morceaux.append("Le paquet ne fournit pas de fichier de licence : voir la source ci-dessus.")
        for nom_fichier, texte in textes:
            morceaux.append(f"\n--- {nom_fichier} ---\n{texte}\n")

    morceaux.append(section("Composants natifs"))
    morceaux.append(COMPOSANTS_NATIFS)
    morceaux.append(section("Interface : bibliothèques JavaScript (static/vendor)"))
    morceaux.append((RACINE / "static" / "vendor" / "LICENCES.txt").read_text(encoding="utf-8").strip())

    dossier_programme.mkdir(parents=True, exist_ok=True)
    (dossier_programme / "LICENCES_TIERCES.txt").write_text("\n".join(morceaux) + "\n", encoding="utf-8")
    shutil.copyfile(RACINE / "LICENSE", dossier_programme / "LICENSE.txt")
    print(f"  LICENCES_TIERCES.txt et LICENSE.txt écrits dans {dossier_programme}")
    if sans_texte:
        print(f"  Sans fichier de licence (renvoi vers la source) : {', '.join(sans_texte)}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage : licences_tierces.py <dossier du programme>")
    main(Path(sys.argv[1]))
