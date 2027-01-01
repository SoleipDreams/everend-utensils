"""«Mejorar imagen con IA» sin descargar ni ejecutar el modelo."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.processors.realesrgan_processor import RealESRGANProcessor


class _Runtime:
    """Imita al ejecutable: amplía por la escala que recibe y guarda con qué se llamó."""

    commands: list[list[str]] = []
    returncode = 0

    def __init__(self, command, **_options):
        self.commands.append(command)
        value = lambda flag: command[command.index(flag) + 1]
        with Image.open(value("-i")) as image:
            image.resize((image.width * int(value("-s")), image.height * int(value("-s")))).save(value("-o"), "PNG")

    def communicate(self, timeout=None):
        return "", None


class EnhanceScaleTests(unittest.TestCase):
    def test_the_model_always_enlarges_four_times_and_the_result_has_the_chosen_size(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "foto ñ.png"
            picture = Image.new("RGB", (30, 20), "white")
            picture.paste("red", (0, 0, 15, 20))
            picture.save(source)
            for scale in (2, 3, 4):
                _Runtime.commands = []
                with self.subTest(scale=scale), patch.object(RealESRGANProcessor, "_ensure_runtime", return_value=(Path(folder) / "exe", Path(folder))), patch(
                    "src.processors.realesrgan_processor.subprocess.Popen", _Runtime
                ):
                    result = RealESRGANProcessor.enhance_image(source, Path(folder) / f"x{scale}.png", scale)
                    command = _Runtime.commands[0]
                    self.assertEqual(command[command.index("-s") + 1], "4")
                    with Image.open(result) as image:
                        self.assertEqual(image.size, (30 * scale, 20 * scale))
                        self.assertEqual(image.convert("RGB").getpixel((2, 2)), (255, 0, 0))
                        self.assertEqual(image.convert("RGB").getpixel((image.width - 3, 2)), (255, 255, 255))


if __name__ == "__main__":
    unittest.main()
