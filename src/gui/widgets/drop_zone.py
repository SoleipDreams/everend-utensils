"""
Widget de zona de arrastrar y soltar archivos.
"""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QListWidget, QPushButton, QHBoxLayout
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from pathlib import Path
from typing import List

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


class FileDropZone(QWidget):
    """Widget para arrastrar y soltar archivos."""
    
    # Señales
    files_dropped = Signal(list)  # Lista de Paths
    files_cleared = Signal()
    
    # Extensiones permitidas
    ALLOWED_EXTENSIONS = {'.pdf', '.mp3', '.wav', '.opus', '.ogg', '.m4a', '.aac', '.flac', '.wma'}
    if Image is not None:
        try:
            Image.init()
            ALLOWED_EXTENSIONS.update(
                extension.lower()
                for extension, image_format in Image.registered_extensions().items()
                if image_format in Image.OPEN
            )
        except Exception:
            ALLOWED_EXTENSIONS.update({'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif', '.tiff', '.tif'})
    
    def __init__(self):
        """Inicializa la zona de drop."""
        super().__init__()
        self.files: List[Path] = []
        self.init_ui()
        self.setAcceptDrops(True)
    
    def init_ui(self):
        """Configura la interfaz."""
        layout = QVBoxLayout()
        
        # Etiqueta de instrucciones
        self.drop_label = QLabel("Arrastra archivos aquí\n\no pulsa «Abrir archivos» para comenzar")
        self.drop_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_label.setStyleSheet("""
            QLabel {
                border: 3px dashed #cccccc;
                border-radius: 10px;
                padding: 40px;
                background-color: #f9f9f9;
                color: #666666;
                font-size: 14px;
            }
        """)
        self.drop_label.setMinimumHeight(190)
        
        # Lista de archivos cargados
        self.file_list = QListWidget()
        self.file_list.setMaximumHeight(150)
        
        # Botones
        btn_layout = QHBoxLayout()
        
        self.clear_btn = QPushButton("Quitar todos")
        self.clear_btn.clicked.connect(self.clear_files)
        self.clear_btn.setEnabled(False)
        
        btn_layout.addStretch()
        btn_layout.addWidget(self.clear_btn)
        
        # Añadir a layout principal
        layout.addWidget(self.drop_label)
        files_heading = QLabel("Archivos seleccionados")
        files_heading.setObjectName("sectionLabel")
        layout.addWidget(files_heading)
        layout.addWidget(self.file_list)
        layout.addLayout(btn_layout)
        
        self.setLayout(layout)
    
    def dragEnterEvent(self, event: QDragEnterEvent):
        """Maneja el evento de arrastrar archivos sobre el widget."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.drop_label.setStyleSheet("""
                QLabel {
                    border: 3px dashed #4CAF50;
                    border-radius: 10px;
                    padding: 40px;
                    background-color: #e8f5e9;
                    color: #4CAF50;
                    font-size: 14px;
                }
            """)
    
    def dragLeaveEvent(self, event):
        """Maneja el evento de salir del área de drop."""
        self.drop_label.setStyleSheet("""
            QLabel {
                border: 3px dashed #cccccc;
                border-radius: 10px;
                padding: 40px;
                background-color: #f9f9f9;
                color: #666666;
                font-size: 14px;
            }
        """)
    
    def dropEvent(self, event: QDropEvent):
        """Maneja el evento de soltar archivos."""
        self.dragLeaveEvent(None)
        
        urls = event.mimeData().urls()
        new_files = []
        rejected_files = []
        
        for url in urls:
            file_path = Path(url.toLocalFile())
            
            if file_path.is_file():
                # Validar extensión
                if file_path.suffix.lower() in self.ALLOWED_EXTENSIONS:
                    if file_path not in self.files:
                        self.files.append(file_path)
                        new_files.append(file_path)
                else:
                    rejected_files.append(file_path)
        
        # Actualizar lista visual
        self.update_file_list()
        
        # Emitir señal si hay archivos nuevos
        if new_files:
            self.files_dropped.emit(self.files)
        
        # Mostrar mensaje si hay archivos rechazados
        if rejected_files:
            extensions = ', '.join(self.ALLOWED_EXTENSIONS)
            print(f"⚠️  Algunos archivos fueron rechazados. Extensiones permitidas: {extensions}")
        
        event.acceptProposedAction()
    
    def update_file_list(self):
        """Actualiza la lista visual de archivos."""
        self.file_list.clear()
        
        for file in self.files:
            self.file_list.addItem(file.name)
        
        self.clear_btn.setEnabled(len(self.files) > 0)
    
    def clear_files(self):
        """Limpia la lista de archivos."""
        self.files.clear()
        self.update_file_list()
        self.files_cleared.emit()
    
    def get_files(self) -> List[Path]:
        """Obtiene la lista actual de archivos."""
        return self.files.copy()
    
    def add_files(self, file_paths: List[Path]):
        """Añade archivos programáticamente."""
        for file_path in file_paths:
            if file_path.suffix.lower() in self.ALLOWED_EXTENSIONS:
                if file_path not in self.files:
                    self.files.append(file_path)
        
        self.update_file_list()
        
        if self.files:
            self.files_dropped.emit(self.files)
