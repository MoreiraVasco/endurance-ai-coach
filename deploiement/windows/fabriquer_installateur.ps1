<#
Fabrique l'installateur Windows d'Endurance AI Coach : dist\EnduranceAICoach-Setup-<version>.exe, le fichier à
partager par un lien (GitHub Releases, Google Drive...).

  1. Environnement Python de fabrication (construction\venv) : dépendances de l'application, PyInstaller, pywebview
  2. Programme autonome (PyInstaller) : construction\pyinstaller\dist\EnduranceAICoach, avec LICENSE.txt et
     LICENCES_TIERCES.txt (licences de Python et des bibliothèques embarquées)
  3. Contrôles : aucune donnée ni aucun secret embarqué, puis essai du programme (--auto-test : données d'essai
     temporaires, sans fenêtre ni réseau)
  4. Installateur (Inno Setup 6)

Prérequis (une fois) : Python 3.13 et Inno Setup 6 (winget install JRSoftware.InnoSetup).
La version vient de config.py (VERSION). Chaque installateur partagé doit avoir une version plus haute que le précédent,
sinon les installations existantes ne voient pas la mise à jour :
    Fabriquer_installateur_Windows.bat -Nouvelle          version suivante (1.4.0 -> 1.5.0), écrite dans config.py
    Fabriquer_installateur_Windows.bat -Version 1.4.1     version choisie
    Fabriquer_installateur_Windows.bat                    version actuelle de config.py, sans la changer
#>
param(
    # Interpréteur qui crée l'environnement de fabrication s'il n'existe pas (défaut : py -3.13, sinon python)
    [string]$Python = "",
    # Version à écrire dans config.py avant de fabriquer (ex. 1.4.1)
    [string]$Version = "",
    # Passe à la version suivante (1.4.0 -> 1.5.0)
    [switch]$Nouvelle
)
$ErrorActionPreference = "Stop"

$Racine = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Construction = Join-Path $Racine "construction"
$Venv = Join-Path $Construction "venv"
$Py = Join-Path $Venv "Scripts\python.exe"
$DistPI = Join-Path $Construction "pyinstaller\dist"
$TravailPI = Join-Path $Construction "pyinstaller\travail"
$Programme = Join-Path $DistPI "EnduranceAICoach"
$Exe = Join-Path $Programme "EnduranceAICoach.exe"
$Sortie = Join-Path $Racine "dist"

function Etape([string]$Texte) { Write-Host ""; Write-Host "== $Texte" -ForegroundColor Cyan }
function Echec([string]$Texte) { Write-Host ""; Write-Host "ÉCHEC : $Texte" -ForegroundColor Red; exit 1 }
function Lancer([string]$Programme, [string[]]$Arguments, [string]$Quoi) {
    & $Programme @Arguments
    if ($LASTEXITCODE -ne 0) { Echec "$Quoi (code $LASTEXITCODE)" }
}

$FichierConfig = Join-Path $Racine "config.py"
$Config = [IO.File]::ReadAllText($FichierConfig)
$Actuelle = [regex]::Match($Config, '(?m)^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"').Groups[1].Value
if (-not $Actuelle) { Echec "VERSION introuvable dans config.py" }
if ($Nouvelle -and $Version) { Echec "choisis -Nouvelle ou -Version, pas les deux" }
if ($Nouvelle) {
    $Morceaux = $Actuelle.Split(".")
    $Version = "$($Morceaux[0]).$([int]$Morceaux[1] + 1).0"
}
if ($Version) {
    if ($Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') { Echec "version invalide : $Version (attendu : 1.5.0)" }
    if ([version]$Version -lt [version]$Actuelle) { Echec "la version $Version est plus basse que celle de config.py ($Actuelle)" }
    if ($Version -ne $Actuelle) {
        # Fins de ligne et encodage (UTF-8 sans BOM) du fichier conservés
        $Config = [regex]::Replace($Config, '(?m)^VERSION = "[0-9.]+"', "VERSION = `"$Version`"")
        [IO.File]::WriteAllText($FichierConfig, $Config, (New-Object Text.UTF8Encoding $false))
        Write-Host "Version $Actuelle -> $Version (config.py)"
    }
} else {
    $Version = $Actuelle
}
Write-Host "Endurance AI Coach $Version"
if (Test-Path (Join-Path $Racine "dist\EnduranceAICoach-Setup-$Version.exe")) {
    Write-Host "Attention : un installateur $Version existe déjà ; il sera remplacé. Pour le partager comme mise à jour, relance avec -Nouvelle." -ForegroundColor Yellow
}

# --- 1. Environnement de fabrication ------------------------------------------------------------------------------
Etape "Environnement Python de fabrication"
if (-not (Test-Path $Py)) {
    if ($Python) { $Createur = @($Python) }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { $Createur = @("py", "-3.13") }
    else { $Createur = @("python") }
    $ArgsCreateur = @($Createur | Select-Object -Skip 1) + @("-m", "venv", $Venv)
    Lancer $Createur[0] $ArgsCreateur "création de l'environnement Python"
}
Lancer $Py @("-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", (Join-Path $Racine "requirements.txt"),
    "pyinstaller==6.22.3", "pywebview==6.2.1") "installation des dépendances"
Write-Host "  OK"

# --- 2. Programme autonome ---------------------------------------------------------------------------------------
Etape "Programme autonome (PyInstaller)"
Lancer $Py @("-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--distpath", $DistPI,
    "--workpath", $TravailPI, (Join-Path $PSScriptRoot "endurance_coach.spec")) "PyInstaller"
if (-not (Test-Path $Exe)) { Echec "programme introuvable : $Exe" }
# Licences à joindre au programme : celle de l'application (MIT) et celles de tout ce qu'il embarque
Lancer $Py @((Join-Path $PSScriptRoot "licences_tierces.py"), $Programme) "licences des composants tiers"
Write-Host "  OK"

# --- 3. Contrôles ------------------------------------------------------------------------------------------------
Etape "Contrôle : ni donnée ni secret embarqués"
$NomsInterdits = @(".env", "secrets.json", "endurance.db", ".garmin_tokens", ".coros_tokens", ".connexions", "diagnostic_coros.json")
$Interdits = @(Get-ChildItem -Path $Programme -Recurse -Force | Where-Object {
    ($NomsInterdits -contains $_.Name) -or (@(".db", ".sqlite3", ".xlsx", ".xlsm") -contains $_.Extension)
})
if ($Interdits.Count -gt 0) {
    $Interdits | ForEach-Object { Write-Host "  $($_.FullName)" }
    Echec "fichiers à ne pas distribuer dans le programme"
}
Write-Host "  OK"

Etape "Essai du programme (données d'essai, sans fenêtre ni réseau)"
$Essai = Join-Path $Construction "auto-test"
if (Test-Path $Essai) { Remove-Item -Recurse -Force $Essai }
New-Item -ItemType Directory -Path $Essai | Out-Null
$Processus = Start-Process -FilePath $Exe -ArgumentList @("--auto-test", "`"$Essai`"") -Wait -PassThru
$Rapport = Join-Path $Essai "auto-test.json"
if (Test-Path $Rapport) { Get-Content $Rapport -Raw -Encoding UTF8 | Write-Host }
if ($Processus.ExitCode -ne 0) { Echec "essai du programme (journal : $Essai\journal\endurance-coach.log)" }
Remove-Item -Recurse -Force $Essai
Write-Host "  OK"

# --- 4. Installateur ---------------------------------------------------------------------------------------------
Etape "Installateur (Inno Setup)"
$Iscc = $null
$Commande = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if ($Commande) { $Iscc = $Commande.Source }
foreach ($Chemin in @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe")) {
    if (-not $Iscc -and (Test-Path $Chemin)) { $Iscc = $Chemin }
}
if (-not $Iscc) { Echec "Inno Setup 6 introuvable (winget install JRSoftware.InnoSetup)" }
New-Item -ItemType Directory -Force -Path $Sortie | Out-Null
Lancer $Iscc @("/Q", "/DVersion=$Version", "/DSource=$Programme", "/DSortie=$Sortie",
    (Join-Path $PSScriptRoot "installateur.iss")) "Inno Setup"

$Setup = Join-Path $Sortie "EnduranceAICoach-Setup-$Version.exe"
if (-not (Test-Path $Setup)) { Echec "installateur introuvable : $Setup" }
$Taille = [math]::Round((Get-Item $Setup).Length / 1MB, 1)
$Empreinte = (Get-FileHash -Algorithm SHA256 $Setup).Hash

Etape "Terminé"
Write-Host "  $Setup ($Taille Mo)"
Write-Host "  SHA-256 : $Empreinte"
Write-Host "  À partager par un lien, avec la notice deploiement\windows\Notice_installation.md"
