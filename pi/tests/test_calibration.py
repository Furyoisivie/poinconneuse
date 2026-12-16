"""Tests de la calibration automatique (calibration.py) avec une caméra et
une mécanique simulées : caméra tournée et en miroir, jeu en Y, bruit."""

import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import calibration  # noqa: E402
import grille  # noqa: E402

PX_PER_MM = 54.0


class Machine:
    """Position machine (µm) avec jeu en Y ; X sans jeu apparent (le firmware
    finit les X- en revenant en X+)."""

    def __init__(self, y_backlash_um=40):
        self.cmd = [0.0, 0.0]        # position commandée
        self.real = [0.0, 0.0]       # position réelle de la pièce
        self.y_backlash = y_backlash_um
        self.y_dir = 1               # dernier sens en Y (jeu déjà rattrapé en +)
        self.moved = []

    def move(self, direction, um):
        self.moved.append((direction, um))
        sign = 1 if direction[1] == "+" else -1
        if direction[0] == "X":
            self.cmd[0] += sign * um
            self.real[0] += sign * um
            return
        self.cmd[1] += sign * um
        lost = self.y_backlash if sign != self.y_dir else 0
        self.y_dir = sign
        self.real[1] += sign * max(0, um - lost)


class Camera:
    """Œil vu par la caméra : rotation, miroir possible, bruit."""

    def __init__(self, machine, eye_um=(400.0, -250.0), angle_deg=93.0, mirror=True,
                 scale=PX_PER_MM, noise_px=0.2, radius_px=54):
        self.m = machine
        self.eye = eye_um
        a = math.radians(angle_deg)
        sx = -1.0 if mirror else 1.0
        k = scale / 1000.0
        # px = R · S · (position de l'œil par rapport au centre caméra)
        self.jac = ((k * math.cos(a) * sx, -k * math.sin(a)),
                    (k * math.sin(a) * sx, k * math.cos(a)))
        self.noise = noise_px
        self.radius = radius_px
        self.rng = random.Random(1)

    def eye_seen(self):
        # La pièce bouge avec la machine : l'œil se déplace de -position.
        rx = self.eye[0] - self.m.real[0]
        ry = self.eye[1] - self.m.real[1]
        (a, b), (c, d) = self.jac
        dx = -(a * rx + b * ry) + self.rng.uniform(-self.noise, self.noise)
        dy = -(c * rx + d * ry) + self.rng.uniform(-self.noise, self.noise)
        return {"center": (648 + dx, 486 + dy), "offset": (dx, dy),
                "distance": math.hypot(dx, dy), "radius": self.radius, "centered": False}


def run(cal, machine, camera, max_steps=60):
    action = cal.start(camera.eye_seen())
    for _ in range(max_steps):
        kind = action[0]
        if kind != "move":
            return action
        for direction, um in action[1]:
            machine.move(direction, um)
        eye = None if cal.phase == "offset" else camera.eye_seen()
        action = cal.measure(eye)
    raise AssertionError("calibration sans fin")


class TestEyeStatus(unittest.TestCase):
    def eye(self, dist=10.0, radius=50):
        return {"offset": (dist, 0.0), "distance": dist, "radius": radius}

    def test_conditions(self):
        self.assertEqual(calibration.eye_status([], 300)[1], "aucun œil détecté")
        self.assertIn("2 yeux", calibration.eye_status([self.eye(), self.eye()], 300)[1])
        self.assertIn("entièrement", calibration.eye_status([self.eye(dist=260)], 300)[1])
        nan = {"offset": (float("nan"), 0.0), "distance": 0.0, "radius": 50}
        self.assertIn("centre", calibration.eye_status([nan], 300)[1])
        eye, reason = calibration.eye_status([self.eye()], 300)
        self.assertIsNotNone(eye)
        self.assertEqual(reason, "")


class TestMoves(unittest.TestCase):
    def test_y_moins_finit_en_y_plus(self):
        self.assertEqual(calibration.axis_moves(-120, -50),
                         [("X-", 120), ("Y-", 50 + calibration.Y_APPROACH_UM),
                          ("Y+", calibration.Y_APPROACH_UM)])
        self.assertEqual(calibration.axis_moves(0, 30), [("Y+", 30)])
        self.assertEqual(calibration.axis_moves(0, 0), [])

    def test_decalages_poincons(self):
        moves, offset = calibration.punch_moves("2.5")
        self.assertEqual(offset, (-48000, -12000))
        self.assertEqual(moves[0], ("X-", 48000))
        moves, offset = calibration.punch_moves("2.0")
        self.assertEqual(offset, (-28000, -12000))   # 2,5 mm + 20 mm en X
        self.assertEqual(moves[0], ("X-", 28000))

    def test_grille_sous_la_camera(self):
        # Grille d'origine = poinçon 2,5 mm ; caméra = poinçon + (48, 12).
        self.assertEqual(grille.CAMERA_OFFSET_MM, (48.0, 12.0))


class TestAutoCalibration(unittest.TestCase):
    def check_success(self, punch, **camera_options):
        machine = Machine()
        camera = Camera(machine, **camera_options)
        cal = calibration.AutoCalibration(punch, PX_PER_MM)
        action = run(cal, machine, camera)
        self.assertEqual(action[0], "done", action)
        summary = action[1]
        ex, ey = summary["final_error_px"]
        self.assertLessEqual(abs(ex), 1.0)
        self.assertLessEqual(abs(ey), 1.0)
        self.assertEqual(summary["offset_um"], tuple(
            int(v * 1000) for v in grille.PUNCH_OFFSETS_MM[punch]))
        # Position réelle finale : œil + décalage du poinçon (à 1 px près, ~19 µm).
        ox, oy = summary["offset_um"]
        self.assertLess(abs(machine.real[0] - (camera.eye[0] + ox)), 25)
        self.assertLess(abs(machine.real[1] - (camera.eye[1] + oy)), 25)
        return summary

    def test_poincon_25_camera_tournee_en_miroir(self):
        self.check_success("2.5")

    def test_poincon_2_camera_droite(self):
        self.check_success("2.0", angle_deg=0.0, mirror=False, eye_um=(-1500.0, 900.0))

    def test_echelle_reelle_differente(self):
        self.check_success("2.5", scale=PX_PER_MM * 1.3, angle_deg=-178.0)

    def test_axe_bloque(self):
        machine = Machine()
        camera = Camera(machine)
        camera.jac = ((0.0, camera.jac[0][1]), (0.0, camera.jac[1][1]))  # X invisible
        action = run(calibration.AutoCalibration("2.5", PX_PER_MM), machine, camera)
        self.assertEqual(action[0], "fail")
        self.assertIn("X", action[1])
        self.assertNotIn(("X-", 48000), machine.moved)  # aucune compensation appliquée

    def test_oeil_trop_loin(self):
        machine = Machine()
        camera = Camera(machine, eye_um=(9000.0, 0.0), radius_px=10)
        action = run(calibration.AutoCalibration("2.5", PX_PER_MM), machine, camera)
        self.assertEqual(action[0], "fail")
        self.assertIn("hors limites", action[1])

    def test_detection_instable(self):
        machine = Machine()
        camera = Camera(machine, noise_px=6.0)
        action = run(calibration.AutoCalibration("2.5", PX_PER_MM), machine, camera)
        self.assertEqual(action[0], "fail")

    def test_centrage_camera_seul(self):
        machine = Machine()
        camera = Camera(machine, eye_um=(400.0, -250.0), angle_deg=0.0, mirror=True,
                        scale=PX_PER_MM, noise_px=0.1, radius_px=59)
        cal = calibration.AutoCalibration(None, PX_PER_MM)
        action = run(cal, machine, camera)
        self.assertEqual(action[0], "done", action)
        summary = action[1]
        self.assertIsNone(summary["punch"])
        self.assertEqual(summary["punch_label"], "Centre caméra")
        self.assertEqual(summary["offset_um"], (0, 0))
        ex, ey = summary["final_error_px"]
        self.assertLessEqual(abs(ex), calibration.TOLERANCE_PX)
        self.assertLessEqual(abs(ey), calibration.TOLERANCE_PX)
        # Position réelle finale : centrée sur l'œil, sans aucun décalage poinçon.
        self.assertLess(abs(machine.real[0] - camera.eye[0]), 25)
        self.assertLess(abs(machine.real[1] - camera.eye[1]), 25)

    def test_centrage_camera_seul_deja_centre(self):
        machine = Machine()
        camera = Camera(machine, eye_um=(0.0, 0.0), angle_deg=0.0, mirror=True,
                        scale=PX_PER_MM, noise_px=0.0, radius_px=59)
        cal = calibration.AutoCalibration(None, PX_PER_MM)
        action = cal.start(camera.eye_seen())
        self.assertEqual(action[0], "done", action)
        self.assertEqual(action[1]["iterations"], 0)
        self.assertEqual(action[1]["offset_um"], (0, 0))
        self.assertEqual(machine.moved, [])


if __name__ == "__main__":
    unittest.main()
