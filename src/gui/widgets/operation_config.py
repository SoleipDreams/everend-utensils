"""Formulario contextual de parámetros de una operación."""

from typing import Any, Dict, Optional

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import QApplication, QStyle
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core.models import OperationDefinition
from ...processors.image_processor import ImageProcessor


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

        if definition.operation_id == "split_pdf":
            control = QSpinBox()
            control.setRange(1, 9999)
            control.setValue(1)
            control.setToolTip("Número de páginas que tendrá cada archivo")
            self.controls["pages_per_file"] = control
            self.form_layout.addRow("Páginas por archivo:", control)
        elif definition.operation_id == "add_watermark":
            control = QLineEdit()
            control.setPlaceholderText("Ejemplo: CONFIDENCIAL")
            control.textChanged.connect(lambda text: self.run_button.setEnabled(bool(text.strip())))
            self.controls["watermark_text"] = control
            self.form_layout.addRow("Texto:", control)
            self.run_button.setEnabled(False)
        elif definition.operation_id == "resize_image":
            width = self._spin(10, 10000, 800)
            height = self._spin(10, 10000, 600)
            self.controls.update(width=width, height=height)
            self.form_layout.addRow("Ancho (px):", width)
            self.form_layout.addRow("Alto (px):", height)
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
                    params[name] = data or control.currentText()
            elif isinstance(control, QLineEdit):
                params[name] = control.text().strip()
            else:
                params[name] = control.value()
        self.submitted.emit(params)
