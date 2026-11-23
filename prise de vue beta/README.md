# prise de vue beta

Snapshots de debug capturés pendant la mise au point du **raffinage sous-pixel
du centre des yeux par l'intersection des traits noirs de la grille**
(`refine_center_with_traits` dans [`pi/vision.py`](../pi/vision.py)).

Contexte : le barycentre de la pastille (sortie de `cv2.moments`) saute
visuellement d'un pixel à l'autre à chaque frame sur les yeux à bavure
d'impression ou à dégradé d'iris. En cherchant à la place l'**intersection des
deux traits noirs orthogonaux de la grille qui passent par l'œil**, on obtient
un centre sous-pixel bien plus stable. Ces images servaient à régler les
seuils (`TRAIT_WINDOW_FACTOR`, `TRAIT_MIN_SPAN_FRACTION`,
`TRAIT_MIN_CONTRAST`, `TRAIT_MAX_HALF_WIDTH_PX`) et à vérifier que le fallback
pastille (contours magenta) ne se déclenche que sur les cas pathologiques.

## Fichiers

| Nom | Contenu |
|---|---|
| `.tmp_f00.jpg` … `.tmp_f09.jpg` | Série de 10 frames consécutives sur un même œil, pour chiffrer la stabilité frame-à-frame du centre raffiné |
| `.tmp_live.jpg`, `.tmp_snap.jpg` | Image brute capteur (1296 × 972) au moment du test |
| `.tmp_mask.jpg` | Masque Otsu dans la fenêtre de l'œil, pastille masquée — entrée des projections verticale/horizontale |
| `.tmp_debug_window.jpg` | Fenêtre carrée (≈ 4r de côté) autour de l'œil, annotée des pics des deux projections |
| `.tmp_centroid.jpg` | Visualisation du centroïde du plateau à ≥ 50 % du pic (vs. argmax + parabole, qui saute entre les bords du plateau) |
| `.tmp_refined.jpg` | Rendu final sur un œil : contour rouge, zone verte, croix du centre raffiné |
| `.tmp_strip.jpg` | Bande comparative de 10 détections côte à côte — contour vert = centre issu des **traits** (source stable), contour rouge = fallback **pastille** |
| `.tmp_synth.jpg` | Image synthétique (œil + traits + bruit) servant de référence : le centre vrai est connu, on mesure l'erreur de chaque méthode |

Préfixe `.tmp_` : fichiers écrits par le pipeline de debug, ignorés par défaut
par le tri des éditeurs. Conservés ici pour servir de référence visuelle le
jour où il faudra reprendre `refine_center_with_traits` (par exemple pour un
autre motif de grille ou un autre papier).
