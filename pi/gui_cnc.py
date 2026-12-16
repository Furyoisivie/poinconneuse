import math
import queue
import subprocess
import socket
import threading
import time
import tkinter as tk
import customtkinter as ctk
import cv2
from PIL import Image, ImageDraw

import calibration
import grille
import slave_link
import vision

try:
    import web_app
except ImportError as exc:
    # Flask absent : la GUI fonctionne, sans l'interface web.
    print(f"Interface web indisponible : {exc}")
    web_app = None

# Liaison série avec le slave (doit correspondre au firmware).
UART_PORT = "/dev/serial0"
UART_BAUDRATE = 115200

# États du slave, tels qu'affichés dans le voyant de liaison.
SLAVE_STATE_LABELS = {
    "IDLE": "Prêt", "JOG": "Jog", "MOVING": "Déplacement",
    "HOMING": "Prise d'origine", "FAULT": "Défaut",
}
SLAVE_FAULT_LABELS = {
    "LINK": "liaison perdue", "LIMIT": "fin de course touché",
    "ESTOP": "arrêt d'urgence", "HOME": "fin de course d'origine introuvable",
}
# Motifs de refus (NAK) renvoyés par le slave.
SLAVE_NAK_LABELS = {
    "NOHOME": "prise d'origine (HOME) à faire d'abord",
    "BUSY": "un mouvement est déjà en cours",
    "FAULT": "slave en défaut, appuyer sur HOME pour acquitter",
    "LIMIT": "hors de la course de la machine",
    "RANGE": "distance hors limites",
    "ESTOP": "arrêt d'urgence enfoncé",
}

# Taille de l'aperçu caméra dans la GUI (ratio 4:3 du capteur).
PREVIEW_SIZE = (480, 360)

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# ==========================================
# THÈME
# ==========================================
FONT = "DejaVu Sans"

BG = "#0B0D10"
CARD = "#151920"
CARD_BORDER = "#252B35"
FIELD = "#1C222B"
FIELD_HOVER = "#273040"
TRACK = "#0F1318"
TEXT = "#E8EAED"
MUTED = "#8A93A0"
DIM = "#4A525E"
ACCENT = "#2D7FF9"
ACCENT_HOVER = "#1F66D1"
OK = "#2ECC71"
WARN = "#F1C40F"
DANGER = "#E74C3C"
DANGER_HOVER = "#C0392B"
ORANGE = "#E67E22"
ORANGE_HOVER = "#CA6A16"


def make_icon(kind, size=22, color=TEXT):
    """Dessine une icône avec PIL : aucune dépendance aux polices emoji,
    absentes sur la Raspberry Pi (les emojis s'affichaient en carrés)."""
    S = size * 4
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    clear = (0, 0, 0, 0)
    w = max(4, S // 10)
    c = S / 2

    if kind == "power":
        m = S * 0.16
        d.arc([m, m, S - m, S - m], start=300, end=240, fill=color, width=w)
        d.line([c, S * 0.06, c, S * 0.46], fill=color, width=w)

    elif kind == "reboot":
        m = S * 0.16
        r = c - m
        end = 300
        d.arc([m, m, S - m, S - m], start=20, end=end, fill=color, width=w)
        a = math.radians(end)
        px, py = c + r * math.cos(a), c + r * math.sin(a)
        tx, ty = -math.sin(a), math.cos(a)   # tangente (sens horaire)
        nx, ny = math.cos(a), math.sin(a)    # normale (radiale)
        L = S * 0.2
        d.polygon([
            (px + tx * L, py + ty * L),
            (px - tx * L * 0.3 + nx * L * 0.75, py - ty * L * 0.3 + ny * L * 0.75),
            (px - tx * L * 0.3 - nx * L * 0.75, py - ty * L * 0.3 - ny * L * 0.75),
        ], fill=color)

    elif kind == "gear":
        teeth = 8
        r_out, r_in = S * 0.47, S * 0.35
        pts = []
        for i in range(teeth * 4):
            a = 2 * math.pi * i / (teeth * 4)
            r = r_out if i % 4 in (1, 2) else r_in
            pts.append((c + r * math.cos(a), c + r * math.sin(a)))
        d.polygon(pts, fill=color)
        h = S * 0.15
        d.ellipse([c - h, c - h, c + h, c + h], fill=clear)

    elif kind == "home":
        d.polygon([(c, S * 0.1), (S * 0.06, S * 0.5), (S * 0.94, S * 0.5)], fill=color)
        d.rectangle([S * 0.2, S * 0.46, S * 0.8, S * 0.9], fill=color)
        d.rectangle([S * 0.42, S * 0.62, S * 0.58, S * 0.9], fill=clear)

    elif kind == "stop":
        d.rounded_rectangle([S * 0.2, S * 0.2, S * 0.8, S * 0.8], radius=S * 0.08, fill=color)

    elif kind == "camera":
        d.rounded_rectangle([S * 0.06, S * 0.28, S * 0.94, S * 0.84], radius=S * 0.1, fill=color)
        d.rectangle([S * 0.34, S * 0.16, S * 0.62, S * 0.3], fill=color)
        r = S * 0.19
        d.ellipse([c - r, S * 0.56 - r, c + r, S * 0.56 + r], fill=clear)
        r = S * 0.1
        d.ellipse([c - r, S * 0.56 - r, c + r, S * 0.56 + r], fill=color)

    elif kind == "list":
        for y in (0.25, 0.5, 0.75):
            d.ellipse([S * 0.06, S * y - w * 0.8, S * 0.06 + w * 1.6, S * y + w * 0.8], fill=color)
            d.line([S * 0.32, S * y, S * 0.94, S * y], fill=color, width=w)

    img = img.resize((size, size), Image.LANCZOS)
    return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))


def make_qr_image(text, size=260):
    """QR code via l'encodeur intégré à OpenCV (aucun paquet en plus)."""
    modules = cv2.QRCodeEncoder.create().encode(text)
    # Marge blanche de 4 modules : nécessaire pour une lecture fiable.
    modules = cv2.copyMakeBorder(modules, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    scale = max(1, size // modules.shape[0])
    big = cv2.resize(modules, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    img = Image.fromarray(big).convert("RGB")
    return ctk.CTkImage(light_image=img, dark_image=img, size=img.size)


def bgr_to_ctk(frame, size):
    """Redimensionne une image OpenCV BGR et la convertit pour un CTkLabel."""
    small = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    img = Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
    return ctk.CTkImage(light_image=img, dark_image=img, size=size)


def draw_eye_banner(frame, eyes, detection_enabled):
    """Bandeau lisible en bas de l'aperçu réduit : le texte incrusté par la
    détection (prévu pour 1296 px) devient illisible une fois réduit."""
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (0, h - 22), (w, h), (0, 0, 0), -1)
    if not detection_enabled:
        text, color = "Detection desactivee", (160, 147, 138)
    elif not eyes:
        text, color = "Aucun oeil dans la zone", (160, 147, 138)
    else:
        best = eyes[0]
        dx, dy = best["offset"]
        state = "CENTRE" if best["centered"] else "A AJUSTER"
        color = (113, 204, 46) if best["centered"] else (60, 76, 231)
        text = f"{len(eyes)} oeil  dx {dx:+.0f}  dy {dy:+.0f} px  {state}"
    cv2.putText(frame, text, (6, h - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.42,
                color, 1, cv2.LINE_AA)
    return frame


def bind_button_parts(button, sequence, func):
    """CTkButton reçoit les clics sur son canvas et ses labels internes
    (texte, image), pas sur le widget lui-même : on lie donc chaque partie."""
    for part in ("_canvas", "_text_label", "_image_label"):
        widget = getattr(button, part, None)
        if widget is not None:
            widget.bind(sequence, func, add="+")


class VirtualKeyboard(ctk.CTkToplevel):
    def __init__(self, parent, target_entry):
        super().__init__(parent)
        self.title("Clavier")

        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        kb_height = 220
        self.geometry(f"{sw}x{kb_height}+0+{sh - kb_height}")

        self.overrideredirect(True)
        self.configure(fg_color=BG)
        self.attributes("-topmost", True)
        self.target = target_entry
        self.is_uppercase = False
        self.buttons = []

        layout = [
            ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0', '-'],
            ['a', 'z', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p', 'EFFACER'],
            ['q', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l', 'm', 'MAJ'],
            ['w', 'x', 'c', 'v', 'b', 'n', '.', ',', '!', 'ESPACE', 'FERMER']
        ]

        for r, row in enumerate(layout):
            self.grid_rowconfigure(r, weight=1)
            for c, key in enumerate(row):
                self.grid_columnconfigure(c, weight=1)
                if key == 'MAJ': btn_color = ACCENT
                elif key in ['FERMER', 'EFFACER']: btn_color = ORANGE
                else: btn_color = FIELD

                btn = ctk.CTkButton(self, text=key, font=(FONT, 12, "bold"), fg_color=btn_color, hover_color=FIELD_HOVER, corner_radius=6)
                btn.configure(command=lambda b=btn: self.press(b))
                btn.grid(row=r, column=c, padx=2, pady=2, sticky="nsew")
                self.buttons.append(btn)

    def toggle_case(self):
        self.is_uppercase = not self.is_uppercase
        for btn in self.buttons:
            text = btn.cget("text")
            if len(text) == 1 and text.isalpha():
                btn.configure(text=text.upper() if self.is_uppercase else text.lower())

    def press(self, btn):
        key = btn.cget("text")
        if key == 'FERMER': self.destroy()
        elif key == 'EFFACER':
            current = self.target.get()
            self.target.delete(0, 'end')
            self.target.insert(0, current[:-1])
        elif key == 'ESPACE': self.target.insert('end', ' ')
        elif key == 'MAJ': self.toggle_case()
        else: self.target.insert('end', key)

class CNCInterface(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Titine control")
        self.overrideredirect(True)
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        self.geometry(f"{sw}x{sh}+0+0")
        self.configure(fg_color=BG)

        self.current_mode = "jog"
        self.current_step = "100 µm"

        self.show_history_var = ctk.BooleanVar(value=True)
        self.show_camera_var = ctk.BooleanVar(value=True)

        # Tâches after() et fenêtres uniques, nettoyées à la fermeture.
        self._closing = False
        self._camera_job = None
        self._last_frame_id = -1
        self._uart_job = None
        self._vision_win = None
        self._vision_values = {}
        self.vision_controls = {}
        self._qr_win = None
        self.gui_view = "annotated"
        self._options_win = None
        self._keyboard = None
        self._wifi_thread = None
        self._wifi_result = None
        self._power_dialog = None
        # Grille des yeux : fenêtre plein écran et MOVE restants vers l'œil visé.
        self._grid_win = None
        self._grid_canvas = None
        self._grid_buttons = {}       # (colonne, ligne) -> (cercle, centre) du canevas
        self._grid_centers_px = {}
        self._grid_pitch_px = (0, 0)
        self._grid_status = None
        # Suite de MOVE automatiques (grille, calibration) : chaque MOVE part
        # après EV,DONE du précédent ; un seul propriétaire à la fois.
        self._seq_moves = []
        self._seq_expected = None     # nom du MOVE en cours
        self._seq_owner = None        # "grid" ou "calib"
        self._seq_on_done = None
        self._seq_on_fail = None
        # Calibration automatique caméra -> œil -> poinçon (calibration.py).
        self.current_punch = "2.5"
        self._calib = None
        self._calib_notes = 0         # lignes du journal de calibration déjà affichées
        self._calib_wait = None       # (image mini, instant mini) avant la mesure
        self._calib_deadline = 0.0
        self._calib_ready = None
        self._grid_target = None      # (colonne, ligne) visé
        self._grid_current = None     # dernier œil atteint

        self.icons = {
            "gear": make_icon("gear", 22),
            "reboot": make_icon("reboot", 22),
            "power": make_icon("power", 22),
            "home": make_icon("home", 20),
            "stop": make_icon("stop", 20),
            "camera": make_icon("camera", 16, MUTED),
            "list": make_icon("list", 16, MUTED),
            "gear_small": make_icon("gear", 16),
        }

        # Disposition : barre du haut sur toute la largeur, puis
        # commandes à gauche et caméra + historique à droite.
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0)
        self.grid_rowconfigure(1, weight=1)

        self._active_jog = None
        self._jog_stop_job = None     # after() en attente pour un stop differe
        self.uart_online = None
        self._stop_alarm = False

        # Liaison UART avec le slave : thread dédié (slave_link.py), trames
        # avec CRC et accusés de réception, heartbeat à 10 Hz, jog homme mort.
        self.link = slave_link.SlaveLink(port=UART_PORT, baudrate=UART_BAUDRATE)

        self.build_top_bar()
        self.build_controls_panel()
        self.build_right_panel()

        # Détecte aussi le relâchement si le doigt quitte le bouton.
        self.bind_all("<ButtonRelease-1>", self.direction_release, add="+")

        self.set_jog_mode()

        # Caméra + détection des yeux dans un thread, partagées avec le web.
        vision.load_params()
        grille.load_punch_offsets()
        self.camera = vision.CameraWorker()
        if not self.camera.start():
            self.video_label.configure(
                text="Caméra indisponible", text_color=DANGER
            )
        self.schedule_camera(0)

        # Interface web (mêmes réglages que l'écran), accessible par QR code.
        self.web = None
        if web_app is not None:
            self.web = web_app.WebServer(self.camera, self.link)
            if self.web.error:
                self.log_event(f"ERREUR : interface web non démarrée ({self.web.error})")

        # Démarre la liaison après la construction de l'écran (les évènements
        # sont affichés dans l'historique).
        if self.link.start():
            print(f"UART prête : {UART_PORT} à {UART_BAUDRATE} bauds")
        self._uart_job = self.after(20, self.poll_link_events)

    # ==========================================
    # CONSTRUCTION DE L'INTERFACE
    # ==========================================
    def card(self, parent, **kwargs):
        return ctk.CTkFrame(
            parent, fg_color=CARD, corner_radius=12,
            border_width=1, border_color=CARD_BORDER, **kwargs
        )

    def icon_button(self, parent, icon, command=None):
        return ctk.CTkButton(
            parent, text="", image=self.icons[icon], width=44, height=38,
            fg_color=FIELD, hover_color=FIELD_HOVER, corner_radius=8,
            command=command if command is not None else (lambda: None)
        )

    def build_top_bar(self):
        bar = self.card(self, height=52)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 6))

        ctk.CTkLabel(
            bar, text="Titine control", font=(FONT, 18, "bold"), text_color=TEXT
        ).pack(side="left", padx=(14, 10), pady=7)

        # État de la liaison UART (mise à jour par le heartbeat PING/PONG).
        self.uart_status_label = ctk.CTkLabel(
            bar, text="●  UART : initialisation…", font=(FONT, 11, "bold"),
            text_color=WARN, fg_color=TRACK, corner_radius=10, height=26
        )
        self.uart_status_label.pack(side="left", pady=7, ipadx=8)

        # Bouton alimentation : appui court = écran noir, appui long = extinction
        self.btn_power = self.icon_button(bar, "power")
        self.btn_power.pack(side="right", padx=(4, 8), pady=7)
        self._power_press_job = None
        self._power_long_press_fired = False
        self._screen_sleep_overlay = None
        self._screen_sleep_button = None
        bind_button_parts(self.btn_power, "<ButtonPress-1>", self.power_button_press)
        bind_button_parts(self.btn_power, "<ButtonRelease-1>", self.power_button_release)

        self.btn_reboot = self.icon_button(
            bar, "reboot", lambda: self.confirm_system_action("reboot")
        )
        self.btn_reboot.pack(side="right", padx=4, pady=7)

        self.btn_options = self.icon_button(bar, "gear", self.open_options_window)
        self.btn_options.pack(side="right", padx=4, pady=7)

        # QR code vers l'interface web de détection des yeux.
        self.btn_qr = ctk.CTkButton(
            bar, text="QR", width=44, height=38, font=(FONT, 14, "bold"),
            fg_color=FIELD, hover_color=FIELD_HOVER, text_color=TEXT,
            corner_radius=8, command=self.show_qr_code
        )
        self.btn_qr.pack(side="right", padx=4, pady=7)

        # Grille des yeux plein écran : un bouton par œil.
        self.btn_grid = ctk.CTkButton(
            bar, text="Grille", width=70, height=38, font=(FONT, 14, "bold"),
            fg_color=FIELD, hover_color=FIELD_HOVER, text_color=TEXT,
            corner_radius=8, command=self.open_grid_window
        )
        self.btn_grid.pack(side="right", padx=4, pady=7)

    def build_controls_panel(self):
        panel = self.card(self)
        panel.grid(row=1, column=0, sticky="nsew", padx=(10, 5), pady=(0, 10))
        self.controls_panel = panel

        # --- SÉLECTEUR DE MODE ---
        track = ctk.CTkFrame(panel, fg_color=TRACK, corner_radius=10)
        track.pack(fill="x", padx=12, pady=(12, 4))
        track.grid_columnconfigure((0, 1, 2), weight=1, uniform="mode")

        self.btn_jog = ctk.CTkButton(
            track, text="Jog continu", font=(FONT, 12, "bold"), height=34,
            corner_radius=8, command=self.set_jog_mode
        )
        self.btn_jog.grid(row=0, column=0, sticky="ew", padx=(4, 2), pady=4)

        self.btn_pas = ctk.CTkButton(
            track, text="Pas à pas", font=(FONT, 12, "bold"), height=34,
            corner_radius=8, command=self.set_pas_mode
        )
        self.btn_pas.grid(row=0, column=1, sticky="ew", padx=2, pady=4)

        # Chaque appui passe à l'œil voisin de la grille (grille.py).
        self.btn_oeil = ctk.CTkButton(
            track, text="Décalage œil", font=(FONT, 12, "bold"), height=34,
            corner_radius=8, command=self.set_oeil_mode
        )
        self.btn_oeil.grid(row=0, column=2, sticky="ew", padx=(2, 4), pady=4)

        self.lbl_dep = ctk.CTkLabel(panel, text="", font=(FONT, 11), text_color=MUTED)
        self.lbl_dep.pack(pady=(0, 0))

        # --- D-PAD ---
        self.dpad_frame = ctk.CTkFrame(panel, fg_color="transparent")
        self.dpad_frame.pack(expand=True)

        btn_opts = {
            "font": (FONT, 32, "bold"),
            "width": 140, "height": 140,
            "fg_color": FIELD, "hover_color": FIELD_HOVER,
            "border_width": 1, "border_color": CARD_BORDER,
            "corner_radius": 22, "text_color": TEXT,
        }

        self.btn_y_plus = ctk.CTkButton(
            self.dpad_frame, text="Y+", **btn_opts,
            command=lambda: self.direction_button_action("Y+")
        )
        self.btn_y_plus.grid(row=0, column=1, pady=4)

        self.btn_x_minus = ctk.CTkButton(
            self.dpad_frame, text="X-", **btn_opts,
            command=lambda: self.direction_button_action("X-")
        )
        self.btn_x_minus.grid(row=1, column=0, padx=4)

        ctk.CTkLabel(
            self.dpad_frame, text="X / Y", width=140,
            font=(FONT, 17, "bold"), text_color=ACCENT
        ).grid(row=1, column=1)

        self.btn_x_plus = ctk.CTkButton(
            self.dpad_frame, text="X+", **btn_opts,
            command=lambda: self.direction_button_action("X+")
        )
        self.btn_x_plus.grid(row=1, column=2, padx=4)

        self.btn_y_minus = ctk.CTkButton(
            self.dpad_frame, text="Y-", **btn_opts,
            command=lambda: self.direction_button_action("Y-")
        )
        self.btn_y_minus.grid(row=2, column=1, pady=4)

        for button, direction in (
            (self.btn_x_plus, "X+"),
            (self.btn_x_minus, "X-"),
            (self.btn_y_plus, "Y+"),
            (self.btn_y_minus, "Y-"),
        ):
            self.bind_direction_events(button, direction)

        # --- AVANCE (mode pas à pas) ---
        # Toujours visible pour une mise en page stable ; grisé en mode jog.
        step_row = ctk.CTkFrame(panel, fg_color="transparent")
        step_row.pack(fill="x", padx=12, pady=(4, 6))
        self.step_row = step_row
        self.lbl_step = ctk.CTkLabel(
            step_row, text="Avance", font=(FONT, 12, "bold"), text_color=MUTED
        )
        self.lbl_step.pack(side="left", padx=(2, 8))

        step_track = ctk.CTkFrame(step_row, fg_color=TRACK, corner_radius=10)
        step_track.pack(side="left", fill="x", expand=True)
        step_track.grid_columnconfigure((0, 1, 2), weight=1)

        self.step_buttons = {}
        for col, step in enumerate(("10 µm", "100 µm", "10 mm")):
            btn = ctk.CTkButton(
                step_track, text=step, height=30, corner_radius=8,
                font=(FONT, 12, "bold"),
                command=lambda s=step: self.select_step(s)
            )
            btn.grid(row=0, column=col, sticky="ew", padx=3, pady=3)
            self.step_buttons[step] = btn

        # --- ACTIONS MACHINE ---
        actions = ctk.CTkFrame(panel, fg_color="transparent")
        actions.pack(fill="x", padx=12, pady=(2, 12))
        self.actions_row = actions
        actions.grid_columnconfigure((0, 1), weight=1)

        self.btn_home = ctk.CTkButton(
            actions, text="  HOME", image=self.icons["home"], compound="left",
            font=(FONT, 14, "bold"), height=46, corner_radius=10,
            fg_color=ORANGE, hover_color=ORANGE_HOVER, text_color="#FFFFFF",
            command=self.home_machine
        )
        self.btn_home.grid(row=0, column=0, sticky="ew", padx=(0, 5))

        self.btn_stop = ctk.CTkButton(
            actions, text="  STOP", image=self.icons["stop"], compound="left",
            font=(FONT, 15, "bold"), height=46, corner_radius=10,
            fg_color=DANGER, hover_color=DANGER_HOVER, text_color="#FFFFFF",
            command=self.stop_machine
        )
        self.btn_stop.grid(row=0, column=1, sticky="ew", padx=(5, 0))

        # --- DÉCALAGE ŒIL : poinçon, centrage caméra et calibration automatique ---
        # Remplace la ligne « Avance » dans ce mode (voir show_mode_row).
        self.eye_row = ctk.CTkFrame(panel, fg_color="transparent")
        self.punch_selector = ctk.CTkSegmentedButton(
            self.eye_row, values=list(grille.PUNCH_LABELS.values()), command=self.select_punch,
            font=(FONT, 12, "bold"), height=30,
            selected_color=ORANGE, selected_hover_color=ORANGE_HOVER
        )
        self.punch_selector.set(grille.PUNCH_LABELS[self.current_punch])
        self.punch_selector.pack(fill="x")
        calib_btns = ctk.CTkFrame(self.eye_row, fg_color="transparent")
        calib_btns.pack(fill="x", pady=(4, 0))
        calib_btns.grid_columnconfigure((0, 1), weight=1)
        self.btn_center_cam = ctk.CTkButton(
            calib_btns, text="Centrer caméra", height=32, font=(FONT, 12, "bold"),
            fg_color="#1F7A5C", hover_color="#176148", state="disabled",
            command=self.start_center_camera
        )
        self.btn_center_cam.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.btn_calib = ctk.CTkButton(
            calib_btns, text="Calibration Auto", height=32, font=(FONT, 12, "bold"),
            fg_color=ACCENT, hover_color=ACCENT_HOVER, state="disabled",
            command=self.start_calibration
        )
        self.btn_calib.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        # Une ligne de résultat (détail complet dans l'historique) ; l'état
        # « prêt / indisponible » s'affiche sous les boutons de mode (lbl_dep).
        self.calib_status = ctk.CTkLabel(
            self.eye_row, text="", font=(FONT, 10), text_color=MUTED, anchor="w", height=16
        )
        self.calib_status.pack(fill="x")

    def build_right_panel(self):
        self.right_panel = ctk.CTkFrame(self, fg_color="transparent")
        self.right_panel.grid(row=1, column=1, sticky="nsew", padx=(5, 10), pady=(0, 10))

        # --- CAMÉRA ---
        self.camera_card = self.card(self.right_panel)
        head = ctk.CTkFrame(self.camera_card, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(6, 4))
        ctk.CTkLabel(
            head, text="  Caméra", image=self.icons["camera"], compound="left",
            font=(FONT, 12, "bold"), text_color=MUTED
        ).pack(side="left")

        ctk.CTkButton(
            head, text="", image=self.icons["gear_small"], width=32, height=26,
            fg_color=FIELD, hover_color=FIELD_HOVER, corner_radius=6,
            command=self.open_vision_window
        ).pack(side="right")

        self.detection_var = ctk.BooleanVar(value=True)
        ctk.CTkSwitch(
            head, text="Yeux", variable=self.detection_var,
            command=self.on_detection_toggle, font=(FONT, 12, "bold"),
            text_color=MUTED, progress_color=ACCENT, switch_width=36, width=90
        ).pack(side="right", padx=(0, 6))

        # Cadre de taille fixe : la carte ne change pas de taille entre le
        # texte "Chargement" et la première image.
        video_box = ctk.CTkFrame(
            self.camera_card, width=480, height=360,
            fg_color="#000000", corner_radius=8
        )
        video_box.pack(padx=12, pady=(0, 12), expand=True)
        video_box.pack_propagate(False)
        self.video_label = ctk.CTkLabel(
            video_box, text="Chargement…", font=(FONT, 12), text_color=MUTED
        )
        self.video_label.pack(fill="both", expand=True)

        # --- HISTORIQUE ---
        self.history_card = self.card(self.right_panel)
        head = ctk.CTkFrame(self.history_card, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(8, 2))
        ctk.CTkLabel(
            head, text="  Historique", image=self.icons["list"], compound="left",
            font=(FONT, 12, "bold"), text_color=MUTED
        ).pack(side="left")

        self.event_log = ctk.CTkTextbox(
            self.history_card, height=60, font=("DejaVu Sans Mono", 10),
            wrap="word", fg_color=TRACK, text_color=TEXT, corner_radius=8
        )
        self.event_log.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.event_log.configure(state="disabled")

        self.refresh_right_panel()

    def refresh_right_panel(self):
        """Place caméra et historique selon les cases cochées. Si les deux
        sont masqués, la colonne disparaît et les commandes prennent toute
        la largeur (plus de zone noire vide)."""
        show_cam = self.show_camera_var.get()
        show_hist = self.show_history_var.get()

        self.camera_card.pack_forget()
        self.history_card.pack_forget()

        if show_cam:
            self.camera_card.pack(
                fill="both", expand=not show_hist,
                pady=(0, 8) if show_hist else 0
            )
        if show_hist:
            self.history_card.pack(fill="both", expand=True)

        if show_cam or show_hist:
            self.right_panel.grid()
        else:
            self.right_panel.grid_remove()

    def destroy(self):
        """Arrête proprement les boucles after(), la caméra et l'UART."""
        if self._closing:
            return
        self._closing = True

        self.close_grid_window()
        for job in (self._camera_job, self._uart_job, self._power_press_job):
            if job is not None:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass

        try:
            self.stop_current_jog()
        except Exception:
            pass
        if getattr(self, "web", None) is not None:
            self.web.stop()
        if getattr(self, "camera", None) is not None:
            self.camera.stop()
        if getattr(self, "link", None) is not None:
            self.link.close()

        super().destroy()

    # --- LIAISON AVEC LE SLAVE (évènements du thread slave_link) ---
    def poll_link_events(self):
        """Affiche les évènements de la liaison (thread UART) toutes les 20 ms."""
        self._uart_job = None
        if self._closing:
            return
        try:
            while True:
                event = self.link.events.get_nowait()
                kind = event[0]
                if kind == "link":
                    self.set_uart_status(event[1], event[2])
                elif kind == "result":
                    self.on_command_result(*event[1:])
                elif kind == "done":
                    self.on_motion_done(*event[1:])
                elif kind == "event":
                    self.on_slave_event(event[1], event[2])
                elif kind == "status":
                    self.on_slave_status(*event[1:])
                elif kind == "firmware":
                    self.on_firmware(event[1], event[2])
                elif kind == "log":
                    self.log_event(event[1])
        except queue.Empty:
            pass

        if self.uart_online:
            text, color = self.link_status_text()
            if self.uart_status_label.cget("text") != text:
                self.uart_status_label.configure(text=text, text_color=color)

        self._uart_job = self.after(20, self.poll_link_events)

    def link_status_text(self):
        """Texte et couleur du voyant quand la liaison est établie."""
        link = self.link
        if self._stop_alarm:
            return "●  STOP NON CONFIRMÉ", DANGER
        if link.compatible is False:
            return "●  Firmware incompatible", DANGER
        state = link.remote_state or "?"
        if state == "FAULT":
            return f"●  Défaut {link.remote_fault or '?'}", DANGER
        parts = [SLAVE_STATE_LABELS.get(state, state)]
        color = OK
        if link.remote_homed is False:
            parts.append("sans origine")
            color = WARN
        elif link.remote_pos_um is not None:
            x, y = link.remote_pos_um
            parts.append(f"X {x / 1000:.3f}  Y {y / 1000:.3f}")
        if link.rtt_ms is not None:
            parts.append(f"{link.rtt_ms:.0f} ms")
        return "●  " + " · ".join(parts), color

    def set_uart_status(self, online, reason=None):
        """Met à jour l'indicateur et journalise uniquement les changements d'état."""
        previous = self.uart_online
        self.uart_online = online

        if online:
            self.uart_status_label.configure(text="●  Liaison OK", text_color=OK)
            if previous is None:
                self.log_event("Liaison : microcontrôleur détecté")
            elif previous is False:
                self.log_event("Liaison : communication rétablie")
        else:
            self.uart_status_label.configure(text="●  Liaison perdue", text_color=DANGER)
            if previous is not False:
                self.cancel_auto_moves("liaison perdue")
                # Le slave coupe lui-même le jog quand il ne reçoit plus
                # rien : on oublie le jog actif pour rester cohérent avec lui.
                if self._active_jog is not None:
                    self.log_event(f"JOG {self._active_jog} annulé (liaison perdue)")
                    self._active_jog = None
                detail = reason or "aucune réponse"
                self.log_event(
                    "ERREUR liaison : communication avec le microcontrôleur perdue — "
                    f"{detail}. Vérifier le branchement et la liaison série."
                )

    def on_command_result(self, name, ok, detail):
        if ok:
            if name == "STOP":
                self._stop_alarm = False
            # Le relâchement d'un jog est fréquent : pas de ligne par confirmation.
            if name.startswith(("MOVE", "HOME")):
                self.log_event(f"{name} en cours")
            elif name != "JOGSTOP":
                self.log_event(f"{name} confirmé")
        elif name == "STOP":
            # Le STOP a été renvoyé ~0,5 s sans confirmation : alarme visible
            # jusqu'au prochain STOP confirmé.
            self._stop_alarm = True
            self.uart_status_label.configure(text="●  STOP NON CONFIRMÉ", text_color=DANGER)
            self.log_event(f"ALARME : STOP non confirmé par le slave ({detail}) — "
                           "utiliser l'arrêt d'urgence matériel")
        else:
            code = detail.split(",")[-1] if detail else ""
            reason = SLAVE_NAK_LABELS.get(code, detail or "sans détail")
            if name.startswith("JOG "):
                # Le jog refusé n'est plus renvoyé : le bouton redevient libre.
                self._active_jog = None
            if name == self._seq_expected:
                self.fail_moves(f"refusé : {reason}")
            self.log_event(f"REFUSÉ : {name} — {reason}")

    def on_motion_done(self, name, ok, detail):
        if ok:
            self.log_event(f"{name} terminé")
        else:
            self.log_event(f"ATTENTION : {name} interrompu ({detail})")
        if name == self._seq_expected:
            self._seq_expected = None
            if not ok:
                self.fail_moves(f"interrompu ({detail})")
            elif self._seq_moves:
                self.send_next_move()
            else:
                self.finish_moves()

    def on_slave_status(self, state, jog, homed, fault):
        # Seuls les défauts sont journalisés ; le reste est dans le voyant.
        if state == "FAULT" and fault and fault != "LINK":
            self.log_event(f"DÉFAUT slave : {SLAVE_FAULT_LABELS.get(fault, fault)} — "
                           "appuyer sur HOME pour acquitter et refaire l'origine")

    def on_firmware(self, compatible, description):
        if compatible:
            self.log_event(f"Firmware : {description}")
        else:
            self.log_event(f"ERREUR firmware incompatible : {description}. "
                           "Mouvements bloqués : flasher le firmware du dépôt.")

    def on_slave_event(self, code, args=()):
        if code == "FAULT":
            return  # journalisé avec l'état (on_slave_status)
        messages = {
            "BOOT": "Slave : démarrage du microcontrôleur — prise d'origine nécessaire",
            "LINKLOST": "Slave : liaison perdue, mouvements arrêtés",
            "JOGTIMEOUT": "Slave : jog arrêté (plus de signal de maintien)",
            "SOFTLIMIT": "Slave : jog arrêté en bout de course",
        }
        self.log_event(messages.get(code, f"Slave : évènement {code} {','.join(args)}".strip()))

    # --- LOGIQUE CAMÉRA ---
    # La capture et la détection tournent dans vision.CameraWorker : la GUI
    # ne fait qu'afficher la dernière image, sans jamais bloquer.
    def schedule_camera(self, delay=50):
        """Programme le prochain rafraîchissement ; une seule boucle à la fois."""
        if self._camera_job is not None:
            try:
                self.after_cancel(self._camera_job)
            except Exception:
                pass
        self._camera_job = self.after(delay, self.refresh_video)

    def current_view_frame(self, snap):
        if self.gui_view == "mask" and snap["mask"] is not None:
            return snap["mask"]
        return snap["annotated"]

    def refresh_video(self):
        self._camera_job = None
        if self._closing:
            return

        snap = self.camera.snapshot()
        if snap["id"] != self._last_frame_id and snap["annotated"] is not None:
            self._last_frame_id = snap["id"]
            frame = self.current_view_frame(snap)
            enabled = self.camera.detection_enabled

            if self.show_camera_var.get():
                small = cv2.resize(frame, PREVIEW_SIZE, interpolation=cv2.INTER_AREA)
                draw_eye_banner(small, snap["eyes"], enabled)
                imgtk = bgr_to_ctk(small, PREVIEW_SIZE)
                self.video_label.imgtk = imgtk
                self.video_label.configure(image=imgtk, text="")

            if self._vision_win is not None and self._vision_win.winfo_exists():
                self.update_vision_preview(frame, snap["eyes"], enabled)
        elif self.camera.error and snap["annotated"] is None:
            self.video_label.configure(
                text="Caméra indisponible", image="", text_color=DANGER
            )

        # Réglages modifiés depuis la page web : on resynchronise les curseurs.
        if self._vision_win is not None and self._vision_win.winfo_exists():
            values = vision.get_params()
            if values != self._vision_values:
                self.sync_vision_controls(values)
        if self.detection_var.get() != self.camera.detection_enabled:
            self.detection_var.set(self.camera.detection_enabled)
        if self.current_mode == "oeil":
            self.update_calib_controls()

        self.schedule_camera(50)

    def update_camera_demand(self):
        """La capture ne tourne que si l'image est affichée quelque part
        (écran ou fenêtre de réglages) ou regardée depuis le web."""
        if getattr(self, "camera", None) is None:
            return  # appel pendant la construction de l'écran
        vision_open = self._vision_win is not None and self._vision_win.winfo_exists()
        self.camera.gui_active = (self.show_camera_var.get() or vision_open
                                  or self.current_mode == "oeil" or self._calib is not None)

    def on_detection_toggle(self):
        self.camera.detection_enabled = self.detection_var.get()
        self.log_event(
            "Détection des yeux " + ("activée" if self.camera.detection_enabled else "désactivée")
        )

    def toggle_camera_visibility(self):
        """Masque ou affiche le retour caméra."""
        if self.show_camera_var.get() and not self.camera.running:
            if not self.camera.start():
                self.show_camera_var.set(False)
                self.log_event(f"ERREUR : impossible de démarrer la caméra ({self.camera.error})")
        if self.show_camera_var.get():
            self.video_label.configure(text="Chargement…", image="", text_color=MUTED)
            self._last_frame_id = -1
        self.update_camera_demand()
        self.refresh_right_panel()

    # --- RÉGLAGES DE LA DÉTECTION (mêmes options que la page web) ---
    def open_vision_window(self):
        if self._vision_win is not None and self._vision_win.winfo_exists():
            self._vision_win.lift()
            return
        if not self.camera.running:
            self.camera.start()

        win = ctk.CTkToplevel(self)
        self._vision_win = win
        win.overrideredirect(True)
        win.configure(fg_color=BG)
        win.attributes("-topmost", True)
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        win.geometry(f"{sw}x{sh}+0+0")
        win.grid_columnconfigure(0, weight=0)
        win.grid_columnconfigure(1, weight=1)
        win.grid_rowconfigure(0, weight=1)

        # --- Colonne gauche : aperçu ---
        left = self.card(win)
        left.grid(row=0, column=0, sticky="nsew", padx=(10, 5), pady=10)

        ctk.CTkLabel(
            left, text="Détection des yeux", font=(FONT, 16, "bold"), text_color=TEXT
        ).pack(anchor="w", padx=14, pady=(10, 6))

        tabs = ctk.CTkFrame(left, fg_color=TRACK, corner_radius=10)
        tabs.pack(fill="x", padx=12, pady=(0, 8))
        tabs.grid_columnconfigure((0, 1), weight=1)
        self.vision_tab_annot = ctk.CTkButton(
            tabs, text="Flux annoté", height=30, corner_radius=8, font=(FONT, 12, "bold"),
            command=lambda: self.set_gui_view("annotated")
        )
        self.vision_tab_annot.grid(row=0, column=0, sticky="ew", padx=(4, 2), pady=4)
        self.vision_tab_mask = ctk.CTkButton(
            tabs, text="Masque binaire", height=30, corner_radius=8, font=(FONT, 12, "bold"),
            command=lambda: self.set_gui_view("mask")
        )
        self.vision_tab_mask.grid(row=0, column=1, sticky="ew", padx=(2, 4), pady=4)

        box = ctk.CTkFrame(left, width=352, height=264, fg_color="#000000", corner_radius=8)
        box.pack(padx=12)
        box.pack_propagate(False)
        self.vision_preview = ctk.CTkLabel(box, text="Chargement…", text_color=MUTED)
        self.vision_preview.pack(fill="both", expand=True)

        self.vision_eyes_label = ctk.CTkLabel(
            left, text="", font=(FONT, 12, "bold"), text_color=MUTED, wraplength=340
        )
        self.vision_eyes_label.pack(fill="x", padx=12, pady=(6, 0))

        ctk.CTkSwitch(
            left, text="Détection des yeux active", variable=self.detection_var,
            command=self.on_detection_toggle, font=(FONT, 12), text_color=TEXT,
            progress_color=ACCENT
        ).pack(anchor="w", padx=14, pady=(6, 10))

        # --- Colonne droite : curseurs ---
        right = self.card(win)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 10), pady=10)

        scroll = ctk.CTkScrollableFrame(
            right, fg_color="transparent",
            scrollbar_button_color=FIELD_HOVER, scrollbar_button_hover_color=DIM
        )
        scroll.pack(fill="both", expand=True, padx=(6, 2), pady=(8, 0))
        # Barre de défilement élargie pour le tactile.
        try:
            scroll._scrollbar.configure(width=22)
        except Exception:
            pass

        values = vision.get_params()
        self._vision_values = dict(values)
        self.vision_controls = {}
        current_group = None
        for name, spec in vision.PARAM_SPECS.items():
            if spec["group"] != current_group:
                current_group = spec["group"]
                ctk.CTkLabel(
                    scroll, text=current_group.upper(), font=(FONT, 11, "bold"),
                    text_color=ACCENT
                ).pack(anchor="w", padx=4, pady=(10, 2))

            row = ctk.CTkFrame(scroll, fg_color="transparent")
            row.pack(fill="x", padx=4, pady=2)

            if spec["type"] == "bool":
                var = ctk.BooleanVar(value=bool(values[name]))
                sw_ctl = ctk.CTkSwitch(
                    row, text=spec["label"], variable=var, font=(FONT, 12),
                    text_color=TEXT, progress_color=ACCENT,
                    command=lambda n=name, v=var: self.on_vision_param(n, v.get())
                )
                sw_ctl.pack(anchor="w", pady=2)
                self.vision_controls[name] = {"type": "bool", "var": var, "switch": sw_ctl}
                continue

            head = ctk.CTkFrame(row, fg_color="transparent")
            head.pack(fill="x")
            title = ctk.CTkLabel(head, text=spec["label"], font=(FONT, 12), text_color=TEXT)
            title.pack(side="left")
            val_label = ctk.CTkLabel(
                head, text=self.format_param(name, values[name]),
                font=("DejaVu Sans Mono", 12, "bold"), text_color=WARN
            )
            val_label.pack(side="right")

            steps = max(1, int(round((spec["max"] - spec["min"]) / spec["step"])))
            slider = ctk.CTkSlider(
                row, from_=spec["min"], to=spec["max"], number_of_steps=steps,
                height=22, button_length=6, progress_color=ACCENT,
                button_color=TEXT, button_hover_color="#FFFFFF",
                command=lambda v, n=name: self.on_vision_param(n, v)
            )
            slider.set(values[name])
            slider.pack(fill="x", pady=(2, 6))
            self.vision_controls[name] = {
                "type": spec["type"], "slider": slider, "label": val_label,
                "title": title,
            }

        self.update_vision_dependencies()

        bottom = ctk.CTkFrame(right, fg_color="transparent")
        bottom.pack(fill="x", padx=10, pady=10)
        self.vision_status = ctk.CTkLabel(bottom, text="", font=(FONT, 11), text_color=MUTED)
        self.vision_status.pack(side="top", anchor="w", pady=(0, 4))
        btn_opts = {"height": 38, "font": (FONT, 12, "bold"), "corner_radius": 10}
        ctk.CTkButton(
            bottom, text="Enregistrer", fg_color=OK, hover_color="#27AE60",
            text_color="#0B0D10", width=120, command=self.save_vision_params, **btn_opts
        ).pack(side="left")
        ctk.CTkButton(
            bottom, text="Défaut", fg_color=FIELD, hover_color=FIELD_HOVER,
            width=90, command=self.reset_vision_params, **btn_opts
        ).pack(side="left", padx=8)
        ctk.CTkButton(
            bottom, text="Fermer", fg_color=FIELD, hover_color=FIELD_HOVER,
            width=90, command=self.close_vision_window, **btn_opts
        ).pack(side="right")

        self.set_gui_view(self.gui_view)
        self.update_camera_demand()
        self._last_frame_id = -1

    def close_vision_window(self):
        win = self._vision_win
        self._vision_win = None
        if win is not None and win.winfo_exists():
            win.destroy()
        self.update_camera_demand()

    def set_gui_view(self, view):
        """Flux annoté ou masque binaire, sur l'aperçu et l'écran principal."""
        self.gui_view = view
        self._last_frame_id = -1
        if self._vision_win is None or not self._vision_win.winfo_exists():
            return
        for btn, active in ((self.vision_tab_annot, view != "mask"),
                            (self.vision_tab_mask, view == "mask")):
            if active:
                btn.configure(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", hover_color=FIELD_HOVER, text_color=MUTED)

    def update_vision_preview(self, frame, eyes, enabled):
        imgtk = bgr_to_ctk(frame, (352, 264))
        self.vision_preview.imgtk = imgtk
        self.vision_preview.configure(image=imgtk, text="")

        summary = vision.eyes_summary(eyes)
        if not enabled:
            text, color = "Détection désactivée", MUTED
        elif not summary["count"]:
            text, color = "Aucun œil dans la zone", MUTED
        else:
            b = summary["best"]
            state = "CENTRÉ" if b["centered"] else "À AJUSTER"
            text = (f"{summary['count']} œil/yeux — dx {b['dx']:+.1f} px, dy {b['dy']:+.1f} px, "
                    f"Ø {b['diameter_mm']:.2f} mm — {state}")
            color = OK if b["centered"] else DANGER
        self.vision_eyes_label.configure(text=f"{text}   ({self.camera.fps:.0f} img/s)", text_color=color)

    @staticmethod
    def format_param(name, value):
        spec = vision.PARAM_SPECS[name]
        if spec["type"] == "float":
            return f"{value:.2f}" if spec["step"] < 0.1 else f"{value:.1f}"
        return str(int(value))

    def on_vision_param(self, name, value):
        values = vision.update_params({name: value})
        self.sync_vision_controls(values)

    def sync_vision_controls(self, values):
        """Aligne curseurs et valeurs affichées (bornes, cercle intérieur
        toujours plus petit que l'extérieur, changements faits sur le web)."""
        self._vision_values = dict(values)
        for name, ctl in self.vision_controls.items():
            v = values[name]
            if ctl["type"] == "bool":
                if ctl["var"].get() != bool(v):
                    ctl["var"].set(bool(v))
            else:
                ctl["label"].configure(text=self.format_param(name, v))
                if abs(ctl["slider"].get() - v) > 1e-6:
                    ctl["slider"].set(v)
        self.update_vision_dependencies()

    def update_vision_dependencies(self):
        """Grise les réglages sans effet dans le mode choisi (couleur / sombre)."""
        enabled = vision.enabled_map(vision.get_params())
        for name, ctl in self.vision_controls.items():
            on = enabled[name]
            if ctl["type"] == "bool":
                ctl["switch"].configure(
                    state="normal" if on else "disabled",
                    text_color=TEXT if on else DIM,
                    progress_color=ACCENT if on else DIM
                )
            else:
                ctl["slider"].configure(state="normal" if on else "disabled",
                                        button_color=TEXT if on else DIM,
                                        progress_color=ACCENT if on else DIM)
                ctl["title"].configure(text_color=TEXT if on else DIM)
                ctl["label"].configure(text_color=WARN if on else DIM)

    def save_vision_params(self):
        try:
            vision.save_params()
            self.vision_status.configure(text="Réglages enregistrés", text_color=OK)
            self.log_event("Réglages de détection enregistrés")
        except OSError as exc:
            self.vision_status.configure(text=f"Erreur : {exc}", text_color=DANGER)

    def reset_vision_params(self):
        self.sync_vision_controls(vision.reset_params())
        self.vision_status.configure(text="Valeurs par défaut (non enregistrées)", text_color=WARN)

    # --- QR CODE VERS L'INTERFACE WEB ---
    def show_qr_code(self):
        if self._qr_win is not None and self._qr_win.winfo_exists():
            self._qr_win.destroy()
            self._qr_win = None
            return

        win = ctk.CTkToplevel(self)
        self._qr_win = win
        win.overrideredirect(True)
        win.configure(fg_color=CARD)
        win.attributes("-topmost", True)
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w, h = 340, min(420, sh - 20)
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

        def close(event=None):
            self._qr_win = None
            if win.winfo_exists():
                win.destroy()

        ctk.CTkLabel(
            win, text="Interface web", font=(FONT, 16, "bold"), text_color=TEXT
        ).pack(pady=(14, 6))

        ip = self.get_ip_address()
        if self.web is None or not self.web.running:
            reason = self.web.error if self.web is not None else "Flask non installé"
            ctk.CTkLabel(
                win, text=f"Serveur web non démarré :\n{reason}", font=(FONT, 12),
                text_color=DANGER, wraplength=w - 30
            ).pack(expand=True)
        elif ip == "Non connecté":
            ctk.CTkLabel(
                win, text="La machine n'est connectée à aucun réseau.", font=(FONT, 12),
                text_color=DANGER, wraplength=w - 30
            ).pack(expand=True)
        else:
            url = f"http://{ip}:{self.web.port}/"
            qr = make_qr_image(url, 250)
            ctk.CTkLabel(win, text="", image=qr).pack(pady=4)
            ctk.CTkLabel(win, text=url, font=(FONT, 13, "bold"), text_color=ACCENT).pack()
            ctk.CTkLabel(
                win, text="Le téléphone doit être sur le même réseau.",
                font=(FONT, 11), text_color=MUTED
            ).pack(pady=(2, 0))

        ctk.CTkButton(
            win, text="Fermer", height=36, font=(FONT, 13, "bold"),
            fg_color=FIELD, hover_color=FIELD_HOVER, corner_radius=10, command=close
        ).pack(side="bottom", fill="x", padx=20, pady=12)

    # --- GRILLE DES YEUX ---
    # Un bouton par œil (grille.py) : un appui envoie MOVE X puis MOVE Y,
    # le second après la fin du premier (EV,DONE). Position approximative.
    def open_grid_window(self):
        if self._grid_win is not None and self._grid_win.winfo_exists():
            self._grid_win.lift()
            return
        self.stop_current_jog()

        win = ctk.CTkToplevel(self)
        self._grid_win = win
        win.overrideredirect(True)
        win.configure(fg_color=BG)
        win.attributes("-topmost", True)
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        win.geometry(f"{sw}x{sh}+0+0")

        head = ctk.CTkFrame(win, fg_color=CARD, corner_radius=0, height=46)
        head.pack(fill="x")
        ctk.CTkLabel(
            head, text="Grille des yeux", font=(FONT, 15, "bold"), text_color=TEXT
        ).pack(side="left", padx=(12, 8), pady=4)
        ctk.CTkButton(
            head, text="Fermer", width=80, height=36, font=(FONT, 13, "bold"),
            fg_color=FIELD, hover_color=FIELD_HOVER, corner_radius=8,
            command=self.close_grid_window
        ).pack(side="right", padx=(4, 8), pady=4)
        ctk.CTkButton(
            head, text="  STOP", image=self.icons["stop"], compound="left",
            width=90, height=36, font=(FONT, 13, "bold"), corner_radius=8,
            fg_color=DANGER, hover_color=DANGER_HOVER, text_color="#FFFFFF",
            command=self.stop_machine
        ).pack(side="right", padx=4, pady=4)
        self._grid_status = ctk.CTkLabel(
            head, text="Choisir un œil", font=(FONT, 12), text_color=MUTED
        )
        self._grid_status.pack(side="left", padx=8)

        # Yeux dessinés sur un canevas, à leurs positions réelles étirées à
        # l'écran ; plus léger que 180 boutons sur la Pi.
        self._grid_canvas = tk.Canvas(win, bg=BG, highlightthickness=0, bd=0)
        self._grid_canvas.pack(fill="both", expand=True)
        self._grid_canvas.bind("<Configure>", lambda event: self.draw_grid_eyes())
        self._grid_canvas.bind("<Button-1>", self.on_grid_touch)

    def draw_grid_eyes(self):
        """Dessine les 180 yeux à l'échelle du canevas. Comme sur la machine,
        l'origine (œil 1,1) est en bas à gauche : Y croît vers le haut."""
        canvas = self._grid_canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 50 or height < 50:
            return
        canvas.delete("all")
        centers = {
            (col, lig): grille.position_oeil_mm(col, lig)
            for col in range(grille.NB_COLONNES) for lig in range(grille.NB_LIGNES)
        }
        xs = [x for x, _ in centers.values()]
        ys = [y for _, y in centers.values()]
        margin = 0.6  # en pas de grille, autour des yeux extrêmes
        left, bottom = 22, 18  # place des numéros de ligne / colonne
        span_x = max(xs) - min(xs) + 2 * margin * grille.PAS_X_MM
        span_y = max(ys) - min(ys) + 2 * margin * grille.PAS_Y_MM
        # Échelles X et Y séparées : la grille occupe tout l'écran.
        scale_x = (width - left - 4) / span_x
        scale_y = (height - bottom - 4) / span_y
        x0 = left - (min(xs) - margin * grille.PAS_X_MM) * scale_x
        y_top = max(ys) + margin * grille.PAS_Y_MM  # Y machine au bord haut
        radius = 0.42 * min(grille.PAS_X_MM * scale_x, grille.PAS_Y_MM * scale_y)

        self._grid_buttons = {}
        self._grid_centers_px = {}
        for (col, lig), (x, y) in centers.items():
            cx, cy = x0 + x * scale_x, 4 + (y_top - y) * scale_y
            self._grid_centers_px[(col, lig)] = (cx, cy)
            ring = canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                                      fill=FIELD, outline=DIM, width=2)
            pupil = canvas.create_oval(cx - radius * 0.38, cy - radius * 0.38,
                                       cx + radius * 0.38, cy + radius * 0.38,
                                       fill=DIM, outline="")
            self._grid_buttons[(col, lig)] = (ring, pupil)
            if lig == 0:
                canvas.create_text(cx, height - bottom / 2, text=str(col + 1), fill=MUTED,
                                   font=(FONT, 9, "bold"))
            if col == 0:
                canvas.create_text(left / 2, cy, text=str(lig + 1), fill=MUTED,
                                   font=(FONT, 9, "bold"))
        self._grid_pitch_px = (grille.PAS_X_MM * scale_x, grille.PAS_Y_MM * scale_y)
        self.refresh_grid_colors()

    def on_grid_touch(self, event):
        """Œil le plus proche du toucher, à moins d'un demi-pas."""
        best, best_d = None, None
        for key, (cx, cy) in self._grid_centers_px.items():
            d = (event.x - cx) ** 2 + (event.y - cy) ** 2
            if best_d is None or d < best_d:
                best, best_d = key, d
        if best is None:
            return
        cx, cy = self._grid_centers_px[best]
        px, py = self._grid_pitch_px
        if abs(event.x - cx) <= px / 2 and abs(event.y - cy) <= py / 2:
            self.grid_go(*best)

    def close_grid_window(self):
        win = self._grid_win
        self._grid_win = None
        self._grid_buttons = {}
        self._grid_centers_px = {}
        self._grid_canvas = None
        self._grid_status = None
        if win is not None and win.winfo_exists():
            win.destroy()

    def set_grid_status(self, text, color=MUTED):
        if self._grid_status is not None:
            self._grid_status.configure(text=text, text_color=color)

    def refresh_grid_colors(self):
        canvas = self._grid_canvas
        for key, (ring, pupil) in self._grid_buttons.items():
            if key == self._grid_target and self._seq_owner == "grid":
                fill, outline, center = ORANGE, ORANGE_HOVER, "#FFFFFF"
            elif key == self._grid_current:
                fill, outline, center = ACCENT, ACCENT_HOVER, "#FFFFFF"
            else:
                fill, outline, center = FIELD, DIM, DIM
            canvas.itemconfigure(ring, fill=fill, outline=outline)
            canvas.itemconfigure(pupil, fill=center)

    def grid_go(self, colonne, ligne):
        name = f"œil C{colonne + 1} L{ligne + 1}"
        link = self.link

        def refuse(text, color):
            # Grille fermée (mode « Décalage œil ») : le refus va dans l'historique.
            self.set_grid_status(text, color)
            if self._grid_win is None:
                self.log_event(f"REFUSÉ : {name} — {text}")

        if self._calib is not None:
            refuse("Calibration automatique en cours", WARN)
            return
        if self.moves_busy():
            refuse("Déplacement en cours, attendre ou STOP", WARN)
            return
        if not self.uart_online:
            refuse("Liaison avec le slave absente", DANGER)
            return
        if link.remote_homed is not True or link.remote_pos_um is None:
            refuse("Prise d'origine (HOME) à faire d'abord", DANGER)
            return
        if link.remote_state != "IDLE":
            state = SLAVE_STATE_LABELS.get(link.remote_state, link.remote_state)
            refuse(f"Slave occupé : {state}", WARN)
            return

        self.stop_current_jog()
        x, y = grille.position_oeil_mm(colonne, ligne)
        moves = grille.deplacements(link.remote_pos_um, (x, y))
        self._grid_target = (colonne, ligne)
        if not moves:
            self.grid_target_reached()
            return
        self.log_event(f"Grille : {name} (X {x:.3f}  Y {y:.3f} mm)")
        self.set_grid_status(f"Vers {name} : X {x:.3f}  Y {y:.3f} mm", WARN)
        self.run_moves("grid", moves, self.grid_target_reached, self.grid_moves_failed)
        self.refresh_grid_colors()

    def grid_target_reached(self):
        self._grid_current = self._grid_target
        col, lig = self._grid_target
        self.set_grid_status(f"Œil C{col + 1} L{lig + 1} sous la caméra", OK)
        self.log_event(f"Grille : œil C{col + 1} L{lig + 1} atteint")
        self.refresh_grid_colors()

    def grid_moves_failed(self, reason):
        self._grid_current = None  # position intermédiaire
        self.log_event(f"Grille : déplacement annulé ({reason})")
        self.set_grid_status(f"Déplacement annulé : {reason}", DANGER)
        self.refresh_grid_colors()

    # --- SUITE DE MOVE AUTOMATIQUES (grille, calibration) ---
    # Réutilise slave_link.move() : un MOVE à la fois, le suivant après son
    # EV,DONE ; refus, interruption, STOP ou perte de liaison -> on_fail.
    def moves_busy(self):
        return self._seq_owner is not None

    def run_moves(self, owner, moves, on_done, on_fail):
        self._seq_owner, self._seq_moves = owner, list(moves)
        self._seq_on_done, self._seq_on_fail = on_done, on_fail
        if self._seq_moves:
            self.send_next_move()
        else:
            self.finish_moves()

    def send_next_move(self):
        direction, micrometers = self._seq_moves.pop(0)
        self._seq_expected = f"MOVE {direction} {micrometers} µm"
        self.link.move(direction, micrometers)

    def finish_moves(self):
        callback = self._seq_on_done
        self._seq_owner = self._seq_expected = None
        self._seq_moves = []
        callback()

    def fail_moves(self, reason):
        if self._seq_owner is None:
            return
        callback = self._seq_on_fail
        self._seq_owner = self._seq_expected = None
        self._seq_moves = []
        callback(reason)

    def cancel_auto_moves(self, reason):
        """Arrête la grille ou la calibration en cours (STOP, liaison perdue...)."""
        if self._seq_owner is not None:
            self.fail_moves(reason)
        elif self._calib is not None:
            self.calibration_failed(reason)

    # --- CALIBRATION AUTOMATIQUE CAMÉRA -> ŒIL -> POINÇON ---
    # Étapes calculées par calibration.AutoCalibration ; ici : MOVE (suite
    # commune ci-dessus), attente d'une image prise après la fin des MOVE,
    # mesure de l'œil par vision.detect_eyes. Rien ne bloque la boucle Tk.
    CALIB_SETTLE_FRAMES = 3     # images à laisser passer après les MOVE
    CALIB_SETTLE_S = 0.25
    CALIB_TIMEOUT_S = 120

    def calibration_blocker(self):
        """(raison, None) si la calibration ne peut pas démarrer, sinon (None, œil)."""
        link = self.link
        if self._calib is not None:
            return "calibration en cours", None
        if not self.uart_online:
            return "liaison avec le slave absente", None
        if link.compatible is False:
            return "firmware incompatible", None
        if link.remote_homed is not True or link.remote_pos_um is None:
            return "prise d'origine (HOME) à faire d'abord", None
        if link.remote_state != "IDLE":
            return f"slave occupé ({SLAVE_STATE_LABELS.get(link.remote_state, link.remote_state)})", None
        if self.moves_busy() or self._active_jog is not None:
            return "déplacement en cours", None
        if not self.camera.running:
            return "caméra indisponible", None
        if not self.camera.detection_enabled:
            return "détection des yeux désactivée (interrupteur Yeux)", None
        snap = self.camera.snapshot()
        eye, reason = calibration.eye_status(snap["eyes"], vision.get_params()["zone_outer_radius"])
        if eye is None:
            return reason, None
        return None, eye

    def update_calib_controls(self):
        """Active « Centrer caméra » et « Calibration Auto » seulement si les conditions sont réunies."""
        if self._calib is not None:
            return
        reason, eye = self.calibration_blocker()
        ready = reason is None
        if ready != self._calib_ready:
            self._calib_ready = ready
            state = "normal" if ready else "disabled"
            self.btn_calib.configure(state=state)
            self.btn_center_cam.configure(state=state)
        if ready:
            dx, dy = eye["offset"]
            text, color = f"Prêt : 1 œil dans le cercle (écart {dx:+.0f} / {dy:+.0f} px)", OK
        else:
            text, color = f"Calibration indisponible : {reason}", MUTED
        if self.lbl_dep.cget("text") != text:
            self.lbl_dep.configure(text=text, text_color=color)

    def set_calib_status(self, text, color=MUTED):
        if len(text) > 72:
            text = text[:71] + "…"  # texte complet dans l'historique
        self.calib_status.configure(text=text, text_color=color)

    def select_punch(self, label):
        punch = next(k for k, v in grille.PUNCH_LABELS.items() if v == label)
        if self._calib is not None:
            # Le poinçon d'une calibration en cours ne change pas.
            self.punch_selector.set(grille.PUNCH_LABELS[self.current_punch])
            self.set_calib_status("Poinçon verrouillé pendant la calibration", WARN)
            return
        if punch != self.current_punch:
            self.current_punch = punch
            ox, oy = grille.PUNCH_OFFSETS_MM[punch]
            self.log_event(f"{label} sélectionné (décalage caméra : X {ox:+g} mm, Y {oy:+g} mm)")

    def start_center_camera(self):
        self.start_calibration(center_only=True)

    def start_calibration(self, center_only=False):
        reason, eye = self.calibration_blocker()
        if reason is not None:
            action_name = "Centrage" if center_only else "Calibration"
            self.set_calib_status(f"{action_name} impossible : {reason}", DANGER)
            return
        self.stop_current_jog()
        punch = None if center_only else self.current_punch
        self._calib = calibration.AutoCalibration(punch, vision.get_params()["px_per_mm"])
        self._calib_notes = 0
        self._calib_deadline = time.monotonic() + self.CALIB_TIMEOUT_S
        self._calib_ready = None
        dx, dy = eye["offset"]
        if center_only:
            self.log_event(f"Centrage caméra : démarrage, œil à {dx:+.1f} / {dy:+.1f} px du centre")
            self.btn_center_cam.configure(state="disabled", text="Centrage…")
            self.btn_calib.configure(state="disabled")
            self.lbl_dep.configure(text="Centrage caméra en cours : STOP pour interrompre", text_color=WARN)
        else:
            self.log_event(f"Calibration auto : démarrage, {grille.PUNCH_LABELS[punch]}, "
                           f"œil à {dx:+.1f} / {dy:+.1f} px du centre")
            self.btn_calib.configure(state="disabled", text="Calibration…")
            self.btn_center_cam.configure(state="disabled")
            self.lbl_dep.configure(text="Calibration en cours : STOP pour interrompre", text_color=WARN)
        self.update_camera_demand()
        self.handle_calib_action(self._calib.start(eye))
        self.after(500, self.calibration_watchdog)

    def handle_calib_action(self, action):
        cal = self._calib
        if cal is not None:
            for note in cal.log[self._calib_notes:]:
                self.log_event(f"Calibration auto : {note}")
            self._calib_notes = len(cal.log)
        kind = action[0]
        if kind == "move":
            moves, description = action[1], action[2]
            detail = ", ".join(f"{d} {um} µm" for d, um in moves) or "aucun"
            self.log_event(f"Calibration auto : {description} ({detail})")
            self.set_calib_status(f"Calibration : {description}…", WARN)
            self.run_moves("calib", moves, self.calibration_moves_done, self.calibration_failed)
        elif kind == "done":
            self.calibration_succeeded(action[1])
        else:
            self.calibration_failed(action[1])

    def calibration_moves_done(self):
        cal = self._calib
        if cal is None:
            return
        if cal.phase == "offset":
            # Poinçon en place : plus rien à mesurer.
            self.handle_calib_action(cal.measure(None))
            return
        # Mesure sur une image prise après l'arrêt complet des axes.
        min_id = self.camera.snapshot()["id"] + self.CALIB_SETTLE_FRAMES
        self._calib_wait = (min_id, time.monotonic() + self.CALIB_SETTLE_S)
        self.after(50, self.poll_calibration_frame)

    def poll_calibration_frame(self):
        if self._calib is None or self._calib_wait is None:
            return
        min_id, not_before = self._calib_wait
        snap = self.camera.snapshot()
        if snap["id"] < min_id or time.monotonic() < not_before:
            self.after(50, self.poll_calibration_frame)
            return
        self._calib_wait = None
        eye, reason = calibration.eye_status(snap["eyes"], vision.get_params()["zone_outer_radius"])
        if eye is None:
            self.calibration_failed(f"perte de détection : {reason}")
            return
        self.handle_calib_action(self._calib.measure(eye))

    def calibration_watchdog(self):
        if self._calib is None or self._closing:
            return
        if time.monotonic() > self._calib_deadline:
            self.link.stop()
            self.cancel_auto_moves(f"durée maximale dépassée ({self.CALIB_TIMEOUT_S} s), axes arrêtés")
            return
        self.after(500, self.calibration_watchdog)

    def end_calibration(self):
        self._calib = None
        self._calib_wait = None
        self._calib_ready = None
        self.btn_calib.configure(text="Calibration Auto")
        self.btn_center_cam.configure(text="Centrer caméra")
        self.update_camera_demand()

    def calibration_failed(self, reason):
        if self._calib is None:
            return
        self.end_calibration()
        self.log_event(f"Calibration auto : ÉCHEC — {reason}")
        self.set_calib_status(f"Échec de la calibration : {reason}", DANGER)

    def calibration_succeeded(self, summary):
        self.end_calibration()
        ex, ey = summary["final_error_px"]
        cx, cy = summary["center_um"]
        if summary["punch"] is None:
            text = (f"Œil centré sous la caméra. Erreur finale {ex:+.2f} / {ey:+.2f} px ; "
                    f"centrage X {cx / 1000:+.3f} Y {cy / 1000:+.3f} mm ({summary['iterations']} itér.)")
            self.log_event(f"Centrage caméra : {text}")
            self.set_calib_status(f"Œil centré sous la caméra, erreur {ex:+.2f} / {ey:+.2f} px", OK)
            return
        self._grid_current = None  # l'œil est maintenant sous le poinçon
        ox, oy = summary["offset_um"]
        text = (f"Calibration réussie : {summary['punch_label']} sur l'œil. "
                f"Erreur finale {ex:+.2f} / {ey:+.2f} px ; centrage X {cx / 1000:+.3f} "
                f"Y {cy / 1000:+.3f} mm ({summary['iterations']} itér.) ; "
                f"décalage X {ox / 1000:+g} Y {oy / 1000:+g} mm")
        self.log_event(f"Calibration auto : {text}")
        self.set_calib_status(f"Réussie : {summary['punch_label']} sur l'œil, erreur "
                              f"{ex:+.2f} / {ey:+.2f} px", OK)

    def home_machine(self):
        self.stop_current_jog()
        self.cancel_auto_moves("HOME demandé")
        fault = self.link.remote_fault
        if self.link.remote_state == "FAULT" and fault not in (None, "LINK"):
            # Après un défaut, la position n'est plus fiable : HOME acquitte
            # le défaut puis refait la prise d'origine.
            self.link.reset()
            self.log_event(f"Acquittement du défaut {fault}")
        self.link.home()
        self.log_event("HOME envoyé")

    def stop_machine(self):
        # Prioritaire : passe devant toute autre commande et est renvoyé
        # jusqu'à confirmation (voir slave_link.SlaveLink.stop).
        self._active_jog = None
        self.cancel_auto_moves("STOP")
        self.link.stop()
        self.log_event("STOP envoyé")

    # --- BOUTON D'ALIMENTATION ---
    def power_button_press(self, event=None):
        """Démarre le délai d'appui long (1,5 s)."""
        if self._power_press_job is not None:
            try:
                self.after_cancel(self._power_press_job)
            except Exception:
                pass
        self._power_long_press_fired = False
        self._power_press_job = self.after(1500, self.show_shutdown_confirmation)
        return "break"

    def power_button_release(self, event=None):
        """Appui court : veille. Appui long : ne fait rien de plus au relâchement."""
        if self._power_press_job is not None:
            try:
                self.after_cancel(self._power_press_job)
            except Exception:
                pass
            self._power_press_job = None

            # Le délai n'a pas expiré : c'était un appui court.
            self.sleep_screen()
        # Si le délai a expiré, la fenêtre de confirmation est déjà ouverte.
        return "break"

    def sleep_screen(self):
        """Affiche un écran noir tactile au premier plan, réveillable par un toucher."""
        if self._screen_sleep_overlay is not None:
            return

        overlay = ctk.CTkToplevel(self)
        overlay.overrideredirect(True)
        overlay.configure(fg_color="#000000")
        overlay.attributes("-topmost", True)
        sw = overlay.winfo_screenwidth()
        sh = overlay.winfo_screenheight()
        overlay.geometry(f"{sw}x{sh}+0+0")
        overlay.configure(cursor="none")

        # Un bouton noir plein écran reçoit le toucher de façon fiable ; un bind
        # posé seulement sur un CTkFrame ne reçoit pas toujours les clics enfants.
        wake_button = ctk.CTkButton(
            overlay, text=" ", fg_color="#000000", hover_color="#000000",
            border_width=0, corner_radius=0, command=self.wake_screen
        )
        wake_button.place(x=0, y=0, relwidth=1, relheight=1)
        overlay.bind("<Escape>", self.wake_screen)
        overlay.update_idletasks()
        overlay.lift()
        self._screen_sleep_overlay = overlay
        self._screen_sleep_button = wake_button

    def wake_screen(self, event=None):
        overlay = self._screen_sleep_overlay
        self._screen_sleep_overlay = None
        if overlay is not None:
            try:
                overlay.grab_release()
            except Exception:
                pass
            overlay.destroy()
        self._screen_sleep_button = None
        self.lift()
        return "break"

    def show_shutdown_confirmation(self):
        self._power_press_job = None
        self._power_long_press_fired = True
        self.confirm_system_action("shutdown")

    def confirm_system_action(self, action):
        """Fenêtre de confirmation pour l'extinction ou le redémarrage."""
        if self._power_dialog is not None and self._power_dialog.winfo_exists():
            self._power_dialog.destroy()

        if action == "reboot":
            title = "Redémarrer la machine ?"
            detail = "La Raspberry Pi va redémarrer. L'interface sera de retour dans une minute environ."
            confirm_text = "Redémarrer"
            confirm_color, confirm_hover = ACCENT, ACCENT_HOVER
        else:
            title = "Éteindre la machine ?"
            detail = "La Raspberry Pi va s'arrêter proprement."
            confirm_text = "Éteindre"
            confirm_color, confirm_hover = DANGER, DANGER_HOVER

        dialog = ctk.CTkToplevel(self)
        self._power_dialog = dialog
        dialog.title(title)
        dialog.overrideredirect(True)  # Pas de barre de titre qui décale la fenêtre.
        dialog.configure(fg_color=CARD)
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)

        # Taille limitée à la résolution réelle et centrage sur l'écran actif.
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        width = max(280, min(440, sw - 24))
        height = max(170, min(210, sh - 24))
        x = max(0, (sw - width) // 2)
        y = max(0, (sh - height) // 2)
        dialog.geometry(f"{width}x{height}+{x}+{y}")

        ctk.CTkLabel(
            dialog, text=title,
            font=(FONT, 19, "bold"), text_color=TEXT
        ).pack(pady=(22, 8))
        ctk.CTkLabel(
            dialog, text=detail,
            font=(FONT, 12), text_color=MUTED,
            wraplength=width - 40
        ).pack(pady=(0, 16))

        def close():
            self._power_dialog = None
            try:
                dialog.grab_release()
            except Exception:
                pass
            dialog.destroy()

        buttons = ctk.CTkFrame(dialog, fg_color="transparent")
        buttons.pack(fill="x", side="bottom", padx=20, pady=(0, 18))
        ctk.CTkButton(
            buttons, text="Annuler", height=42, font=(FONT, 13, "bold"),
            fg_color=FIELD, hover_color=FIELD_HOVER, corner_radius=10,
            command=close
        ).pack(side="left", expand=True, fill="x", padx=(0, 8))
        ctk.CTkButton(
            buttons, text=confirm_text, height=42, font=(FONT, 13, "bold"),
            fg_color=confirm_color, hover_color=confirm_hover, corner_radius=10,
            command=lambda: self.run_system_action(action, dialog)
        ).pack(side="right", expand=True, fill="x", padx=(8, 0))

        dialog.update_idletasks()
        dialog.lift()
        dialog.focus_force()
        try:
            dialog.grab_set()
        except Exception:
            pass

    def run_system_action(self, action, dialog=None):
        """Demande l'arrêt ou le redémarrage du système puis ferme l'interface."""
        # La fenêtre de confirmation suffit : un messagebox natif supplémentaire
        # pouvait s'ouvrir derrière les fenêtres "topmost" et bloquer l'écran.
        if dialog is not None:
            self._power_dialog = None
            try:
                dialog.grab_release()
                dialog.destroy()
            except Exception:
                pass

        # L'origine ne doit pas survivre à l'interface : au redémarrage, une
        # nouvelle prise d'origine sera exigée (UNHOME, drivers coupés).
        self.stop_current_jog()
        self.cancel_auto_moves("arrêt de la machine")
        if self.link.forget_home():
            self.log_event("Origine du slave effacée")
        else:
            self.log_event("ATTENTION : effacement de l'origine non confirmé par le slave")

        if action == "reboot":
            command = ["/usr/bin/sudo", "-n", "/sbin/reboot"]
            label = "redémarrage"
        else:
            command = ["/usr/bin/sudo", "-n", "/sbin/shutdown", "-h", "now"]
            label = "arrêt"

        # On vérifie le résultat avant de fermer la GUI : si sudo demande un mot
        # de passe, l'interface reste ouverte au lieu de laisser un écran vide.
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=10
            )
            ok = result.returncode == 0
            detail = (result.stderr or result.stdout).strip()
        except Exception as exc:
            ok = False
            detail = str(exc)

        if ok:
            self.destroy()
        else:
            self.log_event(f"ERREUR : {label} système impossible ({detail})")

    # --- LOGIQUE INTERFACE EXISTANTE ---
    def log_event(self, message):
        from datetime import datetime

        line = f"[{datetime.now():%H:%M:%S}] {message}"
        # flush : sinon les lignes restent en mémoire et n'arrivent pas tout de
        # suite dans le journal du service (journalctl -u cnc_kiosk).
        print(line, flush=True)

        if hasattr(self, "event_log"):
            self.event_log.configure(state="normal")
            self.event_log.insert("end", line + "\n")
            self.event_log.see("end")

            # Conserve les 100 dernières lignes.
            lines = int(self.event_log.index("end-1c").split(".")[0])
            if lines > 100:
                self.event_log.delete("1.0", f"{lines - 100}.0")

            self.event_log.configure(state="disabled")

    def bind_direction_events(self, button, direction):
        bind_button_parts(
            button, "<ButtonPress-1>",
            lambda event, d=direction: self.direction_press(d, event)
        )

    def direction_press(self, direction, event=None):
        if getattr(self, "current_mode", "jog") != "jog":
            return "break"

        if self._active_jog == direction:
            # Press parasite apres un release parasite (doigt qui traverse les
            # sous-widgets internes du CTkButton) : annule le stop differe.
            if self._jog_stop_job is not None:
                self.after_cancel(self._jog_stop_job)
                self._jog_stop_job = None
            return "break"
        if self._calib is not None:
            self.log_event("REFUSÉ : jog pendant la calibration automatique (STOP pour l'arrêter)")
            return "break"

        # Une seule direction active à la fois. Le thread de liaison renvoie
        # JOG toutes les 100 ms tant que le bouton est maintenu.
        self._active_jog = direction
        self.link.jog_start(direction)
        self.log_event(f"JOG {direction} démarré")
        return "break"

    def direction_release(self, event=None):
        if self._active_jog is None:
            return
        # Tactile : le doigt genere des paires release/press parasites quand il
        # traverse canvas/text_label. On differe le vrai stop ; si un press
        # arrive dans la fenetre, direction_press annule ce stop.
        if self._jog_stop_job is not None:
            self.after_cancel(self._jog_stop_job)
        self._jog_stop_job = self.after(50, self._do_jog_stop)

    def _do_jog_stop(self):
        self._jog_stop_job = None
        self.stop_current_jog()

    def stop_current_jog(self):
        if self._active_jog is not None:
            direction = self._active_jog
            self._active_jog = None
            self.link.jog_stop()
            self.log_event(f"JOG {direction} arrêté")

    def direction_button_action(self, direction):
        """Envoie un déplacement ponctuel, distance exprimée en mm."""
        if self._calib is not None:
            self.log_event("REFUSÉ : déplacement pendant la calibration automatique")
            return
        if getattr(self, "current_mode", "jog") == "oeil":
            self.eye_step(direction)
            return
        if getattr(self, "current_mode", "jog") != "pas":
            return

        steps_mm = {
            "10 µm": 0.01,
            "100 µm": 0.1,
            "10 mm": 10.0,
        }

        distance = steps_mm.get(self.current_step)
        if distance is None:
            self.log_event(f"Pas inconnu : {self.current_step}")
            return

        if direction not in ("X+", "X-", "Y+", "Y-"):
            self.log_event(f"Direction invalide : {direction}")
            return

        # Arrête d'abord un éventuel mouvement Jog continu.
        self.stop_current_jog()

        # Distance transmise en micromètres entiers (pas de décimales à
        # décoder côté microcontrôleur).
        micrometers = int(round(distance * 1000))
        self.link.move(direction, micrometers)
        self.log_event(f"MOVE {direction} {distance:g} mm envoyé")

    def eye_step(self, direction):
        """Mode « Décalage œil » : va à l'œil voisin. Sur un œil de la grille,
        vise la position exacte du voisin (pas de dérive d'arrondi) ; hors
        grille, avance d'un pas de grille."""
        self.stop_current_jog()
        pos = self.link.remote_pos_um
        current = grille.oeil_le_plus_proche(pos) if pos is not None else None
        if current is None:
            micrometers = grille.pas_um(direction)
            self.link.move(direction, micrometers)
            self.log_event(f"MOVE {direction} {micrometers / 1000:g} mm envoyé (1 pas de grille)")
            return
        target = grille.voisin(*current, direction)
        if target is None:
            self.log_event(f"Décalage œil : bord de la grille "
                           f"(œil C{current[0] + 1} L{current[1] + 1})")
            return
        self.grid_go(*target)

    def toggle_history_visibility(self):
        """Affiche ou masque l'historique des commandes."""
        self.refresh_right_panel()

    def set_mode_buttons(self, active):
        for btn in (self.btn_jog, self.btn_pas, self.btn_oeil):
            if btn is active:
                btn.configure(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", hover_color=FIELD_HOVER, text_color=MUTED)

    def disable_step_buttons(self):
        self.lbl_step.configure(text_color=DIM)
        for btn in self.step_buttons.values():
            btn.configure(state="disabled", fg_color="transparent", text_color_disabled=DIM)

    def show_mode_row(self, eye_mode):
        """Ligne sous les flèches : « Avance » ou poinçon + calibration."""
        hide, show = (self.step_row, self.eye_row) if eye_mode else (self.eye_row, self.step_row)
        hide.pack_forget()
        show.pack(fill="x", padx=12, pady=(0, 2) if eye_mode else (4, 6), before=self.actions_row)

    def set_jog_mode(self):
        if self._calib is not None:
            self.stop_machine()  # quitter le mode arrête la calibration
        self.current_mode = "jog"
        self.set_mode_buttons(self.btn_jog)
        self.lbl_dep.configure(text="Maintenir une flèche pour déplacer en continu", text_color=MUTED)
        self.disable_step_buttons()
        self.show_mode_row(False)
        self.update_camera_demand()

    def set_oeil_mode(self):
        self.stop_current_jog()
        self.current_mode = "oeil"
        self.set_mode_buttons(self.btn_oeil)
        self.lbl_dep.configure(
            text=f"Chaque appui passe à l'œil voisin (X {grille.PAS_X_MM:g} mm, "
                 f"Y {grille.PAS_Y_MM:g} mm)", text_color=MUTED
        )
        self.disable_step_buttons()
        self.show_mode_row(True)
        self.update_camera_demand()

    def set_pas_mode(self):
        if self._calib is not None:
            self.stop_machine()
        self.stop_current_jog()
        self.current_mode = "pas"
        self.set_mode_buttons(self.btn_pas)
        self.show_mode_row(False)
        self.update_camera_demand()
        self.lbl_dep.configure(text="Chaque appui déplace de l'avance choisie", text_color=MUTED)
        self.lbl_step.configure(text_color=MUTED)
        for btn in self.step_buttons.values():
            btn.configure(state="normal")
        self.select_step(self.current_step)

    def select_step(self, step_val):
        self.current_step = step_val
        for step, btn in self.step_buttons.items():
            if step == step_val:
                btn.configure(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", hover_color=FIELD_HOVER, text_color=TEXT)

    def open_options_window(self):
        # Une seule fenêtre : plusieurs appuis ouvraient des fenêtres empilées.
        if self._options_win is not None and self._options_win.winfo_exists():
            self._options_win.lift()
            return

        options_win = ctk.CTkToplevel(self)
        self._options_win = options_win
        options_win.title("Paramètres")
        options_win.overrideredirect(True)
        options_win.configure(fg_color=CARD)
        options_win.attributes("-topmost", True)

        sw = self.winfo_screenwidth()
        w, h = 600, 470
        options_win.geometry(f"{w}x{h}+{(sw-w)//2}+5")

        # grab_set() échoue ("window not viewable") si la fenêtre n'est pas
        # encore affichée : on le pose une fois la fenêtre visible.
        def grab_when_visible():
            try:
                if options_win.winfo_exists():
                    options_win.lift()
                    options_win.grab_set()
            except Exception:
                pass
        options_win.after(150, grab_when_visible)

        ip_addr = self.get_ip_address()
        head = ctk.CTkFrame(options_win, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(14, 8))
        ctk.CTkLabel(
            head, text="  Paramètres", image=self.icons["gear"], compound="left",
            font=(FONT, 16, "bold"), text_color=TEXT
        ).pack(side="left")
        ctk.CTkLabel(
            head, text=f"IP : {ip_addr}", font=(FONT, 13), text_color=ACCENT
        ).pack(side="right")

        chk_opts = {
            "font": (FONT, 13), "text_color": TEXT,
            "fg_color": ACCENT, "hover_color": ACCENT_HOVER,
            "checkmark_color": "#FFFFFF", "border_color": DIM,
        }
        self.chk_history = ctk.CTkCheckBox(
            options_win,
            text="Afficher l'historique des commandes",
            variable=self.show_history_var,
            command=self.toggle_history_visibility,
            **chk_opts
        )
        self.chk_history.pack(anchor="w", padx=30, pady=(0, 8))

        self.chk_camera = ctk.CTkCheckBox(
            options_win,
            text="Afficher le retour caméra",
            variable=self.show_camera_var,
            command=self.toggle_camera_visibility,
            **chk_opts
        )
        self.chk_camera.pack(anchor="w", padx=30, pady=(0, 8))

        wifi_frame = ctk.CTkFrame(options_win, fg_color=TRACK, corner_radius=10)
        wifi_frame.pack(fill="x", padx=24, pady=2)

        entry_opts = {
            "height": 32, "font": (FONT, 12), "fg_color": FIELD,
            "border_color": CARD_BORDER, "text_color": TEXT,
        }
        self.ssid_entry = ctk.CTkEntry(wifi_frame, placeholder_text="Réseau Wi-Fi (SSID)", width=220, **entry_opts)
        self.ssid_entry.grid(row=0, column=0, padx=(10, 5), pady=10)
        self.ssid_entry.bind("<Button-1>", lambda e: self.open_keyboard(options_win, self.ssid_entry))

        self.pwd_entry = ctk.CTkEntry(wifi_frame, placeholder_text="Mot de passe", width=220, show="*", **entry_opts)
        self.pwd_entry.grid(row=0, column=1, padx=5, pady=10)
        self.pwd_entry.bind("<Button-1>", lambda e: self.open_keyboard(options_win, self.pwd_entry))

        self.btn_show_pwd = ctk.CTkButton(
            wifi_frame, text="Voir", width=60, height=32, font=(FONT, 12),
            fg_color=FIELD, hover_color=FIELD_HOVER, command=self.toggle_pwd_visibility
        )
        self.btn_show_pwd.grid(row=0, column=2, padx=(0, 10), pady=10)

        self.lbl_wifi_status = ctk.CTkLabel(wifi_frame, text="", font=(FONT, 12), text_color=DANGER)
        self.lbl_wifi_status.grid(row=1, column=0, columnspan=3, pady=(0, 4))

        # --- Offsets caméra → poinçons -----------------------------------
        punch_frame = ctk.CTkFrame(options_win, fg_color=TRACK, corner_radius=10)
        punch_frame.pack(fill="x", padx=24, pady=(10, 2))
        ctk.CTkLabel(
            punch_frame, text="Offsets caméra → poinçons (mm)",
            font=(FONT, 12, "bold"), text_color=MUTED
        ).grid(row=0, column=0, columnspan=5, padx=10, pady=(8, 2), sticky="w")

        self.punch_entries = {}
        for i, punch in enumerate(("2.5", "2.0")):
            ox, oy = grille.PUNCH_OFFSETS_MM[punch]
            ctk.CTkLabel(
                punch_frame, text=grille.PUNCH_LABELS[punch],
                font=(FONT, 12), text_color=TEXT, width=130, anchor="w"
            ).grid(row=1 + i, column=0, padx=(10, 5), pady=6, sticky="w")
            ctk.CTkLabel(punch_frame, text="X", font=(FONT, 12), text_color=MUTED).grid(
                row=1 + i, column=1, padx=(0, 4))
            ex = ctk.CTkEntry(punch_frame, width=90, **entry_opts)
            ex.insert(0, f"{ox:g}")
            ex.grid(row=1 + i, column=2, padx=(0, 10), pady=6)
            ex.bind("<Button-1>", lambda e, w=ex: self.open_keyboard(options_win, w))
            ctk.CTkLabel(punch_frame, text="Y", font=(FONT, 12), text_color=MUTED).grid(
                row=1 + i, column=3, padx=(0, 4))
            ey = ctk.CTkEntry(punch_frame, width=90, **entry_opts)
            ey.insert(0, f"{oy:g}")
            ey.grid(row=1 + i, column=4, padx=(0, 10), pady=6)
            ey.bind("<Button-1>", lambda e, w=ey: self.open_keyboard(options_win, w))
            self.punch_entries[punch] = (ex, ey)

        ctk.CTkButton(
            punch_frame, text="Enregistrer", font=(FONT, 12, "bold"),
            height=30, width=120, fg_color=OK, hover_color="#27AE60",
            text_color="#0B0D10", corner_radius=8,
            command=self.save_punch_offsets
        ).grid(row=3, column=0, columnspan=3, padx=10, pady=(2, 8), sticky="w")
        self.lbl_punch_status = ctk.CTkLabel(
            punch_frame, text="", font=(FONT, 11), text_color=MUTED)
        self.lbl_punch_status.grid(row=3, column=3, columnspan=2, pady=(2, 8), sticky="w")

        bottom_frame = ctk.CTkFrame(options_win, fg_color="transparent")
        bottom_frame.pack(fill="x", side="bottom", padx=24, pady=14)

        ctk.CTkButton(
            bottom_frame, text="Connecter", font=(FONT, 13, "bold"), height=38, width=160,
            fg_color=OK, hover_color="#27AE60", text_color="#0B0D10", corner_radius=10,
            command=self.connect_wifi
        ).pack(side="left")
        ctk.CTkButton(
            bottom_frame, text="Fermer", font=(FONT, 13, "bold"), height=38, width=160,
            fg_color=FIELD, hover_color=FIELD_HOVER, corner_radius=10,
            command=self.close_options_window
        ).pack(side="right")

    def close_options_window(self):
        win = self._options_win
        self._options_win = None
        self._keyboard = None
        if win is not None and win.winfo_exists():
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

    def open_keyboard(self, parent, entry):
        """Ouvre un seul clavier virtuel et le redirige vers le champ touché."""
        if self._keyboard is not None and self._keyboard.winfo_exists():
            self._keyboard.target = entry
            self._keyboard.lift()
            return
        self._keyboard = VirtualKeyboard(parent, entry)

    def toggle_pwd_visibility(self):
        if self.pwd_entry.cget("show") == "*":
            self.pwd_entry.configure(show="")
            self.btn_show_pwd.configure(text="Cacher")
        else:
            self.pwd_entry.configure(show="*")
            self.btn_show_pwd.configure(text="Voir")

    def save_punch_offsets(self):
        """Lit les 4 champs, met à jour grille.PUNCH_OFFSETS_MM et persiste."""
        new_values = {}
        for punch, (ex, ey) in self.punch_entries.items():
            try:
                new_values[punch] = (
                    float(ex.get().replace(",", ".")),
                    float(ey.get().replace(",", ".")))
            except ValueError:
                self.lbl_punch_status.configure(
                    text=f"{grille.PUNCH_LABELS[punch]} : valeur invalide",
                    text_color=DANGER)
                return
        for punch, (x, y) in new_values.items():
            grille.set_punch_offset(punch, x, y)
        try:
            grille.save_punch_offsets()
            self.lbl_punch_status.configure(text="Enregistré", text_color=OK)
        except OSError as exc:
            self.lbl_punch_status.configure(
                text=f"Erreur fichier : {exc}", text_color=DANGER)

    def get_ip_address(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "Non connecté"

    def connect_wifi(self):
        ssid = self.ssid_entry.get().strip()
        pwd = self.pwd_entry.get()
        if not ssid:
            self.lbl_wifi_status.configure(text="Entrez un SSID", text_color=DANGER)
            return
        if self._wifi_thread is not None and self._wifi_thread.is_alive():
            return

        self.lbl_wifi_status.configure(text="Recherche et connexion…", text_color=WARN)

        # nmcli peut prendre plusieurs dizaines de secondes : exécuté dans un
        # thread pour ne pas figer la GUI (heartbeat UART, arrêt du jog, STOP).
        def worker():
            try:
                subprocess.run(
                    ["sudo", "-n", "nmcli", "dev", "wifi", "rescan"],
                    capture_output=True, timeout=15
                )
                cmd = ["sudo", "-n", "nmcli", "dev", "wifi", "connect", ssid]
                if pwd:
                    cmd += ["password", pwd]
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                self._wifi_result = (
                    result.returncode == 0,
                    (result.stderr or result.stdout).strip()
                )
            except subprocess.TimeoutExpired:
                self._wifi_result = (False, "délai dépassé")
            except Exception as exc:
                self._wifi_result = (False, str(exc))

        self._wifi_result = None
        self._wifi_thread = threading.Thread(target=worker, daemon=True)
        self._wifi_thread.start()
        self.after(200, self.poll_wifi_result)

    def poll_wifi_result(self):
        """Récupère le résultat du thread Wi-Fi depuis le thread Tkinter."""
        if self._closing:
            return
        if self._wifi_result is None:
            self.after(200, self.poll_wifi_result)
            return

        ok, detail = self._wifi_result
        self._wifi_result = None
        if ok:
            self.log_event("Wi-Fi connecté")
        else:
            self.log_event(f"Échec connexion Wi-Fi : {detail}")

        label = getattr(self, "lbl_wifi_status", None)
        if label is not None and label.winfo_exists():
            if ok:
                label.configure(text="Connecté", text_color=OK)
            else:
                label.configure(text="Échec : vérifiez le SSID et le mot de passe", text_color=DANGER)

if __name__ == "__main__":
    app = CNCInterface()
    app.mainloop()
