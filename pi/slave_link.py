"""
slave_link.py
Liaison UART fiable avec le microcontrôleur « slave » (protocole de protocol.py).

Tourne dans son propre thread, indépendamment de l'affichage : un écran qui
rame ou une image caméra lente ne retarde ni le heartbeat, ni un STOP.

- Heartbeat HB toutes les 100 ms ; le slave répond
  ST,<état>,<jog>,<origine>,<x_um>,<y_um>,<défaut>.
  Liaison déclarée perdue après 400 ms sans trame valide (au lieu de 1,5 s).
  Le temps aller-retour est mesuré à chaque heartbeat.
- À chaque (re)connexion et à chaque démarrage du slave, la version du
  protocole est vérifiée (VER) ; un firmware incompatible bloque les
  mouvements (le STOP reste toujours envoyé).
- Chaque commande attend un ACK/NAK portant le même numéro de séquence ;
  sans réponse, elle est renvoyée à l'identique (le slave ne la rejoue pas).
- MOVE/HOME : l'ACK signifie « mouvement commencé » ; la fin arrive par
  EV,DONE,<seq> ou EV,ABORTED,<seq>.
- Jog « homme mort » : tant qu'un jog est demandé, JOG est renvoyé toutes
  les 100 ms ; le slave s'arrête seul s'il n'en reçoit plus. Un jog refusé
  (limite, défaut, mouvement en cours) n'est plus renvoyé.
- STOP passe devant toutes les autres commandes et est renvoyé toutes les
  40 ms jusqu'à confirmation (≈ 0,5 s), puis signalé en échec.
- Avant un arrêt ou un redémarrage de la Pi, forget_home() envoie UNHOME :
  le slave oublie son origine et coupe ses drivers.

La GUI lit les évènements dans `events` (file thread-safe) :
    ("link", online: bool, raison: str | None)
    ("status", état: str, jog: str, origine: bool | None, défaut: str | None)
    ("result", nom: str, ok: bool, détail: str)     # ACK / NAK d'une commande
    ("done", nom: str, ok: bool, détail: str)       # fin d'un MOVE / HOME
    ("event", code: str, args: list)                # message spontané du slave
    ("firmware", compatible: bool, description: str)
    ("log", texte: str)
"""

import collections
import queue
import threading
import time

import serial

import protocol

DIRECTIONS = ("X+", "X-", "Y+", "Y-")
MOTION_COMMANDS = ("MOVE", "HOME")


class SlaveLink:
    def __init__(self, port="/dev/serial0", baudrate=115200, serial_factory=None,
                 hb_interval=0.1, link_timeout=0.4, ack_timeout=0.08,
                 jog_interval=0.1, stop_interval=0.04, stop_tries=12):
        self.port = port
        self.baudrate = baudrate
        self._serial_factory = serial_factory or (
            lambda: serial.Serial(port=port, baudrate=baudrate, timeout=0, write_timeout=0.05))
        self.hb_interval = hb_interval
        self.link_timeout = link_timeout
        self.ack_timeout = ack_timeout
        self.jog_interval = jog_interval
        self.stop_interval = stop_interval
        self.stop_tries = stop_tries

        self.events = queue.Queue()
        self.online = None
        self.rtt_ms = None
        self.remote_state = None
        self.remote_jog = None
        self.remote_homed = None      # None : firmware sans état machine
        self.remote_pos_um = None     # (x, y) en µm
        self.remote_fault = None      # "LINK", "LIMIT", "ESTOP", "HOME" ou None
        self.firmware = None          # (version, nom) renvoyés par VER
        self.compatible = None        # None tant que VER n'a pas répondu
        self.error = None
        # Clés créées d'avance : le serveur web peut les lire pendant que le
        # thread de liaison les incrémente, sans que le dictionnaire change de taille.
        self.stats = collections.Counter({k: 0 for k in (
            "retransmits", "timeouts", "bad_frames", "crc_errors",
            "remote_nak", "read_errors", "write_errors")})

        self._ser = None
        self._thread = None
        self._stop_event = threading.Event()
        self._unhome_ack = threading.Event()
        self._outbox = collections.deque()
        self._pending = {}
        self._motion = {}             # seq -> nom des MOVE/HOME en cours
        self._motion_waiters = {}     # seq -> waiter synchrone (move_and_wait)
        self._hb_sent = {}
        self._rx = bytearray()
        self._seq = 0
        self._jog_dir = None
        self._jog_last_ack = None
        self._jog_warned = False
        self._next_jog = 0.0
        self._next_hb = 0.0
        self._last_rx = None
        self._started_at = time.monotonic()

    # ==========================================
    # API (appelée depuis la GUI, thread-safe)
    # ==========================================
    def start(self):
        try:
            self._ser = self._serial_factory()
        except (serial.SerialException, OSError) as exc:
            self.error = str(exc)
            self._ser = None
            self._set_online(False, f"ouverture de {self.port} impossible ({exc})")
            return False
        self._started_at = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="uart", daemon=True)
        self._thread.start()
        return True

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def summary(self):
        """État de la liaison, pour l'API web (/api/status)."""
        rtt = self.rtt_ms
        pos = self.remote_pos_um
        return {
            "online": self.online,
            "rtt_ms": round(rtt, 1) if rtt is not None else None,
            "state": self.remote_state,
            "jog": self.remote_jog,
            "homed": self.remote_homed,
            "x_mm": pos[0] / 1000.0 if pos else None,
            "y_mm": pos[1] / 1000.0 if pos else None,
            "fault": self.remote_fault,
            "firmware": list(self.firmware) if self.firmware else None,
            "compatible": self.compatible,
            "port": self.port,
            "baudrate": self.baudrate,
            "error": self.error,
            "stats": dict(self.stats),
        }

    def jog_start(self, direction):
        if direction not in DIRECTIONS:
            raise ValueError(direction)
        if self._refuse_incompatible(f"JOG {direction}"):
            return
        self._jog_dir = direction
        self._jog_last_ack = time.monotonic()
        self._jog_warned = False
        self._next_jog = 0.0  # envoi immédiat

    def jog_stop(self):
        """Relâchement du bouton. Même perdu, le slave s'arrête seul en 300 ms."""
        if self._jog_dir is None:
            return
        self._jog_dir = None
        self._queue("JOGSTOP", "JOGSTOP", (), tries=5, interval=0.05)

    def stop(self):
        # Toujours envoyé, même à un firmware jugé incompatible.
        self._jog_dir = None
        self._queue("STOP", "STOP", (), tries=self.stop_tries,
                    interval=self.stop_interval, priority=True)

    def move(self, direction, micrometers):
        if direction not in DIRECTIONS:
            raise ValueError(direction)
        name = f"MOVE {direction} {micrometers} µm"
        if self._refuse_incompatible(name):
            return
        self._jog_dir = None
        self._queue(name, "MOVE", (direction, int(micrometers)), tries=3)

    def move_and_wait(self, direction, micrometers, timeout=15.0, stop_event=None):
        """Envoie un MOVE et attend son EV,DONE (ou NAK/EV,ABORTED/timeout).
        Ne consomme pas `events` (utilisable depuis web_app sans gêner la GUI).
        Retourne (ok: bool, detail: str)."""
        if direction not in DIRECTIONS:
            raise ValueError(direction)
        name = f"MOVE {direction} {micrometers} µm"
        if self._refuse_incompatible(name):
            return False, "firmware incompatible"
        if not self.running:
            return False, "liaison série indisponible"
        waiter = {"event": threading.Event(), "ok": False, "detail": ""}
        self._jog_dir = None
        self._queue(name, "MOVE", (direction, int(micrometers)), tries=3, waiter=waiter)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False, f"délai dépassé ({timeout:g} s)"
            if waiter["event"].wait(min(0.05, remaining)):
                return waiter["ok"], waiter["detail"]
            if stop_event is not None and stop_event.is_set():
                return False, "arrêt demandé"

    def home(self):
        if self._refuse_incompatible("HOME"):
            return
        self._jog_dir = None
        self._queue("HOME", "HOME", (), tries=3)

    def reset(self):
        """Acquitte un défaut du slave (fin de course, arrêt d'urgence…)."""
        if self._refuse_incompatible("RESET"):
            return
        self._queue("RESET", "RESET", (), tries=3)

    def forget_home(self, timeout=0.5):
        """Efface l'origine du slave (UNHOME : arrêt, drivers coupés) avant un
        arrêt ou un redémarrage de la Pi. Attend la confirmation au plus
        `timeout` s ; renvoie True si le slave l'a confirmée."""
        if not self.running:
            return False
        self._unhome_ack.clear()
        self._jog_dir = None
        self._queue("UNHOME", "UNHOME", (), tries=5, interval=0.08, priority=True)
        return self._unhome_ack.wait(timeout)

    def close(self, send_stop=True):
        if send_stop and self.running:
            self.stop()
            deadline = time.monotonic() + 0.2
            while self._outbox and time.monotonic() < deadline:
                time.sleep(0.01)
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    # ==========================================
    # Thread de communication
    # ==========================================
    def _refuse_incompatible(self, name):
        if self.compatible is False:
            self._emit("result", name, False, "firmware incompatible")
            return True
        return False

    @staticmethod
    def _resolve_waiter(waiter, ok, detail=""):
        if waiter is not None and not waiter["event"].is_set():
            waiter["ok"] = ok
            waiter["detail"] = detail
            waiter["event"].set()

    def _queue(self, name, cmd, args, tries, interval=None, priority=False, waiter=None):
        if self._ser is None:
            self._resolve_waiter(waiter, False, "liaison série indisponible")
            self._emit("result", name, False, "liaison série indisponible")
            return
        item = (name, cmd, args, tries, interval or self.ack_timeout, waiter)
        if priority:
            self._outbox.appendleft(item)
        else:
            self._outbox.append(item)

    def _request_version(self):
        # Une seule demande à la fois (connexion et EV,BOOT arrivent souvent ensemble).
        if (any(p["cmd"] == "VER" for p in self._pending.values())
                or any(item[1] == "VER" for item in list(self._outbox))):
            return
        self._queue("VER", "VER", (), tries=3)

    def _emit(self, *event):
        self.events.put(event)

    def _next_seq(self):
        for _ in range(255):
            self._seq = self._seq % 255 + 1
            if (self._seq not in self._pending and self._seq not in self._hb_sent
                    and self._seq not in self._motion):
                return self._seq
        return self._seq

    def _write(self, data):
        try:
            self._ser.write(data)
            return True
        except (serial.SerialException, OSError) as exc:
            self.stats["write_errors"] += 1
            self._set_online(False, f"erreur d'écriture ({exc})")
            return False

    def _send(self, name, cmd, args, tries, interval, now, waiter=None):
        seq = self._next_seq()
        frame = protocol.encode(seq, cmd, *args)
        self._pending[seq] = {
            "name": name, "cmd": cmd, "args": args, "frame": frame, "sent": now,
            "tries": 1, "max_tries": tries, "interval": interval, "waiter": waiter,
        }
        self._write(frame)

    def _run(self):
        while not self._stop_event.is_set():
            now = time.monotonic()
            self._read(now)

            # Commandes en attente (STOP en tête de file).
            while self._outbox:
                name, cmd, args, tries, interval, waiter = self._outbox.popleft()
                if cmd in ("STOP", "JOGSTOP"):
                    # Un STOP rend caduc tout renvoi de JOG/MOVE encore en attente.
                    for seq in [s for s, p in self._pending.items() if p["cmd"] in ("JOG", "MOVE")]:
                        cancelled = self._pending.pop(seq)
                        if cancelled["cmd"] == "MOVE":
                            self._resolve_waiter(cancelled.get("waiter"), False, "annulé par l'arrêt")
                            self._emit("result", cancelled["name"], False, "annulé par l'arrêt")
                self._send(name, cmd, args, tries, interval, now, waiter=waiter)

            self._retransmit(now)

            # Jog homme mort : renvoi périodique tant que le bouton est maintenu.
            jog = self._jog_dir
            if jog is not None and now >= self._next_jog:
                self._send(f"JOG {jog}", "JOG", (jog,), 1, self.ack_timeout, now)
                self._next_jog = now + self.jog_interval
            if (jog is not None and not self._jog_warned
                    and now - self._jog_last_ack > 3 * self.jog_interval):
                self._jog_warned = True
                self._emit("log", f"ATTENTION : JOG {jog} non confirmé par le slave")

            if now >= self._next_hb:
                seq = self._next_seq()
                self._hb_sent[seq] = now
                self._write(protocol.encode(seq, "HB"))
                self._next_hb = now + self.hb_interval
                # Oublie les heartbeats restés sans réponse.
                for s in [s for s, t in self._hb_sent.items() if now - t > 1.0]:
                    del self._hb_sent[s]

            self._check_link(now)
            time.sleep(0.002)

    def _read(self, now):
        try:
            waiting = self._ser.in_waiting
            if waiting:
                self._rx.extend(self._ser.read(waiting))
        except (serial.SerialException, OSError) as exc:
            self.stats["read_errors"] += 1
            self._set_online(False, f"erreur de lecture ({exc})")
            time.sleep(0.05)
            return

        if len(self._rx) > 4096:
            del self._rx[:-256]

        while b"\n" in self._rx:
            line, _, rest = self._rx.partition(b"\n")
            self._rx = bytearray(rest)
            if not line.strip():
                continue
            try:
                frame = protocol.decode(bytes(line))
            except protocol.ProtocolError as exc:
                self.stats["bad_frames"] += 1
                if str(exc) == "CRC":
                    self.stats["crc_errors"] += 1
                continue
            self._handle(frame, now)

    def _handle(self, frame, now):
        self._last_rx = now
        self._set_online(True)

        if frame.cmd == "ST":
            sent = self._hb_sent.pop(frame.seq, None)
            if sent is not None:
                self.rtt_ms = (now - sent) * 1000.0
            self._handle_status(frame.args)
            return

        if frame.seq == 0:
            if frame.cmd == "EV":
                self._handle_event(frame.args[0] if frame.args else "?", frame.args[1:])
            elif frame.cmd == "NAK":
                # Trame de la Pi illisible côté slave : le renvoi s'en charge.
                self.stats["remote_nak"] += 1
            return

        pending = self._pending.pop(frame.seq, None)
        if pending is None:
            return  # réponse tardive à une commande déjà renvoyée / abandonnée
        ok = frame.cmd == "ACK"
        detail = ",".join(frame.args) if not ok else ""
        if pending["cmd"] == "JOG":
            if ok:
                self._jog_last_ack = now
            else:
                # Jog refusé (limite, défaut, mouvement en cours) : inutile
                # de le renvoyer toutes les 100 ms.
                if self._jog_dir == pending["args"][0]:
                    self._jog_dir = None
                self._emit("result", pending["name"], False, detail)
            return
        if pending["cmd"] == "VER":
            self._handle_version(ok, frame.args)
            return
        if ok and pending["cmd"] in MOTION_COMMANDS:
            self._motion[frame.seq] = pending["name"]
            if pending.get("waiter") is not None:
                self._motion_waiters[frame.seq] = pending["waiter"]
        elif not ok:
            self._resolve_waiter(pending.get("waiter"), False, detail)
        if ok and pending["cmd"] == "UNHOME":
            self._unhome_ack.set()
        self._emit("result", pending["name"], ok, detail)

    def _handle_status(self, args):
        state = args[0] if args else "?"
        jog = args[1] if len(args) > 1 else "-"
        homed = fault = None
        if len(args) >= 6:
            homed = args[2] == "1"
            try:
                self.remote_pos_um = (int(args[3]), int(args[4]))
            except ValueError:
                self.remote_pos_um = None
            fault = None if args[5] == "-" else args[5]
        if (state, jog, homed, fault) != (self.remote_state, self.remote_jog,
                                          self.remote_homed, self.remote_fault):
            self.remote_state, self.remote_jog = state, jog
            self.remote_homed, self.remote_fault = homed, fault
            self._emit("status", state, jog, homed, fault)

    def _handle_event(self, code, args):
        if code in ("DONE", "ABORTED"):
            try:
                seq = int(args[0])
            except (IndexError, ValueError):
                return
            name = self._motion.pop(seq, None)
            waiter = self._motion_waiters.pop(seq, None)
            if name is None:
                # ACK perdu, mais le mouvement a bien commencé puis s'est terminé.
                pending = self._pending.pop(seq, None)
                if pending is None or pending["cmd"] not in MOTION_COMMANDS:
                    return
                name = pending["name"]
                waiter = pending.get("waiter")
                self._emit("result", name, True, "")
            ok = code == "DONE"
            detail = "" if ok else "interrompu"
            self._resolve_waiter(waiter, ok, detail)
            self._emit("done", name, ok, detail)
            return
        if code == "BOOT":
            # Slave redémarré (peut-être reflashé) : nouvelle vérification.
            self._motion.clear()
            for waiter in self._motion_waiters.values():
                self._resolve_waiter(waiter, False, "redémarrage du slave")
            self._motion_waiters.clear()
            self._request_version()
        self._emit("event", code, list(args))

    def _handle_version(self, ok, args):
        if not ok:
            # Ancien firmware : VER inconnu (NAK,UNK).
            self.firmware = None
            self.compatible = False
            self._emit("firmware", False, f"le slave ne connaît pas VER ({','.join(args)}), "
                                          f"protocole v{protocol.PROTOCOL_VERSION} attendu")
            return
        try:
            version = int(args[0])
        except (IndexError, ValueError):
            version = None
        name = args[1] if len(args) > 1 else "?"
        self.firmware = (version, name)
        self.compatible = version == protocol.PROTOCOL_VERSION
        if self.compatible:
            self._emit("firmware", True, f"{name}, protocole v{version}")
        else:
            self._emit("firmware", False, f"{name}, protocole v{version} "
                                          f"(v{protocol.PROTOCOL_VERSION} attendu)")

    def _retransmit(self, now):
        for seq, p in list(self._pending.items()):
            if now - p["sent"] < p["interval"]:
                continue
            if p["tries"] >= p["max_tries"]:
                del self._pending[seq]
                if p["cmd"] == "VER":
                    continue  # redemandé à la prochaine connexion
                if p["cmd"] != "JOG":
                    self.stats["timeouts"] += 1
                    self._resolve_waiter(p.get("waiter"), False, "pas de réponse du slave")
                    self._emit("result", p["name"], False, "pas de réponse du slave")
                continue
            # Renvoi à l'identique (même seq) : le slave ne rejoue pas la commande.
            p["tries"] += 1
            p["sent"] = now
            self.stats["retransmits"] += 1
            self._write(p["frame"])

    def _check_link(self, now):
        if self._last_rx is None:
            if now - self._started_at >= self.link_timeout:
                self._set_online(False, f"aucune réponse depuis {self.link_timeout * 1000:.0f} ms")
        elif now - self._last_rx >= self.link_timeout:
            self._set_online(False, f"aucune réponse depuis {self.link_timeout * 1000:.0f} ms")

    def _set_online(self, online, reason=None):
        if online == self.online:
            return
        self.online = online
        if online:
            # Vérifie la version à chaque (re)connexion : le slave a pu être reflashé.
            self._request_version()
        else:
            # Le slave coupe lui-même le jog et les mouvements ; on ne les
            # relance pas au retour de la liaison : il faudra appuyer de nouveau.
            self._jog_dir = None
            self.rtt_ms = None
            for name in self._motion.values():
                self._emit("done", name, False, "liaison perdue")
            self._motion.clear()
            for waiter in self._motion_waiters.values():
                self._resolve_waiter(waiter, False, "liaison perdue")
            self._motion_waiters.clear()
        self._emit("link", online, reason)
