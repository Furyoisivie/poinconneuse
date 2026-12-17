"""
Tests du protocole et de la liaison Pi <-> slave, sans matériel.

Un slave simulé (SlaveSim) reproduit le comportement du firmware
firmware/lolin_slave/Programme_slave/Programme_slave.ino : CRC, ACK/NAK,
anti-doublon, jog homme mort, perte de liaison, état machine (origine,
déplacements, fins de course, arrêt d'urgence). Des pertes de trames sont
injectées pour vérifier les renvois.

À garder synchronisé avec le firmware (et le futur firmware STM32).

Lancement, depuis le dossier pi/ :
    python -m unittest discover -s tests -v
"""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import protocol  # noqa: E402
import slave_link  # noqa: E402


# ============================================================
# Câble série simulé
# ============================================================
class Pipe:
    def __init__(self):
        self.buf = bytearray()
        self.lock = threading.Lock()

    def write(self, data):
        with self.lock:
            self.buf.extend(data)

    def take(self):
        with self.lock:
            data = bytes(self.buf)
            self.buf.clear()
            return data


class FakeSerial:
    """Côté Pi : ce que SlaveLink voit comme un serial.Serial."""

    def __init__(self, to_slave, to_pi):
        self.to_slave, self.to_pi = to_slave, to_pi
        self._rx = bytearray()

    @property
    def in_waiting(self):
        self._rx.extend(self.to_pi.take())
        return len(self._rx)

    def read(self, n):
        data = bytes(self._rx[:n])
        del self._rx[:n]
        return data

    def write(self, data):
        self.to_slave.write(data)
        return len(data)

    def close(self):
        pass


# ============================================================
# Slave simulé (même logique que le firmware)
# ============================================================
class SlaveSim(threading.Thread):
    LINK_TIMEOUT = 0.4
    JOG_TIMEOUT = 0.3
    JOG_SPEED, MOVE_SPEED, HOME_SPEED = 5, 10, 20     # µm/ms (= mm/s)
    PULLOFF = 1000
    MAX_MOVE = 1_000_000

    def __init__(self, to_slave, to_pi, start_phys=(30000, 20000),
                 axis_max=(200_000, 200_000), version=protocol.PROTOCOL_VERSION):
        super().__init__(daemon=True)
        self.to_slave, self.to_pi = to_slave, to_pi
        self.rx = bytearray()
        self.state = "IDLE"
        self.fault = None
        self.homed = False
        self.jog = None
        self.last_jog = 0.0
        self.pos = [0, 0]                 # position connue du programme (µm)
        self.phys = list(start_phys)      # position mécanique réelle (simulation)
        self.axis_max = axis_max
        self.motion = None                # {"axis", "dir", "speed", "target", "t"}
        self.motion_seq = 0
        self.homing_step = 0
        self.estop = False
        self.version = version            # None : ancien firmware sans VER
        self.link_up = False
        self.last_frame = 0.0
        self.dedup = []          # (seq, t, reply)
        self.executed = []       # commandes réellement exécutées
        self.events = []
        self.received = []       # commandes reçues (noms)
        self.paused = False      # simule un slave planté (ne lit plus rien)
        self.drop_reply = None   # fonction(cmd, seq) -> True pour perdre la réponse
        self.drop_cmd = None     # fonction(frame bytes) -> True pour perdre une trame reçue
        self.stop_flag = False
        self.lock = threading.Lock()

    def send(self, seq, *fields):
        self.to_pi.write(protocol.encode(seq, *fields))

    def event(self, *fields):
        self.events.append(fields[0] if len(fields) == 1 else fields)
        self.send(0, "EV", *fields)

    # --- couche mouvement ---
    def limit_min(self, axis):
        return self.phys[axis] <= 0

    def limit_max(self, axis):
        return self.phys[axis] >= self.axis_max[axis] + 2 * self.PULLOFF

    def begin(self, axis, direction, speed, target, now):
        self.motion = {"axis": axis, "dir": direction, "speed": speed, "target": target, "t": now}

    def motion_update(self, now):
        m = self.motion
        if m is None:
            return None
        elapsed = int((now - m["t"]) * 1000)
        if elapsed <= 0:
            return None
        m["t"] += elapsed / 1000.0
        elapsed = min(elapsed, 50)
        a = m["axis"]
        step = m["speed"] * elapsed
        reached = False
        if m["target"] is not None:
            remaining = abs(m["target"] - self.pos[a])
            if step >= remaining:
                step, reached = remaining, True
        self.pos[a] += m["dir"] * step
        self.phys[a] += m["dir"] * step
        if (m["dir"] < 0 and self.limit_min(a)) or (m["dir"] > 0 and self.limit_max(a)):
            return "LIMIT"
        if reached:
            self.motion = None
            return "REACHED"
        return None

    # --- état machine ---
    def abort(self):
        self.motion = None
        self.jog = None
        if self.state in ("MOVING", "HOMING"):
            if self.state == "HOMING":
                self.homed = False
            self.event("ABORTED", self.motion_seq)
        if self.state != "FAULT":
            self.state = "IDLE"

    def enter_fault(self, code):
        self.abort()
        if self.state == "FAULT" and code == "LINK":
            return
        self.state, self.fault = "FAULT", code
        if code != "LINK":
            self.homed = False
            self.event("FAULT", code)

    def start_homing_step(self, now):
        axis = self.homing_step // 2
        if self.homing_step % 2 == 0:
            max_travel = self.axis_max[axis] + 4 * self.PULLOFF
            self.begin(axis, -1, self.HOME_SPEED, self.pos[axis] - max_travel, now)
        else:
            self.begin(axis, 1, self.HOME_SPEED, 0, now)

    def update_motion(self, now):
        ev = self.motion_update(now)
        if ev is None:
            return
        if self.state == "HOMING":
            seeking = self.homing_step % 2 == 0
            if ev == "LIMIT" and seeking:
                self.motion = None
                self.pos[self.homing_step // 2] = -self.PULLOFF
                self.homing_step += 1
                self.start_homing_step(now)
                return
            if ev == "REACHED" and seeking:
                self.enter_fault("HOME")
                return
            if ev == "REACHED":
                self.homing_step += 1
                if self.homing_step < 4:
                    self.start_homing_step(now)
                    return
                self.homed, self.state = True, "IDLE"
                self.event("DONE", self.motion_seq)
                return
        if ev == "LIMIT":
            self.enter_fault("LIMIT")
            return
        if self.state == "MOVING":
            self.state = "IDLE"
            self.event("DONE", self.motion_seq)
        elif self.state == "JOG":
            self.jog, self.state = None, "IDLE"
            self.event("SOFTLIMIT")

    def run(self):
        while not self.stop_flag:
            now = time.monotonic()
            if not self.paused:
                self.rx.extend(self.to_slave.take())
                while b"\n" in self.rx:
                    line, _, rest = self.rx.partition(b"\n")
                    self.rx = bytearray(rest)
                    if self.drop_cmd and self.drop_cmd(line):
                        continue
                    self.process(line, now)
                with self.lock:
                    self.update_motion(now)
                    if self.estop and not (self.state == "FAULT" and self.fault == "ESTOP"):
                        self.enter_fault("ESTOP")
                    if self.state == "JOG" and now - self.last_jog >= self.JOG_TIMEOUT:
                        self.abort()
                        self.event("JOGTIMEOUT")
                    if self.link_up and now - self.last_frame >= self.LINK_TIMEOUT:
                        self.link_up = False
                        self.enter_fault("LINK")
                        self.event("LINKLOST")
            time.sleep(0.001)

    def process(self, line, now):
        try:
            f = protocol.decode(line)
        except protocol.ProtocolError as exc:
            self.send(0, "NAK", "CRC" if str(exc) == "CRC" else "FMT")
            return
        with self.lock:
            self.received.append(f.cmd)
            self.last_frame = now
            if not self.link_up:
                self.link_up = True
                if self.state == "FAULT" and self.fault == "LINK":
                    self.state, self.fault = "IDLE", None
            if f.cmd == "HB":
                reply = ("ST", self.state, self.jog or "-", int(self.homed),
                         self.pos[0], self.pos[1], self.fault or "-")
            else:
                if f.cmd != "JOG":
                    for seq, t, rep in self.dedup:
                        if seq == f.seq and now - t < 2.0:
                            self.reply(f, rep)
                            return
                reply = self.execute(f, now)
                if f.cmd != "JOG":
                    self.dedup = (self.dedup + [(f.seq, now, reply)])[-8:]
        self.reply(f, reply)

    def reply(self, f, reply):
        if self.drop_reply and self.drop_reply(f.cmd, f.seq):
            return
        self.send(f.seq, *reply)

    @staticmethod
    def parse_dir(text):
        if text not in slave_link.DIRECTIONS:
            return None
        return (0 if text[0] == "X" else 1), (1 if text[1] == "+" else -1)

    def execute(self, f, now):
        if f.cmd == "STOP":
            self.abort()
            self.executed.append("STOP")
            return ("ACK",)
        if f.cmd == "JOGSTOP":
            if self.state == "JOG":
                self.abort()
            self.executed.append("JOGSTOP")
            return ("ACK",)
        if f.cmd == "VER":
            if self.version is None:
                return ("NAK", "UNK")
            return ("ACK", self.version, "sim")
        if f.cmd == "UNHOME":
            self.abort()
            self.homed = False
            self.executed.append("UNHOME")
            return ("ACK",)
        if f.cmd == "RESET":
            if self.state == "FAULT":
                if self.estop:
                    return ("NAK", "ESTOP")
                self.state, self.fault = "IDLE", None
            self.executed.append("RESET")
            return ("ACK",)
        if f.cmd == "JOG":
            parsed = self.parse_dir(f.args[0]) if len(f.args) == 1 else None
            if parsed is None:
                return ("NAK", "ARG")
            if self.state == "FAULT":
                return ("NAK", "FAULT")
            if self.state in ("MOVING", "HOMING"):
                return ("NAK", "BUSY")
            if self.state == "JOG" and self.jog == f.args[0]:
                self.last_jog = now
                return ("ACK",)
            axis, d = parsed
            limit = self.axis_max[axis] if d > 0 else 0
            toward_switch = self.limit_min(axis) if d < 0 else self.limit_max(axis)
            at_soft = self.homed and (self.pos[axis] >= limit if d > 0 else self.pos[axis] <= limit)
            if toward_switch or at_soft:
                if self.state == "JOG":
                    self.abort()
                return ("NAK", "LIMIT")
            self.begin(axis, d, self.JOG_SPEED, limit if self.homed else None, now)
            self.jog, self.state, self.last_jog = f.args[0], "JOG", now
            return ("ACK",)
        if f.cmd == "MOVE":
            parsed = self.parse_dir(f.args[0]) if len(f.args) == 2 else None
            if parsed is None or not f.args[1].isdigit():
                return ("NAK", "ARG")
            um = int(f.args[1])
            if not 0 < um <= self.MAX_MOVE:
                return ("NAK", "RANGE")
            if self.state == "FAULT":
                return ("NAK", "FAULT")
            if self.state != "IDLE":
                return ("NAK", "BUSY")
            if not self.homed:
                return ("NAK", "NOHOME")
            axis, d = parsed
            target = self.pos[axis] + d * um
            if not 0 <= target <= self.axis_max[axis]:
                return ("NAK", "LIMIT")
            self.begin(axis, d, self.MOVE_SPEED, target, now)
            self.motion_seq, self.state = f.seq, "MOVING"
            self.executed.append(("MOVE", f.args[0], um))
            return ("ACK",)
        if f.cmd == "HOME":
            if self.state == "FAULT":
                return ("NAK", "FAULT")
            if self.state != "IDLE":
                return ("NAK", "BUSY")
            self.homed, self.homing_step = False, 0
            self.motion_seq, self.state = f.seq, "HOMING"
            self.start_homing_step(now)
            self.executed.append("HOME")
            return ("ACK",)
        return ("NAK", "UNK")


def wait_for(predicate, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.002)
    return predicate()


def drain(link):
    out = []
    while not link.events.empty():
        out.append(link.events.get_nowait())
    return out


class EventLog:
    """Accumule les évènements de la liaison pour attendre un évènement précis."""

    def __init__(self, link):
        self.link = link
        self.items = []

    def wait(self, predicate, timeout=1.0):
        def check():
            self.items.extend(drain(self.link))
            return next((e for e in self.items if predicate(e)), None) is not None
        if not wait_for(check, timeout):
            return None
        found = next(e for e in self.items if predicate(e))
        self.items.remove(found)      # chaque évènement n'est rendu qu'une fois
        return found

    def clear(self):
        self.items = []
        drain(self.link)

    def kind(self, kind, name=None, timeout=1.0):
        return self.wait(lambda e: e[0] == kind and (name is None or e[1] == name), timeout)


# ============================================================
# Tests
# ============================================================
class ProtocolTest(unittest.TestCase):
    def test_crc_reference(self):
        # Valeur de contrôle du CRC-8/SMBUS (poly 0x07, init 0x00).
        self.assertEqual(protocol.crc8(b"123456789"), 0xF4)

    def test_aller_retour(self):
        frame = protocol.encode(12, "MOVE", "X+", 100)
        self.assertTrue(frame.startswith(b"$12,MOVE,X+,100*") and frame.endswith(b"\n"))
        self.assertEqual(protocol.decode(frame), protocol.Frame(12, "MOVE", ["X+", "100"]))

    def test_crc_faux_refuse(self):
        frame = bytearray(protocol.encode(3, "STOP"))
        frame[3] = ord("T")  # $3,TTOP...
        with self.assertRaises(protocol.ProtocolError):
            protocol.decode(bytes(frame))

    def test_parasites_avant_trame(self):
        self.assertEqual(protocol.decode(b"\xff\x13garbage" + protocol.encode(0, "EV", "BOOT")).cmd, "EV")


class LinkTestBase(unittest.TestCase):
    sim_options = {}

    def setUp(self):
        to_slave, to_pi = Pipe(), Pipe()
        self.slave = SlaveSim(to_slave, to_pi, **self.sim_options)
        self.slave.start()
        self.link = slave_link.SlaveLink(serial_factory=lambda: FakeSerial(to_slave, to_pi))
        self.assertTrue(self.link.start())
        self.assertTrue(wait_for(lambda: self.link.online, 0.3), "liaison non établie")
        self.log = EventLog(self.link)

    def tearDown(self):
        self.link.close(send_stop=False)
        self.slave.stop_flag = True

    def home(self, phys=(1500, 1500)):
        """Prise d'origine rapide (fins de course proches)."""
        with self.slave.lock:
            self.slave.phys = list(phys)
        self.link.home()
        done = self.log.kind("done", "HOME", timeout=2.0)
        self.assertIsNotNone(done, "prise d'origine non terminée")
        self.assertTrue(done[2])
        self.assertTrue(wait_for(lambda: self.link.remote_homed is True, 0.3))
        self.log.clear()


class LinkTest(LinkTestBase):
    def test_heartbeat_et_temps_aller_retour(self):
        self.assertTrue(wait_for(lambda: self.link.rtt_ms is not None, 0.3))
        self.assertEqual(self.link.remote_state, "IDLE")
        self.assertIs(self.link.remote_homed, False)
        self.assertEqual(self.link.remote_pos_um, (0, 0))

    def test_version_verifiee(self):
        self.assertTrue(wait_for(lambda: self.link.compatible is True, 0.3))
        self.assertEqual(self.link.firmware, (protocol.PROTOCOL_VERSION, "sim"))

    def test_perte_liaison_detectee_cote_pi(self):
        self.slave.paused = True
        t0 = time.monotonic()
        self.assertTrue(wait_for(lambda: self.link.online is False, 1.0))
        self.assertLess(time.monotonic() - t0, 0.6)

    def test_perte_liaison_detectee_cote_slave(self):
        self.link.jog_start("X+")
        self.assertTrue(wait_for(lambda: self.slave.state == "JOG", 0.3))
        self.link.close(send_stop=False)          # la Pi « plante »
        t0 = time.monotonic()
        self.assertTrue(wait_for(lambda: self.slave.state != "JOG", 1.0))
        self.assertLess(time.monotonic() - t0, 0.45)

    def test_jog_maintenu_puis_relache(self):
        self.link.jog_start("Y-")
        self.assertTrue(wait_for(lambda: self.slave.jog == "Y-", 0.2))
        time.sleep(0.6)                           # bien au-delà de l'homme mort (0,3 s)
        self.assertEqual(self.slave.jog, "Y-", "le jog maintenu ne doit pas s'arrêter")
        self.link.jog_stop()
        t0 = time.monotonic()
        self.assertTrue(wait_for(lambda: self.slave.jog is None, 0.3))
        self.assertLess(time.monotonic() - t0, 0.1)
        self.assertLess(self.slave.pos[1], 0, "l'axe Y doit avoir bougé")

    def test_homme_mort_si_jogstop_perdu(self):
        self.slave.drop_cmd = lambda line: b"JOGSTOP" in line
        self.link.jog_start("X-")
        self.assertTrue(wait_for(lambda: self.slave.jog == "X-", 0.2))
        self.link.jog_stop()
        t0 = time.monotonic()
        self.assertTrue(wait_for(lambda: self.slave.jog is None, 1.0))
        self.assertLess(time.monotonic() - t0, 0.4)
        self.assertIn("JOGTIMEOUT", self.slave.events)

    def test_stop_rapide_et_renvoye_si_perdu(self):
        lost = {"n": 0}

        def drop_two_first_stops(line):
            if b",STOP*" in line and lost["n"] < 2:
                lost["n"] += 1
                return True
            return False

        self.slave.drop_cmd = drop_two_first_stops
        self.link.jog_start("X+")
        self.assertTrue(wait_for(lambda: self.slave.jog == "X+", 0.2))
        drain(self.link)
        t0 = time.monotonic()
        self.link.stop()
        self.assertTrue(wait_for(lambda: "STOP" in self.slave.executed, 0.5))
        self.assertLess(time.monotonic() - t0, 0.2)
        self.assertIsNone(self.slave.jog)
        self.assertIsNotNone(self.log.wait(lambda e: e[:3] == ("result", "STOP", True), 0.3))

    def test_origine_effacee_avant_arret_de_la_pi(self):
        self.home()
        lost = {"n": 0}

        def drop_first_unhome(line):
            if b",UNHOME*" in line and lost["n"] < 1:
                lost["n"] += 1
                return True
            return False

        self.slave.drop_cmd = drop_first_unhome
        self.assertTrue(self.link.forget_home())
        self.assertEqual(self.slave.executed.count("UNHOME"), 1)
        self.assertFalse(self.slave.homed)
        self.assertTrue(wait_for(lambda: self.link.remote_homed is False, 0.3))

    def test_origine_effacee_sans_reponse(self):
        self.slave.drop_reply = lambda cmd, seq: cmd == "UNHOME"
        t0 = time.monotonic()
        self.assertFalse(self.link.forget_home(timeout=0.3))
        self.assertLess(time.monotonic() - t0, 0.5)

    def test_stop_jamais_confirme_signale(self):
        self.slave.drop_reply = lambda cmd, seq: cmd == "STOP"
        drain(self.link)
        self.link.stop()
        result = self.log.kind("result", "STOP", timeout=1.5)
        self.assertIsNotNone(result)
        self.assertFalse(result[2])

    def test_move_hors_limites_refuse(self):
        self.link.move("Y+", 2_000_000)
        result = self.log.kind("result", timeout=1.0)
        self.assertFalse(result[2])
        self.assertIn("RANGE", result[3])

    def test_octets_parasites_ignores(self):
        self.slave.to_pi.write(b"\x00\xff#@!garbage\n$9,ACK*00\n")
        time.sleep(0.2)
        self.assertTrue(self.link.online)
        self.assertGreaterEqual(self.link.stats["bad_frames"], 1)


class MachineStateTest(LinkTestBase):
    """État machine du slave : origine, un mouvement à la fois, limites, défauts."""

    def test_move_refuse_sans_origine(self):
        self.link.move("X+", 100)
        result = self.log.kind("result", timeout=1.0)
        self.assertEqual(result[1:], ("MOVE X+ 100 µm", False, "NOHOME"))
        self.assertEqual([e for e in self.slave.executed if e[0] == "MOVE"], [])

    def test_prise_origine(self):
        with self.slave.lock:
            self.slave.phys = [1500, 1500]
        self.link.home()
        self.assertEqual(self.log.kind("result", "HOME")[1:3], ("HOME", True))
        self.assertTrue(wait_for(lambda: self.link.remote_state == "HOMING", 0.3))
        self.home(phys=self.slave.phys)        # attend la fin
        self.assertTrue(wait_for(lambda: self.link.remote_pos_um == (0, 0), 0.3))
        # La position 0 est à HOME_PULLOFF du fin de course (à la latence de
        # détection près : un tour de boucle de la simulation).
        for phys in self.slave.phys:
            self.assertAlmostEqual(phys, SlaveSim.PULLOFF, delta=400)

    def test_move_termine_et_position(self):
        self.home()
        self.link.move("X+", 1000)
        self.assertTrue(self.log.kind("result", "MOVE X+ 1000 µm")[2])
        done = self.log.kind("done", "MOVE X+ 1000 µm")
        self.assertIsNotNone(done)
        self.assertTrue(done[2])
        self.assertTrue(wait_for(lambda: self.link.remote_pos_um == (1000, 0), 0.3))
        self.assertEqual(self.link.summary()["x_mm"], 1.0)

    def test_move_execute_une_seule_fois_si_ack_perdu(self):
        self.home()
        lost = {"n": 0}

        def drop_first_move_ack(cmd, seq):
            if cmd == "MOVE" and lost["n"] == 0:
                lost["n"] += 1
                return True
            return False

        self.slave.drop_reply = drop_first_move_ack
        self.link.move("X+", 5000)                # 0,5 s : l'ACK est renvoyé avant la fin
        self.assertEqual(self.log.kind("result")[1:], ("MOVE X+ 5000 µm", True, ""))
        self.assertTrue(self.log.kind("done", timeout=1.5)[2])
        self.assertEqual([e for e in self.slave.executed if e[0] == "MOVE"], [("MOVE", "X+", 5000)])
        self.assertGreaterEqual(self.link.stats["retransmits"], 1)

    def test_fin_de_move_recue_avant_ack(self):
        self.home()
        self.slave.drop_reply = lambda cmd, seq: cmd == "MOVE"
        self.link.move("Y+", 100)                 # 10 ms : EV,DONE arrive avant tout ACK
        self.assertEqual(self.log.kind("result")[1:], ("MOVE Y+ 100 µm", True, ""))
        self.assertTrue(self.log.kind("done")[2])

    def test_un_seul_mouvement_a_la_fois(self):
        self.home()
        self.link.move("X+", 50000)
        self.assertTrue(self.log.kind("result", "MOVE X+ 50000 µm")[2])
        self.link.move("Y+", 100)
        self.assertEqual(self.log.kind("result", "MOVE Y+ 100 µm")[2:], (False, "BUSY"))
        self.link.jog_start("Y+")
        self.assertEqual(self.log.kind("result", "JOG Y+")[2:], (False, "BUSY"))
        # Jog refusé : il n'est plus renvoyé toutes les 100 ms.
        self.assertTrue(wait_for(lambda: self.link._jog_dir is None, 0.1))
        count = self.slave.received.count("JOG")
        time.sleep(0.3)
        self.assertEqual(self.slave.received.count("JOG"), count)
        self.link.stop()

    def test_move_hors_course_refuse(self):
        self.home()
        self.link.move("X-", 100)
        self.assertEqual(self.log.kind("result")[2:], (False, "LIMIT"))

    def test_stop_interrompt_move(self):
        self.home()
        self.link.move("X+", 50000)
        self.assertTrue(self.log.kind("result", "MOVE X+ 50000 µm")[2])
        time.sleep(0.1)
        self.link.stop()
        done = self.log.kind("done")
        self.assertEqual(done[1:], ("MOVE X+ 50000 µm", False, "interrompu"))
        self.assertTrue(wait_for(lambda: self.link.remote_state == "IDLE", 0.3))
        self.assertTrue(0 < self.slave.pos[0] < 50000)
        self.assertTrue(self.slave.homed, "un STOP ne fait pas perdre l'origine")

    def test_jog_limite_logicielle(self):
        self.slave.axis_max = (3000, 3000)
        self.home()
        self.link.jog_start("X-")                  # déjà à 0
        self.assertEqual(self.log.kind("result", "JOG X-")[2:], (False, "LIMIT"))
        self.link.jog_start("X+")                  # 3 mm à 5 mm/s
        self.assertIsNotNone(self.log.wait(lambda e: e[:2] == ("event", "SOFTLIMIT"), 1.5))
        self.assertEqual(self.slave.pos[0], 3000)
        self.assertTrue(wait_for(lambda: self.link._jog_dir is None, 0.3))
        self.link.jog_stop()

    def test_fin_de_course_touche_defaut_puis_acquittement(self):
        with self.slave.lock:
            self.slave.phys = [100, 1500]           # X à 0,1 mm du fin de course
        self.link.jog_start("X-")
        self.assertIsNotNone(self.log.wait(lambda e: e[:3] == ("event", "FAULT", ["LIMIT"]), 1.0))
        self.assertTrue(wait_for(lambda: self.link.remote_state == "FAULT", 0.3))
        self.assertEqual(self.link.remote_fault, "LIMIT")
        self.link.jog_start("X+")
        self.assertEqual(self.log.kind("result", "JOG X+")[2:], (False, "FAULT"))
        # Acquittement (bouton HOME de l'écran) puis nouvelle origine.
        self.link.reset()
        self.assertTrue(self.log.kind("result", "RESET")[2])
        self.home(phys=self.slave.phys)
        self.assertEqual(self.link.remote_state, "IDLE")

    def test_arret_urgence(self):
        self.slave.estop = True
        self.assertTrue(wait_for(lambda: self.link.remote_fault == "ESTOP", 0.5))
        self.link.reset()
        self.assertEqual(self.log.kind("result", "RESET")[2:], (False, "ESTOP"))
        self.slave.estop = False
        self.link.reset()
        self.assertIsNotNone(self.log.wait(lambda e: e[:3] == ("result", "RESET", True)))
        self.assertTrue(wait_for(lambda: self.link.remote_state == "IDLE", 0.3))
        self.assertIs(self.link.remote_homed, False)

    def test_perte_liaison_pendant_move(self):
        self.home()
        self.link.move("Y+", 50000)
        self.assertTrue(self.log.kind("result", "MOVE Y+ 50000 µm")[2])
        self.slave.drop_cmd = lambda line: True    # plus rien n'arrive au slave
        done = self.log.kind("done", timeout=1.5)
        self.assertFalse(done[2])
        self.assertTrue(wait_for(lambda: self.slave.state == "FAULT", 0.3))
        self.assertEqual(self.slave.fault, "LINK")
        self.slave.drop_cmd = None
        # Le défaut de liaison s'efface seul ; l'origine est conservée.
        self.assertTrue(wait_for(lambda: self.link.online and self.link.remote_state == "IDLE", 1.0))
        self.assertIs(self.link.remote_homed, True)

    def test_redemarrage_slave_reverifie_la_version(self):
        self.assertTrue(wait_for(lambda: self.link.compatible is True, 0.3))
        count = self.slave.received.count("VER")
        self.slave.event("BOOT", protocol.PROTOCOL_VERSION)
        self.assertIsNotNone(self.log.wait(lambda e: e[:2] == ("event", "BOOT")))
        self.assertTrue(wait_for(lambda: self.slave.received.count("VER") == count + 1, 0.3))

    def test_move_and_wait(self):
        self.home()
        ok, detail = self.link.move_and_wait("X+", 500, timeout=2.0)
        self.assertTrue(ok, detail)
        # Second MOVE enchaîné immédiatement : pas de NAK,BUSY possible
        ok, detail = self.link.move_and_wait("Y+", 300, timeout=2.0)
        self.assertTrue(ok, detail)
        self.assertTrue(wait_for(lambda: self.link.remote_pos_um == (500, 300), 0.3))
        # Refus hors course remonté immédiatement
        ok, detail = self.link.move_and_wait("X+", 500000, timeout=2.0)
        self.assertFalse(ok)
        self.assertIn("LIMIT", detail)


class IncompatibleFirmwareTest(LinkTestBase):
    sim_options = {"version": None}               # ancien firmware : VER inconnu

    def test_mouvements_bloques_stop_toujours_envoye(self):
        self.assertTrue(wait_for(lambda: self.link.compatible is False, 0.3))
        self.assertIs(self.log.kind("firmware")[1], False)
        self.link.jog_start("X+")
        self.assertEqual(self.log.kind("result", "JOG X+")[2:], (False, "firmware incompatible"))
        time.sleep(0.15)
        self.assertNotIn("JOG", self.slave.received)
        self.link.stop()
        self.assertTrue(wait_for(lambda: "STOP" in self.slave.executed, 0.3))


class WebStatusTest(unittest.TestCase):
    """L'état de la liaison est lisible à distance via /api/status."""

    class FakeWorker:
        detection_enabled = True
        fps = 0.0
        error = None

        def snapshot(self):
            return {"id": 0, "raw": None, "annotated": None, "mask": None, "eyes": []}

    def test_liaison_dans_api_status(self):
        try:
            import web_app
        except ImportError as exc:  # Flask absent
            self.skipTest(str(exc))
        to_slave, to_pi = Pipe(), Pipe()
        slave = SlaveSim(to_slave, to_pi)
        slave.start()
        link = slave_link.SlaveLink(serial_factory=lambda: FakeSerial(to_slave, to_pi))
        link.start()
        try:
            client = web_app.create_app(self.FakeWorker(), link).test_client()
            self.assertTrue(wait_for(lambda: link.online and link.rtt_ms is not None, 0.5))
            self.assertTrue(wait_for(lambda: link.compatible is True, 0.3))
            status = client.get("/api/status").get_json()["link"]
            self.assertTrue(status["online"])
            self.assertEqual(status["state"], "IDLE")
            self.assertIs(status["homed"], False)
            self.assertEqual((status["x_mm"], status["y_mm"]), (0.0, 0.0))
            self.assertIsNone(status["fault"])
            self.assertTrue(status["compatible"])
            self.assertIsNotNone(status["rtt_ms"])
            self.assertEqual(status["baudrate"], 115200)
            slave.paused = True
            self.assertTrue(wait_for(lambda: client.get("/api/status").get_json()["link"]["online"] is False, 1.0))
        finally:
            link.close(send_stop=False)
            slave.stop_flag = True

        # Sans liaison fournie, le champ existe et vaut null.
        self.assertIsNone(web_app.create_app(self.FakeWorker()).test_client()
                          .get("/api/status").get_json()["link"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
