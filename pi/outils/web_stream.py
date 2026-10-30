#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
calib_fisheye.py
Calibration FISHEYE d'une camera Raspberry Pi (OV5647 grand angle).

Difference avec la calibration classique :
    Le modele "pinhole + distorsion radiale" de cv2.calibrateCamera
    n'arrive pas a representer une optique tres grand angle.
    Ce script utilise le modele fisheye d'OpenCV (cv2.fisheye),
    modele equidistant avec 4 coefficients k1..k4.

Mire physique :
    - 7 colonnes x 4 lignes de cases
    - Cases de 2 x 2 mm
    - 6 x 3 coins internes pour OpenCV

Fonctions :
    - Stream video web (vue brute ou corrigee)
    - Detection de la mire (detecteur robuste SB si disponible)
    - Capture de plusieurs positions de la mire
    - Carte de couverture des captures (points deja captures)
    - Calibration fisheye (K, D), avec rejet automatique des
      images mal conditionnees
    - FOV reel de l'optique (horizontal, vertical, diagonal)
    - Correction de la distorsion avec reglage balance / fov_scale
    - Sauvegarde dans camera_calibration_fisheye.npz
"""

import math
import os
import re
import threading
import time

import cv2
import numpy as np
from flask import Flask, Response, jsonify, request
from picamera2 import Picamera2


# ============================================================
# CONFIGURATION
# ============================================================

HOST = "0.0.0.0"
PORT = 8001

WIDTH = 1296
HEIGHT = 972
FPS = 30

SQUARE_SIZE_MM = 2.0

# 7 x 4 cases => 6 x 3 coins internes
PATTERN_SIZE = (6, 3)

# Le modele fisheye a besoin de plus de vues que le modele classique.
MIN_CALIBRATION_IMAGES = 12

# Deplacement moyen minimal des coins entre deux captures (px).
MIN_DISPLACEMENT_PX = 8.0

CALIBRATION_FILE = "camera_calibration_fisheye.npz"

JPEG_QUALITY = 85

# Valeurs par defaut de la correction
DEFAULT_BALANCE = 0.0     # 0 = image recadree sans bords noirs, 1 = tout le champ
DEFAULT_FOV_SCALE = 1.0   # >1 dezoome, <1 zoome


# ============================================================
# INITIALISATION
# ============================================================

app = Flask(__name__)

frame_lock = threading.Lock()
state_lock = threading.Lock()

latest_frame = None
calibration_images = []

camera_matrix = None      # K
dist_coeffs = None        # D (4x1)
new_camera_matrix = None  # K corrigee
map1 = None
map2 = None
calibrated = False
undistort_enabled = True
balance = DEFAULT_BALANCE
fov_scale = DEFAULT_FOV_SCALE

last_message = "Place la mire devant la camera."
last_rms = None
fov_info = None
rejected_images = 0

# Points 3D de la mire, en millimetres, au format attendu par cv2.fisheye
object_template = np.zeros(
    (PATTERN_SIZE[0] * PATTERN_SIZE[1], 1, 3), np.float64)
object_template[:, 0, :2] = (
    np.mgrid[0:PATTERN_SIZE[0], 0:PATTERN_SIZE[1]].T.reshape(-1, 2)
    * SQUARE_SIZE_MM
)

HAS_SB = hasattr(cv2, "findChessboardCornersSB")


def _fisheye_flag(name, value_4x):
    """
    Constantes fisheye : cv2.fisheye.CALIB_* sous OpenCV 4.x
    (Raspberry Pi OS), cv2.CALIB_* sous OpenCV 5.x.
    """
    if hasattr(cv2.fisheye, name):
        return getattr(cv2.fisheye, name)
    if cv2.__version__.startswith("4"):
        return value_4x
    return getattr(cv2, name)


FLAG_RECOMPUTE_EXTRINSIC = _fisheye_flag("CALIB_RECOMPUTE_EXTRINSIC", 2)
FLAG_CHECK_COND = _fisheye_flag("CALIB_CHECK_COND", 4)
FLAG_FIX_SKEW = _fisheye_flag("CALIB_FIX_SKEW", 8)


# ============================================================
# CAMERA
# ============================================================

picam2 = Picamera2()

config = picam2.create_video_configuration(
    main={"size": (WIDTH, HEIGHT), "format": "RGB888"},
    controls={"FrameRate": FPS},
    buffer_count=4
)

picam2.configure(config)
picam2.start()
time.sleep(2)

capture_lock = threading.Lock()


def read_camera():
    """Capture une image et la convertit en BGR pour OpenCV."""
    with capture_lock:
        rgb = picam2.capture_array()
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


# ============================================================
# DETECTION DE LA MIRE
# ============================================================

def detect_board_fast(frame):
    """Detection rapide pour l'apercu (abandonne vite si pas de mire)."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    found, corners = cv2.findChessboardCorners(
        gray, PATTERN_SIZE,
        cv2.CALIB_CB_ADAPTIVE_THRESH
        + cv2.CALIB_CB_NORMALIZE_IMAGE
        + cv2.CALIB_CB_FAST_CHECK
    )
    return found, corners if found else None


def detect_board_accurate(frame):
    """
    Detection precise pour les captures.
    findChessboardCornersSB est plus robuste sur les bords d'une
    image fisheye (cases fortement deformees) et donne directement
    une precision sous-pixel.
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    if HAS_SB:
        found, corners = cv2.findChessboardCornersSB(
            gray, PATTERN_SIZE,
            cv2.CALIB_CB_EXHAUSTIVE + cv2.CALIB_CB_ACCURACY
        )
        if found:
            return True, corners.reshape(-1, 1, 2).astype(np.float32)

    found, corners = cv2.findChessboardCorners(
        gray, PATTERN_SIZE,
        cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE
    )
    if not found:
        return False, None

    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.001)
    corners = cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1), criteria)
    return True, corners


# ============================================================
# FOV REEL DE L'OPTIQUE FISHEYE
# ============================================================

def theta_from_distorted(theta_d, D):
    """
    Inverse le modele fisheye d'OpenCV :
        theta_d = theta * (1 + k1 t^2 + k2 t^4 + k3 t^6 + k4 t^8)
    par la methode de Newton. Retourne theta (angle au centre optique).
    Fonctionne aussi au-dela de 90 deg, contrairement a atan().
    """
    k1, k2, k3, k4 = D.ravel()[:4]
    th = theta_d
    for _ in range(30):
        t2 = th * th
        f = th * (1 + k1 * t2 + k2 * t2**2 + k3 * t2**3 + k4 * t2**4) - theta_d
        fp = 1 + 3 * k1 * t2 + 5 * k2 * t2**2 + 7 * k3 * t2**3 + 9 * k4 * t2**4
        if abs(fp) < 1e-12:
            break
        step = f / fp
        th -= step
        if abs(step) < 1e-10:
            break
    return th


def pixel_angle(u, v, K, D):
    """Angle (rad) entre l'axe optique et le rayon du pixel (u, v)."""
    fx, fy = K[0, 0], K[1, 1]
    cx, cy = K[0, 2], K[1, 2]
    xd = (u - cx) / fx
    yd = (v - cy) / fy
    return theta_from_distorted(math.hypot(xd, yd), D)


def compute_fov_fisheye(K, D, width, height, K_new):
    """FOV de l'optique (image brute) et FOV de l'image corrigee."""
    cx, cy = K[0, 2], K[1, 2]
    w1, h1 = width - 1, height - 1

    h_fov = pixel_angle(0, cy, K, D) + pixel_angle(w1, cy, K, D)
    v_fov = pixel_angle(cx, 0, K, D) + pixel_angle(cx, h1, K, D)
    d_fov = pixel_angle(0, 0, K, D) + pixel_angle(w1, h1, K, D)

    # Image corrigee : modele pinhole
    fxn, fyn = K_new[0, 0], K_new[1, 1]
    cxn, cyn = K_new[0, 2], K_new[1, 2]
    h_corr = math.atan(cxn / fxn) + math.atan((w1 - cxn) / fxn)
    v_corr = math.atan(cyn / fyn) + math.atan((h1 - cyn) / fyn)

    return {
        "raw_h_deg": math.degrees(h_fov),
        "raw_v_deg": math.degrees(v_fov),
        "raw_diag_deg": math.degrees(d_fov),
        "corrected_h_deg": math.degrees(h_corr),
        "corrected_v_deg": math.degrees(v_corr),
    }


# ============================================================
# CORRECTION (cartes de remappage pre-calculees)
# ============================================================

def build_undistort_maps(K, D, size, bal, scale):
    """
    Pre-calcule les cartes de remappage. On ne refait ce calcul
    qu'au changement de calibration ou de reglage, ce qui rend la
    correction tres rapide sur Raspberry Pi (cv2.remap uniquement).
    """
    K_new = cv2.fisheye.estimateNewCameraMatrixForUndistortRectify(
        K, D, size, np.eye(3), balance=bal, fov_scale=scale)
    m1, m2 = cv2.fisheye.initUndistortRectifyMap(
        K, D, np.eye(3), K_new, size, cv2.CV_16SC2)
    return K_new, m1, m2


def refresh_maps_locked():
    """A appeler avec state_lock deja pris."""
    global new_camera_matrix, map1, map2, fov_info
    size = (WIDTH, HEIGHT)
    new_camera_matrix, map1, map2 = build_undistort_maps(
        camera_matrix, dist_coeffs, size, balance, fov_scale)
    fov_info = compute_fov_fisheye(
        camera_matrix, dist_coeffs, WIDTH, HEIGHT, new_camera_matrix)


# ============================================================
# CALIBRATION FISHEYE
# ============================================================

def fisheye_calibrate(object_points, image_points, image_size):
    """
    Lance cv2.fisheye.calibrate. Si une image est mal conditionnee
    (erreur CALIB_CHECK_COND), elle est retiree et on recommence.
    Retourne (rms, K, D, indices_retenus).
    """
    criteria = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 100, 1e-6)
    base_flags = FLAG_RECOMPUTE_EXTRINSIC + FLAG_FIX_SKEW

    keep = list(range(len(object_points)))

    while len(keep) >= MIN_CALIBRATION_IMAGES:
        obj = [object_points[i] for i in keep]
        img = [image_points[i] for i in keep]
        K = np.zeros((3, 3))
        D = np.zeros((4, 1))
        try:
            rms, K, D, _, _ = cv2.fisheye.calibrate(
                obj, img, image_size, K, D, None, None,
                base_flags + FLAG_CHECK_COND, criteria)
            return rms, K, D, keep
        except cv2.error as exc:
            match = re.search(r"input array (\d+)", str(exc))
            if not match:
                break
            bad = int(match.group(1))
            print(f"Image {keep[bad]} mal conditionnee, retiree.")
            keep.pop(bad)

    # Dernier essai sans verification de conditionnement
    obj = [object_points[i] for i in keep]
    img = [image_points[i] for i in keep]
    K = np.zeros((3, 3))
    D = np.zeros((4, 1))
    rms, K, D, _, _ = cv2.fisheye.calibrate(
        obj, img, image_size, K, D, None, None, base_flags, criteria)
    return rms, K, D, keep


def run_calibration():
    global camera_matrix, dist_coeffs, calibrated
    global last_message, last_rms, rejected_images

    with state_lock:
        images = list(calibration_images)

    if len(images) < MIN_CALIBRATION_IMAGES:
        with state_lock:
            last_message = (
                f"Il faut au moins {MIN_CALIBRATION_IMAGES} images. "
                f"Actuellement : {len(images)}."
            )
        return False

    object_points = [object_template.copy() for _ in images]
    image_points = [
        item["corners"].reshape(-1, 1, 2).astype(np.float64) for item in images
    ]
    image_size = images[0]["image_size"]

    try:
        rms, K, D, keep = fisheye_calibrate(object_points, image_points, image_size)
    except Exception as exc:
        with state_lock:
            last_message = (
                f"Erreur calibration : {exc}. Ajoute des vues plus variees "
                "(mire inclinee, dans les coins de l'image)."
            )
        return False

    with state_lock:
        # On ne garde que les images retenues par la calibration.
        rejected_images = len(calibration_images) - len(keep)
        calibration_images[:] = [calibration_images[i] for i in keep]

        camera_matrix = K
        dist_coeffs = D
        calibrated = True
        last_rms = float(rms)
        refresh_maps_locked()
        save_calibration_locked()

        last_message = (
            f"Calibration fisheye reussie. RMS = {rms:.4f} px. "
            f"FOV brut H = {fov_info['raw_h_deg']:.1f} deg, "
            f"V = {fov_info['raw_v_deg']:.1f} deg, "
            f"diag = {fov_info['raw_diag_deg']:.1f} deg. "
            f"Images rejetees : {rejected_images}."
        )

    return True


def save_calibration_locked():
    np.savez(
        CALIBRATION_FILE,
        model=np.array("fisheye"),
        camera_matrix=camera_matrix,
        dist_coeffs=dist_coeffs,
        new_camera_matrix=new_camera_matrix,
        balance=np.array(balance),
        fov_scale=np.array(fov_scale),
        image_size=np.array((WIDTH, HEIGHT)),
        rms=np.array(last_rms if last_rms is not None else -1.0),
        square_size_mm=np.array(SQUARE_SIZE_MM),
        pattern_size=np.array(PATTERN_SIZE),
    )


def load_calibration():
    """Recharge une calibration fisheye existante au demarrage."""
    global camera_matrix, dist_coeffs, calibrated, last_rms
    global balance, fov_scale, last_message

    if not os.path.exists(CALIBRATION_FILE):
        return
    try:
        data = np.load(CALIBRATION_FILE)
        if str(data["model"]) != "fisheye":
            return
        size = tuple(int(v) for v in data["image_size"])
        if size != (WIDTH, HEIGHT):
            print("Calibration ignoree : resolution differente.")
            return
        with state_lock:
            camera_matrix = data["camera_matrix"]
            dist_coeffs = data["dist_coeffs"]
            balance = float(data["balance"])
            fov_scale = float(data["fov_scale"])
            last_rms = float(data["rms"])
            calibrated = True
            refresh_maps_locked()
            last_message = f"Calibration chargee depuis {CALIBRATION_FILE}."
        print(last_message)
    except Exception as exc:
        print(f"Impossible de charger {CALIBRATION_FILE} : {exc}")


# ============================================================
# COUVERTURE DES CAPTURES
# ============================================================

def draw_coverage(frame, all_corners, corrected, K, D, K_new):
    """
    Dessine tous les coins deja captures. Pour une bonne calibration
    fisheye, ces points doivent couvrir toute l'image, y compris les
    coins et les bords, la ou la distorsion est la plus forte.
    """
    if not all_corners:
        return
    pts = np.concatenate(all_corners).reshape(-1, 1, 2).astype(np.float64)

    if corrected:
        pts = cv2.fisheye.undistortPoints(pts, K, D, R=np.eye(3), P=K_new)

    for x, y in pts.reshape(-1, 2):
        if 0 <= x < frame.shape[1] and 0 <= y < frame.shape[0]:
            cv2.circle(frame, (int(x), int(y)), 3, (255, 0, 255), -1)


# ============================================================
# STREAM VIDEO
# ============================================================

def generate_frames():
    global latest_frame

    while True:
        try:
            frame = read_camera()

            with frame_lock:
                latest_frame = frame.copy()

            with state_lock:
                is_calibrated = calibrated
                apply_correction = undistort_enabled and calibrated
                m1, m2 = map1, map2
                K = None if camera_matrix is None else camera_matrix.copy()
                D = None if dist_coeffs is None else dist_coeffs.copy()
                K_new = None if new_camera_matrix is None else new_camera_matrix.copy()
                message = last_message
                count = len(calibration_images)
                all_corners = [item["corners"] for item in calibration_images]
                fov = None if fov_info is None else dict(fov_info)
                rms = last_rms
                bal, scale = balance, fov_scale

            if apply_correction and m1 is not None:
                frame = cv2.remap(frame, m1, m2, cv2.INTER_LINEAR,
                                  borderMode=cv2.BORDER_CONSTANT)

            draw_coverage(frame, all_corners, apply_correction, K, D, K_new)

            found, corners = detect_board_fast(frame)
            if found:
                cv2.drawChessboardCorners(frame, PATTERN_SIZE, corners, True)

            # --- Bandeau d'informations ------------------------
            cv2.rectangle(frame, (8, 8), (640, 150), (25, 25, 25), -1)

            cv2.putText(frame, f"Mire detectee : {'OUI' if found else 'NON'}",
                        (20, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.65,
                        (0, 255, 0) if found else (0, 0, 255), 2)

            cv2.putText(frame, f"Images : {count}/{MIN_CALIBRATION_IMAGES}",
                        (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                        (255, 255, 255), 1)

            if fov is not None:
                text = (f"FOV brut H {fov['raw_h_deg']:.1f} | "
                        f"V {fov['raw_v_deg']:.1f} | "
                        f"diag {fov['raw_diag_deg']:.1f} deg")
                text2 = (f"FOV corrige H {fov['corrected_h_deg']:.1f} | "
                         f"V {fov['corrected_v_deg']:.1f} deg   RMS {rms:.3f} px")
            else:
                text = "FOV : calibration requise"
                text2 = ""

            cv2.putText(frame, text, (20, 88), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (255, 255, 255), 1)
            cv2.putText(frame, text2, (20, 112), cv2.FONT_HERSHEY_SIMPLEX,
                        0.55, (200, 200, 200), 1)

            mode = (f"Correction fisheye : ON (balance {bal:.2f}, fov_scale {scale:.2f})"
                    if apply_correction else
                    "Correction fisheye : OFF" + ("" if is_calibrated else " (non calibre)"))
            cv2.putText(frame, mode, (20, 138), cv2.FONT_HERSHEY_SIMPLEX,
                        0.5, (0, 220, 255), 1)

            ok, buffer = cv2.imencode(".jpg", frame,
                                      [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
            if not ok:
                continue

            yield (b"--frame\r\n"
                   b"Content-Type: image/jpeg\r\n\r\n"
                   + buffer.tobytes() + b"\r\n")

        except Exception as exc:
            print("Erreur stream :", exc)
            time.sleep(0.1)


# ============================================================
# PAGE WEB
# ============================================================

HTML_PAGE = r"""
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Calibration fisheye - Raspberry Pi</title>
<style>
body { background: #17202b; color: #f5f5f5; font-family: Arial, sans-serif;
       text-align: center; margin: 0; padding: 20px; }
h1 { color: #7ab070; }
img { width: 100%; max-width: 960px; height: auto;
      border: 2px solid #5f8f57; border-radius: 8px; }
button { padding: 12px 16px; margin: 6px; border: 0; border-radius: 5px;
         cursor: pointer; font-size: 15px; background: #5f8f57; color: white; }
button:hover { background: #7ab070; }
button.secondary { background: #475569; }
button.secondary:hover { background: #64748b; }
.sliders { max-width: 900px; margin: 10px auto; display: grid;
           grid-template-columns: 1fr 1fr; gap: 16px; text-align: left; }
@media (max-width: 700px) { .sliders { grid-template-columns: 1fr; } }
.sliders label { display: flex; justify-content: space-between; font-size: 14px; }
.sliders .val { font-family: monospace; color: #fbbf24; }
.sliders input { width: 100%; }
#status { background: #263443; padding: 15px; margin: 15px auto; max-width: 900px;
          border-radius: 8px; white-space: pre-wrap; text-align: left;
          font-family: monospace; font-size: 13px; }
.small { color: #c3ccd5; font-size: 14px; }
</style>
</head>
<body>
<h1>Calibration fisheye</h1>

<p class="small">
Mire : 7 colonnes x 4 lignes de cases de 2 mm.<br>
Capture la mire partout dans l'image, <b>surtout dans les coins et sur les bords</b>,
et inclinée dans plusieurs directions. Les points violets montrent la couverture.
</p>

<img src="/video_feed" alt="Flux camera">

<div>
  <button onclick="action('/capture')">Capturer une image</button>
  <button onclick="action('/calibrate')">Calibrer (fisheye)</button>
  <button onclick="action('/toggle')">Vue brute / corrigée</button>
  <button class="secondary" onclick="action('/undo')">Supprimer la dernière capture</button>
  <button class="secondary" onclick="if (confirm('Effacer toutes les captures ?')) action('/clear')">Tout effacer</button>
</div>

<div class="sliders">
  <div>
    <label><span>Balance (0 = recadré, 1 = champ complet)</span>
           <span class="val" id="balance-val">0.00</span></label>
    <input type="range" id="balance" min="0" max="1" step="0.01" value="0">
  </div>
  <div>
    <label><span>FOV scale (&gt;1 dézoome)</span>
           <span class="val" id="fov_scale-val">1.00</span></label>
    <input type="range" id="fov_scale" min="0.5" max="2" step="0.01" value="1">
  </div>
</div>

<div id="status">Connexion...</div>

<script>
async function action(url) {
  try {
    const r = await fetch(url, {method: 'POST'});
    const data = await r.json();
    document.getElementById('status').textContent = JSON.stringify(data, null, 2);
  } catch (e) {
    document.getElementById('status').textContent = 'Erreur de communication : ' + e;
  }
}

let timer = null;
function sendCorrection() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const body = {
      balance: Number(document.getElementById('balance').value),
      fov_scale: Number(document.getElementById('fov_scale').value)
    };
    await fetch('/correction', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body)
    });
  }, 150);
}

for (const id of ['balance', 'fov_scale']) {
  const el = document.getElementById(id);
  el.addEventListener('input', () => {
    document.getElementById(id + '-val').textContent = Number(el.value).toFixed(2);
    sendCorrection();
  });
}

async function refresh(initSliders) {
  try {
    const r = await fetch('/status');
    const data = await r.json();
    document.getElementById('status').textContent = JSON.stringify(data, null, 2);
    if (initSliders) {
      for (const id of ['balance', 'fov_scale']) {
        document.getElementById(id).value = data[id];
        document.getElementById(id + '-val').textContent = Number(data[id]).toFixed(2);
      }
    }
  } catch (e) {}
}

setInterval(() => refresh(false), 2000);
refresh(true);
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return HTML_PAGE


@app.route("/video_feed")
def video_feed():
    return Response(generate_frames(),
                    mimetype="multipart/x-mixed-replace; boundary=frame")


# ============================================================
# API WEB
# ============================================================

@app.route("/capture", methods=["POST"])
def capture():
    global last_message

    with frame_lock:
        frame = None if latest_frame is None else latest_frame.copy()

    if frame is None:
        return jsonify({"success": False, "message": "Aucune image disponible."}), 503

    # Detection sur l'image BRUTE : la calibration se fait toujours
    # sur l'image deformee, meme si la vue corrigee est affichee.
    found, corners = detect_board_accurate(frame)

    if not found:
        with state_lock:
            last_message = ("Mire non detectee. Verifie le contraste, "
                            "la mise au point et le cadrage.")
        return jsonify({"success": False,
                        "message": "Mire non detectee. Capture non ajoutee."}), 400

    with state_lock:
        if calibration_images:
            previous = calibration_images[-1]["corners"]
            displacement = float(np.mean(np.linalg.norm(
                corners.reshape(-1, 2) - previous.reshape(-1, 2), axis=1)))
            if displacement < MIN_DISPLACEMENT_PX:
                last_message = ("Image trop proche de la precedente. "
                                "Deplace ou incline la mire.")
                return jsonify({"success": False, "message": last_message}), 400

        calibration_images.append({
            "corners": corners.copy(),
            "image_size": (frame.shape[1], frame.shape[0]),
        })
        count = len(calibration_images)
        last_message = f"Capture ajoutee : {count} image(s)."

    return jsonify({"success": True, "images": count, "message": last_message})


@app.route("/undo", methods=["POST"])
def undo():
    global last_message
    with state_lock:
        if calibration_images:
            calibration_images.pop()
        count = len(calibration_images)
        last_message = f"Derniere capture supprimee : {count} image(s)."
    return jsonify({"success": True, "images": count, "message": last_message})


@app.route("/calibrate", methods=["POST"])
def calibrate():
    success = run_calibration()
    with state_lock:
        result = {
            "success": success,
            "message": last_message,
            "images": len(calibration_images),
            "images_rejetees": rejected_images,
            "rms_reprojection_px": last_rms,
            "fov": fov_info,
            "saved_file": CALIBRATION_FILE if success else None,
        }
    return jsonify(result), 200 if success else 400


@app.route("/correction", methods=["POST"])
def correction():
    """Reglage live de balance et fov_scale (recalcule les cartes)."""
    global balance, fov_scale
    data = request.get_json(silent=True) or {}
    with state_lock:
        try:
            if "balance" in data:
                balance = min(1.0, max(0.0, float(data["balance"])))
            if "fov_scale" in data:
                fov_scale = min(2.0, max(0.5, float(data["fov_scale"])))
        except (TypeError, ValueError):
            pass
        if calibrated:
            refresh_maps_locked()
            save_calibration_locked()
        return jsonify({"success": True, "balance": balance,
                        "fov_scale": fov_scale, "fov": fov_info})


@app.route("/clear", methods=["POST"])
def clear():
    global calibrated, camera_matrix, dist_coeffs, new_camera_matrix
    global map1, map2, last_rms, fov_info, last_message, rejected_images

    with state_lock:
        calibration_images.clear()
        calibrated = False
        camera_matrix = None
        dist_coeffs = None
        new_camera_matrix = None
        map1 = map2 = None
        last_rms = None
        fov_info = None
        rejected_images = 0
        last_message = "Captures effacees. Nouvelle calibration requise."
        # Le fichier sauvegarde n'est pas supprime.

    return jsonify({"success": True, "message": last_message})


@app.route("/toggle", methods=["POST"])
def toggle():
    global undistort_enabled
    with state_lock:
        undistort_enabled = not undistort_enabled
        enabled = undistort_enabled
    return jsonify({"success": True, "correction_active": enabled})


@app.route("/status")
def status():
    with state_lock:
        return jsonify({
            "modele": "fisheye (equidistant, k1..k4)",
            "camera_resolution": f"{WIDTH}x{HEIGHT}",
            "pattern_inner_corners": list(PATTERN_SIZE),
            "square_size_mm": SQUARE_SIZE_MM,
            "detecteur": "findChessboardCornersSB" if HAS_SB else "findChessboardCorners",
            "images_captured": len(calibration_images),
            "minimum_images": MIN_CALIBRATION_IMAGES,
            "calibrated": calibrated,
            "undistortion_enabled": undistort_enabled,
            "balance": balance,
            "fov_scale": fov_scale,
            "rms_reprojection_px": last_rms,
            "fov": fov_info,
            "K": None if camera_matrix is None else camera_matrix.round(3).tolist(),
            "D": None if dist_coeffs is None else dist_coeffs.ravel().round(6).tolist(),
            "message": last_message,
        })


# ============================================================
# DEMARRAGE
# ============================================================

if __name__ == "__main__":
    print("=" * 55)
    print("Calibration FISHEYE - Raspberry Pi")
    print(f"Page web : http://<IP_RASPBERRY>:{PORT}")
    print(f"Resolution : {WIDTH} x {HEIGHT}")
    print(f"Mire : {PATTERN_SIZE[0]} x {PATTERN_SIZE[1]} coins internes")
    print(f"Taille des cases : {SQUARE_SIZE_MM} mm")
    print(f"Detecteur : {'SB (robuste)' if HAS_SB else 'classique'}")
    print("=" * 55)

    load_calibration()

    try:
        app.run(host=HOST, port=PORT, threaded=True,
                debug=False, use_reloader=False)
    finally:
        picam2.stop()
