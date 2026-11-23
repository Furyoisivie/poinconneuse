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

import json
import math
import os
from typing import List, Optional, Tuple

NB_COLONNES = 15
NB_LIGNES = 12

# Premier œil (colonne 1, ligne 1) et pas de la grille, en mm.
X_START_MM = 1.28
Y_START_MM = -8.75
PAS_X_MM = 8.9558
PAS_Y_MM = 7.115
# Rotation de la grille autour du premier œil, sens horaire, en radians.
ANGLE_RAD = 0.0020595

# --- Décalages caméra / poinçons (repère machine, en mm) ---
# Œil centré sous la caméra : MOVE machine à faire pour l'amener sous chaque
# poinçon. Mesures : poinçon 2,5 mm à -48 mm en X de la caméra, aligné en Y ;
# poinçon 2 mm à -27,6 mm en X et -0,35 mm en Y de la caméra.
PUNCH_OFFSETS_MM = {
    "2.5": (-48.0, 0.0),
    "2.0": (-27.6, -0.35),
}
PUNCH_LABELS = {"2.5": "Poinçon 2,5 mm", "2.0": "Poinçon 2 mm"}

# Décalage caméra <-> position de référence des coordonnées de la grille (le
# code d'origine référait la grille au poinçon 2,5 mm). Reste dans l'ancienne
# convention pour ne pas déplacer la grille elle-même.
CAMERA_OFFSET_MM = (48.0, 12.0)

# En dessous, l'axe est considéré déjà en place (1 pas moteur = 1,25 µm).
TOLERANCE_UM = 2

# --- Persistance des offsets poinçons (réglables depuis la fenêtre Paramètres) ---
_PUNCH_PARAMS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "machine_params.json")


def set_punch_offset(punch: str, x_mm: float, y_mm: float) -> None:
    if punch not in PUNCH_OFFSETS_MM:
        raise ValueError(f"poinçon inconnu : {punch}")
    PUNCH_OFFSETS_MM[punch] = (float(x_mm), float(y_mm))


def load_punch_offsets() -> None:
    """Met à jour PUNCH_OFFSETS_MM depuis machine_params.json si présent."""
    if not os.path.exists(_PUNCH_PARAMS_FILE):
        return
    try:
        with open(_PUNCH_PARAMS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for punch, offset in data.get("punch_offsets_mm", {}).items():
            if punch in PUNCH_OFFSETS_MM and len(offset) == 2:
                PUNCH_OFFSETS_MM[punch] = (float(offset[0]), float(offset[1]))
        print(f"Offsets poinçons chargés depuis {_PUNCH_PARAMS_FILE}")
    except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
        print(f"Impossible de lire {_PUNCH_PARAMS_FILE} : {exc}")


def save_punch_offsets() -> None:
    data = {"punch_offsets_mm": {k: list(v) for k, v in PUNCH_OFFSETS_MM.items()}}
    with open(_PUNCH_PARAMS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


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


def oeil_le_plus_proche(position_um: Tuple[int, int]) -> Optional[Tuple[int, int]]:
    """Œil (colonne, ligne) sous lequel se trouve la machine, à moins d'un
    demi-pas en X et en Y ; None hors de la grille."""
    x, y = position_um[0] / 1000.0, position_um[1] / 1000.0
    best, best_d = None, None
    for colonne in range(NB_COLONNES):
        for ligne in range(NB_LIGNES):
            ox, oy = position_oeil_mm(colonne, ligne)
            if abs(x - ox) <= PAS_X_MM / 2 and abs(y - oy) <= PAS_Y_MM / 2:
                d = (x - ox) ** 2 + (y - oy) ** 2
                if best_d is None or d < best_d:
                    best, best_d = (colonne, ligne), d
    return best


def voisin(colonne: int, ligne: int, direction: str) -> Optional[Tuple[int, int]]:
    """Œil voisin dans la direction "X+", "X-", "Y+" ou "Y-" (X+ = colonne
    suivante, Y+ = ligne suivante) ; None au bord de la grille."""
    dc, dl = {"X+": (1, 0), "X-": (-1, 0), "Y+": (0, 1), "Y-": (0, -1)}[direction]
    colonne, ligne = colonne + dc, ligne + dl
    if 0 <= colonne < NB_COLONNES and 0 <= ligne < NB_LIGNES:
        return colonne, ligne
    return None


def pas_um(direction: str) -> int:
    """Pas de la grille sur l'axe de la direction, en µm."""
    return int(round((PAS_X_MM if direction[0] == "X" else PAS_Y_MM) * 1000))


def deplacements(position_um: Tuple[int, int], cible_mm: Tuple[float, float]) -> List[Tuple[str, int]]:
    """MOVE relatifs (direction, µm) pour aller de position_um à cible_mm :
    X puis Y, comme le code d'origine. Liste vide si déjà en place."""
    moves = []
    for axe, actuel, cible in zip("XY", position_um, cible_mm):
        delta = int(round(cible * 1000)) - actuel
        if abs(delta) > TOLERANCE_UM:
            moves.append((f"{axe}{'+' if delta > 0 else '-'}", abs(delta)))
    return moves
