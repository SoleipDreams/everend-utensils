"""
Everend Utensils - Utilidades locales para documentos, imágenes y audio
Punto de entrada de la aplicación.
"""
import sys
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

# Añadir src al path para imports
sys.path.insert(0, str(Path(__file__).parent / 'src'))

from src.gui.main_window import MainWindow


def main():
    """Función principal de la aplicación."""
    # Crear aplicación
    app = QApplication(sys.argv)
    
    # Configurar aplicación
    app.setApplicationName("EverendUtensils")
    app.setOrganizationName("SoleipDreams")
    app.setApplicationDisplayName("Everend Utensils - Everyday Tools")
    
    # Habilitar DPI alto
    app.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
    app.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
    
    # Crear y mostrar ventana principal
    window = MainWindow()
    window.show()
    
    # Ejecutar aplicación
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
