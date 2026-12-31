"""Ventana principal y flujo guiado de Everend Utensils."""

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QStyle,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from ..core.models import CancellationToken, OperationRequest, OperationResult
from ..core.operation_registry import OperationRegistry
from ..core.operation_service import OperationService
from ..processors.audio_processor import AudioProcessor
from ..processors.image_processor import ImageProcessor
from ..processors.pdf_processor import PDFProcessor
from ..processors.worker_thread import WorkerThread
from ..utils.config import Config
from ..utils.file_manager import OutputManager as FileManager
from .widgets.drop_zone import FileDropZone
from .widgets.operation_config import OperationConfigWidget, VideoLinksInput
from .widgets.operation_selector import OperationSelectorScroll
from .widgets.output_manager import OutputManager


class MainWindow(QMainWindow):
    """Shell de la aplicación; el procesamiento vive en OperationService."""

    def __init__(self) -> None:
        super().__init__()
        self.config = Config()
        self.file_manager = FileManager(self.config.get_output_folder())
        self.pdf_processor = PDFProcessor()
        self.image_processor = ImageProcessor()
        self.audio_processor = AudioProcessor()
        self.operation_service = OperationService(
            self.file_manager,
            self.pdf_processor,
            self.image_processor,
            self.audio_processor,
        )
        self.current_worker: Optional[WorkerThread] = None
        self.cancellation_token: Optional[CancellationToken] = None
        self.selected_definition = None
        self.selected_files: List[Path] = []
        self.workflow_mode = "automatic"

        self.init_ui()
        self.load_styles()
        self.connect_signals()

        geometry = self.config.get_window_geometry()
        if geometry:
            self.restoreGeometry(geometry)

    def init_ui(self) -> None:
        self.setWindowTitle("Everend Utensils")
        self.setMinimumSize(960, 680)
        self._set_app_icon()

        self.create_menu_bar()
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(28, 20, 28, 12)
        root.setSpacing(14)

        header = QFrame()
        header.setObjectName("appHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 4)
        header_layout.setSpacing(12)

        logo_label = QLabel()
        logo_label.setObjectName("appLogo")
        logo_label.setFixedSize(48, 48)
        logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_path = Path(__file__).resolve().parents[2] / "assets" / "brand" / "everend-utensils-logo.png"
        if logo_path.exists():
            pixmap = QPixmap(str(logo_path)).scaled(
                48,
                48,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            logo_label.setPixmap(pixmap)
        logo_label.setAccessibleName("Logo de Everend Utensils")

        header_text = QVBoxLayout()
        header_text.setContentsMargins(0, 0, 0, 0)
        header_text.setSpacing(2)
        self.title_label = QLabel("Everend Utensils")
        self.title_label.setObjectName("appTitle")
        self.subtitle_label = QLabel("Procesa documentos, imágenes y audio desde un solo lugar")
        self.subtitle_label.setObjectName("appSubtitle")
        self.step_label = QLabel("Paso 1 de 4 · Agrega tus archivos")
        self.step_label.setObjectName("stepLabel")
        header_text.addWidget(self.title_label)
        header_text.addWidget(self.subtitle_label)
        header_text.addSpacing(4)
        header_text.addWidget(self.step_label)
        header_layout.addWidget(logo_label)
        header_layout.addLayout(header_text, 1)
        root.addWidget(header)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._create_start_page())
        self.pages.addWidget(self._create_operation_page())
        self.pages.addWidget(self._create_config_page())
        self.pages.addWidget(self._create_processing_page())
        self.pages.addWidget(self._create_results_page())
        self.pages.addWidget(self._create_directed_file_page())
        root.addWidget(self.pages, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)
        self.progress_bar.setAccessibleName("Progreso de la operación")
        root.addWidget(self.progress_bar)

        self.status_bar = QStatusBar()
        self.status_bar.showMessage("Listo")
        self.setStatusBar(self.status_bar)

    def _create_start_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(14)

        intro = QLabel("Elige cómo quieres trabajar")
        intro.setObjectName("pageTitle")
        intro.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(intro)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)

        self.automatic_mode_radio, automatic_card = self._create_mode_card(
            "Automático",
            "Agrega tus archivos y Everend mostrará las herramientas compatibles.",
        )
        self.directed_mode_radio, directed_card = self._create_mode_card(
            "Dirigido",
            "Elige primero una herramienta y después agrega los archivos que necesita.",
        )
        self.mode_group.addButton(self.automatic_mode_radio)
        self.mode_group.addButton(self.directed_mode_radio)
        self.automatic_mode_radio.setChecked(True)
        mode_row.addWidget(automatic_card)
        mode_row.addWidget(directed_card)
        layout.addLayout(mode_row)

        self.mode_pages = QStackedWidget()
        self.mode_pages.setObjectName("modePages")

        automatic_page = QWidget()
        automatic_layout = QVBoxLayout(automatic_page)
        automatic_layout.setContentsMargins(0, 4, 0, 0)
        automatic_layout.setSpacing(12)

        automatic_intro = QLabel("Comienza con uno o varios archivos")
        automatic_intro.setObjectName("sectionLabel")
        automatic_intro.setAlignment(Qt.AlignmentFlag.AlignCenter)
        automatic_layout.addWidget(automatic_intro)

        self.open_files_button = QPushButton("Abrir archivos")
        self.open_files_button.setObjectName("primaryButton")
        self.open_files_button.setIcon(self._standard_icon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.open_files_button.setIconSize(QSize(18, 18))
        self.open_files_button.setMinimumHeight(48)
        self.open_files_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.open_files_button.setAccessibleName("Abrir archivos")
        button_row = QHBoxLayout()
        button_row.addStretch()
        button_row.addWidget(self.open_files_button)
        button_row.addStretch()
        automatic_layout.addLayout(button_row)

        youtube_row = QHBoxLayout()
        youtube_row.addWidget(QLabel("Enlaces de video:"))
        self.youtube_url_input = VideoLinksInput()
        youtube_row.addWidget(self.youtube_url_input, 1)
        self.youtube_url_button = QPushButton("Configurar descarga")
        self.youtube_url_button.setObjectName("secondaryButton")
        self.youtube_url_button.setEnabled(False)
        youtube_row.addWidget(self.youtube_url_button)
        automatic_layout.addLayout(youtube_row)

        self.drop_zone = FileDropZone()
        automatic_layout.addWidget(self.drop_zone, 1)

        self.supported_label = QLabel("PDF · formatos de imagen compatibles con Pillow · MP3 · WAV · OGG · OPUS · M4A · FLAC")
        self.supported_label.setObjectName("mutedLabel")
        self.supported_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        automatic_layout.addWidget(self.supported_label)

        self.continue_button = QPushButton("Continuar con estos archivos")
        self.continue_button.setObjectName("primaryButton")
        self.continue_button.setIcon(self._standard_icon(QStyle.StandardPixmap.SP_ArrowForward))
        self.continue_button.setIconSize(QSize(18, 18))
        self.continue_button.setEnabled(False)
        self.continue_button.setAccessibleName("Continuar con estos archivos")
        button_row = QHBoxLayout()
        button_row.addStretch()
        button_row.addWidget(self.continue_button)
        button_row.addStretch()
        automatic_layout.addLayout(button_row)

        directed_page = QWidget()
        directed_layout = QVBoxLayout(directed_page)
        directed_layout.setContentsMargins(0, 4, 0, 0)
        directed_layout.setSpacing(8)
        directed_intro = QLabel("Elige una herramienta para continuar")
        directed_intro.setObjectName("sectionLabel")
        directed_intro.setAlignment(Qt.AlignmentFlag.AlignCenter)
        directed_layout.addWidget(directed_intro)
        directed_hint = QLabel("La siguiente pantalla aceptará únicamente los archivos compatibles con la herramienta elegida.")
        directed_hint.setObjectName("mutedLabel")
        directed_hint.setWordWrap(True)
        directed_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        directed_layout.addWidget(directed_hint)
        self.directed_operation_selector = OperationSelectorScroll()
        self.directed_operation_selector.setObjectName("directedOperationSelector")
        self.directed_operation_selector.set_operations([item for item in OperationRegistry.all() if not item.agent_only and not item.person_only])
        directed_layout.addWidget(self.directed_operation_selector, 1)

        self.mode_pages.addWidget(automatic_page)
        self.mode_pages.addWidget(directed_page)
        layout.addWidget(self.mode_pages, 1)
        return page

    def _create_mode_card(self, title: str, description: str):
        card = QFrame()
        card.setObjectName("modeCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(5)
        radio = QRadioButton(title)
        radio.setObjectName("modeChoice")
        description_label = QLabel(description)
        description_label.setObjectName("modeDescription")
        description_label.setWordWrap(True)
        card_layout.addWidget(radio)
        card_layout.addWidget(description_label)
        return radio, card

    def _create_operation_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.operation_files_label = QLabel()
        self.operation_files_label.setObjectName("selectionSummary")
        self.operation_files_label.setWordWrap(True)
        layout.addWidget(self.operation_files_label)

        self.operation_selector = OperationSelectorScroll()
        layout.addWidget(self.operation_selector, 1)

        self.operation_back_button = QPushButton("Volver a archivos")
        self.operation_back_button.setIcon(self._standard_icon(QStyle.StandardPixmap.SP_ArrowBack))
        self.operation_back_button.setIconSize(QSize(16, 16))
        self.operation_back_button.setAccessibleName("Volver a archivos")
        nav = QHBoxLayout()
        nav.addWidget(self.operation_back_button)
        nav.addStretch()
        layout.addLayout(nav)
        return page

    def _create_directed_file_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(12)

        self.directed_operation_summary = QLabel()
        self.directed_operation_summary.setObjectName("selectionSummary")
        self.directed_operation_summary.setWordWrap(True)
        layout.addWidget(self.directed_operation_summary)

        title = QLabel("Agrega los archivos de esta herramienta")
        title.setObjectName("pageTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        self.directed_open_files_button = QPushButton("Abrir archivos")
        self.directed_open_files_button.setObjectName("primaryButton")
        self.directed_open_files_button.setIcon(self._standard_icon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.directed_open_files_button.setIconSize(QSize(18, 18))
        open_row = QHBoxLayout()
        open_row.addStretch()
        open_row.addWidget(self.directed_open_files_button)
        open_row.addStretch()
        layout.addLayout(open_row)

        self.directed_drop_zone = FileDropZone()
        layout.addWidget(self.directed_drop_zone, 1)

        self.directed_supported_label = QLabel()
        self.directed_supported_label.setObjectName("mutedLabel")
        self.directed_supported_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.directed_supported_label.setWordWrap(True)
        layout.addWidget(self.directed_supported_label)

        self.directed_continue_button = QPushButton("Continuar a configuración")
        self.directed_continue_button.setObjectName("primaryButton")
        self.directed_continue_button.setIcon(self._standard_icon(QStyle.StandardPixmap.SP_ArrowForward))
        self.directed_continue_button.setIconSize(QSize(18, 18))
        self.directed_continue_button.setEnabled(False)
        continue_row = QHBoxLayout()
        continue_row.addStretch()
        continue_row.addWidget(self.directed_continue_button)
        continue_row.addStretch()
        layout.addLayout(continue_row)

        self.directed_back_button = QPushButton("Volver a herramientas")
        self.directed_back_button.setIcon(self._standard_icon(QStyle.StandardPixmap.SP_ArrowBack))
        self.directed_back_button.setIconSize(QSize(16, 16))
        back_row = QHBoxLayout()
        back_row.addWidget(self.directed_back_button)
        back_row.addStretch()
        layout.addLayout(back_row)
        return page

    def _create_config_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.config_files_label = QLabel()
        self.config_files_label.setObjectName("selectionSummary")
        self.config_files_label.setWordWrap(True)
        layout.addWidget(self.config_files_label)
        self.operation_config = OperationConfigWidget()
        layout.addWidget(self.operation_config, 1)
        return page

    def _create_processing_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addStretch()
        self.processing_title = QLabel("Procesando…")
        self.processing_title.setObjectName("pageTitle")
        self.processing_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.processing_title)
        self.processing_detail = QLabel("La aplicación está trabajando en segundo plano.")
        self.processing_detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.processing_detail)
        self.cancel_button = QPushButton("Cancelar operación")
        self.cancel_button.setIcon(self._standard_icon(QStyle.StandardPixmap.SP_MediaStop))
        self.cancel_button.setIconSize(QSize(18, 18))
        self.cancel_button.setAccessibleName("Cancelar operación")
        cancel_row = QHBoxLayout()
        cancel_row.addStretch()
        cancel_row.addWidget(self.cancel_button)
        cancel_row.addStretch()
        layout.addLayout(cancel_row)
        layout.addStretch()
        return page

    def _create_results_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.results_title = QLabel("Operación completada")
        self.results_title.setObjectName("pageTitle")
        layout.addWidget(self.results_title)
        self.output_manager = OutputManager()
        self.output_manager.set_output_folder(self.file_manager.base_output)
        layout.addWidget(self.output_manager, 1)

        self.new_operation_button = QPushButton("Procesar otros archivos")
        self.new_operation_button.setObjectName("primaryButton")
        self.new_operation_button.setIcon(self._standard_icon(QStyle.StandardPixmap.SP_BrowserReload))
        self.new_operation_button.setIconSize(QSize(18, 18))
        self.new_operation_button.setAccessibleName("Procesar otros archivos")
        nav = QHBoxLayout()
        nav.addStretch()
        nav.addWidget(self.new_operation_button)
        nav.addStretch()
        layout.addLayout(nav)
        return page

    def create_menu_bar(self) -> None:
        file_menu = self.menuBar().addMenu("Archivo")
        open_action = QAction("Abrir archivos…", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self.open_files_dialog)
        file_menu.addAction(open_action)
        file_menu.addSeparator()
        exit_action = QAction("Salir", self)
        exit_action.setShortcut("Ctrl+Q")
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        config_menu = self.menuBar().addMenu("Configuración")
        output_action = QAction("Cambiar carpeta de salida…", self)
        output_action.triggered.connect(self.change_output_folder)
        config_menu.addAction(output_action)

        help_menu = self.menuBar().addMenu("Ayuda")
        about_action = QAction("Acerca de", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

    @staticmethod
    def _standard_icon(pixmap: QStyle.StandardPixmap) -> QIcon:
        """Obtiene iconos nativos consistentes con el sistema operativo."""
        return QApplication.style().standardIcon(pixmap)

    def _set_app_icon(self) -> None:
        """Usa el icono de marca en la ventana y la barra de tareas."""
        icon_path = Path(__file__).resolve().parents[2] / "resources" / "branding" / "everend-utensils.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

    def connect_signals(self) -> None:
        self.automatic_mode_radio.clicked.connect(lambda: self._set_workflow_mode("automatic"))
        self.directed_mode_radio.clicked.connect(lambda: self._set_workflow_mode("directed"))
        self.open_files_button.clicked.connect(self.open_files_dialog)
        self.youtube_url_input.textChanged.connect(
            lambda: self.youtube_url_button.setEnabled(bool(self.youtube_url_input.toPlainText().strip()))
        )
        self.youtube_url_button.clicked.connect(self.start_youtube_from_url)
        self.continue_button.clicked.connect(lambda: self._go_to(1))
        self.operation_back_button.clicked.connect(lambda: self._go_to(0))
        self.drop_zone.files_dropped.connect(self.on_files_changed)
        self.drop_zone.files_cleared.connect(self.on_files_changed)
        self.operation_selector.operation_selected.connect(self.select_operation)
        self.directed_operation_selector.operation_selected.connect(self.select_directed_operation)
        self.directed_open_files_button.clicked.connect(lambda: self.open_files_dialog(self.directed_drop_zone))
        self.directed_drop_zone.files_dropped.connect(self.on_directed_files_changed)
        self.directed_drop_zone.files_cleared.connect(self.on_directed_files_changed)
        self.directed_continue_button.clicked.connect(self.continue_directed)
        self.directed_back_button.clicked.connect(lambda: self._go_to(0))
        self.operation_config.submitted.connect(self.start_operation)
        self.operation_config.back_requested.connect(self._back_from_config)
        self.cancel_button.clicked.connect(self.cancel_operation)
        self.new_operation_button.clicked.connect(self.reset_workflow)

    def _set_workflow_mode(self, mode: str) -> None:
        self.workflow_mode = mode
        self.mode_pages.setCurrentIndex(0 if mode == "automatic" else 1)
        if mode == "automatic":
            self.selected_files = self.drop_zone.get_files()
            self.continue_button.setEnabled(bool(self.selected_files))
        else:
            self.selected_files = self.directed_drop_zone.get_files()
        self._update_step_label(0)

    def _back_from_config(self) -> None:
        self._go_to(5 if self.workflow_mode == "directed" else 1)

    def _go_to(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self._update_step_label(index)

    def _update_step_label(self, index: int) -> None:
        labels = {
            0: (
                "Automático · Paso 1 de 4 · Agrega tus archivos"
                if self.workflow_mode == "automatic"
                else "Dirigido · Paso 1 de 4 · Elige una herramienta"
            ),
            1: "Paso 2 de 4 · Elige una herramienta",
            2: "Paso 3 de 4 · Configura la operación",
            3: "Paso 4 de 4 · Procesando",
            4: "Listo · Revisa tus resultados",
            5: "Dirigido · Paso 2 de 4 · Agrega tus archivos",
        }
        self.step_label.setText(labels[index])

    def on_files_changed(self, _files=None) -> None:
        self.selected_files = self.drop_zone.get_files()
        has_files = bool(self.selected_files)
        self.continue_button.setEnabled(has_files)
        if has_files:
            self.operation_files_label.setText(self._file_summary())
            self.config_files_label.setText(self._file_summary())
            self.operation_selector.set_operations(OperationRegistry.compatible(self.selected_files))
            self.status_bar.showMessage(f"{len(self.selected_files)} archivo(s) seleccionado(s)")
        else:
            self.operation_selector.set_operations([])
            self.status_bar.showMessage("Agrega archivos para comenzar")

    def start_youtube_from_url(self) -> None:
        """Abre la configuración del descargador desde el modo automático."""
        url = self.youtube_url_input.toPlainText().strip()
        if not url:
            return
        self.selected_definition = OperationRegistry.get("youtube_download")
        self.selected_files = []
        self.operation_config.set_definition(self.selected_definition)
        url_control = self.operation_config.controls.get("url")
        if isinstance(url_control, VideoLinksInput):
            url_control.setPlainText(url)
        self.config_files_label.setText("Descarga desde enlaces")
        self._go_to(2)

    def _file_summary(self, files: Optional[List[Path]] = None) -> str:
        selected = self.selected_files if files is None else files
        names = ", ".join(path.name for path in selected[:4])
        if len(selected) > 4:
            names += f" y {len(selected) - 4} más"
        return f"{len(selected)} archivo(s): {names}"

    def select_operation(self, operation_id: str) -> None:
        self.selected_definition = OperationRegistry.get(operation_id)
        self.operation_config.set_definition(self.selected_definition)
        self.config_files_label.setText(self._file_summary())
        self._go_to(2)

    def select_directed_operation(self, operation_id: str) -> None:
        self.selected_definition = OperationRegistry.get(operation_id)
        if operation_id == "youtube_download":
            self.selected_files = []
            self.operation_config.set_definition(self.selected_definition)
            self.config_files_label.setText("Fuente: URL del video")
            self._go_to(2)
            return
        self.directed_drop_zone.clear_files()
        self.directed_drop_zone.set_allowed_extensions(self.selected_definition.extensions)
        self.directed_operation_summary.setText(
            f"Herramienta elegida: {self.selected_definition.label}\n{self.selected_definition.description}"
        )
        hint = (
            f"{self._file_requirement(self.selected_definition)} · "
            f"Extensiones: {self._format_extensions(self.selected_definition.extensions)}"
        )
        if self.selected_definition.dependency_hint:
            hint += f" · {self.selected_definition.dependency_hint}"
        self.directed_supported_label.setText(hint)
        self.directed_continue_button.setEnabled(False)
        self.selected_files = []
        self._go_to(5)

    def continue_directed(self) -> None:
        if not self.selected_definition or not self.selected_definition.supports(self.selected_files):
            return
        self.operation_config.set_definition(self.selected_definition)
        self.config_files_label.setText(self._file_summary())
        self._go_to(2)

    @staticmethod
    def _file_requirement(definition) -> str:
        if definition.min_files == definition.max_files:
            return f"Selecciona exactamente {definition.min_files} archivo(s)"
        if definition.max_files is None:
            return f"Selecciona al menos {definition.min_files} archivo(s)"
        return f"Selecciona entre {definition.min_files} y {definition.max_files} archivos"

    @staticmethod
    def _format_extensions(extensions) -> str:
        values = sorted(extensions)
        if len(values) > 12:
            return ", ".join(values[:12]) + ", …"
        return ", ".join(values)

    def on_directed_files_changed(self, _files=None) -> None:
        self.selected_files = self.directed_drop_zone.get_files()
        valid = bool(self.selected_definition and self.selected_definition.supports(self.selected_files))
        self.directed_continue_button.setEnabled(valid)
        if not self.selected_files:
            self.status_bar.showMessage("Agrega archivos para continuar")
        elif valid:
            self.status_bar.showMessage(f"{len(self.selected_files)} archivo(s) listo(s) para la herramienta")
        else:
            self.status_bar.showMessage(self._file_requirement(self.selected_definition))

    def start_operation(self, parameters: dict) -> None:
        url_operation = self.selected_definition and self.selected_definition.operation_id == "youtube_download"
        if not self.selected_definition or (not self.selected_files and not url_operation):
            return
        request = OperationRequest(
            operation_id=self.selected_definition.operation_id,
            input_files=self.selected_files,
            parameters=parameters,
            output_folder=self.file_manager.base_output,
        )
        self.cancellation_token = CancellationToken()
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.cancel_button.setEnabled(True)
        self.processing_title.setText(f"{self.selected_definition.label}…")
        self.processing_detail.setText("Puedes cancelar el trabajo si necesitas detenerlo.")
        self._go_to(3)

        worker: Optional[WorkerThread] = None

        def process() -> OperationResult:
            return self.operation_service.run(
                request,
                progress_callback=worker.progress.emit,
                cancellation_token=self.cancellation_token,
            )

        worker = WorkerThread(process, cancellation_token=self.cancellation_token)
        self.current_worker = worker
        worker.progress.connect(self.progress_bar.setValue)
        worker.status.connect(self.processing_detail.setText)
        worker.finished.connect(self.on_operation_finished)
        worker.error.connect(self.on_operation_error)
        worker.start()

    def on_operation_finished(self, result: OperationResult) -> None:
        self.progress_bar.setVisible(False)
        self.cancel_button.setEnabled(False)
        self.output_manager.add_multiple_files(result.output_files, "success")
        self.results_title.setText(f"{self.selected_definition.label} completada")
        status = f"Listo: {len(result.output_files)} archivo(s) generado(s)"
        if result.metadata.get("text"):
            try:
                import pyperclip
                pyperclip.copy(result.metadata["text"])
                status += " · Texto copiado al portapapeles"
            except Exception:
                status += " · Texto guardado en el archivo"
        self.status_bar.showMessage(status)
        self._go_to(4)
        self.current_worker = None
        if errors := result.metadata.get("download_errors"):
            QMessageBox.warning(
                self, "Algunos enlaces no se descargaron",
                "\n\n".join(f"{error['url']}\n{error['message']}" for error in errors),
            )

    def on_operation_error(self, error_message: str) -> None:
        self.progress_bar.setVisible(False)
        self.cancel_button.setEnabled(False)
        self.current_worker = None
        short_message = error_message.split("\n\nDetalle:", 1)[0]
        self.status_bar.showMessage("No se pudo completar la operación")
        QMessageBox.critical(self, "No se pudo completar", short_message)
        self._go_to(2)

    def cancel_operation(self) -> None:
        if self.cancellation_token:
            self.cancellation_token.cancel()
        self.cancel_button.setEnabled(False)
        self.processing_detail.setText("Cancelando…")

    def reset_workflow(self) -> None:
        if self.current_worker and self.current_worker.isRunning():
            self.cancel_operation()
        self.drop_zone.clear_files()
        self.directed_drop_zone.clear_files()
        self.youtube_url_input.clear()
        self.selected_definition = None
        self.selected_files = []
        self.output_manager.clear_list()
        self._go_to(0)

    def open_files_dialog(self, target_drop_zone: Optional[FileDropZone] = None) -> None:
        target = target_drop_zone or self.drop_zone
        last_folder = self.config.get_last_input_folder() or str(Path.home())
        all_extensions = sorted(target.allowed_extensions)
        audio_extensions_set = {".mp3", ".wav", ".opus", ".ogg", ".m4a", ".aac", ".flac", ".wma"}
        image_extensions = sorted(extension for extension in all_extensions if extension not in {".pdf", *audio_extensions_set})
        audio_extensions = sorted(extension for extension in all_extensions if extension in audio_extensions_set)
        all_filter = " ".join(f"*{extension}" for extension in all_extensions)
        image_filter = " ".join(f"*{extension}" for extension in image_extensions)
        audio_filter = " ".join(f"*{extension}" for extension in audio_extensions)
        filters = [f"Archivos compatibles ({all_filter})"]
        if ".pdf" in all_extensions:
            filters.append("PDF (*.pdf)")
        if image_filter:
            filters.append(f"Imágenes ({image_filter})")
        if audio_filter:
            filters.append(f"Audio ({audio_filter})")
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Seleccionar archivos",
            last_folder,
            ";;".join(filters),
        )
        if files:
            paths = [Path(file) for file in files]
            target.add_files(paths)
            self.config.set_last_input_folder(str(paths[0].parent))

    def change_output_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta de salida", self.config.get_output_folder())
        if folder:
            self.config.set_output_folder(folder)
            self.file_manager = FileManager(folder)
            self.operation_service.file_manager = self.file_manager
            self.output_manager.set_output_folder(self.file_manager.base_output)
            self.status_bar.showMessage(f"Carpeta de salida: {folder}")

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "Acerca de Everend Utensils",
            "<h2>Everend Utensils</h2>"
            "<p>Herramientas para documentos, imágenes y audio.</p>"
            "<p>Arquitectura: Python + PySide6 con procesamiento en segundo plano.</p>",
        )

    def load_styles(self) -> None:
        style_path = Path(__file__).parent / "styles.qss"
        if style_path.exists():
            self.setStyleSheet(style_path.read_text(encoding="utf-8"))

    def closeEvent(self, event) -> None:
        self.config.set_window_geometry(self.saveGeometry())
        if self.current_worker and self.current_worker.isRunning():
            self.cancel_operation()
            self.current_worker.stop()
        event.accept()
