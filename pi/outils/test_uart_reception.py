
import time
import serial

PORT = "/dev/serial0"
BAUDRATE = 9600

commands = [
    "HELP",
    "MOVE X+ 10",
    "MOVE Y- 0.1",
    "STOP",
]

try:
    with serial.Serial(PORT, BAUDRATE, timeout=0.5) as uart:
        print(f"Port ouvert : {PORT} à {BAUDRATE} bauds")
        print("Attente du démarrage...")
        time.sleep(2)

        for command in commands:
            print(f"\n>>> Envoi : {command}")
            uart.write((command + "\n").encode("ascii"))
            uart.flush()

            # Lecture des éventuelles réponses pendant 1,5 seconde
            deadline = time.monotonic() + 1.5
            received = False

            while time.monotonic() < deadline:
                line = uart.readline()
                if line:
                    print("<<< Reçu :", repr(line.decode(
                        "utf-8", errors="replace"
                    )))
                    received = True

            if not received:
                print("<<< Aucune réponse reçue")

except Exception as exc:
    print(f"ERREUR : {type(exc).__name__}: {exc}")
