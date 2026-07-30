"""
Widget para gestionar y visualizar archivos de salida.
"""
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QColor
from pathlib import Path
import subprocess
import platform


class OutputManager(QWidget):
    """Widget para gestionar archivos de salida."""
    
    # Señales
    open_folder_requested = Signal()
    clear_requested = Signal()
    
    def __init__(self):
        """Inicializa el gestor de salida."""
        super().__init__()
        self.output_folder = Path.home() / "Documents" / "Everend Utensils" / "Output"
        self.init_ui()
    
    def init_ui(self):
        """Configura la interfaz."""
        layout = QVBoxLayout()
        
        # Título
        title_label = QLabel("Resultados")
        title_label.setObjectName("sectionLabel")
        
        # Lista de archivos procesados
        self.file_list = QListWidget()
        self.file_list.setIconSize(QSize(16, 16))
        self.file_list.setMinimumHeight(200)
        
        # Botones
        btn_layout = QHBoxLayout()
        
        self.open_folder_btn = QPushButton("Abrir carpeta")
        self.open_folder_btn.setObjectName("primaryButton")
        self.open_folder_btn.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self.open_folder_btn.setIconSize(QSize(18, 18))
        self.open_folder_btn.clicked.connect(self.open_output_folder)
        
        self.open_file_btn = QPushButton("Abrir seleccionado")
        self.open_file_btn.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon))
        self.open_file_btn.setIconSize(QSize(16, 16))
        self.open_file_btn.clicked.connect(self.open_selected_file)
        self.open_file_btn.setEnabled(False)

        self.clear_btn = QPushButton("Limpiar historial")
        self.clear_btn.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_TrashIcon))
        self.clear_btn.setIconSize(QSize(16, 16))
        self.clear_btn.clicked.connect(self.clear_list)
        self.clear_btn.setEnabled(False)
        
        btn_layout.addWidget(self.open_folder_btn)
        btn_layout.addWidget(self.open_file_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(self.clear_btn)
        
        # Estadísticas
        self.stats_label = QLabel("Total de archivos: 0")
        self.stats_label.setObjectName("mutedLabel")
        
        # Añadir al layout
        layout.addWidget(title_label)
        layout.addWidget(self.file_list)
        layout.addWidget(self.stats_label)
        layout.addLayout(btn_layout)
        
        self.setLayout(layout)
    
    def add_file(self, file_path: Path, status: str = "success", message: str = ""):
        """
        Añade un archivo a la lista.
        
        Args:
            file_path: Ruta del archivo procesado
            status: 'success', 'error', 'warning'
            message: Mensaje adicional
        """
        # Crear texto del item
        if message:
            text = f"{file_path.name} - {message}"
        else:
            text = file_path.name
        
        # Añadir a la lista
        item = QListWidgetItem(text)
        
        # Aplicar color según estado
        if status == "success":
            item.setForeground(QColor("#187A66"))
            item.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_DialogOkButton))
        elif status == "error":
            item.setForeground(QColor("#B42318"))
            item.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_DialogCancelButton))
        elif status == "warning":
            item.setForeground(QColor("#8A5A00"))
            item.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning))
        
        item.setData(256, str(file_path))
        self.file_list.addItem(item)
        self.file_list.setCurrentItem(item)
        
        # Scroll al final
        self.file_list.scrollToBottom()
        
        # Actualizar estadísticas
        self.update_stats()
        
        # Habilitar botón de limpiar
        self.clear_btn.setEnabled(True)
        self.open_file_btn.setEnabled(True)
    
    def add_multiple_files(self, file_paths: list, status: str = "success"):
        """Añade múltiples archivos a la vez."""
        for file_path in file_paths:
            self.add_file(file_path, status)
    
    def clear_list(self):
        """Limpia la lista de archivos."""
        self.file_list.clear()
        self.update_stats()
        self.clear_btn.setEnabled(False)
        self.open_file_btn.setEnabled(False)
        self.clear_requested.emit()
    
    def update_stats(self):
        """Actualiza el contador de archivos."""
        count = self.file_list.count()
        self.stats_label.setText(f"Total de archivos: {count}")
    
    def open_output_folder(self):
        """Abre la carpeta de salida en el explorador del sistema."""
        try:
            system = platform.system()
            
            # Crear carpeta si no existe
            self.output_folder.mkdir(parents=True, exist_ok=True)
            
            if system == 'Windows':
                import os
                os.startfile(str(self.output_folder))
            elif system == 'Darwin':  # macOS
                subprocess.run(['open', str(self.output_folder)])
            else:  # Linux
                subprocess.run(['xdg-open', str(self.output_folder)])
            
            self.open_folder_requested.emit()
        except Exception as e:
            print(f"Error al abrir carpeta: {e}")
    
    def set_output_folder(self, folder: Path):
        """Establece la carpeta de salida."""
        self.output_folder = folder

    def open_selected_file(self):
        """Abre el resultado seleccionado con la aplicación predeterminada."""
        item = self.file_list.currentItem()
        if not item:
            return
        try:
            from ...utils.file_manager import OutputManager as FileManager
            FileManager.open_path(Path(item.data(256)))
        except Exception as exc:
            print(f"No se pudo abrir el archivo: {exc}")
    
    def get_file_count(self) -> int:
        """Obtiene el número de archivos en la lista."""
        return self.file_list.count()
