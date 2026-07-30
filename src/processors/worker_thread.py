"""
Worker thread para ejecutar operaciones en background sin bloquear la UI.
"""
from PySide6.QtCore import QThread, Signal
from typing import Callable, Any, Optional
import traceback
from ..core.models import CancellationToken


class WorkerThread(QThread):
    """Thread worker para ejecutar operaciones largas en background."""
    
    # Señales
    progress = Signal(int)  # Progreso (0-100)
    finished = Signal(object)  # Resultado exitoso
    error = Signal(str)  # Error con mensaje
    status = Signal(str)  # Mensaje de estado
    
    def __init__(self, function: Callable, *args, cancellation_token: Optional[CancellationToken] = None, **kwargs):
        """
        Inicializa el worker thread.
        
        Args:
            function: Función a ejecutar en el thread
            *args: Argumentos posicionales para la función
            **kwargs: Argumentos nombrados para la función
        """
        super().__init__()
        self.function = function
        self.args = args
        self.kwargs = kwargs
        self.result = None
        self._is_running = True
        self.cancellation_token = cancellation_token or CancellationToken()
    
    def run(self):
        """Ejecuta la función en el thread."""
        try:
            self.status.emit("Iniciando operación...")
            self.progress.emit(10)
            self.cancellation_token.raise_if_cancelled()
            
            # Ejecutar la función
            self.result = self.function(*self.args, **self.kwargs)
            
            self.progress.emit(100)
            self.status.emit("Operación completada")
            self.finished.emit(self.result)
            
        except Exception as e:
            error_msg = f"{str(e)}\n\nDetalle:\n{traceback.format_exc()}"
            self.error.emit(error_msg)
    
    def stop(self):
        """Detiene el thread."""
        self._is_running = False
        self.cancellation_token.cancel()
        self.quit()
        if self.isRunning():
            self.wait(2000)


class ProgressWorker(QThread):
    """
    Worker con soporte para reportar progreso detallado.
    Útil para operaciones que procesan múltiples archivos.
    """
    
    progress = Signal(int, int)  # (actual, total)
    item_processed = Signal(str)  # Nombre del item procesado
    finished = Signal(list)  # Lista de resultados
    error = Signal(str)
    status = Signal(str)
    
    def __init__(self, function: Callable, items: list, *args, **kwargs):
        """
        Inicializa el worker con progreso.
        
        Args:
            function: Función a ejecutar para cada item
            items: Lista de items a procesar
            *args: Argumentos adicionales para la función
            **kwargs: Argumentos nombrados adicionales
        """
        super().__init__()
        self.function = function
        self.items = items
        self.args = args
        self.kwargs = kwargs
        self.results = []
        self._is_running = True
    
    def run(self):
        """Ejecuta la función para cada item reportando progreso."""
        try:
            total = len(self.items)
            self.status.emit(f"Procesando {total} archivos...")
            
            for idx, item in enumerate(self.items):
                if not self._is_running:
                    break
                
                # Reportar progreso
                self.progress.emit(idx + 1, total)
                self.status.emit(f"Procesando: {item}")
                
                # Ejecutar función para este item
                result = self.function(item, *self.args, **self.kwargs)
                self.results.append(result)
                
                # Reportar item procesado
                self.item_processed.emit(str(item))
            
            self.finished.emit(self.results)
            self.status.emit("Todos los archivos procesados")
            
        except Exception as e:
            error_msg = f"{str(e)}\n\nDetalle:\n{traceback.format_exc()}"
            self.error.emit(error_msg)
    
    def stop(self):
        """Detiene el procesamiento."""
        self._is_running = False
        self.quit()
        self.wait()
