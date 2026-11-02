"""Tests de la grille des yeux (grille.py), sans interface ni matériel."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import grille  # noqa: E402

# Course utile du slave (AXIS_MIN_UM / AXIS_MAX_UM du firmware), en mm.
COURSE_X_MM = (0.0, 150.0)
COURSE_Y_MM = (-9.5, 80.0)


class TestGrille(unittest.TestCase):
    def test_taille(self):
        self.assertEqual(grille.NB_COLONNES * grille.NB_LIGNES, 180)

    def test_premier_oeil(self):
        self.assertEqual(grille.position_oeil_mm(0, 0),
                         (grille.X_START_MM + grille.CAMERA_OFFSET_MM[0],
                          grille.Y_START_MM + grille.CAMERA_OFFSET_MM[1]))

    def test_pas(self):
        x0, y0 = grille.position_oeil_mm(0, 0)
        x1, y1 = grille.position_oeil_mm(1, 0)
        x2, y2 = grille.position_oeil_mm(0, 1)
        self.assertAlmostEqual(x1 - x0, grille.PAS_X_MM, places=3)
        self.assertAlmostEqual(y2 - y0, grille.PAS_Y_MM, places=3)
        # Rotation horaire de la grille : la ligne monte légèrement en X.
        self.assertLess(y1, y0)
        self.assertGreater(x2, x0)

    def test_hors_grille(self):
        for col, lig in ((-1, 0), (0, -1), (grille.NB_COLONNES, 0), (0, grille.NB_LIGNES)):
            with self.assertRaises(ValueError):
                grille.position_oeil_mm(col, lig)

    def test_grille_dans_la_course(self):
        # Positions du poinçon 2,5 mm (grille d'origine, sans décalage caméra).
        cam_x, cam_y = grille.CAMERA_OFFSET_MM
        for col in range(grille.NB_COLONNES):
            for lig in range(grille.NB_LIGNES):
                x, y = grille.position_oeil_mm(col, lig)
                x, y = x - cam_x, y - cam_y
                self.assertTrue(COURSE_X_MM[0] <= x <= COURSE_X_MM[1], (col, lig, x))
                self.assertTrue(COURSE_Y_MM[0] <= y <= COURSE_Y_MM[1], (col, lig, y))

    def test_grille_camera_au_dessus_du_minimum(self):
        # Sous la caméra, la grille reste au-dessus des fins de course mini ; le
        # haut de course (AXIS_MAX_UM du firmware, estimé) reste à mesurer.
        for col in range(grille.NB_COLONNES):
            for lig in range(grille.NB_LIGNES):
                x, y = grille.position_oeil_mm(col, lig)
                self.assertGreaterEqual(x, COURSE_X_MM[0])
                self.assertGreaterEqual(y, COURSE_Y_MM[0])

    def test_deplacements_x_puis_y(self):
        # Fin de prise d'origine : X 5 mm, Y 0.
        self.assertEqual(grille.deplacements((5000, 0), (49.28, 3.25)),
                         [("X+", 44280), ("Y+", 3250)])
        self.assertEqual(grille.deplacements((1280, -8750), (10.237, -1.617)),
                         [("X+", 8957), ("Y+", 7133)])

    def test_oeil_le_plus_proche(self):
        x, y = grille.position_oeil_mm(6, 4)
        self.assertEqual(grille.oeil_le_plus_proche((int(x * 1000), int(y * 1000))), (6, 4))
        # Décalé de presque un demi-pas : toujours le même œil.
        self.assertEqual(grille.oeil_le_plus_proche((int(x * 1000) + 4000, int(y * 1000) - 3000)), (6, 4))
        # Fin de prise d'origine (X 5, Y 0) : la grille sous la caméra commence à X 49.
        self.assertIsNone(grille.oeil_le_plus_proche((5000, 0)))
        self.assertIsNone(grille.oeil_le_plus_proche((-20000, 0)))
        self.assertIsNone(grille.oeil_le_plus_proche((5000, 120000)))

    def test_voisin(self):
        self.assertEqual(grille.voisin(6, 4, "X+"), (7, 4))
        self.assertEqual(grille.voisin(6, 4, "X-"), (5, 4))
        self.assertEqual(grille.voisin(6, 4, "Y+"), (6, 5))
        self.assertEqual(grille.voisin(6, 4, "Y-"), (6, 3))
        self.assertIsNone(grille.voisin(0, 0, "X-"))
        self.assertIsNone(grille.voisin(0, 0, "Y-"))
        self.assertIsNone(grille.voisin(grille.NB_COLONNES - 1, 0, "X+"))
        self.assertIsNone(grille.voisin(0, grille.NB_LIGNES - 1, "Y+"))

    def test_pas_um(self):
        self.assertIn(grille.pas_um("X+"), (8956, 8957))  # 8956,5 µm
        self.assertEqual(grille.pas_um("Y-"), 7133)

    def test_deja_en_place(self):
        self.assertEqual(grille.deplacements((1280, -8750), (1.281, -8.749)), [])
        self.assertEqual(grille.deplacements((1280, -8750), (1.28, -8.74)), [("Y+", 10)])


if __name__ == "__main__":
    unittest.main()
