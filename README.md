# Poinçonneuse CNC


![Python](https://img.shields.io/badge/Python-3.x-blue?logo=python&logoColor=white)
![C++](https://img.shields.io/badge/C%2B%2B-Arduino-blue?logo=cplusplus&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Raspberry%20Pi-C51A4A?logo=raspberrypi&logoColor=white)
![Protocol](https://img.shields.io/badge/UART-115200%20bauds-6A5ACD)
![Status](https://img.shields.io/badge/Status-Prototype-orange)

[![CI](https://github.com/Furyoisivie/poinconneuse/actions/workflows/ci.yml/badge.svg)](https://github.com/Furyoisivie/poinconneuse/actions/workflows/ci.yml)



Poinçonneuse à deux axes (X/Y) pilotée depuis un écran tactile, avec centrage
des « yeux » (pastilles) par caméra.

```
Raspberry Pi 4 (écran tactile 800×480, caméra CSI OV5647)
   │  gui_cnc.py : interface CNC + détection des yeux + interface web (port 8000)
   │
   │  UART 115 200 bauds, trames avec CRC — GPIO14 (TX) → RX, GPIO15 (RX) ← TX, masse commune
   ▼
Microcontrôleur « slave »
   prototype : LOLIN (WEMOS) D1 mini / ESP8266
   cible     : STM32 + drivers TMC2209 (carte du dossier pcb/)
```

> [!WARNING]
> **Version prototype — pas encore déployable en production.**
> Le firmware actuel tourne sur une LOLIN D1 mini et **simule** les moteurs,
> les fins de course et l'arrêt d'urgence. Le protocole, l'état machine et le
> côté Raspberry Pi sont validés sur la machine, mais la version finale demande
> encore du travail sur le code Arduino / microcontrôleur :
> - portage sur STM32 (`motion_*.cpp` et `io_*.cpp` à écrire pour le matériel réel) ;
> - pilotage réel des TMC2209 (STEP/DIR, rampes d'accélération) ;
> - lecture des vrais fins de course et d'un arrêt d'urgence câblé, watchdog ;
> - réglage de la course utile (`AXIS_MAX_UM`) et des vitesses ;
> - acquisition des données capteurs.

## Organisation

| Dossier | Contenu |
|---|---|
| `pi/` | Code de la Raspberry Pi, déployé dans `~/camera_project` |
| `pi/gui_cnc.py` | Interface tactile : jog, pas à pas, HOME/STOP, caméra, historique, Wi-Fi, veille, redémarrage, arrêt |
| `pi/vision.py` | Capture caméra en tâche de fond et détection des yeux (mode couleur ou mode sombre) |
| `pi/web_app.py` | Page web de réglage de la détection (flux vidéo + curseurs), ouverte par le bouton QR |
| `pi/params.json` | Réglages de détection de référence (la machine garde les siens, voir Déploiement) |
| `pi/outils/` | Outils autonomes : calibration du champ de vision et fisheye, tests UART, ancienne page `detection_yeux.py` |
| `firmware/lolin_slave/` | Firmware de prototypage ESP8266, découpé en modules (protocole, liaison, état machine, mouvements, entrées) |
| `pcb/` | Projet KiCad de la carte de commande (STM32, TMC2209, E/S, alimentation) et nomenclatures |
| `deploy/` | Script de déploiement vers la Pi et service systemd de l'interface |

## Liaison UART Pi ↔ slave (115 200 bauds)

Une trame par ligne, avec numéro de séquence et CRC :

```
$<seq>,<CMD>[,<arg>...]*<CRC>
        ex. $12,MOVE,X+,100*15
```

- `seq` : 1..255 pour les commandes de la Pi, repris dans la réponse ; 0 pour
  les messages spontanés du slave.
- `CRC` : CRC-8 (polynôme 0x07, init 0x00) des octets entre `$` et `*`,
  en hexadécimal. Implémenté dans `pi/protocol.py` et dans le firmware.

Version du protocole : **2** (`PROTOCOL_VERSION` dans `pi/protocol.py` et
dans le firmware, à incrémenter des deux côtés à chaque changement incompatible).

| Pi → slave | Réponse | Rôle |
|---|---|---|
| `HB` (toutes les 100 ms) | `ST,<état>,<jog>,<origine 0\|1>,<x_µm>,<y_µm>,<défaut>` | Heartbeat ; la Pi mesure le temps aller-retour |
| `VER` (à chaque connexion et après `EV,BOOT`) | `ACK,<version>,<nom>` | Firmware incompatible → mouvements bloqués côté Pi |
| `JOG,<X+\|X-\|Y+\|Y->` (toutes les 100 ms tant que le bouton est maintenu) | `ACK` / `NAK,<BUSY\|FAULT\|LIMIT>` | Jog « homme mort » |
| `JOGSTOP` | `ACK` | Relâchement du bouton (n'arrête pas un MOVE/HOME) |
| `STOP` | `ACK` | Arrêt prioritaire, toujours accepté |
| `MOVE,<dir>,<µm>` | `ACK` / `NAK,<RANGE\|BUSY\|FAULT\|NOHOME\|LIMIT>` | Déplacement relatif, en micromètres entiers |
| `HOME` | `ACK` / `NAK,<BUSY\|FAULT>` | Prise d'origine (X puis Y) |
| `RESET` | `ACK` / `NAK,ESTOP` | Acquittement d'un défaut |
| trame invalide | `NAK,<CRC\|FMT\|ARG\|UNK\|LEN>` | |

L'`ACK` d'un `MOVE`/`HOME` veut dire « mouvement commencé » ; la fin est
signalée par `EV,DONE,<seq>` ou `EV,ABORTED,<seq>` (même `seq` que la commande).

Messages spontanés du slave : `EV,BOOT,<version>`, `EV,LINKLOST`,
`EV,JOGTIMEOUT`, `EV,SOFTLIMIT`, `EV,DONE,<seq>`, `EV,ABORTED,<seq>`,
`EV,FAULT,<LIMIT|ESTOP|HOME>`.

**État machine du slave**

```
          JOG ┌─────┐ JOGSTOP / STOP / homme mort / bout de course
        ┌────►│ JOG ├──────────────┐
        │     └─────┘              ▼
     ┌──┴───┐  MOVE (origine faite) ┌────────┐  arrivée (EV,DONE) / STOP (EV,ABORTED)
     │ IDLE ├──────────────────────►│ MOVING ├──────► IDLE
     └──┬───┘                       └────────┘
        │ HOME  ┌────────┐ X puis Y : recherche du fin de course mini, recul à 0
        └──────►│ HOMING ├──────► IDLE, origine faite (EV,DONE)
                └────────┘

  tout état ──► FAULT : LINK  liaison perdue          → s'efface au retour de la liaison
                        LIMIT fin de course touché    → RESET + nouvelle origine
                        ESTOP arrêt d'urgence          → RESET refusé tant qu'il est enfoncé
                        HOME  fin de course introuvable → RESET + nouvelle origine
```

- Un seul mouvement à la fois (`NAK,BUSY`), aucun `MOVE` avant une origine (`NAK,NOHOME`).
- Origine faite : `MOVE` et jog limités à la course utile `0..AXIS_MAX_UM` (à
  régler dans le firmware) ; sans origine, seuls les fins de course protègent.
- Sur l'écran, le bouton **HOME** acquitte un défaut puis refait l'origine.
- Sur le prototype LOLIN, les axes, fins de course et l'arrêt d'urgence sont
  **simulés** (`motion_sim.cpp`, `io_sim.cpp`) : c'est la seule partie à
  réécrire pour le STM32 (STEP/DIR des TMC2209, entrées capteurs), voir
  « Firmware » plus bas.

**Sécurités**

| Situation | Réaction |
|---|---|
| Plus aucune trame de la Pi pendant 400 ms | Le slave arrête tout, passe en `FAULT`, éteint sa LED |
| Plus de réponse du slave pendant 400 ms | La Pi affiche « Liaison perdue » et oublie le jog en cours |
| Plus de `JOG` pendant 300 ms (Pi figée, `JOGSTOP` perdu) | Le slave arrête l'axe |
| Commande sans `ACK` après 80 ms | Renvoyée à l'identique ; le slave ne la rejoue pas (anti-doublon sur le `seq`) |
| `STOP` | Passe devant les autres commandes, renvoyé toutes les 40 ms (≈ 0,5 s), puis alarme « STOP NON CONFIRMÉ » |

Ces sécurités logicielles ne remplacent pas un arrêt d'urgence matériel qui
coupe directement l'alimentation des moteurs.

Côté Pi, la liaison tourne dans son propre thread (`pi/slave_link.py`) : un
écran ou une caméra lents ne retardent ni le heartbeat ni un STOP.

Tests sans matériel (slave simulé, pertes de trames injectées), depuis `pi/` :

```bash
python -m unittest discover -s tests -v
```

Les scripts `pi/outils/test_uart_*.py` utilisent l'ancien protocole (texte
brut à 9600 bauds) et ne fonctionnent plus avec ce firmware.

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

Le firmware est découpé en modules ; chaque module garde ses variables dans
son `.cpp` (`static`) et n'expose que des fonctions dans son `.h` :

| Fichier | Rôle |
|---|---|
| `Programme_slave.ino` | `setup()` et `loop()` uniquement |
| `config.h` | Réglages partagés : version, vitesses, course, délais, broches, `SLAVE_SIMULATION` |
| `protocol.h/.cpp` | Trames `$seq,CMD,...*CRC`, CRC-8, envoi des réponses et évènements |
| `link.h/.cpp` | Lecture UART, heartbeat, anti-doublon, perte de liaison, LED |
| `machine.h/.cpp` | État machine et commandes (description complète du protocole) |
| `motion.h` + `motion_sim.cpp` | Mouvements des axes ; version simulée |
| `io.h` + `io_sim.cpp` | Fins de course et arrêt d'urgence ; version simulée |

Dépendances : `link` → `machine` → `motion` / `io` ; tous utilisent `protocol`
et `config`. Pour la carte STM32 : passer `SLAVE_SIMULATION` à 0 et écrire
`motion_tmc2209.cpp` et `io_stm32.cpp` en respectant `motion.h` et `io.h` ;
protocole, liaison et état machine restent inchangés. Les futurs modules
(acquisition capteurs, etc.) suivent le même principe.

## Détection des yeux

- **Mode couleur** (par défaut) : un œil est ce qui s'écarte de la couleur locale
  du fond (ΔE en Lab), qu'il soit plus clair ou plus sombre. Fonctionne pour les
  yeux noirs, rouges, jaunes, dorés, bleus, gris ou blancs cerclés de rouge.
- **Mode sombre** : ancien comportement (pixels sombres ou très saturés).
- Taille des yeux réglée en millimètres via l'échelle px/mm (54 px/mm estimés,
  à recalibrer si la caméra ou sa hauteur changent).
- Les réglages sont identiques sur l'écran (engrenage de la carte Caméra) et
  sur la page web, et partagés en direct.
## Architecture du système

Le diagramme suivant présente l'architecture logicielle et matérielle
du système, les différents modules et leurs interactions.

![Diagramme d'architecture de la poinçonneuse CNC](images/architecture.png)