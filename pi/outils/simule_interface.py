"""Simule l'interface de la Pi sur PC et capture une PNG par vue.

Patches :
- overrideredirect(False) + geometry 800x480 (l'ecran reel de la Pi).
- Picamera2 absent : l'apercu affiche "camera indisponible".
- Port serie absent : la barre du haut affiche "Liaison perdue".

Sortie : docs/screens/*.png
"""

import os
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
pi_root = os.path.dirname(here)
repo_root = os.path.dirname(pi_root)
sys.path.insert(0, pi_root)

out_dir = os.path.join(repo_root, "docs", "screens")
os.makedirs(out_dir, exist_ok=True)

import gui_cnc  # noqa: E402
from PIL import ImageGrab  # noqa: E402


def grab(win, name):
    if win is None or not win.winfo_exists():
        print(f"  (saute {name} : fenetre absente)")
        return
    try:
        try:
            win.attributes("-topmost", True)
        except Exception:
            pass
        win.lift()
        try:
            win.focus_force()
        except Exception:
            pass
        win.update_idletasks()
        win.update()
        time.sleep(0.6)
        win.update()
        x = win.winfo_rootx()
        y = win.winfo_rooty()
        w = win.winfo_width()
        h = win.winfo_height()
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        path = os.path.join(out_dir, f"{name}.png")
        img.save(path)
        print(f"  -> {name}.png ({w}x{h})")
        try:
            win.attributes("-topmost", False)
        except Exception:
            pass
    except Exception as exc:
        print(f"  ERREUR {name} : {exc}")


def main():
    original_init = gui_cnc.CNCInterface.__init__

    def patched_init(self):
        original_init(self)
        try:
            self.overrideredirect(False)
        except Exception:
            pass
        self.geometry("800x480+40+40")

    gui_cnc.CNCInterface.__init__ = patched_init

    app = gui_cnc.CNCInterface()

    # On fenetre toute popup qui s'ouvre en overrideredirect.
    def unfullscreen(win):
        try:
            win.overrideredirect(False)
        except Exception:
            pass

    delay = 1500  # laisse la caméra timeout et les labels se peindre

    def step(fn):
        nonlocal delay
        app.after(delay, fn)
        delay += 1200

    # 1. Accueil (mode jog par defaut)
    step(lambda: grab(app, "01_accueil"))

    # 2. Pas a pas
    step(lambda: app.set_pas_mode())
    step(lambda: grab(app, "02_pas_a_pas"))

    # 3. Decalage oeil
    step(lambda: app.set_oeil_mode())
    step(lambda: grab(app, "03_decalage_oeil"))

    # 4. Grille plein ecran
    def open_grid():
        app.set_jog_mode()  # revient dans un etat sain
        app.open_grid_window()
        win = getattr(app, "_grid_win", None)
        if win is not None:
            unfullscreen(win)
            win.geometry("800x480+40+40")
    step(open_grid)
    step(lambda: grab(getattr(app, "_grid_win", None), "04_grille"))
    step(lambda: getattr(app, "_grid_win", None) and app._grid_win.destroy())

    # 5. Options (avec offsets poincons)
    step(lambda: app.open_options_window())
    step(lambda: grab(getattr(app, "_options_win", None), "05_options"))
    step(lambda: getattr(app, "_options_win", None) and app._options_win.destroy())

    # 6. Reglages detection
    step(lambda: app.open_vision_window())
    step(lambda: grab(getattr(app, "_vision_win", None), "06_reglages_detection"))
    step(lambda: getattr(app, "_vision_win", None) and app._vision_win.destroy())

    # 7. QR code (pointe vers l'interface web)
    step(lambda: app.show_qr_code())
    step(lambda: grab(getattr(app, "_qr_win", None), "07_qr_code"))
    step(lambda: getattr(app, "_qr_win", None) and app._qr_win.destroy())

    # Fin
    step(lambda: (print("Fin."), app.destroy()))

    app.mainloop()


if __name__ == "__main__":
    main()
