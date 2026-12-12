"""
Lance toutes les suites de tests/ (fichiers test_*.py), chacune dans son propre processus Python, puis affiche le
bilan. Aucun outil à installer : seules les dépendances de l'application (requirements.txt) sont utilisées.

    python tests/lancer_tests.py                  toutes les suites
    python tests/lancer_tests.py gemini coros     seulement les suites dont le nom contient « gemini » ou « coros »
    python tests/lancer_tests.py -v               affiche aussi le détail des suites réussies

Code de sortie : 0 si toutes les suites passent, 1 sinon. Chaque suite travaille dans un dossier jetable, sur une
base d'exemple fabriquée, sans réseau : la vraie base, les vraies clés et les vrais comptes ne sont jamais utilisés.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

TESTS = Path(__file__).resolve().parent
DELAI_MAX_S = 600


def main() -> int:
    verbeux = "-v" in sys.argv[1:]
    filtres = [a.lower() for a in sys.argv[1:] if not a.startswith("-")]
    suites = sorted(p for p in TESTS.glob("test_*.py") if not filtres or any(f in p.stem.lower() for f in filtres))
    if not suites:
        print("Aucune suite ne correspond.")
        return 1
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    resultats = []
    debut_total = time.monotonic()
    for suite in suites:
        debut = time.monotonic()
        try:
            proc = subprocess.run([sys.executable, str(suite)], cwd=TESTS, env=env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=DELAI_MAX_S)
            code, sortie = proc.returncode, proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            code, sortie = -1, f"{exc.stdout or ''}\nDÉLAI DÉPASSÉ ({DELAI_MAX_S} s)"
        duree = time.monotonic() - debut
        bilan = next((ligne for ligne in reversed(sortie.splitlines()) if ligne.startswith("BILAN")), "pas de bilan")
        ok = code == 0
        resultats.append(ok)
        print(f"{'OK    ' if ok else 'ÉCHEC '} {suite.stem:<30} {duree:6.1f} s  {bilan.removeprefix('BILAN : ')}")
        if not ok or verbeux:
            print("      " + "\n      ".join(sortie.rstrip().splitlines()[-40:]))
    nb_ok = sum(resultats)
    print(f"\n{nb_ok}/{len(resultats)} suites réussies en {time.monotonic() - debut_total:.0f} s")
    return 0 if nb_ok == len(resultats) else 1


if __name__ == "__main__":
    sys.exit(main())
