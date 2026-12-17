#!/usr/bin/env python3
"""
web_app.py
Interface web complete servie par la GUI (gui_cnc.py).

Reprend le meme look que l'ecran tactile (fond sombre, memes couleurs,
pave directionnel, modes jog/pas/decalage oeil, HOME/STOP) et partage le
flux camera + les reglages de detection. Deux clients (ecran tactile et
page web) peuvent etre actifs en meme temps : le slave sert les commandes
dans l'ordre d'arrivee, et un STOP venant de l'un ou l'autre arrete tout.
"""

import threading
import time

import cv2
from flask import Flask, Response, jsonify, request
from werkzeug.serving import make_server

import calibration
import grille
import slave_link
import vision

WEB_PORT = 8000
DIRECTIONS = slave_link.DIRECTIONS  # ("X+", "X-", "Y+", "Y-")
STEPS_UM = {"10 µm": 10, "100 µm": 100, "10 mm": 10000}

INDEX_HTML = r"""
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Titine control</title>
<style>
  * { box-sizing: border-box; }
  :root {
    --bg: #0B0D10;      --card: #151920;      --card-border: #252B35;
    --field: #1C222B;   --field-hover: #273040;  --track: #0F1318;
    --text: #E8EAED;    --muted: #8A93A0;
    --accent: #2D7FF9;  --accent-hover: #1F6BDC;
    --orange: #F39C12;  --orange-hover: #D98411;
    --danger: #E74C3C;  --danger-hover: #C0392B;
    --ok: #2ECC71;      --warn: #F1C40F;
  }
  html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text);
               font-family: "DejaVu Sans", Arial, sans-serif; height: 100%; }
  body { padding: 10px; min-height: 100vh; display: flex; flex-direction: column; gap: 10px; }

  /* Barre du haut */
  .topbar { display: flex; align-items: center; gap: 12px; background: var(--card);
            border: 1px solid var(--card-border); border-radius: 12px; padding: 10px 14px; }
  .topbar .title { font-size: 20px; font-weight: bold; }
  .topbar .link-badge { display: flex; align-items: center; gap: 6px; font-size: 13px;
                        font-weight: bold; margin-left: 8px; }
  .topbar .link-badge .dot { width: 10px; height: 10px; border-radius: 50%;
                             background: var(--danger); }
  .topbar .link-badge.ok .dot { background: var(--ok); }
  .topbar .spacer { flex: 1; }
  .topbar button { background: var(--field); color: var(--text);
                   border: 1px solid var(--card-border); border-radius: 8px;
                   padding: 8px 14px; font-weight: bold; font-size: 13px; cursor: pointer; }
  .topbar button:hover { background: var(--field-hover); }
  .topbar button.icon { width: 42px; padding: 8px 0; }

  /* Layout 2 colonnes */
  .layout { display: grid; grid-template-columns: minmax(320px, 420px) 1fr;
            gap: 10px; flex: 1; min-height: 0; }
  @media (max-width: 900px) { .layout { grid-template-columns: 1fr; } }
  .card { background: var(--card); border: 1px solid var(--card-border);
          border-radius: 12px; padding: 12px; display: flex; flex-direction: column; }

  /* Onglets mode */
  .mode-tabs { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 4px;
               background: var(--track); border-radius: 10px; padding: 4px; }
  .mode-tabs button { background: transparent; color: var(--text); border: none;
                      padding: 10px 6px; border-radius: 8px; font-weight: bold;
                      font-size: 13px; cursor: pointer; }
  .mode-tabs button.active { background: var(--accent); color: #fff; }
  .mode-hint { color: var(--muted); font-size: 12px; text-align: center; margin: 8px 0 4px; }

  /* Pave directionnel */
  .dpad { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px;
          margin: 10px auto; max-width: 420px; }
  .dpad .pad-cell { aspect-ratio: 1; }
  .dpad button { width: 100%; height: 100%; background: var(--field);
                 border: 1px solid var(--card-border); border-radius: 18px;
                 color: var(--text); font-size: 28px; font-weight: bold;
                 cursor: pointer; touch-action: manipulation;
                 user-select: none; -webkit-user-select: none; }
  .dpad button:active, .dpad button.pressed { background: var(--accent); color: #fff; }
  .dpad .center { display: flex; align-items: center; justify-content: center;
                  color: var(--accent); font-weight: bold; font-size: 15px; }

  /* Ligne du mode "Décalage œil" */
  .eye-row { display: flex; flex-direction: column; gap: 8px; margin: 10px 0; }
  .punch-tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 3px;
                background: var(--track); border-radius: 10px; padding: 3px; }
  .punch-tabs button { background: transparent; border: none; color: var(--text);
                       padding: 10px; border-radius: 8px; font-weight: bold;
                       font-size: 13px; cursor: pointer; }
  .punch-tabs button.active { background: var(--accent); color: #fff; }
  .calib-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
  .center-btn { background: #1F7A5C; color: #fff; border: none;
                padding: 12px; border-radius: 10px; font-size: 14px;
                font-weight: bold; cursor: pointer; }
  .center-btn:hover { background: #176148; }
  .center-btn:disabled { background: var(--field); color: var(--muted); cursor: default; }
  .calib-btn { background: var(--orange); color: #fff; border: none;
               padding: 12px; border-radius: 10px; font-size: 14px;
               font-weight: bold; cursor: pointer; }
  .calib-btn:hover { background: var(--orange-hover); }
  .calib-btn:disabled { background: var(--field); color: var(--muted); cursor: default; }

  /* Selecteur avance */
  .step-row { display: flex; align-items: center; gap: 8px; margin: 10px 0; }
  .step-row .lbl { color: var(--muted); font-weight: bold; font-size: 13px; }
  .step-track { flex: 1; display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 3px;
                background: var(--track); border-radius: 10px; padding: 3px; }
  .step-track button { background: transparent; border: none; color: var(--text);
                       padding: 8px; border-radius: 8px; font-weight: bold;
                       font-size: 13px; cursor: pointer; }
  .step-track button.active { background: var(--accent); color: #fff; }
  .step-row.disabled { opacity: .4; pointer-events: none; }

  /* HOME / STOP */
  .actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 8px; }
  .actions button { padding: 14px; border-radius: 12px; font-size: 15px;
                    font-weight: bold; color: #fff; border: none; cursor: pointer; }
  .actions .home { background: var(--orange); }
  .actions .home:hover { background: var(--orange-hover); }
  .actions .stop { background: var(--danger); }
  .actions .stop:hover { background: var(--danger-hover); }

  /* Colonne droite : camera */
  .camera { flex: 1; min-height: 0; }
  .camera-head { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
  .camera-head .cam-title { font-weight: bold; font-size: 14px; }
  .camera-head .spacer { flex: 1; }
  .camera-head label { display: flex; align-items: center; gap: 6px; cursor: pointer;
                       font-size: 13px; font-weight: bold; }
  .tabs { display: flex; gap: 6px; margin-bottom: 8px; }
  .tabs button { background: var(--field); color: var(--text); border: 1px solid var(--card-border);
                 border-radius: 8px; padding: 6px 12px; font-size: 12px; cursor: pointer; }
  .tabs button.active { background: var(--accent); border-color: var(--accent); color: #fff; }
  .video-box { flex: 1; min-height: 240px; background: #000; border: 1px solid var(--card-border);
               border-radius: 10px; display: flex; align-items: center; justify-content: center;
               overflow: hidden; }
  .video-box img { width: 100%; height: 100%; object-fit: contain; display: block; }
  .video-box.empty { color: var(--danger); font-size: 14px; }

  /* Status machine */
  .machine-status { font-size: 12px; color: var(--muted); margin-top: 6px; line-height: 1.4; }
  .machine-status .pos { font-family: monospace; color: var(--warn); }
  .machine-status.fault { color: var(--danger); font-weight: bold; }
  .eyes-info { font-size: 13px; margin-top: 6px; min-height: 18px; font-weight: bold; }
  .eyes-info.ok { color: var(--ok); } .eyes-info.off { color: var(--danger); }
  .eyes-info.muted { color: var(--muted); }

  /* Reglages popup */
  .modal-bg { position: fixed; inset: 0; background: rgba(0, 0, 0, .7);
              display: none; align-items: center; justify-content: center;
              z-index: 50; padding: 20px; }
  .modal-bg.open { display: flex; }
  .modal { background: var(--card); border: 1px solid var(--card-border);
           border-radius: 14px; padding: 20px; max-width: 700px; width: 100%;
           max-height: 90vh; overflow-y: auto; }
  .modal h2 { margin: 0 0 14px; font-size: 18px; }
  .modal h3 { font-size: 13px; color: var(--accent); margin: 14px 0 8px;
              text-transform: uppercase; letter-spacing: .05em; }
  .row { margin-bottom: 10px; }
  .row label { display: flex; justify-content: space-between; font-size: 13px;
               margin-bottom: 3px; }
  .row .val { font-family: monospace; color: var(--warn); }
  .row input[type=range] { width: 100%; }
  .row.check label { justify-content: flex-start; gap: 8px; cursor: pointer; }
  .row.disabled { opacity: .4; }
  .modal .foot { display: flex; gap: 8px; justify-content: flex-end; margin-top: 14px; }
  .modal .foot button { background: var(--field); color: var(--text);
                        border: 1px solid var(--card-border); border-radius: 8px;
                        padding: 8px 16px; cursor: pointer; font-size: 13px; }
  .modal .foot button:hover { background: var(--field-hover); }
  .modal #save-status { font-size: 12px; color: var(--muted); align-self: center;
                        margin-right: auto; }

  /* Modal grille : canvas qui occupe la place dispo */
  .modal.grid-modal { max-width: 95vw; width: 95vw; max-height: 95vh;
                      display: flex; flex-direction: column; }
  .grid-canvas-wrap { flex: 1; min-height: 0; display: flex; align-items: center;
                      justify-content: center; background: var(--track);
                      border-radius: 10px; margin-top: 10px; overflow: hidden; }
  .grid-canvas-wrap canvas { max-width: 100%; max-height: 100%; cursor: pointer;
                             touch-action: manipulation; }
  .grid-head { display: flex; align-items: center; gap: 10px; }
  .grid-head .queue-info { font-size: 13px; color: var(--muted); }

  /* Modal options : grille de champs offsets */
  .punch-grid { display: grid; grid-template-columns: auto 1fr 1fr; gap: 8px 12px;
                align-items: center; margin: 10px 0; }
  .punch-grid label { font-size: 13px; font-weight: bold; }
  .punch-grid input { background: var(--track); border: 1px solid var(--card-border);
                      color: var(--text); border-radius: 6px; padding: 8px 10px;
                      font-family: monospace; font-size: 14px; width: 100%; }
  .punch-grid input:focus { outline: 2px solid var(--accent); border-color: var(--accent); }
  .punch-grid .unit { color: var(--muted); font-size: 12px; text-align: center;
                      font-weight: bold; }

  /* Modal calibration */
  .calib-status { font-size: 14px; font-weight: bold; margin: 6px 0 10px; }
  .calib-status.running { color: var(--warn); }
  .calib-status.ok { color: var(--ok); }
  .calib-status.fail { color: var(--danger); }
  .calib-meta { font-size: 12px; color: var(--muted); margin-bottom: 8px; }
  .calib-log { background: var(--track); border: 1px solid var(--card-border);
               border-radius: 8px; padding: 10px; max-height: 300px; overflow-y: auto;
               font-family: monospace; font-size: 12px; line-height: 1.5; }
  .calib-log div { padding: 2px 0; }
  .calib-log .empty { color: var(--muted); font-style: italic; }
</style>
</head>
<body>

<!-- Barre du haut -->
<div class="topbar">
  <div class="title">Titine control</div>
  <div id="link-badge" class="link-badge"><span class="dot"></span><span id="link-text">UART : init…</span></div>
  <div class="spacer"></div>
  <button onclick="openGridModal()" title="Grille des yeux">Grille</button>
  <button onclick="openOptionsModal()" title="Options et offsets">Options</button>
  <button class="icon" onclick="openVisionModal()" title="Réglages détection">⚙</button>
</div>

<div class="layout">
  <!-- Colonne gauche : commandes -->
  <div class="card controls">
    <div class="mode-tabs">
      <button id="mode-jog" class="active" onclick="setMode('jog')">Jog continu</button>
      <button id="mode-pas" onclick="setMode('pas')">Pas à pas</button>
      <button id="mode-oeil" onclick="setMode('oeil')">Décalage œil</button>
    </div>
    <div id="mode-hint" class="mode-hint">Maintenir une flèche pour déplacer en continu</div>

    <!-- Ligne spécifique au mode œil : poinçon + centrage caméra + Calibration Auto -->
    <div id="eye-row" class="eye-row" style="display:none">
      <div class="punch-tabs">
        <button data-punch="2.5" class="active" onclick="setPunch('2.5')">Poinçon 2,5 mm</button>
        <button data-punch="2.0" onclick="setPunch('2.0')">Poinçon 2 mm</button>
      </div>
      <div class="calib-actions">
        <button class="center-btn" onclick="openCalibrationModal(true)">Centrer caméra</button>
        <button class="calib-btn" onclick="openCalibrationModal(false)">Calibration Auto</button>
      </div>
    </div>

    <div class="dpad">
      <div></div>
      <div class="pad-cell"><button data-dir="Y+">Y+</button></div>
      <div></div>
      <div class="pad-cell"><button data-dir="X-">X-</button></div>
      <div class="pad-cell center">X / Y</div>
      <div class="pad-cell"><button data-dir="X+">X+</button></div>
      <div></div>
      <div class="pad-cell"><button data-dir="Y-">Y-</button></div>
      <div></div>
    </div>

    <div id="step-row" class="step-row disabled">
      <div class="lbl">Avance</div>
      <div class="step-track">
        <button data-step="10 µm" onclick="setStep('10 µm')">10 µm</button>
        <button data-step="100 µm" class="active" onclick="setStep('100 µm')">100 µm</button>
        <button data-step="10 mm" onclick="setStep('10 mm')">10 mm</button>
      </div>
    </div>

    <div class="actions">
      <button class="home" onclick="doHome()">HOME</button>
      <button class="stop" onclick="doStop()">STOP</button>
    </div>

    <div id="machine-status" class="machine-status">État : …</div>
  </div>

  <!-- Colonne droite : camera -->
  <div class="card camera">
    <div class="camera-head">
      <div class="cam-title">📷 Caméra</div>
      <div class="spacer"></div>
      <label><input type="checkbox" id="det-enabled" onchange="setDetection(this.checked)"> Yeux</label>
    </div>
    <div class="tabs">
      <button id="tab-annot" class="active" onclick="setView('annotated')">Flux annoté</button>
      <button id="tab-mask" onclick="setView('mask')">Masque binaire</button>
    </div>
    <div class="video-box"><img id="feed" src="/video_feed" alt="Flux caméra"></div>
    <div id="eyes" class="eyes-info muted"></div>
  </div>
</div>

<!-- Popup reglages detection -->
<div id="vision-modal" class="modal-bg" onclick="if(event.target===this)closeVisionModal()">
  <div class="modal">
    <h2>Réglages de détection</h2>
    <div class="row check"><label><input type="checkbox" id="det-enabled-modal"
      onchange="setDetection(this.checked)">Détection des yeux active</label></div>
    <div id="controls"></div>
    <div class="foot">
      <div id="save-status"></div>
      <button onclick="resetParams()">Valeurs par défaut</button>
      <button onclick="saveParams()">Enregistrer</button>
      <button onclick="closeVisionModal()">Fermer</button>
    </div>
  </div>
</div>

<!-- Popup grille des yeux -->
<div id="grid-modal" class="modal-bg" onclick="if(event.target===this)closeGridModal()">
  <div class="modal grid-modal">
    <div class="grid-head">
      <h2 style="margin:0">Grille des yeux</h2>
      <div class="queue-info" id="grid-queue">Appuie sur un œil pour y aller</div>
      <div style="flex:1"></div>
      <button onclick="doStop(); cancelGridQueue();" style="background:var(--danger); color:#fff; padding:8px 18px; border:none; border-radius:8px; font-weight:bold; cursor:pointer;">STOP</button>
      <button onclick="closeGridModal()">Fermer</button>
    </div>
    <div class="grid-canvas-wrap"><canvas id="grid-canvas"></canvas></div>
  </div>
</div>

<!-- Popup options -->
<div id="options-modal" class="modal-bg" onclick="if(event.target===this)closeOptionsModal()">
  <div class="modal">
    <h2>Options</h2>
    <h3>Offsets caméra → poinçons (mm)</h3>
    <div class="punch-grid" id="punch-grid">
      <div></div><div class="unit">X</div><div class="unit">Y</div>
    </div>
    <div class="foot">
      <div id="options-status"></div>
      <button onclick="saveOptions()">Enregistrer</button>
      <button onclick="closeOptionsModal()">Fermer</button>
    </div>
  </div>
</div>

<!-- Popup calibration -->
<div id="calib-modal" class="modal-bg">
  <div class="modal">
    <h2 id="calib-title">Calibration automatique</h2>
    <div id="calib-status" class="calib-status">prêt</div>
    <div id="calib-meta" class="calib-meta">—</div>
    <div id="calib-log" class="calib-log"><div class="empty">Appuie sur Démarrer pour lancer la calibration.</div></div>
    <div class="foot">
      <button onclick="closeCalibrationModal()">Fermer</button>
      <button id="calib-stop" onclick="stopCalibration()" style="background:var(--danger); color:#fff;">STOP</button>
      <button id="calib-go" onclick="startCalibration()" style="background:var(--orange); color:#fff;">Démarrer</button>
    </div>
  </div>
</div>

<script>
const inputs = {};
let pending = {};
let timer = null;
let dragging = false;

// --- Mode et pave directionnel ---
let currentMode = 'jog';        // 'jog' | 'pas' | 'oeil'
let currentStep = '100 µm';
let activeJog = null;           // direction courante du jog continu
let jogStopTimer = null;        // defere le jog_stop (comme gui_cnc, cf. direction_release)

function setSaveStatus(msg) {
  const el = document.getElementById('save-status');
  if (el) el.textContent = msg || '';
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
  }).catch(() => setSaveStatus('Erreur de communication'));
}

function setMode(mode) {
  if (activeJog) stopJog();  // changement de mode : stoppe un jog en cours
  currentMode = mode;
  for (const m of ['jog', 'pas', 'oeil']) {
    document.getElementById('mode-' + m).classList.toggle('active', m === mode);
  }
  const hint = document.getElementById('mode-hint');
  if (mode === 'jog')  hint.textContent = 'Maintenir une flèche pour déplacer en continu';
  if (mode === 'pas')  hint.textContent = "Chaque appui déplace de l'avance choisie";
  if (mode === 'oeil') hint.textContent = "Chaque appui passe à l'œil voisin";
  document.getElementById('step-row').style.display = (mode === 'pas') ? '' : 'none';
  document.getElementById('eye-row').style.display  = (mode === 'oeil') ? '' : 'none';
}

let currentPunch = '2.5';
function setPunch(punch) {
  currentPunch = punch;
  document.querySelectorAll('.punch-tabs button').forEach(b => {
    b.classList.toggle('active', b.dataset.punch === punch);
  });
}

function setStep(step) {
  currentStep = step;
  document.querySelectorAll('.step-track button').forEach(b => {
    b.classList.toggle('active', b.dataset.step === step);
  });
}

// --- Pave directionnel : jog continu (press/release) ou MOVE (clic en mode pas) ---
function startJog(direction) {
  if (currentMode !== 'jog') return;
  if (activeJog === direction) {
    // Press parasite apres release parasite (doigt qui traverse les sous-elts)
    if (jogStopTimer) { clearTimeout(jogStopTimer); jogStopTimer = null; }
    return;
  }
  activeJog = direction;
  fetch('/api/machine/jog', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ direction })
  });
}

function stopJog() {
  if (activeJog === null) return;
  activeJog = null;
  fetch('/api/machine/jogstop', { method: 'POST' }).catch(() => {});
}

function scheduleStopJog() {
  // Deferre comme la GUI tactile : si un press revient dans 50 ms, on annule.
  if (activeJog === null) return;
  if (jogStopTimer) clearTimeout(jogStopTimer);
  jogStopTimer = setTimeout(() => { jogStopTimer = null; stopJog(); }, 50);
}

function doMove(direction) {
  if (currentMode !== 'pas') return;
  const um = { '10 µm': 10, '100 µm': 100, '10 mm': 10000 }[currentStep];
  fetch('/api/machine/move', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ direction, micrometers: um })
  });
}

function doHome() { fetch('/api/machine/home', { method: 'POST' }); }
function doStop() {
  activeJog = null;
  if (jogStopTimer) { clearTimeout(jogStopTimer); jogStopTimer = null; }
  fetch('/api/machine/stop', { method: 'POST' });
}

document.querySelectorAll('.dpad button').forEach(btn => {
  const dir = btn.dataset.dir;
  // Jog continu : pointerdown -> start, pointerup/leave/cancel -> stop
  btn.addEventListener('pointerdown', e => {
    e.preventDefault();
    btn.classList.add('pressed');
    if (currentMode === 'jog') startJog(dir);
    else if (currentMode === 'pas') doMove(dir);
    else if (currentMode === 'oeil') doEyeStep(dir);
  });
  const release = () => { btn.classList.remove('pressed'); scheduleStopJog(); };
  btn.addEventListener('pointerup', release);
  btn.addEventListener('pointerleave', release);
  btn.addEventListener('pointercancel', release);
  btn.addEventListener('contextmenu', e => e.preventDefault());
});

// --- Mode œil : eye_step (réutilise la file grille pour enchaîner X puis Y) ---
async function doEyeStep(direction) {
  try {
    const r = await fetch('/api/machine/eye_step', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ direction }),
    });
    const d = await r.json();
    if (!d.ok || !d.moves.length) return;
    // Réutilise le mécanisme de la grille pour enchaîner les MOVE.
    cancelGridQueue();
    gridInProgress = null;  // pas d'œil cible visuel ici
    gridQueue = d.moves.slice();
    runNextGridMove();
  } catch (e) {}
}

// Securite : stoppe le jog si l'onglet se ferme ou perd le focus
window.addEventListener('beforeunload', () => { if (activeJog) stopJog(); });
document.addEventListener('visibilitychange', () => {
  if (document.hidden && activeJog) stopJog();
});

// --- Popup reglages detection ---
function openVisionModal() {
  document.getElementById('vision-modal').classList.add('open');
}
function closeVisionModal() {
  document.getElementById('vision-modal').classList.remove('open');
}

// --- Grille des yeux ---
let gridData = null;             // { cols, rows, eyes: [{col,row,x_mm,y_mm}], ... }
let gridLastReached = null;      // {col,row} dernier œil atteint (bleu)
let gridInProgress = null;       // {col,row} œil en cours d'approche (orange)
let gridQueue = [];              // MOVE restants de la cible courante
let gridWaitingDone = false;     // true pendant qu'un MOVE est en cours
let gridLastLinkState = null;    // detecte MOVING -> IDLE

async function openGridModal() {
  if (!gridData) {
    try {
      const r = await fetch('/api/grille/eyes'); gridData = await r.json();
    } catch (e) {
      alert('Impossible de charger la grille'); return;
    }
  }
  document.getElementById('grid-modal').classList.add('open');
  // dessin apres l'ouverture (dimensions reelles connues)
  requestAnimationFrame(drawGrid);
}
function closeGridModal() {
  document.getElementById('grid-modal').classList.remove('open');
}

function drawGrid() {
  if (!gridData) return;
  const canvas = document.getElementById('grid-canvas');
  const wrap = canvas.parentElement;
  // Taille rendu : max possible dans le wrapper, en gardant le ratio de la grille.
  const marginFactor = 1.2;
  const xs = gridData.eyes.map(e => e.x_mm), ys = gridData.eyes.map(e => e.y_mm);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const spanX = (maxX - minX + marginFactor * gridData.pitch_x_mm);
  const spanY = (maxY - minY + marginFactor * gridData.pitch_y_mm);
  const availW = wrap.clientWidth - 8;
  const availH = wrap.clientHeight - 8;
  const scale = Math.min(availW / spanX, availH / spanY);
  canvas.width  = Math.floor(spanX * scale);
  canvas.height = Math.floor(spanY * scale);
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#0F1318'; ctx.fillRect(0, 0, canvas.width, canvas.height);
  const radius = 0.42 * Math.min(gridData.pitch_x_mm * scale, gridData.pitch_y_mm * scale);
  const originX = -(minX - 0.5 * marginFactor * gridData.pitch_x_mm) * scale;
  const originY_mm = maxY + 0.5 * marginFactor * gridData.pitch_y_mm;

  gridData._draw = { scale, originX, originY_mm, radius };

  for (const e of gridData.eyes) {
    const px = originX + e.x_mm * scale;
    const py = (originY_mm - e.y_mm) * scale;   // Y machine monte, canvas descend
    let color = '#1C222B', border = '#252B35';
    if (gridLastReached && gridLastReached.col === e.col && gridLastReached.row === e.row) {
      color = '#2D7FF9'; border = '#2D7FF9';
    }
    if (gridInProgress && gridInProgress.col === e.col && gridInProgress.row === e.row) {
      color = '#F39C12'; border = '#F39C12';
    }
    ctx.beginPath(); ctx.arc(px, py, radius, 0, 2 * Math.PI);
    ctx.fillStyle = color; ctx.fill();
    ctx.strokeStyle = border; ctx.lineWidth = 1.2; ctx.stroke();
  }
}

document.getElementById('grid-canvas').addEventListener('click', ev => {
  if (!gridData || !gridData._draw) return;
  const canvas = ev.currentTarget;
  const rect = canvas.getBoundingClientRect();
  const sx = canvas.width / rect.width, sy = canvas.height / rect.height;
  const px = (ev.clientX - rect.left) * sx, py = (ev.clientY - rect.top) * sy;
  const { scale, originX, originY_mm, radius } = gridData._draw;
  // Œil le plus proche en pixels
  let best = null, bestD = Infinity;
  for (const e of gridData.eyes) {
    const ex = originX + e.x_mm * scale;
    const ey = (originY_mm - e.y_mm) * scale;
    const d = (px - ex) ** 2 + (py - ey) ** 2;
    if (d < bestD) { bestD = d; best = e; }
  }
  if (!best || bestD > (radius * 2) ** 2) return;
  gotoEye(best.col, best.row);
});

async function gotoEye(col, row) {
  cancelGridQueue();
  gridInProgress = { col, row };
  drawGrid();
  try {
    const r = await fetch('/api/grille/plan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ col, row }),
    });
    const d = await r.json();
    if (!d.ok) {
      document.getElementById('grid-queue').textContent = 'Erreur : ' + d.error;
      gridInProgress = null; drawGrid(); return;
    }
    if (!d.moves.length) {
      // Deja en place
      gridLastReached = { col, row }; gridInProgress = null;
      drawGrid();
      document.getElementById('grid-queue').textContent = 'Déjà sur l\'œil ciblé';
      return;
    }
    gridQueue = d.moves.slice();
    runNextGridMove();
  } catch (e) {
    document.getElementById('grid-queue').textContent = 'Erreur réseau';
    gridInProgress = null; drawGrid();
  }
}

function runNextGridMove() {
  if (!gridQueue.length) {
    // Termine : œil atteint
    gridLastReached = gridInProgress; gridInProgress = null; gridWaitingDone = false;
    drawGrid();
    document.getElementById('grid-queue').textContent = 'Œil atteint';
    return;
  }
  const [direction, um] = gridQueue.shift();
  document.getElementById('grid-queue').textContent =
    'MOVE ' + direction + ' ' + um + ' µm (' + gridQueue.length + ' restant' + (gridQueue.length > 1 ? 's' : '') + ')';
  gridWaitingDone = true;
  fetch('/api/machine/move', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ direction, micrometers: um }),
  });
  // La suite est dechenchee par le poll() qui detecte state passant a IDLE.
}

function cancelGridQueue() {
  gridQueue = [];
  gridWaitingDone = false;
  gridInProgress = null;
  drawGrid();
}

// Appele par poll() quand le link.state change
function onLinkStateChanged(prev, state) {
  if (gridWaitingDone && prev === 'MOVING' && state === 'IDLE') {
    gridWaitingDone = false;
    runNextGridMove();
  }
  if (state === 'FAULT' || state === 'HOMING') {
    // Annule une file de grille en cours si quelque chose d'autre arrive
    if (gridQueue.length || gridWaitingDone) {
      document.getElementById('grid-queue').textContent = 'Interrompu (' + state + ')';
      gridQueue = []; gridWaitingDone = false; gridInProgress = null; drawGrid();
    }
  }
}

window.addEventListener('resize', () => {
  if (document.getElementById('grid-modal').classList.contains('open')) drawGrid();
});

// --- Popup options (offsets poincons) ---
let optionsData = null;
async function openOptionsModal() {
  try {
    const r = await fetch('/api/options/punch_offsets');
    optionsData = await r.json();
  } catch (e) { alert('Impossible de charger les offsets'); return; }
  const g = document.getElementById('punch-grid');
  // On vide tout sauf les entetes X/Y
  while (g.children.length > 3) g.removeChild(g.lastChild);
  for (const [punch, label] of Object.entries(optionsData.labels)) {
    const [x, y] = optionsData.offsets[punch];
    const lbl = document.createElement('label'); lbl.textContent = label;
    const inX = document.createElement('input'); inX.type = 'text'; inX.value = x;
    inX.dataset.punch = punch; inX.dataset.axis = 'x';
    const inY = document.createElement('input'); inY.type = 'text'; inY.value = y;
    inY.dataset.punch = punch; inY.dataset.axis = 'y';
    g.appendChild(lbl); g.appendChild(inX); g.appendChild(inY);
  }
  document.getElementById('options-status').textContent = '';
  document.getElementById('options-modal').classList.add('open');
}
function closeOptionsModal() {
  document.getElementById('options-modal').classList.remove('open');
}
function saveOptions() {
  const offsets = {};
  const inputs = document.querySelectorAll('#punch-grid input');
  for (const inp of inputs) {
    const v = parseFloat(inp.value.replace(',', '.'));
    if (!isFinite(v)) {
      document.getElementById('options-status').textContent = 'Valeur invalide : ' + inp.value;
      document.getElementById('options-status').style.color = 'var(--danger)'; return;
    }
    if (!offsets[inp.dataset.punch]) offsets[inp.dataset.punch] = [0, 0];
    offsets[inp.dataset.punch][inp.dataset.axis === 'x' ? 0 : 1] = v;
  }
  fetch('/api/options/punch_offsets', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ offsets }),
  }).then(r => r.json()).then(d => {
    const el = document.getElementById('options-status');
    if (d.ok) {
      el.textContent = 'Enregistré'; el.style.color = 'var(--ok)';
    } else {
      el.textContent = 'Erreur : ' + d.error; el.style.color = 'var(--danger)';
    }
  });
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
    .then(d => setSaveStatus(d.ok ? 'Enregistré dans ' + d.file : 'Erreur : ' + d.error))
    .catch(() => setSaveStatus('Erreur de communication'));
}

function resetParams() {
  fetch('/api/params/reset', { method: 'POST' })
    .then(r => r.json())
    .then(d => { applyValues(d.values, d.enabled); setSaveStatus('Valeurs par défaut (non enregistrées)'); });
}

// --- Modal calibration auto / centrage caméra ---
let calibPollTimer = null;
let calibCenterOnly = false;
function openCalibrationModal(centerOnly = false) {
  calibCenterOnly = !!centerOnly;
  document.getElementById('calib-title').textContent =
    calibCenterOnly ? 'Centrage caméra' : 'Calibration automatique';
  const goBtn = document.getElementById('calib-go');
  goBtn.textContent = calibCenterOnly ? 'Centrer' : 'Démarrer';
  goBtn.style.background = calibCenterOnly ? '#1F7A5C' : 'var(--orange)';
  document.getElementById('calib-modal').classList.add('open');
  refreshCalibration();
  if (!calibPollTimer) calibPollTimer = setInterval(refreshCalibration, 400);
}
function closeCalibrationModal() {
  document.getElementById('calib-modal').classList.remove('open');
  if (calibPollTimer) { clearInterval(calibPollTimer); calibPollTimer = null; }
}
async function startCalibration() {
  try {
    const r = await fetch('/api/calibration/start', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        punch: calibCenterOnly ? null : currentPunch,
        center_only: calibCenterOnly,
      }),
    });
    const d = await r.json();
    if (!d.ok) {
      document.getElementById('calib-status').textContent = 'Erreur : ' + d.error;
      document.getElementById('calib-status').className = 'calib-status fail';
    }
  } catch (e) {}
  refreshCalibration();
}
async function stopCalibration() {
  await fetch('/api/calibration/stop', { method: 'POST' });
  refreshCalibration();
}
async function refreshCalibration() {
  try {
    const r = await fetch('/api/calibration/status');
    const d = await r.json();
    const st = document.getElementById('calib-status');
    st.textContent = d.status || '—';
    st.className = 'calib-status ' + (d.running ? 'running' : (d.summary ? 'ok' : (d.error ? 'fail' : '')));
    document.getElementById('calib-go').disabled = !!d.running;
    document.getElementById('calib-stop').disabled = !d.running;
    const meta = document.getElementById('calib-meta');
    const parts = [];
    if (d.punch) parts.push('poinçon ' + d.punch);
    else if (d.phase && d.phase !== 'idle') parts.push('centre caméra');
    parts.push('phase ' + d.phase);
    parts.push(d.iterations + ' itération' + (d.iterations > 1 ? 's' : ''));
    meta.textContent = parts.join(' · ');
    const log = document.getElementById('calib-log');
    if (d.log && d.log.length) {
      log.innerHTML = d.log.map(l => '<div>' + l.replace(/</g, '&lt;') + '</div>').join('');
      log.scrollTop = log.scrollHeight;
    } else {
      log.innerHTML = '<div class="empty">aucune activité</div>';
    }
    if (d.summary) {
      const s = d.summary;
      log.innerHTML += '<div style="color:var(--ok); font-weight:bold; margin-top:6px;">'
        + 'Réussie : ' + s.punch_label + ' · erreur '
        + s.final_error_px[0].toFixed(2) + ' / ' + s.final_error_px[1].toFixed(2) + ' px · '
        + s.iterations + ' itér.</div>';
    }
  } catch (e) {}
}

function formatLinkBadge(L) {
  const badge = document.getElementById('link-badge');
  const text = document.getElementById('link-text');
  if (!L) { badge.className = 'link-badge'; text.textContent = 'Liaison : indisponible'; return; }
  if (!L.online) { badge.className = 'link-badge'; text.textContent = 'Liaison perdue'; return; }
  const bad = L.compatible === false || L.state === 'FAULT';
  badge.className = 'link-badge' + (bad ? '' : ' ok');
  let t = L.state || '?';
  if (L.fault) t += ' (' + L.fault + ')';
  if (L.homed === false) t += ' · sans origine';
  text.textContent = t;
}

function formatMachineStatus(L) {
  const el = document.getElementById('machine-status');
  if (!L || !L.online) {
    el.className = 'machine-status fault';
    el.textContent = L ? 'Liaison perdue' : 'Liaison non disponible';
    return;
  }
  el.className = 'machine-status' + (L.state === 'FAULT' ? ' fault' : '');
  let pos = '—';
  if (L.homed && L.x_mm !== null) {
    pos = 'X <span class="pos">' + L.x_mm.toFixed(3) + '</span> Y <span class="pos">' + L.y_mm.toFixed(3) + '</span> mm';
  } else if (L.homed === false) {
    pos = 'origine non faite';
  }
  let t = 'État : ' + (L.state || '?');
  if (L.fault) t += ' · ' + L.fault;
  if (L.rtt_ms !== null) t += ' · ' + L.rtt_ms + ' ms';
  el.innerHTML = t + '<br>' + pos;
}

function poll() {
  fetch('/api/status').then(r => r.json()).then(d => {
    document.getElementById('det-enabled').checked = d.detection;
    const modalCb = document.getElementById('det-enabled-modal');
    if (modalCb) modalCb.checked = d.detection;
    formatLinkBadge(d.link);
    formatMachineStatus(d.link);
    // Detecte la transition MOVING -> IDLE pour la file grille
    const state = d.link && d.link.online ? d.link.state : null;
    onLinkStateChanged(gridLastLinkState, state);
    gridLastLinkState = state;

    const el = document.getElementById('eyes');
    if (!d.detection) {
      el.className = 'eyes-info muted'; el.textContent = 'Détection désactivée';
    } else if (!d.eyes.count) {
      el.className = 'eyes-info muted'; el.textContent = 'Aucun œil dans la zone';
    } else {
      const b = d.eyes.best;
      el.className = 'eyes-info ' + (b.centered ? 'ok' : 'off');
      el.textContent = d.eyes.count + ' œil(s) · Ø ' + b.diameter_mm + ' mm · ' +
                       (b.centered ? 'CENTRÉ' : 'dx=' + b.dx + ' dy=' + b.dy + ' px');
    }
    if (!dragging && Object.keys(pending).length === 0) applyValues(d.values, d.enabled);
  }).catch(() => {});
}

fetch('/api/params')
  .then(r => r.json())
  .then(d => { buildControls(d.specs, d.values, d.enabled); setInterval(poll, 500); poll(); })
  .catch(() => setSaveStatus('Impossible de charger les réglages'));
</script>
</body>
</html>
"""


class CalibrationRunner:
    """Execute une calibration automatique (camera -> oeil -> poincon) dans
    un thread, pour la page web. Reprend la meme sequence que gui_cnc.py :
    AutoCalibration + run_moves + attente d'une image stable + measure().
    """
    SETTLE_FRAMES = 3
    SETTLE_S = 0.3
    TIMEOUT_S = 60.0
    MOVE_TIMEOUT_S = 15.0

    def __init__(self, worker, link):
        self.worker = worker
        self.link = link
        self._thread = None
        self._lock = threading.Lock()
        self._stop_flag = threading.Event()
        self.state = {}
        self._reset()

    def _reset(self):
        self.state = {
            "running": False, "punch": None, "phase": "idle",
            "iterations": 0, "log": [], "status": "prêt",
            "error": None, "summary": None,
        }

    def start(self, punch):
        with self._lock:
            if self.state["running"]:
                return False, "déjà en cours"
            self._reset()
            self.state["running"] = True
            self.state["punch"] = punch
            self.state["status"] = "démarrage…"
        self._stop_flag.clear()
        self._thread = threading.Thread(
            target=self._run, args=(punch,), name="calib-web", daemon=True)
        self._thread.start()
        return True, None

    def stop(self):
        self._stop_flag.set()
        if self.link is not None:
            try:
                self.link.stop()
            except Exception:
                pass

    def snapshot(self):
        with self._lock:
            return dict(self.state, log=list(self.state["log"]))

    def _set_status(self, text):
        with self._lock:
            self.state["status"] = text

    def _fail(self, reason):
        with self._lock:
            self.state["error"] = reason
            self.state["status"] = f"échec : {reason}"
            self.state["phase"] = "failed"

    def _succeed(self, summary):
        with self._lock:
            self.state["summary"] = summary
            self.state["status"] = "réussie"
            self.state["phase"] = "done"

    def _sync_log(self, calib):
        with self._lock:
            self.state["log"] = list(calib.log)
            self.state["iterations"] = calib.iterations
            self.state["phase"] = calib.phase

    def _run(self, punch):
        try:
            self._do(punch)
        except Exception as exc:
            self._fail(f"exception : {exc}")
        finally:
            with self._lock:
                self.state["running"] = False

    def _do(self, punch):
        if self.link is None:
            return self._fail("liaison non disponible")
        if self.worker is None or not getattr(self.worker, "running", False):
            return self._fail("caméra indisponible")
        if self.link.remote_homed is not True or self.link.remote_pos_um is None:
            return self._fail("prise d'origine (HOME) à faire d'abord")
        if punch is not None and punch not in grille.PUNCH_OFFSETS_MM:
            return self._fail(f"poinçon inconnu : {punch}")
        self.worker.detection_enabled = True
        deadline = time.monotonic() + self.TIMEOUT_S

        self._set_status("attente de l'œil…")
        eye = self._wait_eye(timeout=5.0)
        if eye is None:
            return self._fail("aucun œil dans la zone de détection")

        calib = calibration.AutoCalibration(punch, vision.get_params()["px_per_mm"])
        action = calib.start(eye)
        self._sync_log(calib)

        while not self._stop_flag.is_set() and time.monotonic() < deadline:
            kind = action[0]
            if kind == "done":
                return self._succeed(action[1])
            if kind == "fail":
                return self._fail(action[1])
            # kind == "move"
            moves, description = action[1], action[2]
            self._set_status(description + "…")
            if not self._run_moves(moves):
                return
            # Phase "offset" : poinçon aligné, pas de nouvelle mesure
            if calib.phase == "offset":
                action = calib.measure(None)
                self._sync_log(calib)
                continue
            if not self._wait_settle():
                return self._fail("arrêt demandé pendant la stabilisation")
            eye = self._wait_eye(timeout=3.0)
            if eye is None:
                return self._fail("œil perdu après mouvement")
            action = calib.measure(eye)
            self._sync_log(calib)

        if self._stop_flag.is_set():
            self._fail("arrêt demandé")
        else:
            self._fail(f"durée maximale dépassée ({self.TIMEOUT_S:g} s)")

    def _wait_eye(self, timeout):
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            if self._stop_flag.is_set():
                return None
            snap = self.worker.snapshot()
            eye, _ = calibration.eye_status(
                snap["eyes"], vision.get_params()["zone_outer_radius"])
            if eye is not None:
                return eye
            time.sleep(0.08)
        return None

    def _wait_settle(self):
        snap0 = self.worker.snapshot()
        min_id = snap0["id"] + self.SETTLE_FRAMES
        not_before = time.monotonic() + self.SETTLE_S
        while True:
            if self._stop_flag.is_set():
                return False
            snap = self.worker.snapshot()
            if snap["id"] >= min_id and time.monotonic() >= not_before:
                return True
            time.sleep(0.05)

    def _run_moves(self, moves):
        for direction, um in moves:
            if self._stop_flag.is_set():
                return False
            # Attend l'EV,DONE exact du MOVE (ou un NAK / EV,ABORTED) : évite la
            # course avec le heartbeat 100 ms qui laissait remote_state à IDLE.
            ok, detail = self.link.move_and_wait(
                direction, um, timeout=self.MOVE_TIMEOUT_S, stop_event=self._stop_flag)
            if not ok:
                self._fail(f"MOVE {direction} {um} µm : {detail or 'échec'}")
                return False
        return True

    def _wait_state(self, target, timeout):
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            if self._stop_flag.is_set():
                return False
            if self.link.remote_state == target:
                return True
            time.sleep(0.03)
        return False


def create_app(worker, link=None):
    app = Flask(__name__)
    calib_runner = CalibrationRunner(worker, link)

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

    # --- Commandes machine (jog continu, pas a pas, HOME, STOP) ---
    # Le slave_link gere deja la file d'attente et le dead-man du jog : on
    # delegue tout, Flask ne fait que valider la trame et appeler l'API thread-safe.

    def _require_link():
        if link is None:
            return jsonify({"ok": False, "error": "liaison non disponible"}), 503
        return None

    @app.route("/api/machine/jog", methods=["POST"])
    def api_machine_jog():
        err = _require_link()
        if err is not None:
            return err
        data = request.get_json(silent=True) or {}
        direction = data.get("direction")
        if direction not in DIRECTIONS:
            return jsonify({"ok": False, "error": "direction invalide"}), 400
        link.jog_start(direction)
        return jsonify({"ok": True})

    @app.route("/api/machine/jogstop", methods=["POST"])
    def api_machine_jogstop():
        err = _require_link()
        if err is not None:
            return err
        link.jog_stop()
        return jsonify({"ok": True})

    @app.route("/api/machine/move", methods=["POST"])
    def api_machine_move():
        err = _require_link()
        if err is not None:
            return err
        data = request.get_json(silent=True) or {}
        direction = data.get("direction")
        micrometers = data.get("micrometers")
        if direction not in DIRECTIONS:
            return jsonify({"ok": False, "error": "direction invalide"}), 400
        try:
            micrometers = int(micrometers)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "distance invalide"}), 400
        if micrometers <= 0:
            return jsonify({"ok": False, "error": "distance doit etre positive"}), 400
        link.move(direction, micrometers)
        return jsonify({"ok": True})

    @app.route("/api/machine/home", methods=["POST"])
    def api_machine_home():
        err = _require_link()
        if err is not None:
            return err
        # Comme home_machine() de la GUI : si FAULT non-LINK, acquitte d'abord.
        fault = link.remote_fault
        if link.remote_state == "FAULT" and fault not in (None, "LINK"):
            link.reset()
        link.home()
        return jsonify({"ok": True})

    @app.route("/api/machine/stop", methods=["POST"])
    def api_machine_stop():
        err = _require_link()
        if err is not None:
            return err
        link.stop()
        return jsonify({"ok": True})

    # --- Grille 15x12 ---
    # Le JS dessine lui-meme la grille a partir des positions en mm ; il
    # enchaine les MOVE sequentiellement (polling state == IDLE entre chaque).

    @app.route("/api/grille/eyes")
    def api_grille_eyes():
        eyes = []
        for col in range(grille.NB_COLONNES):
            for row in range(grille.NB_LIGNES):
                x, y = grille.position_oeil_mm(col, row)
                eyes.append({"col": col, "row": row, "x_mm": x, "y_mm": y})
        return jsonify({
            "cols": grille.NB_COLONNES,
            "rows": grille.NB_LIGNES,
            "pitch_x_mm": grille.PAS_X_MM,
            "pitch_y_mm": grille.PAS_Y_MM,
            "eyes": eyes,
        })

    @app.route("/api/grille/plan", methods=["POST"])
    def api_grille_plan():
        err = _require_link()
        if err is not None:
            return err
        data = request.get_json(silent=True) or {}
        try:
            col = int(data.get("col"))
            row = int(data.get("row"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "col/row invalides"}), 400
        if not (0 <= col < grille.NB_COLONNES and 0 <= row < grille.NB_LIGNES):
            return jsonify({"ok": False, "error": "œil hors grille"}), 400
        pos = link.remote_pos_um
        if pos is None:
            return jsonify({"ok": False, "error": "position inconnue"}), 409
        cible = grille.position_oeil_mm(col, row)
        moves = grille.deplacements(pos, cible)
        return jsonify({"ok": True, "moves": [[d, um] for d, um in moves]})

    # --- Mode "Décalage œil" ---
    @app.route("/api/machine/eye_step", methods=["POST"])
    def api_eye_step():
        err = _require_link()
        if err is not None:
            return err
        data = request.get_json(silent=True) or {}
        direction = data.get("direction")
        if direction not in DIRECTIONS:
            return jsonify({"ok": False, "error": "direction invalide"}), 400
        pos = link.remote_pos_um
        if pos is None:
            return jsonify({"ok": False, "error": "position inconnue"}), 409
        current = grille.oeil_le_plus_proche(pos)
        if current is None:
            # Hors grille : un pas simple dans la direction
            um = grille.pas_um(direction)
            return jsonify({"ok": True, "moves": [[direction, um]]})
        target = grille.voisin(*current, direction)
        if target is None:
            return jsonify({"ok": False, "error": "bord de la grille"}), 400
        cible = grille.position_oeil_mm(*target)
        moves = grille.deplacements(pos, cible)
        return jsonify({"ok": True, "moves": [[d, um] for d, um in moves]})

    # --- Calibration auto ---
    @app.route("/api/calibration/start", methods=["POST"])
    def api_calib_start():
        if link is None:
            return jsonify({"ok": False, "error": "liaison non disponible"}), 503
        data = request.get_json(silent=True) or {}
        if data.get("center_only") or data.get("punch") is None:
            punch = None
        else:
            punch = data.get("punch")
            if punch not in grille.PUNCH_OFFSETS_MM:
                return jsonify({"ok": False, "error": "poinçon inconnu"}), 400
        ok, err = calib_runner.start(punch)
        if not ok:
            return jsonify({"ok": False, "error": err}), 409
        return jsonify({"ok": True})

    @app.route("/api/calibration/stop", methods=["POST"])
    def api_calib_stop():
        calib_runner.stop()
        return jsonify({"ok": True})

    @app.route("/api/calibration/status")
    def api_calib_status():
        return jsonify(calib_runner.snapshot())

    # --- Options (offsets poinçons) ---
    @app.route("/api/options/punch_offsets", methods=["GET"])
    def api_get_offsets():
        return jsonify({
            "offsets": {k: list(v) for k, v in grille.PUNCH_OFFSETS_MM.items()},
            "labels": grille.PUNCH_LABELS,
        })

    @app.route("/api/options/punch_offsets", methods=["POST"])
    def api_set_offsets():
        data = request.get_json(silent=True) or {}
        offsets = data.get("offsets") or {}
        try:
            for punch, (x, y) in offsets.items():
                if punch not in grille.PUNCH_OFFSETS_MM:
                    return jsonify({"ok": False, "error": f"poinçon inconnu : {punch}"}), 400
                grille.set_punch_offset(punch, float(x), float(y))
            grille.save_punch_offsets()
        except (TypeError, ValueError) as exc:
            return jsonify({"ok": False, "error": f"valeur invalide : {exc}"}), 400
        except OSError as exc:
            return jsonify({"ok": False, "error": f"écriture impossible : {exc}"}), 500
        return jsonify({
            "ok": True,
            "offsets": {k: list(v) for k, v in grille.PUNCH_OFFSETS_MM.items()},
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
