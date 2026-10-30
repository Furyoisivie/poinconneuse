import time
import serial

PORT = "/dev/serial0"
BAUDRATE = 9600

with serial.Serial(PORT, BAUDRATE, timeout=1) as uart:
    time.sleep(2)

    commands = [
        "JOG X+ FLAG ON",
        "JOG X+ FLAG OFF",
        "HOME",
        "STOP",
    ]

    for command in commands:
        uart.write((command + "\n").encode("ascii"))
        uart.flush()
        print(f"Commande envoyee : {command}")
        time.sleep(0.5)
