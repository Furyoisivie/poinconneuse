# Interface tactile de la poinçonneuse

Captures de chaque vue de l'écran tactile de la Raspberry Pi
(`pi/gui_cnc.py`), avec les interactions et commandes envoyées au slave
pour chacune. Les captures ont été prises sur PC via
`pi/outils/simule_interface.py` (fenêtre 800 × 480, taille de l'écran DSI
d'origine) : l'aperçu caméra et la barre d'état montrent les fallbacks
« indisponible » / « liaison perdue ».

> Protocole, format de trames, sécurités : voir le [README
> principal](../README.md) et [`pi/README.md`](../pi/README.md).

---

## 1. Accueil — mode Jog continu

![Accueil, jog continu](01_accueil.png)

Vue par défaut au démarrage de l'interface.

**Barre du haut (gauche → droite)**
- `CNC Control` : titre.
- Indicateur de liaison : point vert + état slave (`IDLE`, `MOVING`,
  `JOG`, `HOMING`, `FAULT`) ou point rouge + « Liaison perdue » si le
  heartbeat n'est plus confirmé au bout de 400 ms.
- `Grille` : ouvre la [grille plein écran des 180 yeux](#4--grille-des-yeux).
- `QR` : ouvre la [fenêtre du QR code](#7--qr-code--interface-web) pour
  rejoindre l'interface web depuis un téléphone.
- Engrenage : ouvre les [Paramètres généraux](#5--options--paramètres).
- Redémarrer : `UNHOME` au slave, puis `reboot` de la Pi (confirmation
  modale).
- Éteindre (appui long 1,5 s) : `UNHOME` au slave, puis `poweroff` de la Pi.

**Colonne de gauche — commandes axes**
- Trois onglets de mode : **Jog continu** (sélectionné ici), **Pas à pas**,
  **Décalage œil**.
- Message « Maintenir une flèche pour déplacer en continu ».
- Pavé Y+ / X- / X+ / Y- avec repère `X / Y` au centre.
- **Jog continu — comportement** : tant que la flèche reste enfoncée, la
  Pi envoie `JOG,<dir>` toutes les 100 ms ; au relâchement (ou si le
  doigt quitte le bouton), elle envoie `JOGSTOP`. Si aucune `JOG` ne
  parvient au slave pendant 300 ms (Pi figée, `JOGSTOP` perdu), le
  slave arrête l'axe tout seul : c'est le jog « homme mort ».
- `HOME` (orange) : si le slave est en `FAULT`, envoie `RESET` pour
  acquitter puis `HOME`. La prise d'origine fait X puis Y et se termine
  par `EV,DONE,<seq>`.
- `STOP` (rouge) : prioritaire. Passe devant toute autre commande, est
  renvoyé toutes les 40 ms jusqu'à confirmation, puis alarme « STOP non
  confirmé » après 12 essais (≈ 0,5 s). Annule aussi toute suite
  automatique de `MOVE` (grille, calibration).

**Colonne de droite — caméra**
- En-tête : titre `Caméra`, interrupteur **Yeux** (active la détection),
  engrenage (ouvre les [Réglages de détection](#6--réglages-de-détection-des-yeux)).
- Aperçu temps réel 480 × 360, flux annoté avec la zone de détection et
  les yeux trouvés. En l'absence de caméra (simulation ou matériel
  débranché), le cadre affiche « Caméra indisponible ».

---

## 2. Mode Pas à pas

![Pas à pas](02_pas_a_pas.png)

Onglet **Pas à pas** actif.

- Message « Chaque appui déplace de l'avance choisie ».
- Sélecteur d'avance en bas : **10 µm**, **100 µm**, **10 mm** (ici
  100 µm est actif).
- **Comportement** : chaque appui sur une flèche envoie un unique
  `MOVE,<dir>,<avance_µm>`. Pas de maintien : il faut relâcher et ré‑appuyer
  pour un second pas. L'`ACK` du slave veut dire « mouvement commencé » ;
  la fin est signalée par `EV,DONE,<seq>`. Un pas trop grand est refusé
  par le slave avec `NAK,LIMIT` ou `NAK,RANGE`.
- Le pavé Y+/X-/X+/Y- et le reste de l'interface (HOME/STOP, caméra,
  historique) restent disponibles.

---

## 3. Mode Décalage œil (calibration automatique)

![Décalage œil + calibration auto](03_decalage_oeil.png)

Onglet **Décalage œil** actif.

- Ligne de statut : « Calibration indisponible : liaison avec le slave
  absente » (ici), ou le motif précis (origine à faire, pas d'œil
  détecté, œil hors du cercle vert…). Le bouton **Calibration Auto** n'est
  actif que quand toutes les conditions sont réunies : liaison OK,
  firmware compatible, HOME fait, `IDLE`, détection active, **un seul** œil
  entièrement dans le cercle vert.
- **Comportement des flèches** : chaque appui passe à l'œil voisin dans
  la grille. Si la machine est déjà à moins d'un demi-pas d'un œil, la
  position exacte du voisin est visée (`MOVE` en X puis en Y, via la
  suite `run_moves` de `gui_cnc.py`) ; sinon, un pas de grille sec
  (8,9558 mm en X, 7,115 mm en Y).
- Sélecteur **Poinçon 2,5 mm / Poinçon 2 mm** : fige le poinçon visé pour
  la calibration. Changer de poinçon en cours de calibration est refusé.
- **Calibration Auto** (bouton orange, ici tronqué « atio ») : centre
  l'œil sous la caméra à ±1 px puis envoie le décalage caméra → poinçon
  choisi.
  - Jacobien image hardcodé depuis `px_per_mm` et l'orientation fixée
    (caméra montée tête-en-bas) : plus de phase de mesure préalable.
  - Centrage par `u = −J⁻¹·erreur`, 15 itérations max, 4 sans progrès =
    abandon, correction > 6 mm = abandon.
  - Déplacements terminés en venant du sens + (compensation du jeu : un
    `Y-` est remplacé par `Y-(d+300)` puis `Y+300`).
  - Détail des étapes dans l'historique (`Calibration auto : …`) et
    dans `journalctl -u cnc_kiosk`.

---

## 4. Grille des yeux

![Grille plein écran](04_grille.png)

Déclenchée par le bouton `Grille` de la barre du haut.

- Plein écran : 15 colonnes × 12 lignes = 180 yeux, dessinés à leurs
  positions réelles (pas 8,9558 × 7,115 mm) étirées à l'écran. Origine en
  bas à gauche (colonne 1 / ligne 1), comme sur la machine.
- **Appui sur un œil** : enchaîne `MOVE X` puis `MOVE Y` (le second après
  l'`EV,DONE` du premier) pour amener l'œil, de façon approximative, sous
  la caméra. Un seul œil visé à la fois.
- Code couleur :
  - **Orange** : œil en cours d'approche.
  - **Bleu** : dernier œil atteint.
- **STOP** (en haut à droite) : annule la suite de MOVE et les suivants
  prévus. Même rôle que le STOP de la page principale, mais toujours
  visible pendant le survol de la grille.
- **Fermer** : retour à la page d'accueil (aucun mouvement interrompu
  côté slave : il faut STOP pour ça).
- Prérequis : prise d'origine faite. Avec la course actuelle du firmware
  (X 0..190 mm, Y −6..74,5 mm), tous les 180 yeux rentrent, mais la
  première ligne (−8,75 mm) est sous `AXIS_MIN_UM` : elle sera refusée
  tant que le firmware n'est pas rouvert.

---

## 5. Options / Paramètres

![Fenêtre Paramètres](05_options.png)

Ouverte par l'engrenage de la barre du haut.

- **IP** (coin supérieur droit) : adresse IP actuelle de la Pi. Même
  valeur que celle encodée dans le QR.
- **Afficher l'historique des commandes** : montre ou masque le panneau
  d'historique à droite de la page d'accueil.
- **Afficher le retour caméra** : même chose pour l'aperçu caméra. En
  mode *Décalage œil*, la caméra reste active même si masquée (nécessaire
  à la calibration).
- **Réseau Wi-Fi** : SSID + mot de passe ; bouton **Voir** pour afficher
  le mot de passe en clair pendant la saisie ; **Connecter** en bas lance
  `nmcli` (ou équivalent) pour rejoindre le réseau. Résultat affiché sous
  les champs.
- **Offsets caméra → poinçons (mm)** : les deux lignes éditables
  définissent le `MOVE` exact à faire depuis « œil centré sous la
  caméra » pour l'amener sous chaque poinçon.
  - Poinçon 2,5 mm : (−48 ; 0) mm par défaut.
  - Poinçon 2 mm : (−27,6 ; −0,35) mm par défaut.
  - **Enregistrer** persiste les valeurs dans `pi/machine_params.json` et
    les applique immédiatement à `grille.PUNCH_OFFSETS_MM` : la prochaine
    calibration auto utilise les nouveaux offsets, sans redémarrage. Le
    label « Enregistré » s'affiche en vert à côté du bouton ; en cas de
    saisie invalide, un message rouge précise le champ fautif.
- **Fermer** (en bas à droite) : ferme la fenêtre sans toucher aux
  réglages non enregistrés.

---

## 6. Réglages de détection des yeux

![Réglages détection](06_reglages_detection.png)

Ouverte par l'engrenage de la carte **Caméra**, à droite de l'interrupteur
*Yeux*. Fenêtre plein écran de grande largeur : tous les curseurs sont
visibles d'un coup.

- Onglets en haut à gauche : **Flux annoté** (image avec zone de
  détection + yeux trouvés) ou **Masque binaire** (sortie de
  segmentation). Le reste du panneau de gauche est l'aperçu caméra.
- **Détection des yeux active** : interrupteur global. Équivalent à
  l'interrupteur *Yeux* de la page d'accueil, synchronisé en direct.

**ZONE DE DÉTECTION** (cercle vert + cible orange visibles sur le flux)
- Rayon cercle extérieur (vert) : limite au-delà de laquelle les yeux
  sont ignorés.
- Rayon cercle intérieur (orange) : seuil « œil centré ».
- Décalage centre X / Y : repositionne le centre de référence par rapport
  au centre image (prévu pour compenser un centre optique décalé).

**SEGMENTATION**
- **Mode couleur** (recommandé) : détection par écart au fond local en
  ΔE Lab, fonctionne pour les yeux noirs, rouges, jaunes, dorés, bleus,
  gris ou blancs cerclés. Seuil fixe ou Otsu automatique.
- **Mode sombre** (ancien) : seuils absolus sur sombre + saturation iris
  (les curseurs correspondants deviennent cliquables).
- Fenêtre d'estimation du fond : rayon en px pour la moyenne locale du
  fond.
- Flou gaussien : lissage préalable.

**MORPHOLOGIE**
- Suppression des traits (px) : efface les traits noirs de la grille sur
  le masque, pour ne pas les compter comme œil.
- Fermeture pupille / iris : bouche les petits trous à l'intérieur des
  pastilles.

**TAILLE DES YEUX** (en bas, hors cadre ici)
- Échelle `px_per_mm` (54 px/mm estimés) : convertit le rayon pixel en
  diamètre mm. Alimente **directement** la calibration auto (Jacobien
  hardcodé = diag(−s, +s), s = px_per_mm/1000).
- Diamètre min / max en mm : filtre les contours trop petits ou trop
  gros.

**Boutons bas**
- **Enregistrer** : persiste dans `pi/params.json` et pousse les
  réglages en direct à `vision.py` et à la page web.
- **Défaut** : recharge les valeurs d'usine.
- **Fermer** : ferme sans enregistrer.

Les mêmes réglages sont disponibles sur la page web (bouton QR),
partagés en direct : un changement d'un côté est visible immédiatement
de l'autre.

---

## 7. QR code — interface web

![QR vers l'interface web](07_qr_code.png)

Ouverte par le bouton `QR` de la barre du haut.

- QR codé avec `http://<ip_pi>:8000/` : flashable depuis un téléphone sur
  le même réseau.
- URL en clair sous le QR (clic → copie dans le presse-papier sur les
  systèmes qui le supportent).
- La page web (`pi/web_app.py`, Flask) montre le flux vidéo en live avec
  les mêmes réglages de détection que l'écran — utile pour régler la
  caméra loin de la machine.
- **Fermer** : ferme la popup. La page web reste accessible tant que le
  service `cnc_kiosk.service` tourne.

---

## Régénérer les captures

Depuis la racine du dépôt :

```bash
python pi/outils/simule_interface.py
```

Le script patche `overrideredirect(False)`, met la fenêtre en 800 × 480
(écran DSI d'origine), ouvre successivement chaque vue et grabe la zone
de la fenêtre dans `docs/screens/*.png`. Marche sans Picamera2 ni port
série (fallbacks « indisponible » / « Liaison perdue »). Il reste à
copier manuellement dans ce dossier `Interface/` les PNG qui ont
réellement changé.
