"""
grille.py
Grille des yeux (15 colonnes x 12 lignes) et déplacements pour amener un œil
sous la caméra. Calcul seul, sans interface : utilisé par gui_cnc.py.

Positions reprises du code d'origine de la machine
(firmware/reference/Poinconneuse_A-main, config.h / grille.h) : même repère
que la prise d'origine du slave (X : origine au capteur, Y : capteur à -10 mm).
Position approximative : sans les corrections de calibration ni la
cartographie œil par œil du code d'origine.
"""

import math
from typing import List, Tuple

NB_COLONNES = 15
NB_LIGNES = 12

# Premier œil (colonne 1, ligne 1) et pas de la grille, en mm.
X_START_MM = 1.28
Y_START_MM = -8.75
PAS_X_MM = 8.9565
PAS_Y_MM = 7.133
# Rotation de la grille autour du premier œil, sens horaire, en radians.
ANGLE_RAD = 0.0020595

# Décalage entre le point visé par la grille d'origine (poinçon) et le centre
# de la caméra, en mm. A MESURER sur la machine : (0, 0) vise le poinçon.
CAMERA_OFFSET_MM = (0.0, 0.0)

# En dessous, l'axe est considéré déjà en place (1 pas moteur = 1,25 µm).
TOLERANCE_UM = 2


def position_oeil_mm(colonne: int, ligne: int) -> Tuple[float, float]:
    """Position machine (mm) de l'œil (colonne, ligne), indices à partir de 0."""
    if not (0 <= colonne < NB_COLONNES and 0 <= ligne < NB_LIGNES):
        raise ValueError(f"œil hors grille : colonne {colonne}, ligne {ligne}")
    dx = colonne * PAS_X_MM
    dy = ligne * PAS_Y_MM
    c, s = math.cos(ANGLE_RAD), math.sin(ANGLE_RAD)
    x = X_START_MM + dx * c + dy * s + CAMERA_OFFSET_MM[0]
    y = Y_START_MM - dx * s + dy * c + CAMERA_OFFSET_MM[1]
    return x, y


def deplacements(position_um: Tuple[int, int], cible_mm: Tuple[float, float]) -> List[Tuple[str, int]]:
    """MOVE relatifs (direction, µm) pour aller de position_um à cible_mm :
    X puis Y, comme le code d'origine. Liste vide si déjà en place."""
    moves = []
    for axe, actuel, cible in zip("XY", position_um, cible_mm):
        delta = int(round(cible * 1000)) - actuel
        if abs(delta) > TOLERANCE_UM:
            moves.append((f"{axe}{'+' if delta > 0 else '-'}", abs(delta)))
    return moves
