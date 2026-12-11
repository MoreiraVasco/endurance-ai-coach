#!/usr/bin/env bash
# Installe ou met à jour Endurance AI Coach sur un serveur Linux (Jetson, Raspberry Pi, mini-PC…), sans droits root.
# Lancé par deploiement/envoyer_vers_linux.ps1 depuis le PC, une fois le nouveau code copié dans ~/endurance-coach/app.new.
# Lancé à la main sans app.new, il répare l'installation du code déjà en place (Python, dépendances, service).
#
#   ~/endurance-coach/app       code de l'application (remplacé à chaque mise à jour ; app.old = version précédente)
#   ~/endurance-coach/donnees   base, jetons des montres, clés Gemini : jamais touché par une mise à jour
#   ~/endurance-coach/venv      Python 3.13 et dépendances de l'application
#   ~/endurance-coach/outils    uv et Python, téléchargés une seule fois (le Python du système n'est pas modifié)
#
# L'application écoute seulement sur 127.0.0.1 : elle n'a pas de mot de passe. Pour l'ouvrir depuis le PC ou le
# téléphone, passer par Tailscale (« tailscale serve », jamais « tailscale funnel », qui l'ouvrirait à tout Internet).
set -euo pipefail

RACINE="${ENDURANCE_RACINE:-$HOME/endurance-coach}"
PORT="${ENDURANCE_PORT:-7255}"
VERSION_PYTHON="3.13"
SERVICE="endurance-coach"
NOUVEAU="$RACINE/app.new"
APP="$RACINE/app"
ANCIEN="$RACINE/app.old"
DONNEES="$RACINE/donnees"
VENV="$RACINE/venv"
OUTILS="$RACINE/outils"
UNITE="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$SERVICE.service"
UTILISATEUR="${USER:-$(id -un)}"
UV="$OUTILS/uv"
export UV_PYTHON_INSTALL_DIR="$OUTILS/python"
export UV_CACHE_DIR="$OUTILS/cache"

etape() { printf '\n== %s\n' "$*"; }
echec() { printf '\nÉCHEC : %s\n' "$*" >&2; exit 1; }

if [ -f "$NOUVEAU/app.py" ]; then
    SOURCE="$NOUVEAU"
elif [ -f "$APP/app.py" ]; then
    SOURCE="$APP"
    echo "Pas de nouveau code dans $NOUVEAU : réparation de l'installation en place."
else
    echec "aucun code dans $NOUVEAU : lance l'envoi depuis le PC (deploiement\\Envoyer_vers_Linux.bat)."
fi
command -v curl >/dev/null || echec "curl est nécessaire (sudo apt install curl)."
command -v systemctl >/dev/null || echec "systemd est nécessaire pour lancer l'application au démarrage."
mkdir -p "$DONNEES" "$OUTILS" "$(dirname "$UNITE")"
chmod 700 "$DONNEES"

# 1. uv : télécharge un Python récent et les dépendances, sans toucher au Python du système
if [ ! -x "$UV" ]; then
    etape "Installation de uv dans $OUTILS"
    curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$OUTILS" sh
    [ -x "$UV" ] || echec "uv n'a pas été installé dans $OUTILS."
fi

# 2. Python et dépendances (l'environnement n'est recréé que s'il manque ou n'a pas la bonne version de Python)
etape "Python $VERSION_PYTHON et dépendances"
if ! "$VENV/bin/python" -c "import sys; sys.exit('%d.%d' % sys.version_info[:2] != '$VERSION_PYTHON')" 2>/dev/null; then
    rm -rf "$VENV"
    "$UV" venv --python "$VERSION_PYTHON" --python-preference only-managed "$VENV"
fi
"$UV" pip install --python "$VENV/bin/python" -r "$SOURCE/requirements.txt"

# 3. Le nouveau code doit se charger avant de remplacer celui qui tourne
etape "Vérification du code"
( cd "$SOURCE" && ENDURANCE_DATA_DIR="$DONNEES" "$VENV/bin/python" -c "import app" ) \
    || echec "le code ne se charge pas : la version en place n'a pas été remplacée."

# 4. Remplacement du code (la version précédente est gardée dans app.old)
if [ "$SOURCE" = "$NOUVEAU" ]; then
    etape "Mise en place du nouveau code"
    rm -rf "$ANCIEN"
    if [ -d "$APP" ]; then mv "$APP" "$ANCIEN"; fi
    mv "$NOUVEAU" "$APP"
fi

# 5. Service de l'utilisateur : démarre l'application, la relance si elle s'arrête
etape "Service $SERVICE"
cat > "$UNITE" <<FIN_UNITE
[Unit]
Description=Endurance AI Coach (http://127.0.0.1:$PORT)

[Service]
WorkingDirectory=$APP
Environment=ENDURANCE_DATA_DIR=$DONNEES
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONUTF8=1
ExecStart=$VENV/bin/python -m uvicorn app:app --host 127.0.0.1 --port $PORT
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
FIN_UNITE
systemctl --user daemon-reload
systemctl --user enable "$SERVICE" >/dev/null 2>&1
systemctl --user restart "$SERVICE"

# 6. L'application doit répondre ; sinon retour à la version précédente
etape "Vérification de l'application"
# Sans message d'erreur : l'application met quelques secondes à démarrer (6 s sur une Jetson Xavier NX)
repond() { curl -fs -o /dev/null -m 5 "http://127.0.0.1:$PORT/"; }
for _ in $(seq 1 45); do
    if repond; then break; fi
    sleep 1
done
if ! repond; then
    journalctl --user-unit "$SERVICE" -n 30 --no-pager 2>/dev/null || true
    if [ "$SOURCE" = "$NOUVEAU" ] && [ -d "$ANCIEN" ]; then
        echo "Retour à la version précédente."
        rm -rf "$APP.echec"
        mv "$APP" "$APP.echec"
        mv "$ANCIEN" "$APP"
        systemctl --user restart "$SERVICE"
    fi
    echec "l'application ne répond pas sur le port $PORT."
fi
if ! curl -fsS -o /dev/null -m 30 "http://127.0.0.1:$PORT/api/dashboard"; then
    echo "Attention : le tableau de bord ne répond pas (journal : journalctl --user-unit $SERVICE -n 50)."
fi

echo
echo "Endurance AI Coach tourne sur cette machine : http://127.0.0.1:$PORT ($("$VENV/bin/python" --version))."
if [ "$(loginctl show-user "$UTILISATEUR" -p Linger --value 2>/dev/null)" != "yes" ]; then
    echo "À faire une fois, pour qu'elle démarre avec la machine et tourne même sans session ouverte :"
    echo "    sudo loginctl enable-linger $UTILISATEUR"
fi
if ! command -v tailscale >/dev/null 2>&1; then
    echo "Pour l'ouvrir depuis le PC et le téléphone : installe Tailscale (README, « Serveur Linux et Tailscale »)."
elif ! tailscale serve status 2>/dev/null | grep -q "127.0.0.1:$PORT"; then
    echo "Pour l'ouvrir depuis tes appareils Tailscale :"
    echo "    sudo tailscale serve --bg $PORT"
fi
