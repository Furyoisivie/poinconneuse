"""
calibration.py
Calibration automatique caméra -> œil -> poinçon. Calcul seul, sans
interface ni matériel : gui_cnc.py exécute les déplacements (MOVE via
slave_link), fournit les mesures de la caméra (vision.detect_eyes) et
appelle AutoCalibration à chaque étape.

Déroulement :
1. Mesure du repère image : deux petits déplacements en X+ puis deux en Y+
   (le premier de chaque axe rattrape le jeu, le second est mesuré). On en
   déduit la matrice px par µm, signes et orientation de la caméra compris :
   aucune hypothèse sur le sens de l'image.
2. Centrage itératif : correction = -J⁻¹ · erreur, jusqu'à |Δx| ≤ 1 px et
   |Δy| ≤ 1 px, avec des garde-fous (pas maxi, déplacement total maxi,
   nombre d'itérations, non-convergence).
3. Compensation du décalage caméra -> poinçon choisi (grille.PUNCH_OFFSETS_MM).

Tous les déplacements finissent en venant du sens + : X par le rattrapage de
jeu du firmware, Y par un dépassement de Y_APPROACH_UM puis un retour.
"""

import math
from typing import List, Optional, Tuple

import grille

TOLERANCE_PX = 0.25          # erreur de centrage visée sur chaque axe (~8 µm à 63 px/mm)
PROBE_UM = 300              # déplacement de mesure du repère image
Y_APPROACH_UM = 300         # dépassement en Y- pour finir en venant du sens +
MAX_STEP_UM = 2000          # correction maxi par itération et par axe
MAX_TOTAL_UM = 6000         # écart maxi au point de départ pendant le centrage
MAX_ITERATIONS = 15
STALL_ITERATIONS = 4        # itérations sans progrès avant abandon
MIN_MOVE_UM = 2             # en dessous, la correction est arrondie à ce pas
# Matrice mesurée acceptée entre ces facteurs de l'échelle théorique.
SCALE_MIN, SCALE_MAX = 0.5, 2.0
MIN_ANGLE_DEG = 30          # angle mini entre les axes X et Y vus par la caméra

# Diamètre réel des pastilles sur le papier. Sert à recalculer px/mm en
# direct depuis le diamètre mesuré : compense les variations de hauteur
# de feuille qui changent le grandissement (un papier 0,1 mm plus épais
# agrandit l'œil d'environ 1 % à 20 cm de focale).
EYE_NOMINAL_DIAMETER_MM = 2.2
# Garde-fou : si le px/mm mesuré sort de ±20 % du nominal (diamètre très
# erroné : reflet, œil fragmenté), on garde la valeur enregistrée.
SCALE_ACCEPT_RATIO = 0.20

Move = Tuple[str, int]


class CalibrationError(Exception):
    pass


def eye_status(eyes, zone_outer_radius) -> Tuple[Optional[dict], str]:
    """(œil, "") si un seul œil est détecté, entièrement dans le cercle de
    détection et avec un centre valide ; sinon (None, raison)."""
    if not eyes:
        return None, "aucun œil détecté"
    if len(eyes) > 1:
        return None, f"{len(eyes)} yeux détectés, un seul attendu"
    eye = eyes[0]
    dx, dy = eye.get("offset", (float("nan"), float("nan")))
    if not (math.isfinite(dx) and math.isfinite(dy)):
        return None, "centre de l'œil non identifié"
    if eye["distance"] + eye["radius"] > zone_outer_radius:
        return None, "œil pas entièrement dans le cercle de détection"
    return eye, ""


def axis_moves(dx_um: int, dy_um: int) -> List[Move]:
    """MOVE relatifs pour (dx, dy) µm, X puis Y. Y- dépasse puis revient en Y+."""
    moves = []
    if dx_um:
        moves.append(("X+" if dx_um > 0 else "X-", abs(dx_um)))
    if dy_um > 0:
        moves.append(("Y+", dy_um))
    elif dy_um < 0:
        moves += [("Y-", -dy_um + Y_APPROACH_UM), ("Y+", Y_APPROACH_UM)]
    return moves


def punch_moves(punch: str) -> Tuple[List[Move], Tuple[int, int]]:
    """Déplacements (et décalage en µm) pour passer de la caméra au poinçon."""
    ox, oy = grille.PUNCH_OFFSETS_MM[punch]
    dx, dy = int(round(ox * 1000)), int(round(oy * 1000))
    return axis_moves(dx, dy), (dx, dy)


def image_matrix(jx: Tuple[float, float], jy: Tuple[float, float], px_per_mm: float):
    """Vérifie la matrice image (colonnes = px par µm d'un MOVE X+ / Y+)."""
    expected = px_per_mm / 1000.0
    for name, col in (("X", jx), ("Y", jy)):
        norm = math.hypot(*col)
        if not SCALE_MIN * expected <= norm <= SCALE_MAX * expected:
            raise CalibrationError(
                f"déplacement {name} mal vu par la caméra ({norm * 1000:.1f} px/mm mesurés, "
                f"{px_per_mm:g} attendus) : œil qui glisse, mauvaise échelle ou axe bloqué")
    det = jx[0] * jy[1] - jx[1] * jy[0]
    sin_angle = abs(det) / (math.hypot(*jx) * math.hypot(*jy))
    if sin_angle < math.sin(math.radians(MIN_ANGLE_DEG)):
        raise CalibrationError("les axes X et Y vus par la caméra sont presque parallèles")
    return (jx, jy, det)


def correction_um(matrix, error_px: Tuple[float, float]) -> Tuple[int, int]:
    """Déplacement (µm) qui ramène l'œil au centre : -J⁻¹ · erreur."""
    (a, c), (b, d), det = matrix          # J = [[a, b], [c, d]]
    ex, ey = error_px
    ux = -(d * ex - b * ey) / det
    uy = -(-c * ex + a * ey) / det
    result = []
    for u, e_axis in ((ux, ex), (uy, ey)):
        u = max(-MAX_STEP_UM, min(MAX_STEP_UM, u))
        n = int(round(u))
        if n == 0 and abs(u) > 0.25:
            n = MIN_MOVE_UM if u > 0 else -MIN_MOVE_UM
        result.append(n)
    return result[0], result[1]


class AutoCalibration:
    """Étapes de la calibration. Chaque appel renvoie l'action suivante :
        ("move", [(direction, µm), ...], description)
        ("done", résumé)
        ("fail", raison)
    La GUI exécute les MOVE, attend une image prise après la fin des
    déplacements et rappelle measure() avec l'œil mesuré."""

    def __init__(self, punch: Optional[str], px_per_mm: float):
        if punch is not None and punch not in grille.PUNCH_OFFSETS_MM:
            raise ValueError(punch)
        self.punch = punch
        self.px_per_mm = px_per_mm
        self.phase = "start"
        self.matrix = None
        self.last = None
        self.jx = None
        self.iterations = 0
        self.best_error = None
        self.stalled = 0
        self.center_um = [0, 0]      # déplacement net du centrage
        self.final_error = None
        self.offset_um = None
        self.log = []

    def _note(self, text):
        self.log.append(text)

    def start(self, eye):
        # Jacobien hardcodé à partir de px_per_mm : pas de phase de mesure
        # (plus de MOVE d'étalonnage). MOVE X+ fait apparaître l'œil en X- dans
        # l'image (axe caméra X inversé par rapport au machine X), Y+ -> image Y+.
        # On recalcule px/mm sur place depuis le diamètre réel mesuré de la
        # pastille : ça neutralise les variations de hauteur de feuille.
        d_px = 2.0 * eye["radius"]
        px_per_mm_measured = d_px / EYE_NOMINAL_DIAMETER_MM if d_px > 0 else 0.0
        ratio_delta = (abs(px_per_mm_measured - self.px_per_mm) / self.px_per_mm
                       if self.px_per_mm > 0 else 1.0)
        if px_per_mm_measured > 0 and ratio_delta <= SCALE_ACCEPT_RATIO:
            px_per_mm = px_per_mm_measured
            self._note(f"échelle depuis diamètre mesuré : {px_per_mm:.2f} px/mm "
                       f"(Ø {d_px:.1f} px pour {EYE_NOMINAL_DIAMETER_MM:g} mm, "
                       f"nominal {self.px_per_mm:g})")
        else:
            px_per_mm = self.px_per_mm
            self._note(f"diamètre mesuré aberrant ({d_px:.1f} px -> "
                       f"{px_per_mm_measured:.2f} px/mm) : garde la valeur nominale "
                       f"{self.px_per_mm:g} px/mm")
        scale = px_per_mm / 1000.0
        self.jx = (-scale, 0.0)
        jy = (0.0, scale)
        self.matrix = image_matrix(self.jx, jy, px_per_mm)
        self._note(f"départ : erreur {eye['offset'][0]:+.1f} / {eye['offset'][1]:+.1f} px")
        self.phase = "center"
        return self._center_step(eye["offset"])

    def measure(self, eye):
        """Œil mesuré après les derniers MOVE (None pendant la compensation)."""
        try:
            return self._measure(eye)
        except CalibrationError as exc:
            self.phase = "failed"
            return "fail", str(exc)

    def _measure(self, eye):
        if self.phase == "offset":
            self.phase = "done"
            return "done", self.summary()
        if self.phase == "center":
            return self._center_step(eye["offset"])
        raise CalibrationError(f"étape inattendue : {self.phase}")

    def _center_step(self, offset):
        ex, ey = offset
        if abs(ex) <= TOLERANCE_PX and abs(ey) <= TOLERANCE_PX:
            self.final_error = (ex, ey)
            self._note(f"centré en {self.iterations} itération(s) : {ex:+.2f} / {ey:+.2f} px")
            if self.punch is None:
                self.offset_um = (0, 0)
                self.phase = "done"
                return "done", self.summary()
            moves, self.offset_um = punch_moves(self.punch)
            self.phase = "offset"
            label = grille.PUNCH_LABELS[self.punch]
            return "move", moves, f"compensation caméra -> {label}"

        error = math.hypot(ex, ey)
        if self.best_error is None or error < 0.9 * self.best_error:
            self.best_error = error
            self.stalled = 0
        else:
            self.stalled += 1
            if self.stalled >= STALL_ITERATIONS:
                raise CalibrationError(
                    f"le centrage ne converge pas (erreur {ex:+.1f} / {ey:+.1f} px) : "
                    "jeu mécanique, œil qui bouge ou détection instable")
        if self.iterations >= MAX_ITERATIONS:
            raise CalibrationError(
                f"précision ±{TOLERANCE_PX:g} px non atteinte après {MAX_ITERATIONS} "
                f"itérations (erreur {ex:+.1f} / {ey:+.1f} px)")

        dx, dy = correction_um(self.matrix, (ex, ey))
        total = (self.center_um[0] + dx, self.center_um[1] + dy)
        if max(abs(total[0]), abs(total[1])) > MAX_TOTAL_UM:
            raise CalibrationError(
                f"correction hors limites ({total[0] / 1000:+.2f} / {total[1] / 1000:+.2f} mm "
                f"depuis le départ, maxi {MAX_TOTAL_UM / 1000:g} mm)")
        self.iterations += 1
        self.center_um = list(total)
        self._note(f"itération {self.iterations} : erreur {ex:+.1f} / {ey:+.1f} px "
                   f"-> X {dx:+d} µm, Y {dy:+d} µm")
        return "move", axis_moves(dx, dy), f"centrage, itération {self.iterations}"

    def summary(self):
        return {
            "punch": self.punch,
            "punch_label": grille.PUNCH_LABELS[self.punch] if self.punch is not None else "Centre caméra",
            "final_error_px": self.final_error,
            "iterations": self.iterations,
            "center_um": tuple(self.center_um),
            "offset_um": self.offset_um,
        }
