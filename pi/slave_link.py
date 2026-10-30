"""
slave_link.py
Liaison UART fiable avec le microcontrôleur « slave » (protocole de protocol.py).

Tourne dans son propre thread, indépendamment de l'affichage : un écran qui
rame ou une image caméra lente ne retarde ni le heartbeat, ni un STOP.

- Heartbeat HB toutes les 100 ms ; le slave répond ST,<état>,<jog>.
  Liaison déclarée perdue après 400 ms sans trame valide (au lieu de 1,5 s).
  Le temps aller-retour est mesuré à chaque heartbeat.
- Chaque commande attend un ACK/NAK portant le même numéro de séquence ;
  sans réponse, elle est renvoyée à l'identique (le slave ne la rejoue pas).
- Jog « homme mort » : tant qu'un jog est demandé, JOG est renvoyé toutes
  les 100 ms ; le slave s'arrête seul s'il n'en reçoit plus.
- STOP passe devant toutes les autres commandes et est renvoyé toutes les
  40 ms jusqu'à confirmation (≈ 0,5 s), puis signalé en échec.

La GUI lit les évènements dans `events` (file thread-safe) :
    ("link", online: bool, raison: str | None)
    ("status", état: str, jog: str)
    ("result", nom: str, ok: bool, détail: str)
    ("event", code: str)            # message spontané du slave
    ("log", texte: str)
"""

import collections
import queue
import threading
import time

import serial

import protocol

DIRECTIONS = ("X+", "X-", "Y+", "Y-")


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
        self.error = None
        # Clés créées d'avance : le serveur web peut les lire pendant que le
        # thread de liaison les incrémente, sans que le dictionnaire change de taille.
        self.stats = collections.Counter({k: 0 for k in (
            "retransmits", "timeouts", "bad_frames", "crc_errors",
            "remote_nak", "read_errors", "write_errors")})

        self._ser = None
        self._thread = None
        self._stop_event = threading.Event()
        self._outbox = collections.deque()
        self._pending = {}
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
        return {
            "online": self.online,
            "rtt_ms": round(rtt, 1) if rtt is not None else None,
            "state": self.remote_state,
            "jog": self.remote_jog,
            "port": self.port,
            "baudrate": self.baudrate,
            "error": self.error,
            "stats": dict(self.stats),
        }

    def jog_start(self, direction):
        if direction not in DIRECTIONS:
            raise ValueError(direction)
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
        self._jog_dir = None
        self._queue("STOP", "STOP", (), tries=self.stop_tries,
                    interval=self.stop_interval, priority=True)

    def move(self, direction, micrometers):
        if direction not in DIRECTIONS:
            raise ValueError(direction)
        self._jog_dir = None
        self._queue(f"MOVE {direction} {micrometers} µm", "MOVE",
                    (direction, int(micrometers)), tries=3)

    def home(self):
        self._jog_dir = None
        self._queue("HOME", "HOME", (), tries=3)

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
    def _queue(self, name, cmd, args, tries, interval=None, priority=False):
        if self._ser is None:
            self._emit("result", name, False, "liaison série indisponible")
            return
        item = (name, cmd, args, tries, interval or self.ack_timeout)
        if priority:
            self._outbox.appendleft(item)
        else:
            self._outbox.append(item)

    def _emit(self, *event):
        self.events.put(event)

    def _next_seq(self):
        for _ in range(255):
            self._seq = self._seq % 255 + 1
            if self._seq not in self._pending and self._seq not in self._hb_sent:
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

    def _send(self, name, cmd, args, tries, interval, now):
        seq = self._next_seq()
        frame = protocol.encode(seq, cmd, *args)
        self._pending[seq] = {
            "name": name, "cmd": cmd, "frame": frame, "sent": now,
            "tries": 1, "max_tries": tries, "interval": interval,
        }
        self._write(frame)

    def _run(self):
        while not self._stop_event.is_set():
            now = time.monotonic()
            self._read(now)

            # Commandes en attente (STOP en tête de file).
            while self._outbox:
                name, cmd, args, tries, interval = self._outbox.popleft()
                if cmd in ("STOP", "JOGSTOP"):
                    # Un STOP rend caduc tout renvoi de JOG/MOVE encore en attente.
                    for seq in [s for s, p in self._pending.items() if p["cmd"] in ("JOG", "MOVE")]:
                        cancelled = self._pending.pop(seq)
                        if cancelled["cmd"] == "MOVE":
                            self._emit("result", cancelled["name"], False, "annulé par l'arrêt")
                self._send(name, cmd, args, tries, interval, now)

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
            state = frame.args[0] if frame.args else "?"
            jog = frame.args[1] if len(frame.args) > 1 else "-"
            if (state, jog) != (self.remote_state, self.remote_jog):
                self.remote_state, self.remote_jog = state, jog
                self._emit("status", state, jog)
            return

        if frame.seq == 0:
            if frame.cmd == "EV":
                self._emit("event", frame.args[0] if frame.args else "?")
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
                self._emit("result", pending["name"], False, detail)
            return
        self._emit("result", pending["name"], ok, detail)

    def _retransmit(self, now):
        for seq, p in list(self._pending.items()):
            if now - p["sent"] < p["interval"]:
                continue
            if p["tries"] >= p["max_tries"]:
                del self._pending[seq]
                if p["cmd"] != "JOG":
                    self.stats["timeouts"] += 1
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
        if not online:
            # Le slave coupe lui-même le jog ; on ne le relance pas au retour
            # de la liaison : il faudra appuyer de nouveau.
            self._jog_dir = None
            self.rtt_ms = None
        self._emit("link", online, reason)
