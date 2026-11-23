#!/usr/bin/env python3
"""
mesure_grille.py
Outil de diagnostic : mesure la position réelle de N yeux sur une ligne (ou une
colonne) pour vérifier la régularité des entre-axes imprimés de la feuille.

Pré-requis :
    - Service cnc_kiosk.service ARRÊTÉ (port série + caméra libres).
    - HOME déjà fait avant de lancer le service ? Non : ce script relance un HOME
      lui-même si nécessaire. Mais la position (55.245, -4.683) est posée comme
      cible absolue dans le repère machine après HOME.
    - Feuille en place.

Protocole :
    1. Déplace la machine vers START_MM (approximativement le 1er œil).
    2. Centre l'œil sous la caméra (AutoCalibration, phase "center" uniquement,
       pas de MOVE vers le poinçon).
    3. Lit la position machine réelle (slave_link.remote_pos_um) et l'enregistre.
    4. MOVE X+ STEP_MM, répète jusqu'à N mesures.
    5. Affiche la liste des positions et les écarts par rapport au pas nominal.
"""

import argparse
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calibration
import grille
import slave_link
import vision

CENTER_TIMEOUT_S = 40
CAM_SETTLE_FRAMES = 3
CAM_SETTLE_S = 0.25
MOVE_POLL_S = 0.05
MOVE_TIMEOUT_S = 15


class SeqRunner:
    """Exécute une liste de MOVE séquentiellement, attend l'EV,DONE de chacun.
    Drain la file link.events ; ignore les évènements non-MOVE."""

    def __init__(self, link):
        self.link = link

    def _drain_queue(self, pending, deadline):
        """Lit link.events jusqu'à trouver done/result pour `pending` ou timeout.
        Retourne (True, "") si done ok, (False, raison) sinon."""
        import queue
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False, f"timeout {pending}"
            try:
                evt = self.link.events.get(timeout=remaining)
            except queue.Empty:
                return False, f"timeout {pending}"
            if evt[0] == "done" and evt[1] == pending:
                return bool(evt[2]), evt[3]
            if evt[0] == "result" and evt[1] == pending and not evt[2]:
                return False, f"refusé : {evt[3]}"

    def run(self, moves):
        for direction, um in moves:
            name = f"MOVE {direction} {um} µm"
            self.link.move(direction, um)
            ok, detail = self._drain_queue(name, time.monotonic() + MOVE_TIMEOUT_S)
            if not ok:
                raise RuntimeError(f"{name} : {detail}")


def wait_slave_ready(link, timeout=10):
    """Attend que la liaison soit vivante, compatible, HOME fait et IDLE."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if (link.online and link.compatible and link.remote_homed is True
                and link.remote_pos_um is not None
                and link.remote_state == "IDLE"):
            return
        time.sleep(0.1)
    raise RuntimeError(
        f"slave pas prêt après {timeout} s : online={link.online} "
        f"compat={link.compatible} homed={link.remote_homed} "
        f"pos={link.remote_pos_um} state={link.remote_state}")


def centre_oeil(link, cam, runner, label):
    """Centre l'œil sous la caméra via AutoCalibration (phase center seulement).
    Retourne (x_um, y_um) = position machine réelle du centre de l'œil."""
    # On passe par AutoCalibration car il porte toute la logique J^-1 + garde-fous.
    # On s'arrête quand sa phase devient "offset" (centré, prêt à aller sous le
    # poinçon) : on ne veut PAS les MOVE vers le poinçon.
    params = vision.get_params()
    # Attend une image fraîche avec un œil détecté dans le cercle de détection.
    t0 = time.monotonic()
    while True:
        snap = cam.snapshot()
        eye, reason = calibration.eye_status(
            snap["eyes"], params["zone_outer_radius"])
        if eye is not None:
            break
        if time.monotonic() - t0 > 5:
            raise RuntimeError(
                f"{label} : aucun œil détecté ({reason})")
        time.sleep(0.1)

    cal = calibration.AutoCalibration("2.5", params["px_per_mm"])
    action = cal.start(eye)

    t_center = time.monotonic()
    while True:
        if time.monotonic() - t_center > CENTER_TIMEOUT_S:
            raise RuntimeError(f"{label} : centrage timeout")
        kind = action[0]
        if kind == "fail":
            raise RuntimeError(f"{label} : échec calib ({action[1]})")
        if kind == "move":
            moves = action[1]
            if cal.phase == "offset":
                # Centré ! Le MOVE suivant irait vers le poinçon ; on s'arrête.
                for note in cal.log:
                    print(f"      {note}")
                return link.remote_pos_um
            runner.run(moves)
            # Mesure sur image prise après l'arrêt complet
            min_id = cam.snapshot()["id"] + CAM_SETTLE_FRAMES
            deadline = time.monotonic() + CAM_SETTLE_S
            while True:
                snap = cam.snapshot()
                if snap["id"] >= min_id and time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
            eye, reason = calibration.eye_status(
                snap["eyes"], params["zone_outer_radius"])
            if eye is None:
                raise RuntimeError(f"{label} : perte détection ({reason})")
            action = cal.measure(eye)
        elif kind == "done":
            # Ne devrait pas arriver avant qu'on intercepte "offset", mais sécurité.
            return link.remote_pos_um


def main():
    ap = argparse.ArgumentParser(description="Mesure régularité grille yeux (ligne ou colonne).")
    ap.add_argument("--axe", choices=["X", "Y"], default="X",
                    help="axe du pas entre mesures (défaut: X)")
    ap.add_argument("--n", type=int, default=8, help="nombre d'yeux à mesurer")
    ap.add_argument("--step", type=float, default=17.965,
                    help="pas nominal en mm entre deux yeux (défaut: 17.965 mm)")
    ap.add_argument("--start-x", type=float, default=55.245,
                    help="position X de départ, mm (défaut: 55.245)")
    ap.add_argument("--start-y", type=float, default=-4.683,
                    help="position Y de départ, mm (défaut: -4.683)")
    args = ap.parse_args()

    axe = args.axe
    step_mm = args.step
    nb_points = args.n
    start_mm = (args.start_x, args.start_y)

    print(f"mesure_grille : {nb_points} yeux, axe {axe}+, "
          f"pas nominal {step_mm} mm, départ ({start_mm[0]}, {start_mm[1]})")
    vision.load_params()

    link = slave_link.SlaveLink()
    link.start()
    print("- attente slave…")
    wait_slave_ready(link, timeout=15)
    print(f"  slave prêt : pos = ({link.remote_pos_um[0]/1000:.3f}, "
          f"{link.remote_pos_um[1]/1000:.3f}) mm, état = {link.remote_state}")

    cam = vision.CameraWorker()
    if not cam.start():
        print(f"ERREUR caméra : {cam.error}")
        link.stop()
        return 1
    # Laisse le temps à l'exposition de se stabiliser
    time.sleep(1.0)
    print("- caméra ok")

    runner = SeqRunner(link)

    # 1. MOVE vers start_mm
    moves = grille.deplacements(link.remote_pos_um, start_mm)
    print(f"- déplacement vers {start_mm} : {len(moves)} MOVE")
    runner.run(moves)

    mesures = []
    try:
        for i in range(nb_points):
            # Centrage sur l'œil courant
            label = f"point {i+1}/{nb_points}"
            print(f"- {label} : centrage")
            pos_um = centre_oeil(link, cam, runner, label)
            x_mm = pos_um[0] / 1000.0
            y_mm = pos_um[1] / 1000.0
            mesures.append({"i": i + 1, "x_mm": x_mm, "y_mm": y_mm})
            print(f"  -> X {x_mm:+.4f}  Y {y_mm:+.4f}  mm")

            # Pas vers l'œil suivant (sauf dernier)
            if i < nb_points - 1:
                step_um = int(round(step_mm * 1000))
                print(f"- pas {axe}+ {step_mm} mm")
                runner.run([(f"{axe}+", step_um)])
    except Exception as exc:
        print(f"ERREUR : {exc}")
    finally:
        cam.stop()
        link.stop()

    # 2. Analyse
    if len(mesures) < 2:
        print("Pas assez de mesures")
        return 1

    print()
    print(f"{'i':>3} {'X (mm)':>12} {'Y (mm)':>12} "
          f"{'dX':>10} {'dY':>10} {'dX-nominal':>12}")
    print("-" * 72)
    for k, m in enumerate(mesures):
        if k == 0:
            print(f"{m['i']:>3} {m['x_mm']:>12.4f} {m['y_mm']:>12.4f} "
                  f"{'':>10} {'':>10} {'':>12}")
        else:
            prev = mesures[k - 1]
            dx = m['x_mm'] - prev['x_mm']
            dy = m['y_mm'] - prev['y_mm']
            err = dx - step_mm if axe == "X" else dy - step_mm
            print(f"{m['i']:>3} {m['x_mm']:>12.4f} {m['y_mm']:>12.4f} "
                  f"{dx:>+10.4f} {dy:>+10.4f} {err:>+12.4f}")

    # Stats dX
    deltas_x = [mesures[k]['x_mm'] - mesures[k-1]['x_mm']
                for k in range(1, len(mesures))]
    deltas_y = [mesures[k]['y_mm'] - mesures[k-1]['y_mm']
                for k in range(1, len(mesures))]
    mx = sum(deltas_x) / len(deltas_x)
    my = sum(deltas_y) / len(deltas_y)
    sx = math.sqrt(sum((d - mx) ** 2 for d in deltas_x) / len(deltas_x))
    sy = math.sqrt(sum((d - my) ** 2 for d in deltas_y) / len(deltas_y))
    print()
    nx = step_mm if axe == "X" else None
    ny = step_mm if axe == "Y" else None
    print(f"ΔX : moyen {mx:+.4f} mm "
          f"{'(nominal ' + str(nx) + ')' if nx else '                '}"
          f"  écart-type {sx:.4f} mm  min/max {min(deltas_x):+.4f}/{max(deltas_x):+.4f}")
    print(f"ΔY : moyen {my:+.4f} mm "
          f"{'(nominal ' + str(ny) + ')' if ny else '                '}"
          f"  écart-type {sy:.4f} mm  min/max {min(deltas_y):+.4f}/{max(deltas_y):+.4f}")

    # Régression linéaire Y en fonction de X pour estimer l'angle de la ligne
    xs = [m['x_mm'] for m in mesures]
    ys = [m['y_mm'] for m in mesures]
    n = len(xs)
    sumx = sum(xs); sumy = sum(ys)
    sumxx = sum(x*x for x in xs); sumxy = sum(x*y for x, y in zip(xs, ys))
    denom = n * sumxx - sumx * sumx
    if denom != 0:
        slope = (n * sumxy - sumx * sumy) / denom
        theta_rad = math.atan(slope)
        print(f"Régression ligne : pente = {slope:+.6f}  "
              f"θ = {theta_rad:+.6f} rad = {math.degrees(theta_rad):+.4f}°")

    # Sauve en JSON pour inspection ultérieure
    out_path = f"/tmp/mesure_grille_{axe}.json"
    with open(out_path, "w") as f:
        json.dump({"mesures": mesures, "step_nominal_mm": step_mm,
                   "axe": axe, "start_mm": list(start_mm)}, f, indent=2)
    print(f"Résultats sauvegardés dans {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
