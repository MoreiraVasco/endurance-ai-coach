<#
Envoie le code de l'application sur un serveur Linux (Jetson, Raspberry Pi, mini-PC...) et l'y installe ou l'y met à
jour avec deploiement/linux/installer.sh. Le plus simple : double-cliquer sur deploiement\Envoyer_vers_Linux.bat.

    Envoyer_vers_Linux.bat                            cible SSH « xavier » (alias du fichier ~/.ssh/config)
    Envoyer_vers_Linux.bat -Cible res@machine.local   autre serveur
    Envoyer_vers_Linux.bat -CopierBase                copie aussi la base de ce PC, qui remplace celle du serveur

Le serveur doit accepter une connexion SSH par clé. Ne partent que les fichiers du projet suivis par Git, ou nouveaux
et non ignorés : ni .env, ni base, ni jetons des montres, ni clés Gemini. Avec -CopierBase, la base qui était sur le
serveur est gardée à côté (avant-copie.endurance.db) ; les clés Gemini et la montre sont à ressaisir sur le serveur.
#>
param(
    [string]$Cible = "xavier",
    [switch]$CopierBase
)
[Console]::OutputEncoding = [Text.Encoding]::UTF8   # noms de fichiers accentués renvoyés par Git

function Invoke-Etape([string]$Message, [scriptblock]$Commande) {
    Write-Host "== $Message"
    & $Commande
    if ($LASTEXITCODE -ne 0) { throw "Échec : $Message (code $LASTEXITCODE)." }
}

$projet = Split-Path -Parent $PSScriptRoot
$travail = Join-Path $env:TEMP "endurance_envoi"
$tar = Join-Path $env:SystemRoot "System32\tar.exe"
Remove-Item -Recurse -Force $travail -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $travail | Out-Null
Push-Location $projet
try {
    # Fichiers suivis par Git, ou nouveaux et non ignorés : le .gitignore écarte .env, data/, les jetons et les clés
    $fichiers = @(git -c core.quotepath=off ls-files -co --exclude-standard | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    if ($fichiers.Count -eq 0) { throw "Aucun fichier à envoyer : Git est-il installé ?" }
    [IO.File]::WriteAllLines((Join-Path $travail "fichiers.txt"), [string[]]$fichiers, (New-Object Text.UTF8Encoding $false))
    Invoke-Etape "Archive du code ($($fichiers.Count) fichiers)" { & $tar -czf (Join-Path $travail "code.tgz") -T (Join-Path $travail "fichiers.txt") }

    Invoke-Etape "Préparation de ~/endurance-coach sur $Cible" { ssh $Cible "mkdir -p ~/endurance-coach && rm -rf ~/endurance-coach/app.new && mkdir ~/endurance-coach/app.new" }
    Push-Location $travail   # chemins relatifs pour scp : « C:\... » serait lu comme un nom de machine
    try { Invoke-Etape "Envoi du code" { scp -q code.tgz "${Cible}:endurance-coach/code.tgz" } } finally { Pop-Location }

    if ($CopierBase) {
        $base = (python -c "import config; print(config.DB_PATH)" | Select-Object -Last 1).Trim()
        if (-not (Test-Path -LiteralPath $base)) { throw "Base introuvable : $base" }
        # Sauvegarde SQLite, et non simple copie du fichier : la copie reste cohérente même si l'appli tourne sur ce PC
        Invoke-Etape "Copie de la base de ce PC" { python -c "import pathlib, sqlite3, sys; s = sqlite3.connect(pathlib.Path(sys.argv[1]).as_uri() + '?mode=ro', uri=True); d = sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()" $base (Join-Path $travail "endurance.db") }
        Push-Location $travail
        try { Invoke-Etape "Envoi de la base" { scp -q endurance.db "${Cible}:endurance-coach/endurance.db.nouvelle" } } finally { Pop-Location }
        # Commande entre apostrophes : $f est pour le shell du serveur. L'ancienne base garde son journal (-wal). Une base
        # restée sous l'ancien nom (ironman.db) est mise de côté de la même façon.
        Invoke-Etape "Remplacement de la base sur $Cible (l'ancienne est gardée en avant-copie.endurance.db)" { ssh $Cible 'cd ~/endurance-coach && mkdir -p donnees/data && (systemctl --user stop endurance-coach 2>/dev/null || true) && for f in endurance.db endurance.db-wal endurance.db-shm ironman.db ironman.db-wal ironman.db-shm; do if [ -f donnees/data/$f ]; then mv -f donnees/data/$f donnees/data/avant-copie.$f; fi; done && mv endurance.db.nouvelle donnees/data/endurance.db && chmod 600 donnees/data/endurance.db' }
    }

    Invoke-Etape "Installation sur $Cible" { ssh $Cible "cd ~/endurance-coach && tar -xzf code.tgz -C app.new && rm -f code.tgz && bash app.new/deploiement/linux/installer.sh" }
    Write-Host ""
    Write-Host "Terminé."
} catch {
    Write-Host ""
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    Pop-Location
    Remove-Item -Recurse -Force $travail -ErrorAction SilentlyContinue   # ne laisse aucune copie de la base
}
