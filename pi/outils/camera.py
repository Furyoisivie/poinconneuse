
#!/usr/bin/env python3
"""
camera.py
Acquisition vidéo pour Raspberry Pi 4 + caméra CSI OV5647.

Dépendances :
    python3-picamera2
    python3-opencv
    python3-numpy
"""

import time
import cv2
from picamera2 import Picamera2


class Camera:
    """Gestion de l'acquisition d'images depuis la caméra CSI."""

    def __init__(
        self,
        width=1296,
        height=972,
        frame_rate=30,
        jpeg_quality=85
    ):
        self.width = width
        self.height = height
        self.frame_rate = frame_rate
        self.jpeg_quality = jpeg_quality
        self.picam2 = None
        self.started = False

    def start(self):
        """Configure et démarre la caméra."""
        if self.started:
            return self

        self.picam2 = Picamera2()

        config = self.picam2.create_video_configuration(
            main={
                "size": (self.width, self.height),
                "format": "RGB888"
            },
            buffer_count=4,
            controls={
                "FrameRate": self.frame_rate
            }
        )

        self.picam2.configure(config)
        self.picam2.start()

        # Stabilisation de l'exposition automatique.
        time.sleep(2)

        self.started = True
        print(
            f"Caméra démarrée : "
            f"{self.width}x{self.height} à {self.frame_rate} FPS"
        )

        return self

    def get_frame(self):
        """
        Retourne une image OpenCV BGR.
        Retourne None si la caméra n'est pas démarrée.
        """
        if not self.started:
            return None

        # Picamera2 renvoie une image RGB.
        frame_rgb = self.picam2.capture_array()

        # OpenCV travaille habituellement en BGR.
        frame_bgr = cv2.cvtColor(
            frame_rgb,
            cv2.COLOR_RGB2BGR
        )

        return frame_bgr

    def get_jpeg(self, frame=None):
        """
        Encode une image en JPEG.
        Utile pour un flux vidéo HTTP.
        Retourne les octets JPEG, ou None en cas d'échec.
        """
        if frame is None:
            frame = self.get_frame()

        if frame is None:
            return None

        success, encoded = cv2.imencode(
            ".jpg",
            frame,
            [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality]
        )

        if not success:
            return None

        return encoded.tobytes()

    def stop(self):
        """Arrête proprement la caméra."""
        if self.picam2 is not None and self.started:
            self.picam2.stop()
            self.picam2.close()
            self.started = False
            self.picam2 = None
            print("Caméra arrêtée.")


def main():
    """Test autonome de l'acquisition, sans interface graphique."""
    camera = Camera()

    try:
        camera.start()

        # Capture et sauvegarde d'une image de test.
        frame = camera.get_frame()

        if frame is None:
            raise RuntimeError("Impossible de récupérer une image.")

        output_file = "/tmp/camera_test.jpg"

        if not cv2.imwrite(output_file, frame):
            raise RuntimeError("Impossible d'enregistrer l'image.")

        print(f"Image enregistrée : {output_file}")
        print(f"Dimensions obtenues : {frame.shape[1]}x{frame.shape[0]}")

    except KeyboardInterrupt:
        print("\nInterruption demandée.")

    finally:
        camera.stop()


if __name__ == "__main__":
    main()
