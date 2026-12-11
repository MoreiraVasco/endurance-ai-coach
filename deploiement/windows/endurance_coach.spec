# -*- mode: python ; coding: utf-8 -*-
"""
Recette PyInstaller du programme Windows (dossier EnduranceAICoach, sans console), utilisée par
fabriquer_installateur.ps1 : python -m PyInstaller deploiement/windows/endurance_coach.spec

Embarque Python, le code et l'interface (static) ; jamais les données ni les secrets du dossier du projet
(.env, base, jetons des montres, clés), que fabriquer_installateur.ps1 vérifie après coup.
"""
import re
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ICI = Path(SPECPATH)  # noqa: F821 - défini par PyInstaller
RACINE = ICI.parent.parent
VERSION = re.search(r'^VERSION = "([0-9.]+)"', (RACINE / "config.py").read_text(encoding="utf-8"), re.M).group(1)
NUMEROS = tuple(int(n) for n in (VERSION.split(".") + ["0", "0", "0"])[:4])

a = Analysis(  # noqa: F821
    [str(ICI / "lanceur.py")],
    pathex=[str(RACINE)],
    datas=[(str(RACINE / "static"), "static")],
    excludes=["tkinter", "_tkinter", "turtledemo", "idlelib", "pytest"],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EnduranceAICoach",
    icon=str(ICI / "icone.ico"),
    console=False,
    upx=False,
    version=VSVersionInfo(
        ffi=FixedFileInfo(filevers=NUMEROS, prodvers=NUMEROS),
        kids=[
            StringFileInfo([
                StringTable("040C04B0", [  # français, Unicode
                    StringStruct("CompanyName", "Endurance AI Coach"),
                    StringStruct("FileDescription", "Endurance AI Coach"),
                    StringStruct("FileVersion", VERSION),
                    StringStruct("InternalName", "EnduranceAICoach"),
                    StringStruct("OriginalFilename", "EnduranceAICoach.exe"),
                    StringStruct("ProductName", "Endurance AI Coach"),
                    StringStruct("ProductVersion", VERSION),
                ])
            ]),
            VarFileInfo([VarStruct("Translation", [0x040C, 1200])]),
        ],
    ),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="EnduranceAICoach")  # noqa: F821
