"""
Panel de herramientas con pestañas para operaciones PDF, Imágenes y Audio.
"""
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QStyle,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import QSize, Signal
from ...processors.image_processor import ImageProcessor


class ToolPanel(QWidget):
    """Panel con herramientas organizadas por categorías."""
    
    # Señales con (operación, parámetros)
    operation_requested = Signal(str, dict)
    
    def __init__(self):
        """Inicializa el panel de herramientas."""
        super().__init__()
        self.init_ui()
        self.set_enabled(False)
    
    def init_ui(self):
        """Configura la interfaz."""
        layout = QVBoxLayout()
        
        # Pestañas
        self.tabs = QTabWidget()
        self.tabs.setIconSize(QSize(16, 16))
        
        # Pestaña PDF
        self.pdf_tab = self.create_pdf_tab()
        self.tabs.addTab(
            self.pdf_tab,
            QApplication.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon),
            "PDF",
        )
        
        # Pestaña Imágenes
        self.image_tab = self.create_image_tab()
        self.tabs.addTab(
            self.image_tab,
            QApplication.style().standardIcon(QStyle.StandardPixmap.SP_DesktopIcon),
            "Imágenes",
        )
        
        # Pestaña Audio
        self.audio_tab = self.create_audio_tab()
        self.tabs.addTab(
            self.audio_tab,
            QApplication.style().standardIcon(QStyle.StandardPixmap.SP_MediaVolume),
            "Audio",
        )
        
        layout.addWidget(self.tabs)
        self.setLayout(layout)
    
    def create_pdf_tab(self) -> QWidget:
        """Crea la pestaña de operaciones PDF."""
        widget = QWidget()
        layout = QVBoxLayout()
        
        # Grupo: Manipulación
        manip_group = QGroupBox("Manipulación")
        manip_layout = QGridLayout()
        
        self.merge_btn = QPushButton("Fusionar PDFs")
        self.merge_btn.clicked.connect(lambda: self.operation_requested.emit("merge_pdfs", {}))
        
        self.split_btn = QPushButton("Dividir PDF")
        self.split_btn.clicked.connect(lambda: self.operation_requested.emit("split_pdf", {}))
        
        self.compress_btn = QPushButton("Comprimir PDF")
        self.compress_btn.clicked.connect(lambda: self.operation_requested.emit("compress_pdf", {}))
        
        manip_layout.addWidget(self.merge_btn, 0, 0)
        manip_layout.addWidget(self.split_btn, 0, 1)
        manip_layout.addWidget(self.compress_btn, 1, 0)
        manip_group.setLayout(manip_layout)
        
        # Grupo: Extracción
        extract_group = QGroupBox("Extracción")
        extract_layout = QGridLayout()
        
        self.extract_text_btn = QPushButton("Extraer Texto")
        self.extract_text_btn.clicked.connect(lambda: self.operation_requested.emit("extract_text", {}))
        
        self.extract_images_btn = QPushButton("Extraer Imágenes")
        self.extract_images_btn.clicked.connect(lambda: self.operation_requested.emit("extract_images", {}))
        
        extract_layout.addWidget(self.extract_text_btn, 0, 0)
        extract_layout.addWidget(self.extract_images_btn, 0, 1)
        extract_group.setLayout(extract_layout)
        
        # Grupo: Marca de Agua
        watermark_group = QGroupBox("Marca de Agua")
        watermark_layout = QVBoxLayout()
        
        wm_input_layout = QHBoxLayout()
        wm_input_layout.addWidget(QLabel("Texto:"))
        self.watermark_input = QLineEdit()
        self.watermark_input.setPlaceholderText("Texto de marca de agua")
        wm_input_layout.addWidget(self.watermark_input)
        
        self.add_watermark_btn = QPushButton("Añadir Marca de Agua")
        self.add_watermark_btn.clicked.connect(self.request_add_watermark)
        
        watermark_layout.addLayout(wm_input_layout)
        watermark_layout.addWidget(self.add_watermark_btn)
        watermark_group.setLayout(watermark_layout)

        # Grupo: Conversiones desde PDF
        pdf_conversion_group = QGroupBox("Conversiones")
        pdf_conversion_layout = QGridLayout()

        self.pdf_to_word_btn = QPushButton("PDF → Word")
        self.pdf_to_word_btn.clicked.connect(lambda: self.operation_requested.emit("pdf_to_word", {}))

        self.pdf_to_images_btn = QPushButton("PDF → Imágenes")
        self.pdf_to_images_btn.clicked.connect(lambda: self.operation_requested.emit("pdf_to_images", {}))

        pdf_conversion_layout.addWidget(self.pdf_to_word_btn, 0, 0)
        pdf_conversion_layout.addWidget(self.pdf_to_images_btn, 0, 1)
        pdf_conversion_group.setLayout(pdf_conversion_layout)
        
        # Añadir grupos
        layout.addWidget(manip_group)
        layout.addWidget(extract_group)
        layout.addWidget(watermark_group)
        layout.addWidget(pdf_conversion_group)
        layout.addStretch()
        
        widget.setLayout(layout)
        return widget
    
    def create_image_tab(self) -> QWidget:
        """Crea la pestaña de operaciones con imágenes."""
        widget = QWidget()
        layout = QVBoxLayout()
        
        # Grupo: Redimensionar
        resize_group = QGroupBox("Redimensionar")
        resize_layout = QVBoxLayout()
        
        size_layout = QHBoxLayout()
        size_layout.addWidget(QLabel("Ancho:"))
        self.width_input = QSpinBox()
        self.width_input.setRange(10, 10000)
        self.width_input.setValue(800)
        size_layout.addWidget(self.width_input)
        
        size_layout.addWidget(QLabel("Alto:"))
        self.height_input = QSpinBox()
        self.height_input.setRange(10, 10000)
        self.height_input.setValue(600)
        size_layout.addWidget(self.height_input)
        
        self.resize_btn = QPushButton("Redimensionar")
        self.resize_btn.clicked.connect(self.request_resize)
        
        resize_layout.addLayout(size_layout)
        resize_layout.addWidget(self.resize_btn)
        resize_group.setLayout(resize_layout)
        
        # Grupo: Comprimir
        compress_group = QGroupBox("Comprimir")
        compress_layout = QVBoxLayout()
        
        quality_layout = QHBoxLayout()
        quality_layout.addWidget(QLabel("Calidad:"))
        self.quality_input = QSpinBox()
        self.quality_input.setRange(1, 100)
        self.quality_input.setValue(85)
        self.quality_input.setSuffix("%")
        quality_layout.addWidget(self.quality_input)
        quality_layout.addStretch()
        
        self.compress_image_btn = QPushButton("Comprimir Imagen")
        self.compress_image_btn.clicked.connect(self.request_compress_image)
        
        compress_layout.addLayout(quality_layout)
        compress_layout.addWidget(self.compress_image_btn)
        compress_group.setLayout(compress_layout)
        
        # Grupo: Recortar
        crop_group = QGroupBox("Recortar")
        crop_layout = QVBoxLayout()
        
        crop_layout.addWidget(QLabel("Coordenadas (x, y, ancho, alto):"))
        
        crop_input_layout = QHBoxLayout()
        self.crop_x = QSpinBox()
        self.crop_x.setRange(0, 10000)
        self.crop_y = QSpinBox()
        self.crop_y.setRange(0, 10000)
        self.crop_width = QSpinBox()
        self.crop_width.setRange(10, 10000)
        self.crop_width.setValue(400)
        self.crop_height = QSpinBox()
        self.crop_height.setRange(10, 10000)
        self.crop_height.setValue(300)
        
        crop_input_layout.addWidget(self.crop_x)
        crop_input_layout.addWidget(self.crop_y)
        crop_input_layout.addWidget(self.crop_width)
        crop_input_layout.addWidget(self.crop_height)
        
        self.crop_btn = QPushButton("Recortar")
        self.crop_btn.clicked.connect(self.request_crop)
        
        crop_layout.addLayout(crop_input_layout)
        crop_layout.addWidget(self.crop_btn)
        crop_group.setLayout(crop_layout)

        # Grupo: Conversión de imágenes
        image_conversion_group = QGroupBox("Convertir")
        image_conversion_layout = QVBoxLayout()

        self.images_to_pdf_btn = QPushButton("Imágenes → PDF")
        self.images_to_pdf_btn.clicked.connect(lambda: self.operation_requested.emit("images_to_pdf", {}))

        format_input_layout = QHBoxLayout()
        format_input_layout.addWidget(QLabel("Formato destino:"))
        self.format_combo = QComboBox()
        for image_format in ImageProcessor.get_supported_output_formats():
            self.format_combo.addItem(image_format["label"], image_format)
        format_input_layout.addWidget(self.format_combo)
        format_input_layout.addStretch()

        self.convert_format_btn = QPushButton("Convertir Formato")
        self.convert_format_btn.clicked.connect(self.request_convert_format)

        image_conversion_layout.addWidget(self.images_to_pdf_btn)
        image_conversion_layout.addLayout(format_input_layout)
        image_conversion_layout.addWidget(self.convert_format_btn)
        image_conversion_group.setLayout(image_conversion_layout)

        # Grupo: Mejorar con IA
        enhance_group = QGroupBox("Mejorar con IA")
        enhance_layout = QVBoxLayout()

        enhance_options_layout = QHBoxLayout()
        enhance_options_layout.addWidget(QLabel("Escala:"))
        self.enhance_scale = QComboBox()
        self.enhance_scale.addItem("2×", 2)
        self.enhance_scale.addItem("3×", 3)
        self.enhance_scale.addItem("4×", 4)
        self.enhance_scale.setCurrentIndex(2)
        enhance_options_layout.addWidget(self.enhance_scale)

        enhance_options_layout.addWidget(QLabel("Tesela:"))
        self.enhance_tile_size = QComboBox()
        self.enhance_tile_size.addItem("Automático", 0)
        self.enhance_tile_size.addItem("128 px", 128)
        self.enhance_tile_size.addItem("256 px", 256)
        self.enhance_tile_size.addItem("512 px", 512)
        self.enhance_tile_size.setCurrentIndex(2)
        enhance_options_layout.addWidget(self.enhance_tile_size)
        enhance_options_layout.addStretch()

        self.enhance_image_btn = QPushButton("Mejorar imagen con IA")
        self.enhance_image_btn.clicked.connect(self.request_enhance_image)

        enhance_layout.addLayout(enhance_options_layout)
        enhance_layout.addWidget(self.enhance_image_btn)
        enhance_group.setLayout(enhance_layout)
        
        # Añadir grupos
        layout.addWidget(resize_group)
        layout.addWidget(enhance_group)
        layout.addWidget(compress_group)
        layout.addWidget(crop_group)
        layout.addWidget(image_conversion_group)
        layout.addStretch()
        
        widget.setLayout(layout)
        return widget
    
    def request_add_watermark(self):
        """Solicita añadir marca de agua con el texto ingresado."""
        text = self.watermark_input.text().strip()
        if text:
            self.operation_requested.emit("add_watermark", {"text": text})
        else:
            print("⚠️  Debes ingresar un texto para la marca de agua")
    
    def request_resize(self):
        """Solicita redimensionar con las dimensiones ingresadas."""
        params = {
            "width": self.width_input.value(),
            "height": self.height_input.value()
        }
        self.operation_requested.emit("resize_image", params)

    def request_enhance_image(self):
        """Solicita mejorar la imagen con Real-ESRGAN."""
        tile_size = self.enhance_tile_size.currentData()
        params = {
            "scale": int(self.enhance_scale.currentData() or 4),
            "tile_size": int(tile_size if tile_size is not None else 256),
        }
        self.operation_requested.emit("enhance_image", params)
    
    def request_compress_image(self):
        """Solicita comprimir con la calidad ingresada."""
        params = {"quality": self.quality_input.value()}
        self.operation_requested.emit("compress_image", params)
    
    def request_crop(self):
        """Solicita recortar con las coordenadas ingresadas."""
        params = {
            "x": self.crop_x.value(),
            "y": self.crop_y.value(),
            "width": self.crop_width.value(),
            "height": self.crop_height.value()
        }
        self.operation_requested.emit("crop_image", params)
    
    def request_convert_format(self):
        """Solicita convertir formato."""
        data = self.format_combo.currentData()
        if isinstance(data, dict):
            params = {"format": data["format"], "extension": data["extension"]}
        else:
            params = {"format": self.format_combo.currentText()}
        self.operation_requested.emit("convert_format", params)
    
    def create_audio_tab(self) -> QWidget:
        """Crea la pestaña de operaciones con audio."""
        widget = QWidget()
        layout = QVBoxLayout()
        
        # Grupo: Transcripción
        transcribe_group = QGroupBox("Transcripción de Audio a Texto")
        transcribe_layout = QVBoxLayout()
        
        # Información sobre Whisper
        info_label = QLabel("Utiliza OpenAI Whisper para transcribir audio")
        info_label.setObjectName("infoLabel")
        transcribe_layout.addWidget(info_label)
        
        # Selector de idioma
        lang_layout = QHBoxLayout()
        lang_layout.addWidget(QLabel("Idioma:"))
        self.language_combo = QComboBox()
        self.language_combo.addItems(["Español", "Inglés"])
        lang_layout.addWidget(self.language_combo)
        lang_layout.addStretch()
        transcribe_layout.addLayout(lang_layout)
        
        # Botón de transcripción
        self.transcribe_btn = QPushButton("Transcribir a Texto")
        self.transcribe_btn.setObjectName("primaryButton")
        self.transcribe_btn.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.transcribe_btn.setIconSize(QSize(18, 18))
        self.transcribe_btn.clicked.connect(self.request_transcribe)
        transcribe_layout.addWidget(self.transcribe_btn)
        
        # Nota sobre FFmpeg
        note_label = QLabel("Nota: requiere FFmpeg instalado en el sistema")
        note_label.setObjectName("warningLabel")
        transcribe_layout.addWidget(note_label)
        
        transcribe_group.setLayout(transcribe_layout)
        
        # Añadir grupos
        layout.addWidget(transcribe_group)
        layout.addStretch()
        
        widget.setLayout(layout)
        return widget
    
    def request_transcribe(self):
        """Solicita transcribir audio a texto."""
        # Mapear idioma seleccionado a código
        language_map = {
            "Español": "es",
            "Inglés": "en"
        }
        selected_language = self.language_combo.currentText()
        params = {"language": language_map.get(selected_language, "es")}
        self.operation_requested.emit("audio_to_text", params)
    
    def set_enabled(self, enabled: bool):
        """Habilita o deshabilita todos los botones."""
        self.pdf_tab.setEnabled(enabled)
        self.image_tab.setEnabled(enabled)
        self.audio_tab.setEnabled(enabled)
