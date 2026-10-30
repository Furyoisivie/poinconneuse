#!/usr/bin/env python3

import atexit
import json
import os
import threading

import cv2
import numpy as np
from flask import Flask, Response, jsonify, request

from camera import Camera

app = Flask(__name__)

# ============================================================
# CONFIGURATION FIXE
# ============================================================

IMAGE_WIDTH = 1296
IMAGE_HEIGHT = 972
FRAME_RATE = 30
JPEG_QUALITY = 85

# Fichier de sauvegarde des réglages (à côté du script).
PARAMS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "params.json")

# Couleurs (BGR)
COLOR_OUTER = (0, 255, 0)
COLOR_INNER = (0, 165, 255)
COLOR_CENTER = (255, 255, 255)
COLOR_EYE_OK = (0, 255, 0)
COLOR_EYE_OFF = (0, 0, 255)
COLOR_TEXT = (255, 0, 0)

# ============================================================
# PARAMETRES REGLABLES (sliders)
# ============================================================
# Chaque entrée génère automatiquement un slider sur la page web.

PARAM_SPECS = {
    # --- Zone de détection ---
    "zone_outer_radius": {"group": "Zone de détection", "label": "Rayon cercle extérieur, vert (px)",
                          "type": "int", "min": 20, "max": 480, "step": 1, "default": 250},
    "zone_inner_radius": {"group": "Zone de détection", "label": "Rayon cercle intérieur, orange (px)",
                          "type": "int", "min": 1, "max": 480, "step": 1, "default": 25},
    "zone_offset_x":     {"group": "Zone de détection", "label": "Décalage centre X (px)",
                          "type": "int", "min": -400, "max": 400, "step": 1, "default": 0},
    "zone_offset_y":     {"group": "Zone de détection", "label": "Décalage centre Y (px)",
                          "type": "int", "min": -400, "max": 400, "step": 1, "default": 0},

    # --- Segmentation ---
    "dark_auto":         {"group": "Segmentation", "label": "Seuil sombre automatique (Otsu)",
                          "type": "bool", "default": True},
    "dark_threshold":    {"group": "Segmentation", "label": "Seuil sombre manuel (0-255)",
                          "type": "int", "min": 0, "max": 255, "step": 1, "default": 100},
    "sat_threshold":     {"group": "Segmentation", "label": "Seuil saturation iris (0-255)",
                          "type": "int", "min": 0, "max": 255, "step": 1, "default": 60},
    "blur_px":           {"group": "Segmentation", "label": "Flou gaussien (px)",
                          "type": "int", "min": 1, "max": 21, "step": 2, "default": 5},

    # --- Morphologie ---
    "line_kernel_px":    {"group": "Morphologie", "label": "Suppression des traits (px)",
                          "type": "int", "min": 1, "max": 61, "step": 1, "default": 15},
    "close_kernel_px":   {"group": "Morphologie", "label": "Fermeture pupille/iris (px)",
                          "type": "int", "min": 1, "max": 41, "step": 1, "default": 7},

    # --- Filtrage des formes ---
    "min_radius":        {"group": "Filtrage", "label": "Rayon min d'un œil (px)",
                          "type": "int", "min": 1, "max": 300, "step": 1, "default": 20},
    "max_radius":        {"group": "Filtrage", "label": "Rayon max d'un œil (px)",
                          "type": "int", "min": 1, "max": 300, "step": 1, "default": 120},
    "min_circularity":   {"group": "Filtrage", "label": "Circularité min (1 = cercle parfait)",
                          "type": "float", "min": 0.10, "max": 1.00, "step": 0.01, "default": 0.65},
}

params_lock = threading.Lock()
params = {name: spec["default"] for name, spec in PARAM_SPECS.items()}


def clamp_param(name, value):
    """Convertit et borne une valeur selon sa spécification."""
    spec = PARAM_SPECS[name]
    if spec["type"] == "bool":
        if isinstance(value, str):
            return value.lower() in ("1", "true", "on", "yes")
        return bool(value)
    v = float(value)
    v = max(spec["min"], min(spec["max"], v))
    if spec["type"] == "int":
        return int(round(v))
    return round(v, 3)


def get_params():
    with params_lock:
        return dict(params)


def update_params(new_values):
    with params_lock:
        for name, value in new_values.items():
            if name in PARAM_SPECS:
                try:
                    params[name] = clamp_param(name, value)
                except (TypeError, ValueError):
                    pass

        # Le cercle intérieur reste toujours strictement dans l'extérieur.
        if params["zone_inner_radius"] >= params["zone_outer_radius"]:
            if "zone_outer_radius" in new_values and "zone_inner_radius" not in new_values:
                params["zone_inner_radius"] = max(1, params["zone_outer_radius"] - 1)
            else:
                params["zone_outer_radius"] = min(
                    PARAM_SPECS["zone_outer_radius"]["max"],
                    params["zone_inner_radius"] + 1)
                params["zone_inner_radius"] = min(
                    params["zone_inner_radius"], params["zone_outer_radius"] - 1)
        return dict(params)


def load_params():
    if not os.path.exists(PARAMS_FILE):
        return
    try:
        with open(PARAMS_FILE, "r", encoding="utf-8") as f:
            update_params(json.load(f))
        print(f"Réglages chargés depuis {PARAMS_FILE}")
    except (OSError, json.JSONDecodeError) as e:
        print(f"Impossible de lire {PARAMS_FILE} : {e}")


def save_params():
    with open(PARAMS_FILE, "w", encoding="utf-8") as f:
        json.dump(get_params(), f, indent=2)


# ============================================================
# CAMERA
# ============================================================

camera = Camera(
    width=IMAGE_WIDTH,
    height=IMAGE_HEIGHT,
    frame_rate=FRAME_RATE,
    jpeg_quality=JPEG_QUALITY
)

camera_lock = threading.Lock()


def stop_camera():
    with camera_lock:
        camera.stop()


atexit.register(stop_camera)


# ============================================================
# OUTILS
# ============================================================

def ellipse_kernel(size):
    size = max(1, int(size))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def draw_detection_zone(img, center, inner_r, outer_r):
    cx, cy = center
    cv2.circle(img, center, outer_r, COLOR_OUTER, 2, cv2.LINE_AA)
    cv2.circle(img, center, inner_r, COLOR_INNER, 2, cv2.LINE_AA)
    arm = 15
    cv2.line(img, (cx - arm, cy), (cx + arm, cy), COLOR_CENTER, 1, cv2.LINE_AA)
    cv2.line(img, (cx, cy - arm), (cx, cy + arm), COLOR_CENTER, 1, cv2.LINE_AA)


# ============================================================
# DETECTION DES YEUX DANS LA ZONE
# ============================================================

def detect_eyes(frame):
    """
    Retourne (image annotée, liste des yeux, image du masque).

    Chaque œil : {"center", "offset", "distance", "centered", "radius"}
    La liste est triée du plus proche au plus éloigné du centre.
    """

    p = get_params()

    h, w = frame.shape[:2]
    zx = w // 2 + p["zone_offset_x"]
    zy = h // 2 + p["zone_offset_y"]
    zone_center = (zx, zy)
    r_out = p["zone_outer_radius"]
    r_in = p["zone_inner_radius"]

    # Recherche sur un disque plus large que la zone pour ne pas
    # couper un œil dont le centre est dedans mais le bord dehors.
    r_search = r_out + p["max_radius"]

    x0 = max(0, zx - r_search)
    y0 = max(0, zy - r_search)
    x1 = min(w, zx + r_search + 1)
    y1 = min(h, zy + r_search + 1)

    annotated = frame.copy()
    mask_view = np.zeros_like(frame)
    draw_detection_zone(annotated, zone_center, r_in, r_out)

    if x1 <= x0 or y1 <= y0:
        return annotated, [], mask_view

    roi = frame[y0:y1, x0:x1]
    roi_center = (zx - x0, zy - y0)

    search_mask = np.zeros(roi.shape[:2], dtype=np.uint8)
    cv2.circle(search_mask, roi_center, r_search, 255, -1)

    blur = p["blur_px"] | 1  # taille impaire obligatoire
    blurred = cv2.GaussianBlur(roi, (blur, blur), 0)
    gray = cv2.cvtColor(blurred, cv2.COLOR_BGR2GRAY)
    sat = cv2.cvtColor(blurred, cv2.COLOR_BGR2HSV)[:, :, 1]

    # --- Masque "sombre" (pupille, bord foncé) -------------
    if p["dark_auto"]:
        pixels = gray[search_mask == 255].reshape(-1, 1)
        dark_thresh, _ = cv2.threshold(
            pixels, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    else:
        dark_thresh = p["dark_threshold"]

    _, dark = cv2.threshold(gray, dark_thresh, 255, cv2.THRESH_BINARY_INV)

    # --- Masque "coloré" (iris) ----------------------------
    _, colored = cv2.threshold(sat, p["sat_threshold"], 255, cv2.THRESH_BINARY)

    binary = cv2.bitwise_or(dark, colored)
    binary = cv2.bitwise_and(binary, search_mask)

    # --- Suppression des traits puis soudure ---------------
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                              ellipse_kernel(p["line_kernel_px"]))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE,
                              ellipse_kernel(p["close_kernel_px"]))

    contours, _ = cv2.findContours(
        binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)

    eyes = []

    for contour in contours:
        area = cv2.contourArea(contour)
        if area <= 0:
            continue

        perimeter = cv2.arcLength(contour, True)
        if perimeter <= 0:
            continue

        circularity = 4 * np.pi * area / (perimeter * perimeter)
        if circularity < p["min_circularity"]:
            continue

        (_, _), radius_float = cv2.minEnclosingCircle(contour)
        radius = int(round(radius_float))
        if not p["min_radius"] <= radius <= p["max_radius"]:
            continue

        m = cv2.moments(contour)
        if m["m00"] == 0:
            continue

        cx_f = m["m10"] / m["m00"] + x0
        cy_f = m["m01"] / m["m00"] + y0

        dx = cx_f - zx
        dy = cy_f - zy
        dist = float(np.hypot(dx, dy))

        if dist > r_out:
            continue

        centered = dist <= r_in
        cx, cy = int(round(cx_f)), int(round(cy_f))
        color = COLOR_EYE_OK if centered else COLOR_EYE_OFF

        eyes.append({
            "center": (cx_f, cy_f),
            "offset": (dx, dy),
            "distance": dist,
            "centered": centered,
            "radius": radius,
        })

        cv2.drawContours(annotated, [contour + (x0, y0)], -1,
                         color, 2, cv2.LINE_AA)
        cv2.drawMarker(annotated, (cx, cy), color,
                       markerType=cv2.MARKER_CROSS,
                       markerSize=16, thickness=2)
        cv2.putText(annotated,
                    f"dx={dx:+.1f} dy={dy:+.1f} r={radius} c={circularity:.2f}",
                    (cx + 10, cy - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    COLOR_TEXT, 1, cv2.LINE_AA)

    eyes.sort(key=lambda e: e["distance"])

    if eyes:
        best = eyes[0]
        bx, by = (int(round(v)) for v in best["center"])
        cv2.line(annotated, zone_center, (bx, by),
                 COLOR_EYE_OK if best["centered"] else COLOR_EYE_OFF,
                 1, cv2.LINE_AA)

    # --- Bandeau de diagnostic -----------------------------
    cv2.putText(annotated, f"Yeux dans la zone : {len(eyes)}",
                (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (0, 255, 0), 2, cv2.LINE_AA)

    if eyes:
        best = eyes[0]
        status = "CENTRE" if best["centered"] else "A AJUSTER"
        dx, dy = best["offset"]
        cv2.putText(annotated,
                    f"Plus proche : dx={dx:+.1f}px dy={dy:+.1f}px  {status}",
                    (20, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                    COLOR_EYE_OK if best["centered"] else COLOR_EYE_OFF,
                    2, cv2.LINE_AA)

    mode = "auto" if p["dark_auto"] else "manuel"
    cv2.putText(annotated,
                f"Seuil sombre ({mode}) : {dark_thresh:.0f}  Sat : {p['sat_threshold']}",
                (20, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                (0, 0, 0), 2, cv2.LINE_AA)

    # --- Vue masque ----------------------------------------
    mask_view[y0:y1, x0:x1] = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
    draw_detection_zone(mask_view, zone_center, r_in, r_out)

    return annotated, eyes, mask_view


# ============================================================
# API REGLAGES
# ============================================================

@app.route("/api/params", methods=["GET"])
def api_get_params():
    return jsonify({"specs": PARAM_SPECS, "values": get_params()})


@app.route("/api/params", methods=["POST"])
def api_set_params():
    data = request.get_json(silent=True) or {}
    return jsonify({"values": update_params(data)})


@app.route("/api/params/save", methods=["POST"])
def api_save_params():
    try:
        save_params()
        return jsonify({"ok": True, "file": PARAMS_FILE})
    except OSError as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/params/reset", methods=["POST"])
def api_reset_params():
    defaults = {name: spec["default"] for name, spec in PARAM_SPECS.items()}
    return jsonify({"values": update_params(defaults)})


# ============================================================
# PAGE WEB
# ============================================================

INDEX_HTML = r"""
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Détection des yeux</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; padding: 16px; background: #202630; color: #f5f5f5;
         font-family: Arial, sans-serif; }
  h1 { font-size: 20px; margin: 0 0 12px; }
  .layout { display: grid; grid-template-columns: 1fr 360px; gap: 16px; }
  @media (max-width: 1000px) { .layout { grid-template-columns: 1fr; } }
  .view img { width: 100%; height: auto; border: 1px solid #64748b;
              border-radius: 8px; display: block; }
  .tabs { display: flex; gap: 8px; margin-bottom: 8px; }
  button { background: #334155; color: #f5f5f5; border: 1px solid #64748b;
           border-radius: 6px; padding: 6px 12px; cursor: pointer; font-size: 14px; }
  button:hover { background: #475569; }
  button.active { background: #0ea5e9; border-color: #0ea5e9; }
  .panel { background: #2a3240; border: 1px solid #475569; border-radius: 8px;
           padding: 12px; max-height: calc(100vh - 80px); overflow-y: auto; }
  .group { margin-bottom: 14px; }
  .group h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .05em;
              color: #7dd3fc; margin: 0 0 8px; }
  .row { margin-bottom: 10px; }
  .row label { display: flex; justify-content: space-between; font-size: 13px;
               margin-bottom: 3px; }
  .row .val { font-family: monospace; color: #fbbf24; }
  .row input[type=range] { width: 100%; }
  .row.check label { justify-content: flex-start; gap: 8px; cursor: pointer; }
  .row.disabled { opacity: .4; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
  #status { font-size: 12px; color: #94a3b8; margin-top: 8px; min-height: 16px; }
  .legend { font-size: 12px; color: #cbd5e1; margin-top: 8px; }
</style>
</head>
<body>
<h1>Caméra OV5647 : détection des yeux</h1>
<div class="layout">
  <div class="view">
    <div class="tabs">
      <button id="tab-annot" class="active" onclick="setView('annotated')">Flux annoté</button>
      <button id="tab-mask" onclick="setView('mask')">Masque binaire</button>
    </div>
    <img id="feed" src="/video_feed" alt="Flux caméra">
    <div class="legend">
      Vert : cercle extérieur (zone de recherche) | Orange : cercle intérieur (zone centrée) | Blanc : centre<br>
      Contour vert : œil centré | Contour rouge : œil à ajuster
    </div>
  </div>
  <div class="panel">
    <div id="controls"></div>
    <div class="actions">
      <button onclick="saveParams()">Enregistrer</button>
      <button onclick="resetParams()">Valeurs par défaut</button>
    </div>
    <div id="status"></div>
  </div>
</div>

<script>
const inputs = {};
let pending = {};
let timer = null;

function setStatus(msg) {
  document.getElementById('status').textContent = msg;
}

function setView(view) {
  document.getElementById('feed').src = view === 'mask' ? '/mask_feed' : '/video_feed';
  document.getElementById('tab-annot').classList.toggle('active', view !== 'mask');
  document.getElementById('tab-mask').classList.toggle('active', view === 'mask');
}

function sendParam(name, value) {
  pending[name] = value;
  clearTimeout(timer);
  timer = setTimeout(() => {
    const body = JSON.stringify(pending);
    pending = {};
    fetch('/api/params', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body
    }).then(r => r.json())
      .then(d => applyValues(d.values))
      .catch(() => setStatus('Erreur de communication'));
  }, 80);
}

function updateDependencies() {
  const auto = inputs.dark_auto && inputs.dark_auto.el.checked;
  if (inputs.dark_threshold) {
    inputs.dark_threshold.row.classList.toggle('disabled', auto);
    inputs.dark_threshold.el.disabled = auto;
  }
}

function applyValues(values) {
  for (const [name, v] of Object.entries(values)) {
    const ctl = inputs[name];
    if (!ctl) continue;
    if (ctl.type === 'bool') {
      ctl.el.checked = !!v;
    } else {
      ctl.el.value = v;
      ctl.out.textContent = v;
    }
  }
  updateDependencies();
}

function buildControls(specs, values) {
  const root = document.getElementById('controls');
  const groups = {};

  for (const [name, s] of Object.entries(specs)) {
    if (!groups[s.group]) {
      const g = document.createElement('div');
      g.className = 'group';
      g.innerHTML = '<h2>' + s.group + '</h2>';
      root.appendChild(g);
      groups[s.group] = g;
    }
    const row = document.createElement('div');
    row.className = 'row';

    if (s.type === 'bool') {
      row.classList.add('check');
      const label = document.createElement('label');
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = !!values[name];
      cb.addEventListener('change', () => {
        sendParam(name, cb.checked);
        updateDependencies();
      });
      label.appendChild(cb);
      label.appendChild(document.createTextNode(s.label));
      row.appendChild(label);
      inputs[name] = { type: 'bool', el: cb, row };
    } else {
      const label = document.createElement('label');
      const txt = document.createElement('span');
      txt.textContent = s.label;
      const out = document.createElement('span');
      out.className = 'val';
      out.textContent = values[name];
      label.appendChild(txt);
      label.appendChild(out);

      const range = document.createElement('input');
      range.type = 'range';
      range.min = s.min;
      range.max = s.max;
      range.step = s.step;
      range.value = values[name];
      range.addEventListener('input', () => {
        out.textContent = range.value;
        sendParam(name, Number(range.value));
      });

      row.appendChild(label);
      row.appendChild(range);
      inputs[name] = { type: s.type, el: range, out, row };
    }
    groups[s.group].appendChild(row);
  }
  updateDependencies();
}

function saveParams() {
  fetch('/api/params/save', { method: 'POST' })
    .then(r => r.json())
    .then(d => setStatus(d.ok ? 'Enregistré dans ' + d.file : 'Erreur : ' + d.error))
    .catch(() => setStatus('Erreur de communication'));
}

function resetParams() {
  fetch('/api/params/reset', { method: 'POST' })
    .then(r => r.json())
    .then(d => { applyValues(d.values); setStatus('Valeurs par défaut (non enregistrées)'); });
}

fetch('/api/params')
  .then(r => r.json())
  .then(d => buildControls(d.specs, d.values))
  .catch(() => setStatus('Impossible de charger les réglages'));
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return INDEX_HTML


# ============================================================
# FLUX VIDEO MJPEG
# ============================================================

def generate_frames(view="annotated"):
    while True:
        with camera_lock:
            frame = camera.get_frame()

        if frame is None:
            continue

        annotated, eyes, mask_view = detect_eyes(frame)
        output = mask_view if view == "mask" else annotated

        success, encoded = cv2.imencode(
            ".jpg", output, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])

        if not success:
            continue

        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            b"Cache-Control: no-cache\r\n\r\n"
            + encoded.tobytes()
            + b"\r\n"
        )


@app.route("/video_feed")
def video_feed():
    return Response(generate_frames("annotated"),
                    mimetype="multipart/x-mixed-replace; boundary=frame",
                    headers={"Cache-Control": "no-cache"})


@app.route("/mask_feed")
def mask_feed():
    return Response(generate_frames("mask"),
                    mimetype="multipart/x-mixed-replace; boundary=frame",
                    headers={"Cache-Control": "no-cache"})


# ============================================================
# DEMARRAGE
# ============================================================

if __name__ == "__main__":
    load_params()
    try:
        camera.start()
        app.run(host="0.0.0.0", port=8000, threaded=True,
                debug=False, use_reloader=False)
    finally:
        stop_camera()
