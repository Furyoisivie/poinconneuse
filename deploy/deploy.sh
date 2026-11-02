#!/usr/bin/env bash
# Déploie le code de pi/ sur la Raspberry Pi.
#
#   ./deploy/deploy.sh             copie, vérifie et installe les fichiers
#   ./deploy/deploy.sh --restart   idem, puis relance l'interface (mot de passe sudo demandé)
#
# - L'ancienne version de chaque fichier est gardée dans ~/camera_project/archives/.
# - params.json n'est jamais écrasé : ce sont les réglages faits sur la machine.
# - Chaque fichier est vérifié (empreinte MD5 + compilation Python) avant installation.

set -euo pipefail

PI_HOST="${PI_HOST:-eye@192.168.1.147}"
PI_DIR="${PI_DIR:-camera_project}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SSH=(ssh -C -o BatchMode=yes -o ConnectTimeout=10)

FILES=(gui_cnc.py grille.py calibration.py vision.py web_app.py protocol.py slave_link.py
       outils/calib_FOV.py outils/test_uart_cnc.py outils/test_uart_reception.py
       outils/detection_yeux.py outils/camera.py outils/web_stream.py)

upload() {
    # Envoi par ssh + cat : scp coupait parfois la connexion sur ce réseau.
    local f="$1" i
    for i in 1 2 3 4; do
        if "${SSH[@]}" "$PI_HOST" "mkdir -p ~/$PI_DIR/$(dirname "$f") && cat > ~/$PI_DIR/$f.new" < "$ROOT/pi/$f"; then
            return 0
        fi
        echo "  nouvel essai ($i) pour $f"; sleep 1
    done
    return 1
}

echo "Envoi vers $PI_HOST:~/$PI_DIR"
for f in "${FILES[@]}"; do
    upload "$f" || { echo "ÉCHEC de l'envoi de $f"; exit 1; }
    local_md5=$(md5sum "$ROOT/pi/$f" | cut -d' ' -f1)
    remote_md5=$("${SSH[@]}" "$PI_HOST" "md5sum ~/$PI_DIR/$f.new" | cut -d' ' -f1)
    [ "$local_md5" = "$remote_md5" ] || { echo "Empreinte différente pour $f"; exit 1; }
    echo "  ok  $f"
done

"${SSH[@]}" "$PI_HOST" bash -s -- "$PI_DIR" "${FILES[@]}" <<'REMOTE'
set -e
dir="$1"; shift
cd ~/"$dir"
# Vérification de syntaxe dans un dossier temporaire : __pycache__ peut
# appartenir à root (l'interface tourne en root) et refuser l'écriture.
check_dir=$(mktemp -d)
for f in "$@"; do PYTHONPYCACHEPREFIX="$check_dir" python3 -m py_compile "$f.new"; done
rm -rf "$check_dir"
ts=$(date +%Y%m%d_%H%M%S)
mkdir -p archives
for f in "$@"; do
    if [ -f "$f" ]; then
        if cmp -s "$f" "$f.new"; then rm "$f.new"; continue; fi
        cp -p "$f" "archives/$(basename "$f").bak_$ts"
    fi
    mv "$f.new" "$f"
    echo "  installé  $f"
done
# Cache Python appartenant éventuellement à root : sans importance, Python
# recompile tout fichier source plus récent que son cache.
rm -rf __pycache__ outils/__pycache__ 2>/dev/null || true
REMOTE

if [ "${1:-}" = "--restart" ]; then
    echo "Relance de l'interface (mot de passe sudo de la Pi) :"
    ssh -t "$PI_HOST" sudo systemctl restart cnc_kiosk.service
else
    echo "Terminé. Pour charger la nouvelle version :"
    echo "  ssh -t $PI_HOST sudo systemctl restart cnc_kiosk.service"
fi
