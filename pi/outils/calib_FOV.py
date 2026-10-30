
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
calib_FOV.py
Calibration du champ de vision d'une camera Raspberry Pi.

Mire physique :
    - 7 colonnes x 4 lignes de cases
    - Cases de 2 x 2 mm
    - 6 x 3 coins internes pour OpenCV

Fonctions :
    - Stream video web
    - Detection de la mire
    - Capture de plusieurs positions de la mire
    - Calibration des parametres intrinseques
    - Estimation du FOV horizontal et vertical
    - Correction de la distorsion optique
    - Sauvegarde dans camera_calibration.npz
"""

import cv2
import numpy as np
import threading
import time
import os
import json
import math

from flask import Flask, Response, request, jsonify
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

MIN_CALIBRATION_IMAGES = 8
CALIBRATION_FILE = "camera_calibration.npz"

JPEG_QUALITY = 85


# ============================================================
# INITIALISATION
# ============================================================

app = Flask(__name__)

camera_lock = threading.Lock()
state_lock = threading.Lock()

latest_frame = None
calibration_images = []
camera_matrix = None
dist_coeffs = None
new_camera_matrix = None
calibrated = False
undistort_enabled = True
last_message = "Place la mire devant la camera."
last_rms = None
fov_horizontal = None
fov_vertical = None


# Points 3D de la mire, en millimetres
object_template = np.zeros(
    (PATTERN_SIZE[0] * PATTERN_SIZE[1], 3),
    np.float32
)

object_template[:, :2] = (
    np.mgrid[
        0:PATTERN_SIZE[0],
        0:PATTERN_SIZE[1]
    ].T.reshape(-1, 2) * SQUARE_SIZE_MM
)


# ============================================================
# CAMERA
# ============================================================

picam2 = Picamera2()

config = picam2.create_video_configuration(
    main={
        "size": (WIDTH, HEIGHT),
        "format": "RGB888"
    },
    controls={
        "FrameRate": FPS
    },
    buffer_count=4
)

picam2.configure(config)
picam2.start()

time.sleep(2)


def read_camera():
    """Capture une image et la convertit en BGR pour OpenCV."""
    rgb = picam2.capture_array()
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


# ============================================================
# DETECTION DE LA MIRE
# ============================================================

def detect_board(frame):
    """
    Retourne les coins internes de la mire si elle est detectee.
    La mire doit etre un damier noir/blanc classique.
    """

    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    found, corners = cv2.findChessboardCorners(
        gray,
        PATTERN_SIZE,
        cv2.CALIB_CB_ADAPTIVE_THRESH
        + cv2.CALIB_CB_NORMALIZE_IMAGE
    )

    if found:
        criteria = (
            cv2.TERM_CRITERIA_EPS
            + cv2.TERM_CRITERIA_MAX_ITER,
            40,
            0.001
        )

        corners = cv2.cornerSubPix(
            gray,
            corners,
            (5, 5),
            (-1, -1),
            criteria
        )

    return found, corners if found else None


# ============================================================
# ESTIMATION DU FOV
# ============================================================

def compute_fov(matrix, width, height):
    """
    Estimation du FOV horizontal et vertical en degres.
    Les angles sont calcules a partir de fx et fy.
    """

    fx = matrix[0, 0]
    fy = matrix[1, 1]

    hfov = math.degrees(
        2.0 * math.atan(width / (2.0 * fx))
    )

    vfov = math.degrees(
        2.0 * math.atan(height / (2.0 * fy))
    )

    return hfov, vfov


# ============================================================
# CALIBRATION
# ============================================================

def run_calibration():
    global camera_matrix, dist_coeffs
    global new_camera_matrix, calibrated
    global last_message, last_rms
    global fov_horizontal, fov_vertical

    with state_lock:
        images = list(calibration_images)

    if len(images) < MIN_CALIBRATION_IMAGES:
        with state_lock:
            last_message = (
                f"Il faut au moins {MIN_CALIBRATION_IMAGES} "
                f"images. Actuellement : {len(images)}."
            )
        return False

    object_points = [
        object_template.copy() for _ in images
    ]

    image_points = [
        item["corners"].copy() for item in images
    ]

    image_size = images[0]["image_size"]

    try:
        rms, matrix, distortion, rvecs, tvecs = (
            cv2.calibrateCamera(
                object_points,
                image_points,
                image_size,
                None,
                None
            )
        )

        optimal_matrix, roi = cv2.getOptimalNewCameraMatrix(
            matrix,
            distortion,
            image_size,
            1.0,
            image_size
        )

        hfov, vfov = compute_fov(
            optimal_matrix,
            image_size[0],
            image_size[1]
        )

        np.savez(
            CALIBRATION_FILE,
            camera_matrix=matrix,
            dist_coeffs=distortion,
            new_camera_matrix=optimal_matrix,
            image_size=np.array(image_size),
            rms=np.array(rms),
            square_size_mm=np.array(SQUARE_SIZE_MM),
            pattern_size=np.array(PATTERN_SIZE)
        )

        with state_lock:
            camera_matrix = matrix
            dist_coeffs = distortion
            new_camera_matrix = optimal_matrix
            calibrated = True
            last_rms = float(rms)
            fov_horizontal = hfov
            fov_vertical = vfov

            last_message = (
                f"Calibration reussie. RMS = {rms:.4f} px. "
                f"FOV H = {hfov:.2f} deg, "
                f"FOV V = {vfov:.2f} deg."
            )

        return True

    except Exception as exc:
        with state_lock:
            last_message = f"Erreur calibration : {exc}"

        return False


# ============================================================
# STREAM VIDEO
# ============================================================

def generate_frames():
    global latest_frame

    while True:
        try:
            frame = read_camera()

            with camera_lock:
                latest_frame = frame.copy()

            found, corners = detect_board(frame)

            if found:
                cv2.drawChessboardCorners(
                    frame,
                    PATTERN_SIZE,
                    corners,
                    True
                )

            with state_lock:
                is_calibrated = calibrated
                apply_undistortion = undistort_enabled
                matrix = (
                    None if camera_matrix is None
                    else camera_matrix.copy()
                )
                distortion = (
                    None if dist_coeffs is None
                    else dist_coeffs.copy()
                )
                optimal = (
                    None if new_camera_matrix is None
                    else new_camera_matrix.copy()
                )
                message = last_message
                count = len(calibration_images)
                hfov = fov_horizontal
                vfov = fov_vertical

            if (
                is_calibrated
                and apply_undistortion
                and matrix is not None
            ):
                frame = cv2.undistort(
                    frame,
                    matrix,
                    distortion,
                    None,
                    optimal
                )

                # Re-detection sur l'image corrigee
                found, corners = detect_board(frame)

                if found:
                    cv2.drawChessboardCorners(
                        frame,
                        PATTERN_SIZE,
                        corners,
                        True
                    )

            # Informations affichees sur le flux
            cv2.rectangle(
                frame, (8, 8), (570, 125),
                (25, 25, 25), -1
            )

            cv2.putText(
                frame,
                f"Mire detectee : {'OUI' if found else 'NON'}",
                (20, 32),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (0, 255, 0) if found else (0, 0, 255),
                2
            )

            cv2.putText(
                frame,
                f"Images : {count}/{MIN_CALIBRATION_IMAGES}",
                (20, 60),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6, (255, 255, 255), 1
            )

            if hfov is not None and vfov is not None:
                text = f"FOV H: {hfov:.2f} deg | V: {vfov:.2f} deg"
            else:
                text = "FOV : calibration requise"

            cv2.putText(
                frame,
                text,
                (20, 88),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6, (255, 255, 255), 1
            )

            cv2.putText(
                frame,
                "Correction : ON" if (
                    is_calibrated and apply_undistortion
                ) else "Correction : OFF",
                (20, 115),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5, (0, 220, 255), 1
            )

            # Flux JPEG MJPEG
            ok, buffer = cv2.imencode(
                ".jpg",
                frame,
                [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]
            )

            if not ok:
                continue

            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n"
                + buffer.tobytes()
                + b"\r\n"
            )

        except Exception as exc:
            print("Erreur stream :", exc)
            time.sleep(0.1)


# ============================================================
# PAGE WEB
# ============================================================

HTML_PAGE = """
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Calibration FOV - Raspberry Pi</title>

<style>
body {
    background: #17202b;
    color: #f5f5f5;
    font-family: Arial, sans-serif;
    text-align: center;
    margin: 0;
    padding: 20px;
}
h1 { color: #7ab070; }
img {
    width: 100%;
    max-width: 960px;
    height: auto;
    border: 2px solid #5f8f57;
    border-radius: 8px;
}
button {
    padding: 12px 16px;
    margin: 6px;
    border: 0;
    border-radius: 5px;
    cursor: pointer;
    font-size: 15px;
    background: #5f8f57;
    color: white;
}
button:hover { background: #7ab070; }
#status {
    background: #263443;
    padding: 15px;
    margin: 15px auto;
    max-width: 900px;
    border-radius: 8px;
    white-space: pre-wrap;
    text-align: left;
}
.small { color: #c3ccd5; font-size: 14px; }
</style>
</head>

<body>
<h1>Calibration du champ de vision</h1>

<p class="small">
Mire : 7 colonnes x 4 lignes de cases de 2 mm.
<br>
Place la mire a plusieurs positions et orientations.
</p>

<img src="/video_feed" alt="Flux camera">

<div>
    <button onclick="action('/capture')">
        Capturer une image de calibration
    </button>

    <button onclick="action('/calibrate')">
        Calculer le FOV
    </button>

    <button onclick="action('/clear')">
        Effacer les captures
    </button>

    <button onclick="action('/toggle')">
        Activer / desactiver la correction
    </button>
</div>

<div id="status">Connexion...</div>

<script>
async function action(url) {
    try {
        const r = await fetch(url, {method: 'POST'});
        const data = await r.json();
        document.getElementById('status').textContent =
            JSON.stringify(data, null, 2);
        await refresh();
    } catch (e) {
        document.getElementById('status').textContent =
            'Erreur de communication : ' + e;
    }
}

async function refresh() {
    try {
        const r = await fetch('/status');
        const data = await r.json();
        document.getElementById('status').textContent =
            JSON.stringify(data, null, 2);
    } catch (e) {}
}

setInterval(refresh, 2000);
refresh();
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return HTML_PAGE


@app.route("/video_feed")
def video_feed():
    return Response(
        generate_frames(),
        mimetype="multipart/x-mixed-replace; boundary=frame"
    )


# ============================================================
# API WEB
# ============================================================

@app.route("/capture", methods=["POST"])
def capture():
    with camera_lock:
        frame = (
            None if latest_frame is None
            else latest_frame.copy()
        )

    if frame is None:
        return jsonify({
            "success": False,
            "message": "Aucune image disponible."
        }), 503

    found, corners = detect_board(frame)

    if not found:
        with state_lock:
            last_message = (
                "Mire non detectee. Verifie le contraste, "
                "la mise au point et le cadrage."
            )

        return jsonify({
            "success": False,
            "message": (
                "Mire non detectee. La capture n'a pas ete ajoutee."
            )
        }), 400

    with state_lock:
        # Evite les captures quasiment identiques :
        # il faut deplacer ou incliner la mire entre les captures.
        if calibration_images:
            previous = calibration_images[-1]["corners"]
            displacement = float(
                np.mean(
                    np.linalg.norm(
                        corners.reshape(-1, 2)
                        - previous.reshape(-1, 2),
                        axis=1
                    )
                )
            )

            if displacement < 8.0:
                last_message = (
                    "Image trop proche de la precedente. "
                    "Deplace ou incline la mire."
                )
                return jsonify({
                    "success": False,
                    "message": last_message
                }), 400

        calibration_images.append({
            "corners": corners.copy(),
            "image_size": (frame.shape[1], frame.shape[0])
        })

        count = len(calibration_images)
        last_message = f"Capture ajoutee : {count} image(s)."

    return jsonify({
        "success": True,
        "images": count,
        "message": last_message
    })


@app.route("/calibrate", methods=["POST"])
def calibrate():
    success = run_calibration()

    with state_lock:
        result = {
            "success": success,
            "message": last_message,
            "images": len(calibration_images),
            "rms_reprojection_px": last_rms,
            "fov_horizontal_deg": fov_horizontal,
            "fov_vertical_deg": fov_vertical,
            "saved_file": CALIBRATION_FILE if success else None
        }

    return jsonify(result), 200 if success else 400


@app.route("/clear", methods=["POST"])
def clear():
    global calibrated, camera_matrix, dist_coeffs
    global new_camera_matrix, last_rms
    global fov_horizontal, fov_vertical, last_message

    with state_lock:
        calibration_images.clear()
        calibrated = False
        camera_matrix = None
        dist_coeffs = None
        new_camera_matrix = None
        last_rms = None
        fov_horizontal = None
        fov_vertical = None
        last_message = "Captures effacees. Nouvelle calibration requise."

    return jsonify({
        "success": True,
        "message": last_message
    })


@app.route("/toggle", methods=["POST"])
def toggle():
    global undistort_enabled

    with state_lock:
        undistort_enabled = not undistort_enabled
        enabled = undistort_enabled

    return jsonify({
        "success": True,
        "correction_active": enabled
    })


@app.route("/status")
def status():
    with state_lock:
        return jsonify({
            "camera_resolution": f"{WIDTH}x{HEIGHT}",
            "pattern_inner_corners": list(PATTERN_SIZE),
            "square_size_mm": SQUARE_SIZE_MM,
            "images_captured": len(calibration_images),
            "minimum_images": MIN_CALIBRATION_IMAGES,
            "calibrated": calibrated,
            "undistortion_enabled": undistort_enabled,
            "rms_reprojection_px": last_rms,
            "fov_horizontal_deg": fov_horizontal,
            "fov_vertical_deg": fov_vertical,
            "message": last_message
        })


# ============================================================
# DEMARRAGE
# ============================================================

if __name__ == "__main__":
    print("=" * 55)
    print("Calibration FOV - Raspberry Pi")
    print(f"Page web : http://<IP_RASPBERRY>:{PORT}")
    print(f"Resolution : {WIDTH} x {HEIGHT}")
    print(f"Mire : {PATTERN_SIZE[0]} x {PATTERN_SIZE[1]} coins internes")
    print(f"Taille des cases : {SQUARE_SIZE_MM} mm")
    print("=" * 55)

    try:
        app.run(
            host=HOST,
            port=PORT,
            threaded=True,
            debug=False,
            use_reloader=False
        )
    finally:
        picam2.stop()
