"""
Tests du protocole et de la liaison Pi <-> slave, sans matériel.

Un slave simulé (SlaveSim) reproduit le comportement du firmware
firmware/lolin_slave/Programme_slave/Programme_slave.ino : CRC, ACK/NAK,
anti-doublon, jog homme mort, perte de liaison. Des pertes de trames sont
injectées pour vérifier les renvois.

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

    def __init__(self, to_slave, to_pi):
        super().__init__(daemon=True)
        self.to_slave, self.to_pi = to_slave, to_pi
        self.rx = bytearray()
        self.state = "IDLE"
        self.jog = None
        self.last_jog = 0.0
        self.link_up = False
        self.last_frame = 0.0
        self.dedup = []          # (seq, t, reply)
        self.executed = []       # commandes réellement exécutées
        self.events = []
        self.paused = False      # simule un slave planté (ne lit plus rien)
        self.drop_reply = None   # fonction(cmd, seq) -> True pour perdre la réponse
        self.drop_cmd = None     # fonction(frame bytes) -> True pour perdre une trame reçue
        self.stop_flag = False
        self.lock = threading.Lock()

    def send(self, seq, *fields):
        self.to_pi.write(protocol.encode(seq, *fields))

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
                    if self.state == "JOG" and now - self.last_jog >= self.JOG_TIMEOUT:
                        self.jog, self.state = None, "IDLE"
                        self.events.append("JOGTIMEOUT")
                        self.send(0, "EV", "JOGTIMEOUT")
                    if self.link_up and now - self.last_frame >= self.LINK_TIMEOUT:
                        self.link_up = False
                        self.jog, self.state = None, "FAULT"
                        self.events.append("LINKLOST")
                        self.send(0, "EV", "LINKLOST")
            time.sleep(0.001)

    def process(self, line, now):
        try:
            f = protocol.decode(line)
        except protocol.ProtocolError as exc:
            self.send(0, "NAK", "CRC" if str(exc) == "CRC" else "FMT")
            return
        with self.lock:
            self.last_frame = now
            if not self.link_up:
                self.link_up = True
                if self.state == "FAULT":
                    self.state = "IDLE"
            if f.cmd == "HB":
                reply = ("ST", self.state, self.jog or "-")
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

    def execute(self, f, now):
        if f.cmd in ("STOP", "JOGSTOP"):
            self.jog = None
            if self.state == "JOG":
                self.state = "IDLE"
            self.executed.append(f.cmd)
            return ("ACK",)
        if f.cmd == "JOG":
            if len(f.args) != 1 or f.args[0] not in slave_link.DIRECTIONS:
                return ("NAK", "ARG")
            self.jog, self.state, self.last_jog = f.args[0], "JOG", now
            return ("ACK",)
        if f.cmd == "MOVE":
            if len(f.args) != 2 or f.args[0] not in slave_link.DIRECTIONS or not f.args[1].isdigit():
                return ("NAK", "ARG")
            if not 0 < int(f.args[1]) <= 1_000_000:
                return ("NAK", "RANGE")
            self.jog = None
            self.state = "IDLE"
            self.executed.append(("MOVE", f.args[0], int(f.args[1])))
            return ("ACK",)
        if f.cmd == "HOME":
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


class LinkTest(unittest.TestCase):
    def setUp(self):
        to_slave, to_pi = Pipe(), Pipe()
        self.slave = SlaveSim(to_slave, to_pi)
        self.slave.start()
        self.link = slave_link.SlaveLink(serial_factory=lambda: FakeSerial(to_slave, to_pi))
        self.assertTrue(self.link.start())
        self.assertTrue(wait_for(lambda: self.link.online, 0.3), "liaison non établie")

    def tearDown(self):
        self.link.close(send_stop=False)
        self.slave.stop_flag = True

    def test_heartbeat_et_temps_aller_retour(self):
        self.assertTrue(wait_for(lambda: self.link.rtt_ms is not None, 0.3))
        self.assertEqual(self.link.remote_state, "IDLE")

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
        self.assertTrue(wait_for(lambda: any(e[:3] == ("result", "STOP", True) for e in drain(self.link)), 0.3))

    def test_stop_jamais_confirme_signale(self):
        self.slave.drop_reply = lambda cmd, seq: cmd == "STOP"
        drain(self.link)
        self.link.stop()
        events = []
        self.assertTrue(wait_for(lambda: events.extend(drain(self.link)) or
                                 any(e[0] == "result" and e[1] == "STOP" for e in events), 1.5))
        result = [e for e in events if e[0] == "result" and e[1] == "STOP"][0]
        self.assertFalse(result[2])

    def test_move_execute_une_seule_fois_si_ack_perdu(self):
        lost = {"n": 0}

        def drop_first_move_ack(cmd, seq):
            if cmd == "MOVE" and lost["n"] == 0:
                lost["n"] += 1
                return True
            return False

        self.slave.drop_reply = drop_first_move_ack
        drain(self.link)
        self.link.move("X+", 100)
        events = []
        self.assertTrue(wait_for(lambda: events.extend(drain(self.link)) or
                                 any(e[0] == "result" for e in events), 1.0))
        self.assertIn(("result", "MOVE X+ 100 µm", True, ""), events)
        self.assertEqual([e for e in self.slave.executed if e[0] == "MOVE"], [("MOVE", "X+", 100)])
        self.assertGreaterEqual(self.link.stats["retransmits"], 1)

    def test_move_hors_limites_refuse(self):
        drain(self.link)
        self.link.move("Y+", 2_000_000)
        events = []
        self.assertTrue(wait_for(lambda: events.extend(drain(self.link)) or
                                 any(e[0] == "result" for e in events), 1.0))
        result = [e for e in events if e[0] == "result"][0]
        self.assertFalse(result[2])
        self.assertIn("RANGE", result[3])

    def test_octets_parasites_ignores(self):
        self.slave.to_pi.write(b"\x00\xff#@!garbage\n$9,ACK*00\n")
        time.sleep(0.2)
        self.assertTrue(self.link.online)
        self.assertGreaterEqual(self.link.stats["bad_frames"], 1)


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
            status = client.get("/api/status").get_json()["link"]
            self.assertTrue(status["online"])
            self.assertEqual(status["state"], "IDLE")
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
