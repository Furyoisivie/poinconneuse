# Poinçonneuse CNC

Poinçonneuse à deux axes (X/Y) pilotée depuis un écran tactile, avec centrage
des « yeux » (pastilles) par caméra.

```
Raspberry Pi 4 (écran tactile 800×480, caméra CSI OV5647)
   │  gui_cnc.py : interface CNC + détection des yeux + interface web (port 8000)
   │
   │  UART 9600 bauds — GPIO14 (TX) → RX, GPIO15 (RX) ← TX, masse commune
   ▼
Microcontrôleur « slave »
   prototype : LOLIN (WEMOS) D1 mini / ESP8266
   cible     : STM32 + drivers TMC2209 (carte du dossier pcb/)
```

## Organisation

| Dossier | Contenu |
|---|---|
| `pi/` | Code de la Raspberry Pi, déployé dans `~/camera_project` |
| `pi/gui_cnc.py` | Interface tactile : jog, pas à pas, HOME/STOP, caméra, historique, Wi-Fi, veille, redémarrage, arrêt |
| `pi/vision.py` | Capture caméra en tâche de fond et détection des yeux (mode couleur ou mode sombre) |
| `pi/web_app.py` | Page web de réglage de la détection (flux vidéo + curseurs), ouverte par le bouton QR |
| `pi/params.json` | Réglages de détection de référence (la machine garde les siens, voir Déploiement) |
| `pi/outils/` | Outils autonomes : calibration du champ de vision et fisheye, tests UART, ancienne page `detection_yeux.py` |
| `firmware/lolin_slave/` | Firmware de prototypage ESP8266 (réception des commandes, heartbeat) |
| `pcb/` | Projet KiCad de la carte de commande (STM32, TMC2209, E/S, alimentation) et nomenclatures |
| `deploy/` | Script de déploiement vers la Pi et service systemd de l'interface |

## Protocole UART (texte, une commande par ligne terminée par `\n`)

| Pi → slave | Réponse | Rôle |
|---|---|---|
| `PING` (toutes les 500 ms) | `PONG` | Heartbeat dans les deux sens : la Pi affiche « UART déconnecté » après 1,5 s sans `PONG` ; le slave coupe le jog après 1,5 s sans aucune ligne reçue |
| `JOG <X+\|X-\|Y+\|Y-> FLAG ON/OFF` | `SIM JOG …` | Jog continu tant que le bouton est maintenu |
| `MOVE <dir> <mm>` | `SIM MOVE …` | Déplacement relatif (0,01 / 0,1 / 10 mm) |
| `HOME`, `STOP` | `SIM … OK` | Prise d'origine, arrêt |

Le slave envoie aussi `EVENT LINK LOST` quand la liaison est perdue, et
`ERROR …` en cas de commande invalide.

## Déploiement sur la Raspberry Pi

Depuis Git Bash, à la racine du dépôt (connexion SSH par clé vers `eye@192.168.1.21`) :

```bash
./deploy/deploy.sh             # envoie, vérifie (MD5 + compilation) et installe
./deploy/deploy.sh --restart   # idem, puis relance l'interface (mot de passe sudo)
```

- L'ancienne version de chaque fichier modifié est gardée dans `~/camera_project/archives/`.
- `params.json` n'est jamais écrasé : ce sont les réglages faits sur la machine.
  Pour récupérer ceux de la machine dans le dépôt :
  `ssh eye@192.168.1.21 cat camera_project/params.json > pi/params.json`
- L'interface est lancée au démarrage par `deploy/cnc_kiosk.service`
  (`/etc/systemd/system/cnc_kiosk.service` sur la Pi).

Dépendances sur la Pi (paquets Debian) : `python3-picamera2`, `python3-opencv`,
`python3-flask`, `python3-serial`, `python3-pil`, et `customtkinter`.

## Firmware de prototypage (LOLIN D1 mini)

Ouvrir `firmware/lolin_slave/Programme_slave/Programme_slave.ino` dans l'IDE
Arduino, carte « LOLIN(WEMOS) D1 R2 & mini » (cœur ESP8266), ou :

```bash
arduino-cli compile --fqbn esp8266:esp8266:d1_mini firmware/lolin_slave/Programme_slave
```

Les broches TX/RX du D1 mini sont partagées avec son port USB : débrancher la
Pi pour flasher, et l'USB d'un PC pour tester avec la Pi. La LED intégrée est
allumée quand la liaison avec la Pi est active.

## Détection des yeux

- **Mode couleur** (par défaut) : un œil est ce qui s'écarte de la couleur locale
  du fond (ΔE en Lab), qu'il soit plus clair ou plus sombre. Fonctionne pour les
  yeux noirs, rouges, jaunes, dorés, bleus, gris ou blancs cerclés de rouge.
- **Mode sombre** : ancien comportement (pixels sombres ou très saturés).
- Taille des yeux réglée en millimètres via l'échelle px/mm (54 px/mm estimés,
  à recalibrer si la caméra ou sa hauteur changent).
- Les réglages sont identiques sur l'écran (engrenage de la carte Caméra) et
  sur la page web, et partagés en direct.
