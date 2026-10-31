"""
protocol.py
Trames UART entre la Raspberry Pi et le microcontrôleur « slave ».

Format (texte, une trame par ligne) :
    $<seq>,<CMD>[,<arg>...]*<CRC>\\n

- seq : 1..255 pour les commandes de la Pi, repris tel quel dans la réponse ;
        0 pour les messages spontanés du slave (EV,..., NAK sans seq fiable).
- CRC : CRC-8 (polynôme 0x07, init 0x00) des octets entre '$' et '*',
        en deux chiffres hexadécimaux majuscules.

Doit rester identique à firmware/lolin_slave/Programme_slave/Programme_slave.ino
(et au futur firmware STM32).
"""

from typing import List, NamedTuple

# Version du protocole, renvoyée par le slave (EV,BOOT,<v> et réponse à VER).
# À incrémenter des deux côtés à chaque changement incompatible.
PROTOCOL_VERSION = 2


class ProtocolError(ValueError):
    pass


class Frame(NamedTuple):
    seq: int
    cmd: str
    args: List[str]


def crc8(data: bytes) -> int:
    """CRC-8 poly 0x07, init 0x00 (CRC-8/SMBUS). crc8(b"123456789") == 0xF4."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def encode(seq: int, cmd: str, *args) -> bytes:
    payload = ",".join([str(seq), cmd, *(str(a) for a in args)]).encode("ascii")
    return b"$" + payload + b"*" + f"{crc8(payload):02X}".encode("ascii") + b"\n"


def decode(line: bytes) -> Frame:
    """Décode une ligne (sans le \\n). Lève ProtocolError si elle est invalide."""
    line = line.strip()
    # Ignore d'éventuels octets parasites avant le début de trame.
    start = line.rfind(b"$")
    if start < 0:
        raise ProtocolError("pas de début de trame")
    line = line[start:]
    if len(line) < 5 or line[-3:-2] != b"*":
        raise ProtocolError("format")

    payload = line[1:-3]
    try:
        received = int(line[-2:], 16)
    except ValueError:
        raise ProtocolError("CRC illisible")
    if received != crc8(payload):
        raise ProtocolError("CRC")

    try:
        fields = payload.decode("ascii").split(",")
    except UnicodeDecodeError:
        raise ProtocolError("caractères invalides")
    if len(fields) < 2 or not fields[0].isdigit():
        raise ProtocolError("format")
    seq = int(fields[0])
    if seq > 255:
        raise ProtocolError("seq")
    return Frame(seq, fields[1], fields[2:])
