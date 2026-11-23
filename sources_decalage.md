# Sources de décalage résiduel poinçon ↔ œil

Liste exhaustive des causes suspectées du décalage résiduel entre le centre
de l'œil visé et le point d'impact réel du poinçon, après une calibration
automatique réussie (le centrage caméra lui-même se termine à ±1 px ≈
±18 µm). Les résidus observés sont typiquement de quelques dizaines à
quelques centaines de microns.

Chaque cause est décrite avec :
- l'ordre de grandeur plausible de son effet sur la précision finale,
- une piste pour la **mesurer** ou l'isoler des autres,
- une piste pour la **mitiger** quand c'est faisable.

Les causes sont classées de celles qui touchent la mesure (vision) à
celles qui touchent l'exécution (mécanique), en passant par le modèle de
grille et la référence caméra → poinçon.

---

## 1. Vision — caméra et détection d'œil

### 1.1 Détection imparfaite du barycentre
- **Cause** : le barycentre de la pastille (`cv2.moments`) saute d'un
  pixel à l'autre d'une frame à l'autre sur les yeux à bavure, dégradé
  d'iris ou bord dentelé. Le raffinage sous-pixel par intersection des
  deux traits noirs (`refine_center_with_traits` dans `pi/vision.py`)
  réduit fortement le problème, mais retombe sur le barycentre pastille
  si les traits sont trop faibles ou absents.
- **Ordre** : 1 à 3 px ≈ 20 à 60 µm en l'absence de raffinage ; < 0,5 px
  (≈ 10 µm) avec les traits.
- **Détection** : regarder l'overlay — un indicateur **P** (magenta) en
  haut à droite du flux veut dire que l'œil courant n'a pas été raffiné
  par les traits. Lancer `pi/outils/mesure_grille.py` et comparer les
  écart-types des positions mesurées sur 8 yeux (sx, sy). Au-delà de
  10 µm d'écart-type, c'est la vision qui domine le bruit.
- **Mitigation** : améliorer l'impression des yeux (bords nets),
  s'assurer que les deux traits noirs passent bien sur chaque œil visé,
  ajuster les seuils `TRAIT_MIN_SPAN_FRACTION` / `TRAIT_MIN_CONTRAST`.

### 1.2 Traits de grille mal effacés dans le masque
- **Cause** : la morphologie (`Suppression des traits`) peut laisser des
  pixels des traits noirs attachés au contour de la pastille. Résultat :
  le contour devient asymétrique, `fitEllipse` déporte le centre.
- **Ordre** : 0,5 à 2 px ≈ 10 à 40 µm selon l'épaisseur résiduelle.
- **Détection** : passer la fenêtre de **Masque binaire** dans les
  réglages de détection ; chercher des « doigts » qui débordent du
  disque.
- **Mitigation** : augmenter le curseur `Suppression des traits (px)` ;
  si trop agressif (il grignote la pastille), revenir en arrière et
  compter plutôt sur le raffinage par les traits (§1.1) qui, lui, n'est
  pas gêné par ces débordements.

### 1.3 Variation de luminosité / balance des blancs
- **Cause** : le capteur OV5647 ajuste automatiquement l'exposition et
  les gains. Un changement de lumière ambiante entre deux yeux de la
  même feuille modifie le seuil Otsu, donc le contour détecté et le
  centre. Impacte aussi la robustesse du raffinage traits noirs
  (contraste faible = fallback pastille).
- **Ordre** : 0,2 à 1 px ≈ 5 à 20 µm sur les variations lentes ; peut
  monter à plusieurs px si l'éclairage bat (fenêtre ouverte, néons en
  bout de vie).
- **Détection** : regarder l'histogramme de `_tmp_strip.jpg`
  (voir `prise de vue beta/`) : si les 10 détections sur le même œil
  n'ont pas toutes la même couleur / le même rayon, l'éclairage est
  instable.
- **Mitigation** : **bandeau LED prévu** autour de la caméra (prévu dans
  le planning hardware), caisson sombre au-dessus de la feuille, ou fixer
  l'exposition et les gains de Picamera2 (`controls={"ExposureTime": …,
  "AnalogueGain": …}` dans `vision.CameraWorker`).

### 1.4 Distorsion optique de l'objectif
- **Cause** : l'objectif de l'OV5647 n'est pas parfait, la projection
  n'est pas une pure perspective. Un œil au bord du champ apparaît
  déplacé de quelques px par rapport à sa position « idéale ».
  `pi/outils/calib_FOV.py` sait mesurer cette distorsion, **mais la
  correction n'est pas appliquée** sur le flux de `pi/vision.py`.
- **Ordre** : négligeable au centre (< 0,5 px) ; 1 à 5 px au bord du
  champ (20 à 100 µm).
- **Détection** : calibrer avec `calib_FOV.py` (mire échiquier 2 mm),
  comparer le FOV mesuré à la valeur théorique ; `dist_coeffs` donne le
  k1/k2 de distorsion radiale.
- **Mitigation** : intégrer `cv2.undistort` dans `vision.CameraWorker`
  à partir de `camera_calibration.npz` (voir TODO du README principal).

### 1.5 Centre de référence du cercle de détection ≠ centre optique
- **Cause** : la calibration auto compare les yeux au **centre du cercle
  vert** (centre image + `zone_offset_x/y` des réglages de détection),
  pas au centre optique de l'objectif. Si l'un est décalé de l'autre, un
  biais systématique s'ajoute.
- **Ordre** : 1 à 10 px ≈ 20 à 200 µm selon le réglage.
- **Détection** : après calibration FOV, lire le centre optique de la
  matrice intrinsèque (`cx`, `cy`) et le comparer au centre du cercle
  réglé dans l'interface.
- **Mitigation** : fixer `zone_offset_x/y` à partir du centre optique
  trouvé par `calib_FOV.py`.

### 1.6 Échelle `px_per_mm` approximative
- **Cause** : la conversion px → µm du Jacobien (`s = px_per_mm/1000`)
  repose sur une valeur estimée à **54 px/mm** réglée au curseur. Une
  erreur de 2 % sur cette valeur = 2 % d'erreur de centrage à l'itération
  1 ; la boucle `u = −J⁻¹·erreur` converge quand même, mais plus lentement
  et avec des sauts qui risquent d'accumuler du bruit.
- **Ordre** : 1 à 3 % d'erreur sur l'échelle, soit quelques µm résiduels
  par itération ; pas très impactant tant que la boucle converge.
- **Détection** : mesurer le FOV avec `calib_FOV.py` ou la pente moyenne
  de `mesure_grille.py` (pas nominal / pas mesuré).
- **Mitigation** : remplacer le curseur par la valeur issue de la
  calibration FOV.

### 1.7 Micro-bougé caméra pendant la capture
- **Cause** : la Pi mesure *après* arrêt des axes, avec un filet de
  sécurité `CALIB_SETTLE_FRAMES = 3` (3 images après l'`EV,DONE`) et
  `CALIB_SETTLE_S = 0,25` s. Si la structure vibre encore (porte-à-faux
  caméra, déplacement rapide juste avant), le contour détecté bouge.
- **Ordre** : 0,3 à 1 px ≈ 5 à 20 µm sur une structure correcte.
- **Détection** : regarder les 10 frames consécutives (`prise de vue
  beta/.tmp_f00.jpg` à `.tmp_f09.jpg`) : si les centres ne sont pas
  parfaitement superposés caméra statique, il y a du bougé.
- **Mitigation** : augmenter `CALIB_SETTLE_FRAMES` ou `CALIB_SETTLE_S` ;
  à terme, monter la caméra sur une plaque rigide désaccouplée du
  porte-outil.

### 1.8 Parallaxe caméra (hauteur de l'œil variable)
- **Cause** : la caméra voit l'œil avec un certain angle entre son axe
  optique et la normale du support. Si la feuille n'est pas à la hauteur
  pour laquelle l'étalonnage a été fait, l'œil apparaît décalé dans
  l'image sans que la machine ait bougé.
- **Ordre** : 1 mm d'écart de hauteur × tan(angle optique résiduel) ≈
  10 à 50 µm selon le montage.
- **Détection** : poser deux cales d'épaisseur différente sous la
  feuille, mesurer le même œil avec `mesure_grille.py --n 1`.
- **Mitigation** : cale de référence pour la feuille, caméra
  rigoureusement centrée sur l'axe Z mécanique.

---

## 2. Feuille / support

### 2.1 Feuille pas parfaitement plane
- **Cause** : le papier gondole (humidité, pliure), ou n'est pas
  parfaitement plaqué sur son support. Un œil « monte » ou « descend » de
  quelques dixièmes de millimètres ; combiné à la parallaxe (§1.8), ça
  déplace sa position apparente.
- **Ordre** : 50 à 300 µm sur les parties bombées, moins sur le reste.
- **Détection** : à l'œil nu avec une règle droite, ou en comparant deux
  mesures du même œil avant et après pression manuelle sur la feuille.
- **Mitigation** : plaque de maintien sous vide ou cales / aimants de
  plaquage sur tout le pourtour ; feuille conservée à plat avant usage.

### 2.2 Variation du pas imprimé d'un lot de feuilles à l'autre
- **Cause** : les feuilles sont imprimées en série, le pas réel varie
  selon la précision de l'imprimante / de la découpe.
- **Ordre** : 10 à 100 µm sur 15 colonnes.
- **Détection** : `pi/outils/mesure_grille.py --n 8` donne la pente
  moyenne et l'écart-type ; refaire la mesure à chaque nouveau lot.
- **Mitigation** : injecter `PAS_X_MM`, `PAS_Y_MM` et `ANGLE_RAD`
  mesurés dans `pi/grille.py` (ou dans un fichier de calibration par
  lot).

### 2.3 Dilatation thermique de la feuille
- **Cause** : le papier change de taille avec la température (0,01 %/°C
  typique) et surtout avec l'humidité.
- **Ordre** : négligeable (quelques µm) en atelier climatisé, peut
  monter à 100 µm sur une feuille acclimatée depuis une cave humide.
- **Détection** : mesurer la même feuille à deux moments de la journée.
- **Mitigation** : acclimater la feuille 30 min avant usage.

### 2.4 Positionnement de la feuille sur la machine
- **Cause** : rotation / translation de la feuille sur son support d'une
  pose à l'autre.
- **Ordre** : 100 à 500 µm si pas de butée mécanique.
- **Détection** : regarder l'angle θ mesuré par `mesure_grille.py` entre
  deux poses — s'il varie, la feuille n'est pas posée pareil.
- **Mitigation** : butées physiques (deux pions dans deux trous de
  référence), ou réaligner θ à chaque feuille via la mesure 8 yeux post-
  HOME.

---

## 3. Modèle de grille vs. grille réelle

### 3.1 Angle θ figé dans le code
- **Cause** : `grille.ANGLE_RAD = 0.00206 rad` est une valeur mesurée
  **une fois**, pas réévaluée à chaque feuille. Si la feuille n'est pas
  posée exactement comme à la mesure, l'angle réel diffère.
- **Ordre** : 0,1° d'écart sur θ × 134 mm (bout de la grille) ≈ 230 µm.
- **Détection** : `mesure_grille.py` sur une ligne complète donne le θ
  de la pose courante.
- **Mitigation** : ne pas s'appuyer sur la grille théorique pour le
  dernier centrage — toujours finir par la calibration caméra, qui elle
  ne regarde que l'œil visé.

### 3.2 Grille non strictement rectangulaire
- **Cause** : rien ne garantit que les colonnes et les lignes soient
  orthogonales, ni que le pas X soit constant sur toute la feuille. Le
  code modélise un pas unique + une rotation.
- **Ordre** : 50 à 200 µm aux coins si la grille est un parallélogramme.
- **Détection** : mesurer une diagonale avec `mesure_grille.py`, comparer
  au produit (PAS_X, PAS_Y).
- **Mitigation** : cartographie œil par œil (table de correction),
  comme le code d'origine `Poinconneuse_A` le faisait — non repris pour
  l'instant dans le slave moderne.

### 3.3 Erreur de régression linéaire sur θ
- **Cause** : la mesure θ par régression linéaire sur 8 yeux (§
  Mesure θ dans le README) hérite du bruit de centrage de chaque œil
  (§1.1). Sur une ligne de 134 mm, un bruit de 10 µm par point donne une
  incertitude sur la pente de l'ordre de 10 µm / 134 mm ≈ 7×10⁻⁵ rad.
- **Ordre** : 7×10⁻⁵ rad × 134 mm ≈ 10 µm — négligeable face aux autres
  causes.
- **Mitigation** : mesurer plus de points (`--n 12`), ou sur deux lignes
  éloignées et moyenner.

---

## 4. Référentiel caméra ↔ poinçons

### 4.1 Offsets caméra → poinçons imprécis
- **Cause** : les décalages `PUNCH_OFFSETS_MM` = (−48 ; 0) et
  (−27,6 ; −0,35) mm ont été mesurés à la règle et à la calibration
  auto, avec une précision de quelques dixièmes de mm. Toute erreur ici
  se répète à chaque calibration.
- **Ordre** : 100 à 500 µm si pas re-mesurés après un démontage /
  remontage du poinçon.
- **Détection** : lancer une calibration, poinçonner, mesurer l'écart
  trou ↔ œil au binoculaire ; l'écart systématique = erreur d'offset.
- **Mitigation** : la fenêtre **Options** permet d'ajuster finement les
  offsets (persistés dans `pi/machine_params.json`). Procédure : faire 5
  poinçonnages, moyenner l'écart, corriger.

### 4.2 Non-orthogonalité caméra ↔ axes machine
- **Cause** : l'axe du vecteur caméra→poinçon n'est peut-être pas
  exactement parallèle à l'axe X de la machine. Un décalage en X de
  48 mm mesuré sous un petit angle introduit une erreur en Y.
- **Ordre** : 1° de défaut × 48 mm ≈ 840 µm en Y — très sensible, à
  vérifier.
- **Détection** : poinçonner 4 yeux alignés en X depuis le même point de
  calibration ; mesurer l'écart Y entre le 1er et le 4e trou.
- **Mitigation** : corriger les offsets Y en conséquence, ou aligner
  mécaniquement caméra et poinçon sur le même axe.

### 4.3 Dilatation thermique du bâti
- **Cause** : la structure (acier, aluminium) se dilate ~12 µm/m/°C.
  Entre une mise en route à froid et une heure d'usage, les 48 mm entre
  caméra et poinçon peuvent varier.
- **Ordre** : 10°C × 24 µm/m × 0,048 m ≈ 12 µm. Négligeable sauf
  changements thermiques extrêmes.
- **Mitigation** : laisser la machine chauffer 10 min avant les séries
  longues.

---

## 5. Exécution — axes et moteurs

### 5.1 Perte de micro-pas (perte de pas)
- **Cause** : les moteurs pas-à-pas sans retour (pas d'encodeur) peuvent
  « sauter » si la charge dépasse le couple disponible : accélération
  trop forte, obstacle, résonance. Chaque pas perdu = 1,25 µm
  définitivement perdu sur la position lue par le heartbeat.
- **Ordre** : 0 à plusieurs milliers de µm si la perte n'est pas
  détectée (le prochain HOME remettra à zéro).
- **Détection** : `mesure_grille.py` sur une grille connue ; toute
  position qui s'écarte des autres par un multiple de 1,25 µm est
  suspecte.
- **Mitigation** : bien régler le courant des drivers (CNC Shield V3,
  potentiomètres A4988) ; rester en dessous de la vitesse / accélération
  critique ; refaire HOME plus souvent. À terme : passage TMC2209 avec
  détection stall + encodeurs.

### 5.2 Jeu mécanique (backlash)
- **Cause** : jeu entre vis/écrou, pignon/crémaillère, roulements. Le
  firmware compense en X (`BACKLASH_UM[0] = 1 mm`, les `MOVE X-` passent
  la cible de 1 mm puis reviennent) ; **rien n'est fait en Y côté
  firmware**. La Pi complète pour la calibration auto (`Y- (d+300 µm)`
  puis `Y+ 300 µm`), mais pas pour les MOVE de la grille ni du mode pas
  à pas.
- **Ordre** : 20 à 100 µm selon l'état de la mécanique.
- **Détection** : MOVE X+ 1 mm puis MOVE X- 1 mm puis MOVE X+ 1 mm,
  comparer les positions mesurées à la caméra.
- **Mitigation** : mesurer `BACKLASH_UM[1]` et activer la compensation Y
  dans le firmware (le code existe, la valeur est à 0).

### 5.3 Vibration en fin de trajectoire
- **Cause** : à 10 mm/s, la rampe trapézoïdale décélère vite ; la
  structure peut osciller quelques dizaines de ms après l'arrêt logique.
- **Ordre** : 5 à 30 µm.
- **Détection** : poinçonner immédiatement après l'`EV,DONE` vs. après
  une temporisation de 200 ms ; mesurer la dispersion.
- **Mitigation** : baisser `JOG_SPEED`/`MOVE_SPEED` pour les derniers
  mm, ou ajouter un `delay` avant le poinçonnage (actuellement : les
  3 frames caméra servent déjà de temporisation pour la calibration,
  mais pas pour la grille).

### 5.4 Flexion de la structure / porte-outil
- **Cause** : la tête d'impact exerce une force verticale ; si le bâti
  fléchit, le point d'impact réel est décalé par rapport à la position
  logique.
- **Ordre** : dépend fortement du poinçon et de la force — à mesurer.
- **Détection** : poinçonner sur une feuille avec le poinçon chargé vs.
  sans charge.
- **Mitigation** : renforcer la structure, ou ajuster les offsets après
  étalonnage avec poinçon chargé.

### 5.5 Alignement poinçon / axe Z
- **Cause** : si le poinçon n'est pas monté strictement vertical, le
  centre d'impact est décalé par rapport au centre du porte-outil.
- **Ordre** : 1° d'inclinaison × hauteur du poinçon ≈ 100 à 500 µm.
- **Détection** : poinçonner sur une feuille test alignée avec une
  règle.
- **Mitigation** : montage micrométrique du poinçon, cales d'alignement.

### 5.6 Usure du poinçon
- **Cause** : une pointe de poinçon ébréchée ou décentrée n'impacte plus
  au milieu géométrique de son corps.
- **Ordre** : 10 à 100 µm selon l'état.
- **Mitigation** : inspection régulière au binoculaire, remplacement
  programmé.

### 5.7 Résolution de la position retournée par le heartbeat
- **Cause** : le heartbeat renvoie `x_µm`, `y_µm` en entier. La position
  interne du slave est en pas (1,25 µm), convertie en µm par
  arrondi : la Pi peut lire une position « fausse » d'un pas (< 1 µm).
- **Ordre** : < 1,25 µm. Négligeable.

---

## 6. Divers

### 6.1 Erreur d'arrondi au µm côté Pi
- **Cause** : la Pi envoie des `MOVE` en µm entiers. La boucle de
  calibration auto applique `round()` au µm, avec un minimum de 2 µm par
  correction nécessaire : impossible de corriger plus finement que 1 pas
  moteur (1,25 µm).
- **Ordre** : 1 à 2 µm. Limite incompressible du système.

### 6.2 HOME non reproductible
- **Cause** : la position « origine » dépend du moment où le capteur
  mini se relâche pendant l'approche lente — bruit, poussière, usure du
  capteur peuvent déplacer ce point d'une prise à l'autre.
- **Ordre** : 5 à 30 µm de dispersion entre deux HOME.
- **Détection** : faire 10 HOME successifs, mesurer la position d'un
  même œil à chaque fois.
- **Mitigation** : baisser `HOME_SLOW_SPEED` et `HOME_RELEASE_SPEED`
  (déjà bas : 625 et 312 µm/s), capteurs de meilleure qualité, ou passer
  à des capteurs optiques.

---

## Budget d'erreur estimé

En additionnant quadratiquement les contributions typiques après une
calibration auto réussie dans de bonnes conditions :

| Catégorie | Contribution typique |
|---|---|
| Vision (centre d'œil) | 10 à 20 µm |
| Offsets caméra → poinçon | 50 à 100 µm (une fois calés) |
| Jeu Y non compensé (grille/pas à pas) | 30 à 80 µm |
| Vibration en fin de trajectoire | 10 à 30 µm |
| Feuille non plane + parallaxe | 30 à 80 µm |
| **Total (racine carrée)** | **80 à 170 µm** |

Les contributions dominantes sont les **offsets caméra → poinçon**, la
**planéité de la feuille** et le **jeu Y non compensé**. L'ordre
d'attaque recommandé :
1. Affiner les offsets caméra → poinçon par poinçonnage réel + mesure
   binoculaire (procédure dans §4.1).
2. Mettre en place le plaquage de la feuille (§2.1).
3. Mesurer et activer `BACKLASH_UM[1]` dans le firmware (§5.2).
4. Installer le bandeau LED pour fixer l'éclairage (§1.3).
5. Intégrer la correction de distorsion caméra (§1.4).
