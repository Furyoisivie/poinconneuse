#!/usr/bin/env python3
"""
vision.py
Acquisition caméra + détection des yeux, partagées entre l'interface
tactile (gui_cnc.py) et l'interface web (web_app.py).

Une seule application peut ouvrir la caméra CSI : un thread unique capture
les images, applique la détection, et met à disposition la dernière image
(brute, annotée, masque) pour la GUI et pour le flux web.

Les paramètres et l'algorithme de détection reprennent detection_yeux.py.
"""

import json
import math
import os
import threading
import time

import cv2
import numpy as np

try:
    from picamera2 import Picamera2
    from libcamera import Transform
except ImportError:
    # Permet de lancer l'interface hors Raspberry Pi (tests sur PC).
    Picamera2 = None
    Transform = None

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
# PARAMETRES REGLABLES (sliders web et GUI)
# ============================================================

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
    # Mode couleur : un œil est ce qui s'écarte de la couleur locale du fond,
    # qu'il soit plus clair ou plus sombre (noir, rouge, jaune, or, bleu
    # clair, gris, blanc cerclé de rouge...). Mode sombre : ancien
    # comportement (pixels sombres ou très saturés).
    "color_mode":        {"group": "Segmentation", "label": "Mode couleur (écart au fond, toutes couleurs)",
                          "type": "bool", "default": True},
    "de_auto":           {"group": "Segmentation", "label": "Seuil d'écart automatique (Otsu)",
                          "type": "bool", "default": False},
    "de_threshold":      {"group": "Segmentation", "label": "Écart de couleur au fond (ΔE)",
                          "type": "float", "min": 1.0, "max": 60.0, "step": 0.5, "default": 10.0},
    "bg_window_px":      {"group": "Segmentation", "label": "Fenêtre d'estimation du fond (px)",
                          "type": "int", "min": 61, "max": 801, "step": 4, "default": 245},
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
                          "type": "int", "min": 1, "max": 61, "step": 1, "default": 31},
    "close_kernel_px":   {"group": "Morphologie", "label": "Fermeture pupille/iris (px)",
                          "type": "int", "min": 1, "max": 41, "step": 1, "default": 7},

    # --- Taille des yeux ---
    # px/mm estimé sur une pastille de 2 mm (≈ 108 px de diamètre au centre
    # de l'image) : à recalibrer si la caméra ou la hauteur changent.
    "px_per_mm":         {"group": "Taille des yeux", "label": "Échelle (px par mm)",
                          "type": "float", "min": 5.0, "max": 200.0, "step": 0.5, "default": 54.0},
    "eye_min_mm":        {"group": "Taille des yeux", "label": "Diamètre min d'un œil (mm)",
                          "type": "float", "min": 0.2, "max": 10.0, "step": 0.1, "default": 1.4},
    "eye_max_mm":        {"group": "Taille des yeux", "label": "Diamètre max d'un œil (mm)",
                          "type": "float", "min": 0.3, "max": 10.0, "step": 0.1, "default": 3.0},

    # --- Filtrage des formes ---
    "min_circularity":   {"group": "Filtrage", "label": "Circularité min (1 = cercle parfait)",
                          "type": "float", "min": 0.10, "max": 1.00, "step": 0.01, "default": 0.75},
}


def param_enabled(name, p):
    """Un réglage est grisé quand il n'a pas d'effet dans le mode choisi."""
    color = p["color_mode"]
    if name in ("de_auto", "bg_window_px"):
        return color
    if name == "de_threshold":
        return color and not p["de_auto"]
    if name in ("dark_auto", "sat_threshold"):
        return not color
    if name == "dark_threshold":
        return not color and not p["dark_auto"]
    return True


def enabled_map(p):
    return {name: param_enabled(name, p) for name in PARAM_SPECS}


def eye_radius_px(p):
    """Rayons min/max d'un œil en pixels, depuis les diamètres en mm."""
    scale = p["px_per_mm"] / 2.0
    return p["eye_min_mm"] * scale, p["eye_max_mm"] * scale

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
        v = int(round(v))
        # Respecte le pas (ex. flou : valeurs impaires uniquement).
        step = spec.get("step", 1)
        if step > 1:
            v = spec["min"] + int(round((v - spec["min"]) / step)) * step
        return v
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

        # Même règle pour la taille des yeux : min toujours < max.
        if params["eye_min_mm"] >= params["eye_max_mm"]:
            if "eye_max_mm" in new_values and "eye_min_mm" not in new_values:
                params["eye_min_mm"] = max(
                    PARAM_SPECS["eye_min_mm"]["min"], round(params["eye_max_mm"] - 0.1, 3))
            else:
                params["eye_max_mm"] = min(
                    PARAM_SPECS["eye_max_mm"]["max"], round(params["eye_min_mm"] + 0.1, 3))
        return dict(params)


def reset_params():
    return update_params({name: spec["default"] for name, spec in PARAM_SPECS.items()})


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
# OUTILS
# ============================================================

def ellipse_kernel(size):
    size = max(1, int(size))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


# Au-delà de cette taille, l'ouverture/fermeture par noyau elliptique devient
# très lente sur Raspberry Pi 4 (≈ 700 ms à 40 px sur la zone de recherche).
FAST_MORPH_MIN_KERNEL = 21
# Rayon équivalent du disque : k/2 - 0.25 est le plus proche du noyau
# elliptique OpenCV (mesuré sur 300 images avec les réglages de la machine).
FAST_MORPH_RADIUS_OFFSET = 0.25


def morph_disk(binary, op, size):
    """Ouverture / fermeture d'un masque binaire par un disque de diamètre size.

    Petits noyaux : cv2.morphologyEx (noyau elliptique, inchangé).
    Grands noyaux : transformée de distance, ~13x plus rapide sur la Pi
    (≈ 50 ms au lieu de 700 ms à 40 px), quelle que soit la taille. Le disque
    est euclidien au lieu de l'ellipse pixelisée d'OpenCV : contours identiques
    à moins d'un pixel ; seules les formes pile au seuil de largeur peuvent
    être conservées ou supprimées différemment.
    """
    size = max(1, int(size))
    if size < FAST_MORPH_MIN_KERNEL:
        return cv2.morphologyEx(binary, op, ellipse_kernel(size))

    r = size / 2 - FAST_MORPH_RADIUS_OFFSET

    def erode(b):
        # Un pixel survit si le fond le plus proche est à plus de r.
        d = cv2.distanceTransform(b, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        return np.where(d > r, 255, 0).astype(np.uint8)

    def dilate(b):
        # Un pixel est ajouté si le premier plan le plus proche est à r ou moins.
        d = cv2.distanceTransform(cv2.bitwise_not(b), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        return np.where(d <= r, 255, 0).astype(np.uint8)

    if op == cv2.MORPH_OPEN:
        return dilate(erode(binary))
    return erode(dilate(binary))


BG_SCALE = 8


def estimate_background_lab(frame, window_px):
    """Couleur locale du fond, en Lab : médiane sur une fenêtre bien plus
    grande qu'un œil, qui « efface » donc les yeux et les pistes. Le fond
    variant lentement, il est calculé en 1/8 de résolution puis agrandi
    (≈ 30 ms sur la Pi). Compense aussi l'éclairage inégal."""
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (max(1, w // BG_SCALE), max(1, h // BG_SCALE)),
                       interpolation=cv2.INTER_AREA)
    k = max(3, int(round(window_px / BG_SCALE)) | 1)
    k = min(k, (min(small.shape[:2]) - 1) | 1)
    bg_small = cv2.cvtColor(cv2.medianBlur(small, k), cv2.COLOR_BGR2LAB)
    return cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR)


def draw_detection_zone(img, center, inner_r, outer_r):
    cx, cy = center
    cv2.circle(img, center, outer_r, COLOR_OUTER, 2, cv2.LINE_AA)
    cv2.circle(img, center, inner_r, COLOR_INNER, 2, cv2.LINE_AA)
    arm = 15
    cv2.line(img, (cx - arm, cy), (cx + arm, cy), COLOR_CENTER, 1, cv2.LINE_AA)
    cv2.line(img, (cx, cy - arm), (cx, cy + arm), COLOR_CENTER, 1, cv2.LINE_AA)


# ============================================================
# RAFFINAGE DU CENTRE PAR LES TRAITS NOIRS
# ============================================================
# Barycentre pastille : biaisé par la bavure d'impression, le dégradé d'iris,
# les bords dentelés. L'intersection des deux traits noirs orthogonaux qui
# passent par l'œil est une référence sous-pixel beaucoup plus fiable.

TRAIT_WINDOW_FACTOR = 2.0       # demi-fenêtre ≈ 2× rayon œil (fenêtre = 4r de côté)
TRAIT_PASTILLE_MARGIN = 1.5     # masque pastille pour isoler les traits
TRAIT_MIN_SPAN_FRACTION = 0.5   # pic trait doit couvrir ≥ 50 % de la fenêtre hors pastille
TRAIT_MIN_CONTRAST = 3.0        # pic ≥ 3× le fond (sinon pas de trait net)
TRAIT_MAX_HALF_WIDTH_PX = 20    # extension max du centroïde autour du pic (trait < 15 px)


def _trait_centroid(counts, peak_idx):
    """Centre du trait = centroïde des colonnes/lignes "denses" contiguës autour
    du pic (niveau ≥ 50 % du max). Insensible à l'épaisseur du trait : un trait
    de 1, 3 ou 5 px donne son vrai centre, pas son bord. Argmax + parabole, par
    comparaison, biaise vers le premier pixel du plateau → saute visuellement
    entre bord gauche / milieu / bord droit au gré du bruit."""
    peak = float(counts[peak_idx])
    if peak <= 0:
        return float(peak_idx)
    threshold = peak * 0.5
    # Étend tant que la densité reste ≥ seuil, bornée à MAX_HALF_WIDTH autour
    # du pic : un vrai trait fait < 15 px, au-delà ce sont des artefacts (texte
    # d'annotation, bord de pastille mal masqué, autre œil) à ignorer.
    left_bound = max(0, peak_idx - TRAIT_MAX_HALF_WIDTH_PX)
    right_bound = min(len(counts) - 1, peak_idx + TRAIT_MAX_HALF_WIDTH_PX)
    left = peak_idx
    while left > left_bound and counts[left - 1] >= threshold:
        left -= 1
    right = peak_idx
    while right < right_bound and counts[right + 1] >= threshold:
        right += 1
    indices = np.arange(left, right + 1, dtype=np.float64)
    weights = counts[left:right + 1].astype(np.float64)
    total = weights.sum()
    if total <= 0:
        return float(peak_idx)
    return float((indices * weights).sum() / total)


def refine_center_with_traits(frame_gray, cx_f, cy_f, radius_float):
    """Affine le centre d'un œil en cherchant les deux traits noirs orthogonaux
    de la grille qui passent par lui.

    Retourne (cx, cy, "traits") si l'intersection est bien identifiée,
    (cx_f, cy_f, "pastille") sinon : bord d'image, contraste insuffisant ou
    saut incohérent (> rayon œil)."""
    h, w = frame_gray.shape[:2]
    half = int(round(radius_float * TRAIT_WINDOW_FACTOR))
    if half < 4:
        return cx_f, cy_f, "pastille"
    cx_i, cy_i = int(round(cx_f)), int(round(cy_f))
    x0 = cx_i - half
    y0 = cy_i - half
    x1 = cx_i + half + 1
    y1 = cy_i + half + 1
    if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
        return cx_f, cy_f, "pastille"

    window = frame_gray[y0:y1, x0:x1]

    # Otsu sur la fenêtre : sépare "sombre" (traits + pastille) du fond papier.
    _, dark_bin = cv2.threshold(
        window, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    # Masque pastille : seuls les pixels sombres hors du disque appartiennent aux traits.
    yy, xx = np.ogrid[:window.shape[0], :window.shape[1]]
    pastille_r2 = (radius_float * TRAIT_PASTILLE_MARGIN) ** 2
    pastille_mask = (xx - (cx_f - x0)) ** 2 + (yy - (cy_f - y0)) ** 2 < pastille_r2
    dark_bin[pastille_mask] = 0

    # Projections : argmax des sommes par colonne (trait vertical) et par ligne.
    col_counts = np.count_nonzero(dark_bin, axis=0)
    row_counts = np.count_nonzero(dark_bin, axis=1)

    kx = int(np.argmax(col_counts))
    ky = int(np.argmax(row_counts))

    # Longueur utile d'une colonne ou ligne hors pastille (le trait peut y passer).
    usable_h = max(1, window.shape[0] - 2 * int(radius_float * TRAIT_PASTILLE_MARGIN))
    usable_w = max(1, window.shape[1] - 2 * int(radius_float * TRAIT_PASTILLE_MARGIN))
    baseline_col = float(np.median(col_counts))
    baseline_row = float(np.median(row_counts))

    col_strong = (col_counts[kx] >= TRAIT_MIN_SPAN_FRACTION * usable_h
                  and col_counts[kx] >= TRAIT_MIN_CONTRAST * (baseline_col + 1.0))
    row_strong = (row_counts[ky] >= TRAIT_MIN_SPAN_FRACTION * usable_w
                  and row_counts[ky] >= TRAIT_MIN_CONTRAST * (baseline_row + 1.0))
    if not (col_strong and row_strong):
        return cx_f, cy_f, "pastille"

    sub_kx = _trait_centroid(col_counts, kx)
    sub_ky = _trait_centroid(row_counts, ky)

    new_cx = x0 + sub_kx
    new_cy = y0 + sub_ky

    # Garde-fou : un saut > rayon œil trahit un faux trait (poussière, autre œil).
    if (new_cx - cx_f) ** 2 + (new_cy - cy_f) ** 2 > radius_float ** 2:
        return cx_f, cy_f, "pastille"

    return new_cx, new_cy, "traits"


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
    min_radius, max_radius = eye_radius_px(p)

    # Recherche sur un disque plus large que la zone pour ne pas
    # couper un œil dont le centre est dedans mais le bord dehors.
    r_search = r_out + int(math.ceil(max_radius))

    x0 = max(0, zx - r_search)
    y0 = max(0, zy - r_search)
    x1 = min(w, zx + r_search + 1)
    y1 = min(h, zy + r_search + 1)

    annotated = frame.copy()
    mask_view = np.zeros_like(frame)
    draw_detection_zone(annotated, zone_center, r_in, r_out)

    if x1 <= x0 or y1 <= y0:
        return annotated, [], mask_view

    # Image grise pleine résolution : sert au raffinage du centre par les traits noirs.
    frame_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    roi = frame[y0:y1, x0:x1]
    roi_center = (zx - x0, zy - y0)

    search_mask = np.zeros(roi.shape[:2], dtype=np.uint8)
    cv2.circle(search_mask, roi_center, r_search, 255, -1)

    blur = p["blur_px"] | 1  # taille impaire obligatoire
    blurred = cv2.GaussianBlur(roi, (blur, blur), 0)

    if p["color_mode"]:
        # --- Masque "écart au fond" (toutes couleurs) ---------
        bg_lab = estimate_background_lab(frame, p["bg_window_px"])[y0:y1, x0:x1]
        lab = cv2.cvtColor(blurred, cv2.COLOR_BGR2LAB)
        # ΔE² = somme des carrés des écarts L, a, b (fonctions OpenCV :
        # ~5x plus rapide que numpy sur la Pi). On compare ΔE² au seuil².
        d = cv2.absdiff(lab, bg_lab).astype(np.float32)
        delta_e2 = cv2.transform(cv2.multiply(d, d), np.ones((1, 3), np.float32))

        de_thresh = p["de_threshold"]
        if p["de_auto"]:
            de8 = np.clip(cv2.sqrt(delta_e2) * 4, 0, 255).astype(np.uint8)
            pixels = de8[search_mask == 255].reshape(-1, 1)
            if pixels.size > 0:
                de_thresh = cv2.threshold(
                    pixels, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0] / 4

        binary = cv2.threshold(delta_e2, de_thresh * de_thresh, 255,
                               cv2.THRESH_BINARY)[1].astype(np.uint8)
        mode = "auto" if p["de_auto"] else "manuel"
        seg_text = f"Mode couleur : ecart au fond ({mode}) {de_thresh:.1f}"
    else:
        gray = cv2.cvtColor(blurred, cv2.COLOR_BGR2GRAY)
        sat = cv2.cvtColor(blurred, cv2.COLOR_BGR2HSV)[:, :, 1]

        # --- Masque "sombre" (pupille, bord foncé) -------------
        pixels = gray[search_mask == 255].reshape(-1, 1)
        if p["dark_auto"] and pixels.size > 0:
            dark_thresh, _ = cv2.threshold(
                pixels, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        else:
            dark_thresh = p["dark_threshold"]

        _, dark = cv2.threshold(gray, dark_thresh, 255, cv2.THRESH_BINARY_INV)

        # --- Masque "coloré" (iris) ----------------------------
        _, colored = cv2.threshold(sat, p["sat_threshold"], 255, cv2.THRESH_BINARY)

        binary = cv2.bitwise_or(dark, colored)
        mode = "auto" if p["dark_auto"] else "manuel"
        seg_text = f"Seuil sombre ({mode}) : {dark_thresh:.0f}  Sat : {p['sat_threshold']}"

    binary = cv2.bitwise_and(binary, search_mask)

    # --- Suppression des traits puis soudure ---------------
    binary = morph_disk(binary, cv2.MORPH_OPEN, p["line_kernel_px"])
    binary = morph_disk(binary, cv2.MORPH_CLOSE, p["close_kernel_px"])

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

        # fitEllipse donne un diamètre fidèle même avec des bumps résiduels des
        # traits de grille (minEnclosingCircle surestime en mordant dessus).
        if len(contour) >= 5:
            (_, _), (ax1, ax2), _ = cv2.fitEllipse(contour)
            radius_float = (ax1 + ax2) / 4.0
        else:
            (_, _), radius_float = cv2.minEnclosingCircle(contour)
        radius = int(round(radius_float))
        if not min_radius <= radius_float <= max_radius:
            continue
        diameter_mm = 2 * radius_float / p["px_per_mm"]

        m = cv2.moments(contour)
        if m["m00"] == 0:
            continue

        cx_f = m["m10"] / m["m00"] + x0
        cy_f = m["m01"] / m["m00"] + y0

        # Centre affiné par l'intersection des traits noirs orthogonaux qui
        # passent par l'œil : bien plus précis que le barycentre de la pastille.
        cx_f, cy_f, center_source = refine_center_with_traits(
            frame_gray, cx_f, cy_f, radius_float)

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
            "diameter_mm": diameter_mm,
            "center_source": center_source,
        })

        cv2.drawContours(annotated, [contour + (x0, y0)], -1,
                         color, 2, cv2.LINE_AA)
        # Couleur de la croix centrale = source du centre : cyan traits, magenta pastille.
        cross_color = (255, 255, 0) if center_source == "traits" else (255, 0, 255)
        cv2.drawMarker(annotated, (cx, cy), cross_color,
                       markerType=cv2.MARKER_CROSS,
                       markerSize=16, thickness=2)
        cv2.putText(annotated,
                    f"dx={dx:+.1f} dy={dy:+.1f} d={diameter_mm:.2f}mm c={circularity:.2f} [{center_source[0].upper()}]",
                    (cx + 10, cy - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    COLOR_TEXT, 1, cv2.LINE_AA)
        # Gros indicateur de source lisible en coin haut droit (diagnostic).
        cv2.putText(annotated, center_source[0].upper(),
                    (w - 80, 80), cv2.FONT_HERSHEY_SIMPLEX, 2.2,
                    cross_color, 4, cv2.LINE_AA)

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

    cv2.putText(annotated, seg_text,
                (20, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                (0, 0, 0), 2, cv2.LINE_AA)

    # --- Vue masque ----------------------------------------
    mask_view[y0:y1, x0:x1] = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
    draw_detection_zone(mask_view, zone_center, r_in, r_out)

    return annotated, eyes, mask_view


def eyes_summary(eyes):
    """Résumé JSON-compatible pour l'API web et l'affichage GUI."""
    if not eyes:
        return {"count": 0, "best": None}
    best = eyes[0]
    dx, dy = best["offset"]
    return {
        "count": len(eyes),
        "best": {
            "dx": round(dx, 1), "dy": round(dy, 1),
            "radius": best["radius"], "centered": best["centered"],
            "diameter_mm": round(best["diameter_mm"], 2),
        },
    }


# ============================================================
# ACQUISITION + DETECTION EN TACHE DE FOND
# ============================================================

class CameraWorker:
    """Capture continue dans un thread. La GUI et le serveur web lisent
    la dernière image sans jamais bloquer sur la caméra."""

    def __init__(self, width=IMAGE_WIDTH, height=IMAGE_HEIGHT, frame_rate=FRAME_RATE):
        self.size = (width, height)
        self.frame_rate = frame_rate
        self.detection_enabled = True
        # La capture ne tourne que si quelqu'un regarde (GUI ou client web).
        self.gui_active = True
        self.error = None
        self.fps = 0.0

        self._cam = None
        self._thread = None
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._web_clients = 0
        self._frame_id = 0
        self._raw = None
        self._annotated = None
        self._mask = None
        self._eyes = []

    # --- cycle de vie -----------------------------------
    def _open(self):
        if Picamera2 is None:
            self.error = "module picamera2 absent"
            return False
        cam = None
        try:
            cam = Picamera2()
            # Rotation 180 : camera montee tete-en-bas sur la machine.
            cam.configure(cam.create_video_configuration(
                main={"size": self.size, "format": "RGB888"},
                buffer_count=4,
                controls={"FrameRate": self.frame_rate},
                transform=Transform(hflip=1, vflip=1),
            ))
            cam.start()
            self._cam = cam
            self.error = None
            return True
        except Exception as exc:
            self.error = str(exc)
            print(f"Erreur initialisation caméra : {exc}")
            if cam is not None:
                try:
                    cam.close()
                except Exception:
                    pass
            return False

    def start(self):
        """Ouvre la caméra si besoin et lance le thread. True si opérationnel."""
        if self._cam is None and not self._open():
            return False
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="camera", daemon=True)
            self._thread.start()
        return True

    @property
    def running(self):
        return self._cam is not None and self._thread is not None and self._thread.is_alive()

    def stop(self):
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=2)
        if self._cam is not None:
            try:
                self._cam.stop()
            except Exception as exc:
                print(f"Arrêt caméra : {exc}")
            try:
                self._cam.close()
            except Exception as exc:
                print(f"Fermeture caméra : {exc}")
            self._cam = None

    # --- clients web --------------------------------------
    def add_web_client(self):
        with self._cond:
            self._web_clients += 1

    def remove_web_client(self):
        with self._cond:
            self._web_clients = max(0, self._web_clients - 1)

    # --- boucle -------------------------------------------
    def _loop(self):
        last_t = time.monotonic()
        while not self._stop.is_set():
            if not (self.gui_active or self._web_clients > 0):
                time.sleep(0.1)
                continue

            try:
                # "RGB888" Picamera2 = pixels rangés [B, G, R] : déjà au format OpenCV.
                frame = self._cam.capture_array("main")
                if frame.ndim == 3 and frame.shape[2] == 4:
                    frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
            except Exception as exc:
                if self.error is None:
                    print(f"Erreur lecture caméra : {exc}")
                self.error = f"lecture caméra : {exc}"
                time.sleep(0.5)
                continue

            annotated, eyes, mask = frame, [], None
            if self.detection_enabled:
                try:
                    annotated, eyes, mask = detect_eyes(frame)
                except Exception as exc:
                    self.error = f"détection : {exc}"

            now = time.monotonic()
            dt = now - last_t
            last_t = now
            if dt > 0:
                self.fps = 0.8 * self.fps + 0.2 * (1.0 / dt)

            with self._cond:
                self._raw = frame
                self._annotated = annotated
                self._mask = mask
                self._eyes = eyes
                self._frame_id += 1
                if self.error and self.error.startswith("lecture"):
                    self.error = None
                self._cond.notify_all()

    # --- lecture ------------------------------------------
    def _snapshot_locked(self):
        return {
            "id": self._frame_id,
            "raw": self._raw,
            "annotated": self._annotated,
            "mask": self._mask,
            "eyes": self._eyes,
        }

    def snapshot(self):
        with self._cond:
            return self._snapshot_locked()

    def wait_frame(self, last_id, timeout=1.0):
        """Attend une image plus récente que last_id (flux web)."""
        with self._cond:
            self._cond.wait_for(
                lambda: self._frame_id != last_id or self._stop.is_set(),
                timeout=timeout)
            return self._snapshot_locked()

    @property
    def stopped(self):
        return self._stop.is_set()
