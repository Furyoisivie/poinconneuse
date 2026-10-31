#!/usr/bin/env python3
"""
web_app.py
Interface web de détection des yeux, servie par la GUI (gui_cnc.py).

Même page et mêmes réglages que detection_yeux.py, mais la caméra et la
détection sont fournies par le CameraWorker de la GUI : la page web et
l'écran tactile affichent le même flux et partagent les mêmes paramètres.
Aucune commande machine (jog, home, stop) n'est exposée ici.
"""

import threading

import cv2
from flask import Flask, Response, jsonify, request
from werkzeug.serving import make_server

import vision

WEB_PORT = 8000

INDEX_HTML = r"""
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Détection des yeux</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; padding: 16px; background: #0B0D10; color: #E8EAED;
         font-family: Arial, sans-serif; }
  h1 { font-size: 20px; margin: 0 0 12px; }
  .layout { display: grid; grid-template-columns: 1fr 360px; gap: 16px; }
  @media (max-width: 1000px) { .layout { grid-template-columns: 1fr; } }
  .view img { width: 100%; height: auto; border: 1px solid #252B35;
              border-radius: 8px; display: block; background: #000; }
  .tabs { display: flex; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
  button { background: #1C222B; color: #E8EAED; border: 1px solid #252B35;
           border-radius: 8px; padding: 8px 14px; cursor: pointer; font-size: 14px; }
  button:hover { background: #273040; }
  button.active { background: #2D7FF9; border-color: #2D7FF9; }
  .panel { background: #151920; border: 1px solid #252B35; border-radius: 12px;
           padding: 12px; max-height: calc(100vh - 80px); overflow-y: auto; }
  @media (max-width: 1000px) { .panel { max-height: none; } }
  .group { margin-bottom: 14px; }
  .group h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .05em;
              color: #2D7FF9; margin: 0 0 8px; }
  .row { margin-bottom: 10px; }
  .row label { display: flex; justify-content: space-between; font-size: 13px;
               margin-bottom: 3px; }
  .row .val { font-family: monospace; color: #F1C40F; }
  .row input[type=range] { width: 100%; }
  .row.check label { justify-content: flex-start; gap: 8px; cursor: pointer; }
  .row.disabled { opacity: .4; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
  #status { font-size: 12px; color: #8A93A0; margin-top: 8px; min-height: 16px; }
  #eyes { font-size: 14px; margin: 8px 0; font-weight: bold; min-height: 18px; }
  .ok { color: #2ECC71; } .off { color: #E74C3C; } .muted { color: #8A93A0; }
  .legend { font-size: 12px; color: #8A93A0; margin-top: 8px; }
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
    <div id="eyes" class="muted"></div>
    <div id="link" class="muted"></div>
    <div class="legend">
      Vert : cercle extérieur (zone de recherche) | Orange : cercle intérieur (zone centrée) | Blanc : centre<br>
      Contour vert : œil centré | Contour rouge : œil à ajuster
    </div>
  </div>
  <div class="panel">
    <div class="group">
      <h2>Détection</h2>
      <div class="row check"><label><input type="checkbox" id="det-enabled"
        onchange="setDetection(this.checked)">Détection des yeux active</label></div>
    </div>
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
let dragging = false;

function setStatus(msg) {
  document.getElementById('status').textContent = msg;
}

function setView(view) {
  document.getElementById('feed').src = (view === 'mask' ? '/mask_feed' : '/video_feed') + '?t=' + Date.now();
  document.getElementById('tab-annot').classList.toggle('active', view !== 'mask');
  document.getElementById('tab-mask').classList.toggle('active', view === 'mask');
}

function setDetection(enabled) {
  fetch('/api/detection', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled })
  }).catch(() => setStatus('Erreur de communication'));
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
      .then(d => applyValues(d.values, d.enabled))
      .catch(() => setStatus('Erreur de communication'));
  }, 80);
}

// Réglages sans effet dans le mode choisi (couleur / sombre) : grisés.
// Les règles viennent du serveur (vision.param_enabled), comme sur l'écran.
let enabledMap = {};
function updateDependencies(enabled) {
  if (enabled) enabledMap = enabled;
  for (const [name, ctl] of Object.entries(inputs)) {
    const on = enabledMap[name] !== false;
    ctl.row.classList.toggle('disabled', !on);
    ctl.el.disabled = !on;
  }
}

function applyValues(values, enabled) {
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
  updateDependencies(enabled);
}

function buildControls(specs, values, enabled) {
  enabledMap = enabled || {};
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
      cb.addEventListener('change', () => sendParam(name, cb.checked));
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
      range.addEventListener('pointerdown', () => { dragging = true; });
      range.addEventListener('pointerup', () => { dragging = false; });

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
    .then(d => { applyValues(d.values, d.enabled); setStatus('Valeurs par défaut (non enregistrées)'); });
}

// Synchronisation avec l'écran tactile : état de la détection, yeux
// trouvés, et réglages modifiés depuis la machine.
function poll() {
  fetch('/api/status').then(r => r.json()).then(d => {
    document.getElementById('det-enabled').checked = d.detection;
    const ln = document.getElementById('link');
    if (!d.link) {
      ln.className = 'muted'; ln.textContent = 'Liaison machine : non disponible';
    } else if (d.link.online) {
      const L = d.link;
      const bad = L.compatible === false || L.state === 'FAULT';
      ln.className = bad ? 'off' : 'ok';
      let t = 'Liaison machine : OK · ' + (L.state || '?');
      if (L.compatible === false) t += ' · firmware incompatible';
      if (L.fault) t += ' (' + L.fault + ')';
      if (L.homed === false) t += ' · sans origine';
      else if (L.x_mm !== null) t += ' · X ' + L.x_mm.toFixed(3) + ' Y ' + L.y_mm.toFixed(3) + ' mm';
      if (L.rtt_ms !== null) t += ' · ' + L.rtt_ms + ' ms';
      ln.textContent = t;
    } else {
      ln.className = 'off'; ln.textContent = 'Liaison machine : perdue';
    }
    const el = document.getElementById('eyes');
    if (!d.detection) {
      el.className = 'muted'; el.textContent = 'Détection désactivée';
    } else if (!d.eyes.count) {
      el.className = 'muted'; el.textContent = 'Aucun œil dans la zone';
    } else {
      const b = d.eyes.best;
      el.className = b.centered ? 'ok' : 'off';
      el.textContent = d.eyes.count + ' œil/yeux — plus proche : dx=' + b.dx + ' px, dy=' + b.dy +
                       ' px, Ø ' + b.diameter_mm + ' mm — ' + (b.centered ? 'CENTRÉ' : 'À AJUSTER');
    }
    if (!dragging && Object.keys(pending).length === 0) applyValues(d.values, d.enabled);
  }).catch(() => {});
}

fetch('/api/params')
  .then(r => r.json())
  .then(d => { buildControls(d.specs, d.values, d.enabled); setInterval(poll, 700); poll(); })
  .catch(() => setStatus('Impossible de charger les réglages'));
</script>
</body>
</html>
"""


def create_app(worker, link=None):
    app = Flask(__name__)

    @app.route("/")
    def index():
        return INDEX_HTML

    @app.route("/api/params", methods=["GET"])
    def api_get_params():
        values = vision.get_params()
        return jsonify({"specs": vision.PARAM_SPECS, "values": values,
                        "enabled": vision.enabled_map(values)})

    @app.route("/api/params", methods=["POST"])
    def api_set_params():
        data = request.get_json(silent=True) or {}
        values = vision.update_params(data)
        return jsonify({"values": values, "enabled": vision.enabled_map(values)})

    @app.route("/api/params/save", methods=["POST"])
    def api_save_params():
        try:
            vision.save_params()
            return jsonify({"ok": True, "file": vision.PARAMS_FILE})
        except OSError as e:
            return jsonify({"ok": False, "error": str(e)}), 500

    @app.route("/api/params/reset", methods=["POST"])
    def api_reset_params():
        values = vision.reset_params()
        return jsonify({"values": values, "enabled": vision.enabled_map(values)})

    @app.route("/api/detection", methods=["GET", "POST"])
    def api_detection():
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            worker.detection_enabled = bool(data.get("enabled", True))
        return jsonify({"enabled": worker.detection_enabled})

    @app.route("/api/status")
    def api_status():
        snap = worker.snapshot()
        values = vision.get_params()
        return jsonify({
            "detection": worker.detection_enabled,
            "eyes": vision.eyes_summary(snap["eyes"]),
            "values": values,
            "enabled": vision.enabled_map(values),
            "fps": round(worker.fps, 1),
            "error": worker.error,
            # État de la liaison avec le microcontrôleur (None si absente).
            "link": link.summary() if link is not None else None,
        })

    def generate_frames(view):
        worker.add_web_client()
        try:
            last_id = -1
            while not worker.stopped:
                snap = worker.wait_frame(last_id, timeout=1.0)
                if snap["id"] == last_id:
                    continue
                last_id = snap["id"]

                if view == "mask" and snap["mask"] is not None:
                    output = snap["mask"]
                else:
                    output = snap["annotated"]
                if output is None:
                    continue

                success, encoded = cv2.imencode(
                    ".jpg", output, [cv2.IMWRITE_JPEG_QUALITY, vision.JPEG_QUALITY])
                if not success:
                    continue

                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Cache-Control: no-cache\r\n\r\n"
                    + encoded.tobytes()
                    + b"\r\n"
                )
        finally:
            # Appelé aussi quand le navigateur se déconnecte.
            worker.remove_web_client()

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

    return app


class WebServer:
    """Serveur Flask dans un thread, arrêtable proprement depuis la GUI."""

    def __init__(self, worker, link=None, host="0.0.0.0", port=WEB_PORT):
        self.port = port
        self.error = None
        self._server = None
        try:
            self._server = make_server(host, port, create_app(worker, link), threaded=True)
            self._server.daemon_threads = True
        except OSError as exc:
            # Typiquement : port déjà utilisé (detection_yeux.py lancé à côté).
            self.error = str(exc)
            return
        threading.Thread(target=self._server.serve_forever, name="web", daemon=True).start()
        print(f"Interface web : http://0.0.0.0:{port}/")

    @property
    def running(self):
        return self._server is not None

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server = None
