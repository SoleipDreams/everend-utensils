"""Selector visual de operaciones compatibles con los archivos cargados."""

from collections import defaultdict
from typing import Iterable

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import (
    QApplication,
    QGroupBox,
    QPushButton,
    QScrollArea,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from ...core.models import OperationDefinition


class OperationSelector(QWidget):
    """Muestra una lista de acciones filtrada por tipo y cantidad de archivos."""

    operation_selected = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("operationSelector")
        self._layout = QVBoxLayout(self)
        self._layout.setSpacing(12)
        self._layout.addStretch()
        self._empty = None

    def set_operations(self, operations: Iterable[OperationDefinition]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        grouped = defaultdict(list)
        for operation in operations:
            grouped[operation.category].append(operation)

        if not grouped:
            self._empty = QPushButton("No hay herramientas compatibles con estos archivos")
            self._empty.setEnabled(False)
            self._empty.setObjectName("emptyOperationButton")
            self._layout.addWidget(self._empty)
            self._layout.addStretch()
            return

        category_icons = {
            "PDF": QStyle.StandardPixmap.SP_FileIcon,
            "Imágenes": QStyle.StandardPixmap.SP_DesktopIcon,
            "Conversión": QStyle.StandardPixmap.SP_BrowserReload,
            "Audio": QStyle.StandardPixmap.SP_MediaVolume,
        }
        for category, definitions in grouped.items():
            group = QGroupBox(category)
            group_layout = QVBoxLayout(group)
            for definition in definitions:
                button = QPushButton(f"{definition.label}\n{definition.description}")
                button.setObjectName("operationButton")
                icon_type = category_icons.get(category, QStyle.StandardPixmap.SP_CommandLink)
                button.setIcon(QApplication.style().standardIcon(icon_type))
                button.setIconSize(QSize(18, 18))
                button.setMinimumHeight(56)
                button.setToolTip(definition.description)
                button.setAccessibleName(definition.label)
                button.setAccessibleDescription(definition.description)
                button.clicked.connect(lambda checked=False, op=definition.operation_id: self.operation_selected.emit(op))
                group_layout.addWidget(button)
            self._layout.addWidget(group)
        self._layout.addStretch()


class OperationSelectorScroll(QScrollArea):
    """Contenedor con desplazamiento para que la suite pueda crecer sin saturar la ventana."""

    operation_selected = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.selector = OperationSelector()
        self.selector.operation_selected.connect(self.operation_selected)
        self.setWidget(self.selector)

    def set_operations(self, operations: Iterable[OperationDefinition]) -> None:
        self.selector.set_operations(operations)
