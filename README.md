# Poinçonneuse CNC


![Python](https://img.shields.io/badge/Python-3.x-blue?logo=python&logoColor=white)
![C++](https://img.shields.io/badge/C%2B%2B-Arduino-blue?logo=cplusplus&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Raspberry%20Pi-C51A4A?logo=raspberrypi&logoColor=white)
![Protocol](https://img.shields.io/badge/UART-115200%20bauds-6A5ACD)
![Status](https://img.shields.io/badge/Status-Proof%20of%20Concept%20%28POC%29%20%E2%80%94%20install%C3%A9%20sur%20la%20machine%2C%20fonctionne-brightgreen)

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
   machine   : Arduino UNO + CNC Shield V3 (pilotage réel des moteurs)
   prototype : LOLIN (WEMOS) D1 mini / ESP8266 (moteurs simulés)
   à venir   : STM32 + drivers TMC2209 (carte du dossier pcb/)
```

> [!WARNING]
> **Proof of Concept (POC) — installé sur la machine, fonctionne ; pas encore
> la version finale.**
> La machine tourne avec le slave Arduino UNO + CNC Shield V3 et la
> **calibration automatique caméra → œil → poinçon a été testée sur la machine :
> elle fonctionne sans problème**. Restent notamment l'écran 7 pouces, la
> calibration de la caméra et l'arrêt d'urgence (voir [TODO](#todo)).

## État d'avancement

**Fait**

- [x] Liaison Pi ↔ slave fiable : trames avec CRC, ACK/NAK, renvoi, anti-doublon,
      heartbeat 10 Hz, jog « homme mort », STOP prioritaire (protocole v2).
- [x] État machine du slave : origine, `MOVE` / `HOME`, défauts, limites logicielles.
- [x] Pilotage réel des moteurs sur Arduino UNO + CNC Shield V3, repris du code
      de la machine : rampe trapézoïdale, prise d'origine en 4 phases, rattrapage
      de jeu en X ; pas générés par interruption (Timer1).
- [x] Interface tactile : jog continu, pas à pas, HOME/STOP, caméra et détection
      des yeux, historique, interface web.
- [x] Grille plein écran des 180 yeux (15 × 12), origine en bas à gauche.
- [x] Mode « Décalage œil » : passage d'un œil au voisin en X / Y.
- [x] Calibration automatique caméra → œil → poinçon (2,5 mm / 2 mm),
      **testée sur la machine, fonctionne sans problème**.
- [x] Origine effacée (`UNHOME`) avant un arrêt ou un redémarrage de la Pi.
- [x] Tests sans matériel : Pi (slave, caméra et mécanique simulés) et firmware
      (g++, Timer1 émulé) ; CI GitHub (tests + compilation UNO et LOLIN).

<a id="todo"></a>
**TODO** (dans l'ordre, avant la fin du PCB)

- [ ] **Redimensionner l'interface pour un écran 7 pouces (1280×720).** Elle est
      dessinée pour l'écran actuel de 800×480 : la fenêtre prend bien la taille
      de l'écran, mais l'aperçu caméra (`PREVIEW_SIZE` 320×240), les polices, le
      pavé de flèches et la ligne du mode « Décalage œil » ont des tailles fixes
      dans `pi/gui_cnc.py`. Format 16:9 au lieu de 5:3.
- [ ] **Calibration avec la caméra** : échelle réelle `px_per_mm` (54 px/mm
      estimés aujourd'hui), champ de vision et distorsion de l'objectif (outil
      existant `pi/outils/calib_FOV.py`), centre de référence du cercle de
      détection.
- [ ] **Coder la détection du bouton d'arrêt d'urgence.** Côté slave, tout est
      prêt sauf la lecture de l'entrée : `hwEstop()` dans
      `firmware/lolin_slave/Programme_slave/io_cncshield.cpp` renvoie toujours
      `false`. L'état machine gère déjà le défaut `ESTOP` (arrêt, drivers
      coupés, `EV,FAULT,ESTOP`, `RESET` refusé tant que le bouton est enfoncé)
      et la Pi l'affiche. À faire : choisir une broche libre du CNC Shield
      (A3 ou D12 : inutilisées par le firmware actuel, ex-liaison ESP32-CAM du
      code d'origine, vérifier qu'elles ne sont plus câblées), contact NF en
      `INPUT_PULLUP` (fil coupé = arrêt d'urgence), anti-rebond comme les fins
      de course, test dans `firmware/tests`.
- [ ] Arrêt d'urgence **matériel** coupant directement l'alimentation des moteurs
      (le logiciel ne le remplace pas).
- [ ] Mesurer la course réelle et régler `AXIS_MAX_UM` (estimée à 150 × 80 mm,
      pas de fin de course maxi) : au-delà, les colonnes 13 à 15 et la ligne 12
      de la grille sont refusées sous la caméra.
- [ ] Watchdog matériel du microcontrôleur.
- [ ] Portage sur STM32 + TMC2209 (`motion_*.cpp` et `io_*.cpp`, carte `pcb/`).
- [ ] Acquisition des données capteurs.

## Organisation

| Dossier | Contenu |
|---|---|
| `pi/` | Code de la Raspberry Pi, déployé dans `~/camera_project` — détails dans [`pi/README.md`](pi/README.md) |
| `pi/gui_cnc.py` | Interface tactile : jog, pas à pas, HOME/STOP, caméra, historique, Wi-Fi, veille, redémarrage, arrêt |
| `pi/calibration.py` | Calibration automatique caméra → œil → poinçon (calcul seul, testé sans matériel) |
| `pi/grille.py` | Grille des yeux (15 × 12) : position de chaque œil et MOVE pour l'amener sous la caméra |
| `pi/vision.py` | Capture caméra en tâche de fond et détection des yeux (mode couleur ou mode sombre) |
| `pi/web_app.py` | Page web de réglage de la détection (flux vidéo + curseurs), ouverte par le bouton QR |
| `pi/params.json` | Réglages de détection de référence (la machine garde les siens, voir Déploiement) |
| `pi/outils/` | Outils autonomes : calibration du champ de vision et fisheye, tests UART, ancienne page `detection_yeux.py` |
| `firmware/lolin_slave/` | Firmware du slave (UNO + CNC Shield V3 ou LOLIN simulée), découpé en modules (protocole, liaison, état machine, mouvements, entrées) |
| `firmware/tests/` | Tests du firmware sur PC (g++), mécanique simulée au niveau des broches |
| `firmware/reference/` | Code d'origine de la machine (Poinconneuse_A), source de la rampe et de la prise d'origine |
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
| `UNHOME` (boutons Redémarrer / Éteindre de l'écran) | `ACK` | Arrêt, origine effacée, drivers coupés : nouvelle prise d'origine obligatoire |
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
        │ HOME  ┌────────┐ X puis Y : approche rapide, recul, approche lente, dégagement
        └──────►│ HOMING ├──────► IDLE, origine faite (EV,DONE)
                └────────┘

  tout état ──► FAULT : LINK  liaison perdue          → s'efface au retour de la liaison
                        LIMIT fin de course touché    → RESET + nouvelle origine
                        ESTOP arrêt d'urgence          → RESET refusé tant qu'il est enfoncé
                        HOME  fin de course introuvable → RESET + nouvelle origine
```

- Un seul mouvement à la fois (`NAK,BUSY`), aucun `MOVE` avant une origine (`NAK,NOHOME`).
- Origine faite : `MOVE` et jog limités à la course utile `AXIS_MIN_UM..AXIS_MAX_UM`
  (à régler dans le firmware) ; sans origine, seuls les fins de course protègent.
- Sur l'écran, le bouton **HOME** acquitte un défaut puis refait l'origine.
- `MOVE` vers le moins en X : rattrapage de jeu (dépassement de 1 mm puis retour).
- Défaut (sauf liaison perdue) : drivers coupés, nouvelle origine nécessaire.
- Sur le prototype LOLIN, les axes, fins de course et l'arrêt d'urgence sont
  **simulés** (`motion_sim.cpp`, `io_sim.cpp`), voir « Firmware » plus bas.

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

Depuis Git Bash, à la racine du dépôt (connexion SSH par clé vers `eye@192.168.1.147`) :

```bash
./deploy/deploy.sh             # envoie, vérifie (MD5 + compilation) et installe
./deploy/deploy.sh --restart   # idem, puis relance l'interface (mot de passe sudo)
```

- L'ancienne version de chaque fichier modifié est gardée dans `~/camera_project/archives/`.
- `params.json` n'est jamais écrasé : ce sont les réglages faits sur la machine.
  Pour récupérer ceux de la machine dans le dépôt :
  `ssh eye@192.168.1.147 cat camera_project/params.json > pi/params.json`
- L'interface est lancée au démarrage par `deploy/cnc_kiosk.service`
  (`/etc/systemd/system/cnc_kiosk.service` sur la Pi).
- L'écran DSI 720×1280 est basculé en paysage par `deploy/40-dsi-rotation.conf`
  (`/etc/X11/xorg.conf.d/40-dsi-rotation.conf` sur la Pi) : rotation Xorg à droite
  et matrice `libinput` pour que le toucher Goodix suive.

Dépendances sur la Pi (paquets Debian) : `python3-picamera2`, `python3-opencv`,
`python3-flask`, `python3-serial`, `python3-pil`, et `customtkinter`.

## Firmware du slave

Ouvrir `firmware/lolin_slave/Programme_slave/Programme_slave.ino` dans l'IDE
Arduino. La couche matérielle est choisie d'après la carte sélectionnée
(`SLAVE_SIMULATION` dans `config.h`) :

| Carte | Couche | Compilation |
|---|---|---|
| Arduino UNO + CNC Shield V3 | réelle : `motion_stepper.cpp`, `io_cncshield.cpp` | `arduino-cli compile --fqbn arduino:avr:uno firmware/lolin_slave/Programme_slave` |
| LOLIN(WEMOS) D1 R2 & mini | simulée : `motion_sim.cpp`, `io_sim.cpp` | `arduino-cli compile --fqbn esp8266:esp8266:d1_mini firmware/lolin_slave/Programme_slave` |

Sur les deux cartes, TX/RX sont partagés avec le port USB : débrancher la
Pi pour flasher, et l'USB d'un PC pour tester avec la Pi. Sur la LOLIN, la
LED intégrée est allumée quand la liaison avec la Pi est active ; sur le UNO,
D13 est la broche SpinDir du CNC Shield (bouton de la machine) et n'est pas
utilisée.

**Machine réelle (UNO + CNC Shield V3)** — repris du code de la machine
(`firmware/reference/Poinconneuse_A-main`, `moteur.h` / `homing.h` /
`mouvements.h`) :

| Réglage (`config.h`) | Valeur |
|---|---|
| Broches | EN 8 (actif bas), STEP X/Y 2/3, DIR X/Y 5/6, fins de course mini X/Y 9/10 (actifs bas, anti-rebond 1 ms) |
| Mécanique | 800 pas/mm (1 pas = 1,25 µm) |
| Vitesses | 2,5 mm/s (2 000 pas/s) en jog et en `MOVE` |
| Rampe trapézoïdale | départ 800 pas/s, accélération 16 000 pas/s², triangulaire sur les trajets courts |
| Prise d'origine | rapide 2,5 mm/s → recul 3 mm → lente → dégagement jusqu'au relâchement ; X : origine au capteur, puis 5 mm ; Y : capteur à −10 mm, puis 0 |
| Rattrapage de jeu | 1 mm en X, sur les `MOVE` vers le moins |

Les pas sont générés par l'interruption du Timer1 (prédiviseur 8, 0,5 µs) :
leur cadence ne dépend pas de la boucle principale (trames UART). Les arrêts
(`STOP`, `JOGSTOP`, fin de course) sont immédiats : les vitesses
sont assez basses pour ne pas perdre de pas. La grille, la cartographie, la
calibration par ESP32-CAM et l'écran LCD du code d'origine ne sont pas repris
dans le slave : ces fonctions reviennent à la Raspberry Pi.

Le firmware est découpé en modules ; chaque module garde ses variables dans
son `.cpp` (`static`) et n'expose que des fonctions dans son `.h` :

| Fichier | Rôle |
|---|---|
| `Programme_slave.ino` | `setup()` et `loop()` uniquement |
| `config.h` | Réglages partagés : version, vitesses, course, prise d'origine, broches, `SLAVE_SIMULATION` |
| `protocol.h/.cpp` | Trames `$seq,CMD,...*CRC`, CRC-8, envoi des réponses et évènements |
| `link.h/.cpp` | Lecture UART, heartbeat, anti-doublon, perte de liaison, LED |
| `machine.h/.cpp` | État machine, commandes et prise d'origine (description complète du protocole) |
| `motion.h` + `motion_stepper.cpp` / `motion_sim.cpp` | Mouvements des axes : STEP/DIR avec rampe / simulation |
| `io.h` + `io_cncshield.cpp` / `io_sim.cpp` | Fins de course et arrêt d'urgence : CNC Shield / simulation |

Dépendances : `link` → `machine` → `motion` / `io` ; tous utilisent `protocol`
et `config`. Pour la carte STM32 : écrire `motion_tmc2209.cpp` et
`io_stm32.cpp` en respectant `motion.h` et `io.h` ; protocole, liaison et état
machine restent inchangés.

Tests sur PC, sans carte (prise d'origine, rattrapage de jeu, rampe, défauts),
depuis la racine du dépôt :

```bash
bash firmware/tests/run_tests.sh
```

## Grille des yeux

Le bouton **Grille** de la barre du haut ouvre une grille plein écran de
15 colonnes × 12 lignes (180 yeux, dessinés à leurs positions réelles étirées
à l'écran). Un appui sur un œil envoie `MOVE` en X puis
en Y (le second après `EV,DONE` du premier) pour amener l'œil, de façon
approximative, sous la caméra. Orange = déplacement en cours, bleu = dernier
œil atteint ; STOP annule la suite.

- Positions reprises du code d'origine (`pi/grille.py`) : premier œil à
  X 1,28 / Y −8,75 mm, pas de 8,9565 mm en X et 7,133 mm en Y, rotation de
  0,00206 rad. Sans les corrections de calibration ni la cartographie œil par œil.
- Les positions d'origine sont celles du poinçon 2,5 mm ; la grille vise la
  caméra : `CAMERA_OFFSET_MM` = (+48, +12) mm, déduit des décalages poinçons
  (ci-dessous). Avec la course estimée (`AXIS_MAX_UM` 150 × 80 mm), les
  colonnes 13 à 15 et la ligne 12 sont refusées (`LIMIT`) : course à mesurer.
- Prise d'origine obligatoire ; Y descend jusqu'à −9,5 mm (`AXIS_MIN_UM` du firmware).

Mode **Décalage œil** (à côté de Jog continu et Pas à pas) : chaque flèche
passe à l'œil voisin (X± = colonne voisine, Y± = ligne voisine). Si la machine
est sur un œil (à moins d'un demi-pas), la position exacte du voisin est visée,
sans dérive d'arrondi ; sinon, déplacement d'un pas de grille (8,9565 / 7,133 mm).

## Calibration automatique caméra → œil → poinçon

**Testée sur la machine : fonctionne sans problème.**

Dans le mode **Décalage œil** : sélecteur **Poinçon 2,5 mm / Poinçon 2 mm** et
bouton **Calibration Auto**, actif seulement avec un seul œil entièrement dans
le cercle de détection. La Pi mesure d'abord le repère de la caméra (deux petits
déplacements par axe), centre l'œil à ±1 px, puis amène le poinçon choisi sur
l'œil (œil sous la caméra → poinçon 2,5 mm : X −48 / Y −12 mm ; poinçon 2 mm :
X −28 / Y −12 mm).

Méthode détaillée, garde-fous et commandes envoyées au slave :
[`pi/README.md`](pi/README.md#calibration-automatique-caméra--œil--poinçon).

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