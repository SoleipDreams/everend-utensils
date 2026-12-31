"""Formulario contextual de parámetros de una operación."""

from typing import Any, Dict, Optional

from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QStyle
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core.models import OperationDefinition
from ...processors.image_processor import ImageProcessor
from ...processors.video_converter import AUDIO_OUTPUT_CODECS
from ...processors.video_downloader import VideoDownloader


class VideoLinksInput(QPlainTextEdit):
    """Añade los enlaces pegados al campo compartido por el descargador."""

    def __init__(self) -> None:
        super().__init__()
        self.setPlaceholderText("Pega uno o varios enlaces de video")
        self.setMaximumHeight(100)

    def insertFromMimeData(self, source) -> None:
        links = VideoDownloader.split_urls(source.text())
        if links and all(link.lower().startswith(("https://", "http://")) for link in links):
            merged = VideoDownloader.split_urls(f"{self.toPlainText()}\n{source.text()}")
            self.setPlainText("\n".join(merged))
            self.moveCursor(QTextCursor.MoveOperation.End)
        else:
            super().insertFromMimeData(source)


class OperationConfigWidget(QWidget):
    """Genera solo los controles que necesita la operación seleccionada."""

    submitted = Signal(dict)
    back_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.definition: Optional[OperationDefinition] = None
        self.controls: Dict[str, Any] = {}
        self.form_layout = QFormLayout()
        self.title = QLabel()
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.form_group = QGroupBox("Opciones")
        self.form_group.setLayout(self.form_layout)
        self.run_button = QPushButton("Ejecutar operación")
        self.run_button.setObjectName("primaryButton")
        self.run_button.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.run_button.setIconSize(QSize(18, 18))
        self.back_button = QPushButton("Volver a herramientas")
        self.back_button.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_ArrowBack))
        self.back_button.setIconSize(QSize(16, 16))
        self.run_button.clicked.connect(self._submit)
        self.back_button.clicked.connect(self.back_requested)
        self.run_button.setAccessibleName("Ejecutar operación")
        self.back_button.setAccessibleName("Volver a herramientas")

        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        layout.addWidget(self.description)
        layout.addWidget(self.form_group)
        layout.addStretch()
        navigation = QHBoxLayout()
        navigation.addWidget(self.back_button)
        navigation.addStretch()
        navigation.addWidget(self.run_button)
        layout.addLayout(navigation)

    def set_definition(self, definition: OperationDefinition) -> None:
        self.definition = definition
        self.controls.clear()
        self.title.setText(definition.label)
        self.description.setText(definition.description)
        while self.form_layout.rowCount():
            self.form_layout.removeRow(0)
        self.run_button.setEnabled(True)

        if definition.operation_id == "split_pdf":
            control = QSpinBox()
            control.setRange(1, 9999)
            control.setValue(1)
            control.setToolTip("Número de páginas que tendrá cada archivo")
            self.controls["pages_per_file"] = control
            self.form_layout.addRow("Páginas por archivo:", control)
        elif definition.operation_id == "youtube_download":
            url = VideoLinksInput()
            self.controls["url"] = url
            self.form_layout.addRow("Enlaces de video:", url)

            quality = QComboBox()
            quality.addItem("Mejor disponible", "best")
            for value in ("2160", "1440", "1080", "720", "480", "360"):
                quality.addItem(f"{value}p", value)
            quality.setCurrentIndex(3)
            self.controls["quality"] = quality
            container = QComboBox()
            for value in VideoDownloader.VIDEO_FORMATS:
                container.addItem("WebM" if value == "webm" else value.upper(), value)
            container.insertSeparator(container.count())
            for value in AUDIO_OUTPUT_CODECS:
                container.addItem(f"{value.upper()} (audio)", value)
            self.controls["format"] = container
            self.form_layout.addRow("Formato:", container)
            self.form_layout.addRow("Calidad del video:", quality)
            container.currentIndexChanged.connect(
                lambda _index: self.form_layout.setRowVisible(quality, container.currentData() not in AUDIO_OUTPUT_CODECS)
            )
            self.form_layout.addRow(QLabel("Usa esta herramienta únicamente con contenido cuya descarga tengas autorizada."))
        elif definition.operation_id == "convert_video":
            container = QComboBox()
            for value, label in (("mp4", "MP4"), ("mov", "MOV"), ("mkv", "MKV"), ("webm", "WebM"), ("avi", "AVI")):
                container.addItem(label, value)
            container.insertSeparator(container.count())
            for value in AUDIO_OUTPUT_CODECS:
                container.addItem(f"{value.upper()} (audio)", value)
            profile = QComboBox()
            profile.addItem("Compatible · estándar", "compatible")
            profile.addItem("Edición · ProRes 422 (MOV)", "editing")
            profile.currentIndexChanged.connect(
                lambda _index: container.setCurrentIndex(container.findData("mov"))
                if profile.currentData() == "editing" else None
            )
            self.controls.update(container=container, profile=profile)
            self.form_layout.addRow("Formato de salida:", container)
            self.form_layout.addRow("Perfil:", profile)
            profile_hint = QLabel("El perfil ProRes conserva más calidad para edición y genera archivos más grandes.")
            self.form_layout.addRow(profile_hint)

            def update_profile(_index: int) -> None:
                value = container.currentData()
                if value != "mov" and profile.currentData() == "editing":
                    profile.setCurrentIndex(profile.findData("compatible"))
                self.form_layout.setRowVisible(profile, value not in AUDIO_OUTPUT_CODECS)
                self.form_layout.setRowVisible(profile_hint, value not in AUDIO_OUTPUT_CODECS)

            container.currentIndexChanged.connect(update_profile)
        elif definition.operation_id == "add_watermark":
            control = QLineEdit()
            control.setPlaceholderText("Ejemplo: CONFIDENCIAL")
            control.textChanged.connect(lambda text: self.run_button.setEnabled(bool(text.strip())))
            self.controls["watermark_text"] = control
            self.form_layout.addRow("Texto:", control)
            self.run_button.setEnabled(False)
        elif "password" in definition.parameters:
            control = QLineEdit()
            control.setEchoMode(QLineEdit.EchoMode.Password)
            control.textChanged.connect(lambda text: self.run_button.setEnabled(bool(text)))
            self.controls["password"] = control
            self.form_layout.addRow("Contraseña:", control)
            self.run_button.setEnabled(False)
        elif definition.operation_id == "resize_image":
            width = self._spin(10, 10000, 800)
            height = self._spin(10, 10000, 600)
            self.controls.update(width=width, height=height)
            self.form_layout.addRow("Ancho (px):", width)
            self.form_layout.addRow("Alto (px):", height)
        elif definition.operation_id == "enhance_image":
            scale = QComboBox()
            scale.addItem("2×", 2)
            scale.addItem("3×", 3)
            scale.addItem("4×", 4)
            tile_size = QComboBox()
            tile_size.addItem("Automático", 0)
            tile_size.addItem("128 px", 128)
            tile_size.addItem("256 px", 256)
            tile_size.addItem("512 px", 512)
            tile_size.setCurrentIndex(2)
            scale.setToolTip("Escala final de salida con Real-ESRGAN")
            tile_size.setToolTip("Usa teselas pequeñas si la imagen consume mucha memoria")
            self.controls.update(scale=scale, tile_size=tile_size)
            self.form_layout.addRow("Escala de salida:", scale)
            self.form_layout.addRow("Tamaño de tesela:", tile_size)
            self.form_layout.addRow(QLabel("La primera ejecución descargará el modelo Real-ESRGAN."))
        elif definition.operation_id == "compress_image":
            quality = self._spin(1, 100, 85)
            quality.setSuffix(" %")
            self.controls["quality"] = quality
            self.form_layout.addRow("Calidad:", quality)
        elif definition.operation_id == "crop_image":
            for name, label, value in (("x", "X:", 0), ("y", "Y:", 0), ("width", "Ancho:", 400), ("height", "Alto:", 300)):
                control = self._spin(0 if name in ("x", "y") else 10, 10000, value)
                self.controls[name] = control
                self.form_layout.addRow(label, control)
        elif definition.operation_id == "convert_format":
            control = QComboBox()
            for image_format in ImageProcessor.get_supported_output_formats():
                control.addItem(image_format["label"], image_format)
            control.setToolTip("Formatos disponibles según los codecs instalados en Pillow")
            self.controls["format"] = control
            self.form_layout.addRow("Formato destino:", control)
        elif definition.operation_id == "audio_to_text":
            control = QComboBox()
            control.addItem("Español", "es")
            control.addItem("Inglés", "en")
            self.controls["language"] = control
            self.form_layout.addRow("Idioma:", control)
            self.form_layout.addRow(QLabel("El modelo Whisper se descargará al usar audio por primera vez."))
        else:
            self.form_layout.addRow(QLabel("Esta operación no requiere configuración adicional."))

        self.run_button.setEnabled(definition.operation_id != "add_watermark")

    @staticmethod
    def _spin(minimum: int, maximum: int, value: int) -> QSpinBox:
        control = QSpinBox()
        control.setRange(minimum, maximum)
        control.setValue(value)
        return control

    def _submit(self) -> None:
        if not self.definition:
            return
        params: Dict[str, Any] = {}
        for name, control in self.controls.items():
            if isinstance(control, QComboBox):
                data = control.currentData()
                if name == "format" and isinstance(data, dict):
                    params["format"] = data["format"]
                    params["extension"] = data["extension"]
                else:
                    params[name] = data if data is not None else control.currentText()
            elif isinstance(control, QLineEdit):
                params[name] = control.text() if name == "password" else control.text().strip()
            elif isinstance(control, QPlainTextEdit):
                params[name] = control.toPlainText().strip()
            else:
                params[name] = control.value()
        self.submitted.emit(params)
