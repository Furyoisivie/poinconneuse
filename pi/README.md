# Logiciel de la Raspberry Pi

Interface tactile de la poinçonneuse, détection des yeux par caméra,
calibration automatique caméra → œil → poinçon, et commande du slave
(Arduino UNO + CNC Shield V3) par UART. Vue d'ensemble, protocole complet et
firmware : [README principal](../README.md).

## Fichiers

| Fichier | Rôle |
|---|---|
| `gui_cnc.py` | Interface tactile (CustomTkinter) : modes de déplacement, HOME/STOP, caméra, grille, calibration, historique |
| `slave_link.py` | Liaison UART fiable dans un thread dédié : file de commandes, ACK/NAK, renvois, heartbeat, évènements |
| `protocol.py` | Format des trames `$seq,CMD,...*CRC` et CRC-8 (identique au firmware) |
| `calibration.py` | Calcul de la calibration automatique (sans interface ni matériel) |
| `grille.py` | Grille des yeux (15 × 12), décalages caméra / poinçons, œil voisin |
| `vision.py` | Capture caméra en tâche de fond et détection des yeux |
| `web_app.py` | Page web de réglage de la détection (bouton QR) |
| `params.json` | Réglages de détection de référence |
| `tests/` | Tests sans matériel (slave, caméra et mécanique simulés) |

Trois fils d'exécution : l'interface (boucle Tk), la caméra
(`vision.CameraWorker`) et la liaison UART (`slave_link.SlaveLink`).
L'interface ne bloque jamais : elle lit la dernière image et les évènements de
la liaison toutes les 20 à 50 ms. Un écran ou une caméra lents ne retardent ni
le heartbeat, ni un STOP.

## Commandes envoyées au slave

Toutes les commandes passent par `slave_link.SlaveLink` (méthodes `move()`,
`home()`, `stop()`, …), qui les numérote, les renvoie si l'`ACK` ne revient pas
et remonte les réponses à l'interface. Il n'y a pas d'autre chemin vers les
moteurs.

### Format

```
$<seq>,<CMD>[,<arg>...]*<CRC>\n
```

`seq` de 1 à 255 pour la Pi (0 pour les messages spontanés du slave), CRC-8
(polynôme 0x07, init 0x00) des octets entre `$` et `*`. Un `MOVE` est relatif,
en micromètres entiers ; son `ACK` veut dire « mouvement commencé » et sa fin
arrive par `EV,DONE,<seq>` (ou `EV,ABORTED,<seq>`).

```
Pi    → $8,MOVE,X+,300*3B
slave → $8,ACK*16                 mouvement commencé
slave → $0,EV,DONE,8*25           arrivé (même seq que la commande)

Pi    → $17,MOVE,Y+,30000*C7
slave → $17,NAK,LIMIT*AC          refusé : hors de la course
```

### Automatiques

| Quand | Trame | Renvoi sans réponse |
|---|---|---|
| Toutes les 100 ms | `HB` → `ST,<état>,<jog>,<origine>,<x_µm>,<y_µm>,<défaut>` | non (le suivant part 100 ms après) |
| Connexion, `EV,BOOT` | `VER` → `ACK,2,uno-cncshield` | 3 essais |

Exemple : `$7,HB*48` → `$7,ST,IDLE,-,1,49280,3250,-*B9` (au repos, origine
faite, X 49,280 mm, Y 3,250 mm, pas de défaut). Sans réponse pendant 400 ms,
la liaison est déclarée perdue.

### Selon l'action à l'écran

| Action | Trames envoyées | Détail |
|---|---|---|
| **Jog continu** (flèche maintenue) | `JOG,<dir>` toutes les 100 ms, puis `JOGSTOP` au relâchement | Sans `JOG` pendant 300 ms, le slave s'arrête seul |
| **Pas à pas** | `MOVE,<dir>,10` / `100` / `10000` | 10 µm, 100 µm ou 10 mm |
| **Décalage œil** | `MOVE` X puis `MOVE` Y vers l'œil voisin | Le second après `EV,DONE` du premier ; un pas de grille si la machine n'est pas sur un œil |
| **Grille** (appui sur un œil) | `MOVE` X puis `MOVE` Y | Position de l'œil sous la caméra (voir `grille.py`) |
| **Calibration Auto** | Suite de `MOVE` (voir plus bas) | Un `MOVE` à la fois, le suivant après `EV,DONE` |
| **HOME** | `RESET` si le slave est en défaut, puis `HOME` | `HOME` : X puis Y, fin par `EV,DONE` |
| **STOP** | `STOP` | Passe devant toute autre commande, renvoyé toutes les 40 ms (≈ 0,5 s) ; annule grille et calibration |
| **Redémarrer / Éteindre** | `UNHOME` | Origine effacée et drivers coupés avant la commande système ; attente de l'`ACK` 0,5 s au plus |

Nombre d'essais : `MOVE`, `HOME`, `RESET` 3 ; `JOGSTOP` 5 (toutes les 50 ms) ;
`UNHOME` 5 (toutes les 80 ms) ; `STOP` 12 (toutes les 40 ms), puis alarme
« STOP NON CONFIRMÉ ». Un renvoi garde le même `seq` : le slave ne rejoue pas
une commande déjà exécutée et renvoie la même réponse.

### Suite de MOVE (grille, décalage œil, calibration)

`gui_cnc.py` enchaîne les déplacements avec une seule suite commune
(`run_moves`) : un `MOVE` part, la suite attend son `EV,DONE`, puis envoie le
suivant. Un `NAK`, un `EV,ABORTED`, un STOP, un HOME ou une perte de liaison
arrête la suite et prévient son propriétaire (grille ou calibration). Une
seule suite à la fois.

## Calibration automatique caméra → œil → poinçon

**Testée sur la machine : fonctionne sans problème.**

But : amener exactement le poinçon choisi sur l'œil vu par la caméra.

### Repères et conventions

- **Image** : 1296 × 972 px. Le *centre de référence* est le centre du cercle
  de détection vert : centre de l'image + (`zone_offset_x`, `zone_offset_y`).
  `vision.detect_eyes` donne pour chaque œil son centre au sous-pixel (moments
  du contour) et son écart `(dx, dy)` en px par rapport à ce centre.
- **Machine** : positions en µm, remontées par le heartbeat ; `MOVE` relatif.
  1 pas moteur = 1,25 µm.
- **Échelle** : environ 54 px/mm (`px_per_mm` dans les réglages de détection),
  soit **1 px ≈ 18,5 µm ≈ 15 pas** : ±1 px est atteignable.
- **Sens et orientation de la caméra : non supposés.** La calibration les
  mesure au début de chaque passage (étape 2).
- **Décalages poinçons** (`grille.py`, repère machine). Œil centré sous la
  caméra, position à atteindre = position actuelle + décalage :

| Poinçon | Décalage depuis la caméra | Origine |
|---|---|---|
| 2,5 mm | X −48 mm, Y −12 mm | `PUNCH25_FROM_CAMERA_MM` |
| 2 mm | X −28 mm, Y −12 mm | 2,5 mm + `PUNCH20_FROM_PUNCH25_MM` (+20 mm en X, comme le code d'origine) |

  Les positions de la grille d'origine sont celles du poinçon 2,5 mm ; la
  grille vise donc la caméra avec `CAMERA_OFFSET_MM` = (+48, +12) mm, déduit des
  mêmes valeurs. Changer un décalage ne demande de modifier que `grille.py`.

### Conditions de démarrage

Le bouton **Calibration Auto** (mode *Décalage œil*) n'est actif que si tout
est réuni ; sinon la raison s'affiche sous les boutons de mode :

1. liaison avec le slave établie, firmware compatible ;
2. prise d'origine faite, slave au repos (`IDLE`), aucun déplacement en cours ;
3. caméra en marche et détection activée (interrupteur *Yeux*) ;
4. **un seul œil** détecté ;
5. œil **entièrement dans le cercle vert** : `distance + rayon ≤ zone_outer_radius` ;
6. centre de l'œil valide (valeurs finies).

En mode *Décalage œil*, la caméra reste active même si son aperçu est masqué.

### Déroulement

```
Calibration Auto
  │
  ├─ 1. Mesure de départ : écart (dx, dy) de l'œil
  │
  ├─ 2. Repère image   X+ 300 µm (rattrapage du jeu)   → mesure
  │                    X+ 300 µm                        → mesure → colonne X de J
  │                    Y+ 300 µm (rattrapage du jeu)   → mesure
  │                    Y+ 300 µm                        → mesure → colonne Y de J
  │
  ├─ 3. Centrage       tant que |dx| > 1 px ou |dy| > 1 px :
  │                      u = −J⁻¹ · (dx, dy)  →  MOVE X, MOVE Y  → mesure
  │
  ├─ 4. Compensation   MOVE X / Y du décalage du poinçon choisi
  │
  └─ 5. Fin            message de réussite, détail dans l'historique
```

Après chaque groupe de `MOVE`, la mesure attend une image prise **après**
l'arrêt des axes : 3 nouvelles images et au moins 0,25 s après le dernier
`EV,DONE`. Il faut alors exactement un œil, entièrement dans le cercle ; sinon
la calibration s'arrête (« perte de détection »).

**Étape 2 — matrice image.** Pour un `MOVE` X+ de 300 µm, l'œil se déplace de
(Δx, Δy) px : la colonne X de la matrice vaut (Δx, Δy) / 300 px/µm ; idem en
Y. La matrice

```
J = | ∂dx/∂X  ∂dx/∂Y |      (px par µm)
    | ∂dy/∂X  ∂dy/∂Y |
```

contient l'échelle, le sens, la rotation et un éventuel miroir de la caméra.
Elle est refusée (arrêt avec message) si l'une des colonnes s'écarte de plus
de ×2 de `px_per_mm`, par exemple un axe bloqué ou un œil qui glisse, ou si les
axes X et Y vus par la caméra font moins de 30°. Le premier déplacement de
chaque axe n'est pas mesuré : il rattrape le jeu mécanique.

**Étape 3 — centrage.** On cherche u = (uX, uY) µm tel que l'œil revienne au
centre : erreur + J · u = 0, soit **u = −J⁻¹ · erreur**. Chaque composante est
limitée à 2 mm par itération et arrondie au µm (au moins 2 µm si une
correction est nécessaire). Tous les déplacements finissent en venant du sens
+, pour que le jeu soit toujours rattrapé du même côté :

- X : le firmware fait déjà dépasser les `MOVE` X- de 1 mm puis revenir en X+ ;
- Y : la Pi remplace un Y- par `Y- (d + 300 µm)` puis `Y+ 300 µm`.

**Étape 4 — compensation.** Une fois |dx| ≤ 1 px et |dy| ≤ 1 px, la Pi envoie le
décalage du poinçon choisi, avec la même règle pour Y- :

```
Poinçon 2,5 mm :  $9,MOVE,X-,48000*E7   $10,MOVE,Y-,12300*5C   $11,MOVE,Y+,300*51
```

**Étape 5 — fin.** Message affiché (poinçon, erreur finale en px) et ligne
complète dans l'historique : erreur finale, déplacement net du centrage,
nombre d'itérations, décalage appliqué. Le bouton redevient disponible pour
une nouvelle calibration.

### Garde-fous et arrêts

| Situation | Réaction |
|---|---|
| STOP, HOME, changement de mode | Arrêt immédiat de la calibration (STOP envoyé pour un changement de mode) |
| `NAK` (fin de course, `LIMIT`, `BUSY`…), `EV,ABORTED` | Arrêt, raison affichée |
| Perte de la liaison | Arrêt (le slave arrête aussi ses axes) |
| Perte de l'œil, plusieurs yeux, œil hors du cercle | Arrêt « perte de détection » |
| Matrice image incohérente | Arrêt avant tout centrage |
| Plus de 15 itérations, ou 4 sans gagner 10 % d'erreur | Arrêt « ne converge pas » / « précision non atteinte » |
| Correction à plus de 6 mm du point de départ | Arrêt « correction hors limites » |
| Plus de 120 s | STOP envoyé, arrêt |
| Jog, pas à pas ou grille pendant la calibration | Refusés |
| Changement de poinçon pendant la calibration | Refusé (poinçon verrouillé) |

Les limites logicielles du slave (`AXIS_MIN_UM` / `AXIS_MAX_UM`) restent
actives : un `MOVE` hors course est refusé (`NAK,LIMIT`) et arrête la
calibration.

### Diagnostic

Chaque étape est écrite dans l'historique de l'écran et dans le journal du
service (`journalctl -u cnc_kiosk`), préfixée par « Calibration auto : ».
Exemple (essai en simulation) :

```
Calibration auto : démarrage, Poinçon 2,5 mm, œil à -24.9 / +37.2 px du centre
Calibration auto : rattrapage du jeu en X (X+ 300 µm)
Calibration auto : mesure du repère image en X (X+ 300 µm)
Calibration auto : rattrapage du jeu en Y (Y+ 300 µm)
Calibration auto : mesure du repère image en Y (Y+ 300 µm)
Calibration auto : repère image : X+ 1 mm = (+1.2, -53.2) px, Y+ 1 mm = (-54.1, -0.7) px
Calibration auto : itération 1 : erreur -56.6 / +4.5 px -> X +99 µm, Y -1044 µm
Calibration auto : centrage, itération 1 (X+ 99 µm, Y- 1344 µm, Y+ 300 µm)
Calibration auto : centré en 1 itération(s) : -0.21 / +0.17 px
Calibration auto : compensation caméra -> Poinçon 2,5 mm (X- 48000 µm, Y- 12300 µm, Y+ 300 µm)
Calibration auto : Calibration réussie : Poinçon 2,5 mm sur l'œil. Erreur finale -0.21 / +0.17 px ; ...
```

La ligne **« repère image »** donne l'orientation réelle de la caméra : ici,
un déplacement X+ fait monter l'œil dans l'image et un Y+ le fait aller à
gauche (caméra tournée d'environ 90°).

Pour lire le journal à distance :

```bash
ssh eye@192.168.1.147 journalctl -u cnc_kiosk -n 100 --no-pager
```

### Réglages

| Réglage | Fichier | Valeur |
|---|---|---|
| Décalage caméra → poinçon 2,5 mm | `grille.py` `PUNCH25_FROM_CAMERA_MM` | (−48, −12) mm |
| Décalage poinçon 2,5 → 2 mm | `grille.py` `PUNCH20_FROM_PUNCH25_MM` | (+20, 0) mm |
| Précision visée | `calibration.py` `TOLERANCE_PX` | 1 px |
| Déplacement de mesure du repère | `calibration.py` `PROBE_UM` | 300 µm |
| Dépassement pour finir en Y+ | `calibration.py` `Y_APPROACH_UM` | 300 µm |
| Correction maxi par itération / au total | `calibration.py` `MAX_STEP_UM` / `MAX_TOTAL_UM` | 2 mm / 6 mm |
| Itérations maxi / sans progrès | `calibration.py` `MAX_ITERATIONS` / `STALL_ITERATIONS` | 15 / 4 |
| Images et délai avant mesure | `gui_cnc.py` `CALIB_SETTLE_FRAMES` / `CALIB_SETTLE_S` | 3 / 0,25 s |
| Durée maximale | `gui_cnc.py` `CALIB_TIMEOUT_S` | 120 s |
| Échelle de la caméra | réglages de détection `px_per_mm` | 54 px/mm |

Si le poinçon ne tombe pas sur l'œil après une calibration réussie, corriger
les décalages dans `grille.py` : le centrage caméra, lui, ne dépend que de
l'image.

## Tests

Sans matériel, depuis ce dossier :

```bash
python -m unittest discover -s tests -v
```

- `test_liaison.py` : liaison avec un slave simulé (pertes de trames, STOP,
  homme mort, `UNHOME`…).
- `test_grille.py` : positions des yeux, voisins, course.
- `test_calibration.py` : calibration avec une caméra simulée tournée et en
  miroir, du jeu en Y et du bruit ; échelle fausse, axe bloqué, œil trop loin,
  détection instable.

Dépendances des tests sur PC : `requirements-test.txt` (sans Picamera2 ni
CustomTkinter).

## Déploiement

Depuis la racine du dépôt (Git Bash, clé SSH installée sur la Pi) :

```bash
./deploy/deploy.sh --restart
```

Voir [README principal](../README.md#déploiement-sur-la-raspberry-pi).
