"""Modelos de dominio usados por la interfaz y el servicio de operaciones."""

from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple


ProgressCallback = Callable[[int], None]
StatusCallback = Callable[[str], None]
ItemCallback = Callable[[Dict[str, Any]], None]


@dataclass(frozen=True)
class OperationDefinition:
    """Describe una operación que la aplicación puede ofrecer al usuario."""

    operation_id: str
    label: str
    category: str
    description: str
    extensions: FrozenSet[str]
    min_files: int = 1
    max_files: Optional[int] = 1
    parameters: Tuple[str, ...] = ()
    dependency_hint: str = ""
    execution_mode: str = "batch"
    # each: procesa cada archivo por separado; combine: une todos en un resultado;
    # compare: contrasta dos archivos; single: un solo archivo.
    batch_mode: str = "single"
    # Las operaciones para agentes se publican en MCP y CLI, pero no en el catálogo visual.
    agent_only: bool = False
    # Primero propone lo que haría (ver plans.py) y solo aplica lo que la persona confirma.
    review: bool = False
    # Solo la hace una persona desde la aplicación: ni MCP ni la CLI la ofrecen o la ejecutan.
    person_only: bool = False

    def supports(self, files: List[Path]) -> bool:
        """Indica si todos los archivos y la cantidad son compatibles."""
        if len(files) < self.min_files:
            return False
        if self.max_files is not None and len(files) > self.max_files:
            return False
        if not files:
            return self.min_files == 0
        return all(path.suffix.lower() in self.extensions for path in files)


@dataclass
class OperationRequest:
    """Solicitud independiente de la GUI para ejecutar una operación."""

    operation_id: str
    input_files: List[Path]
    parameters: Dict[str, Any] = field(default_factory=dict)
    output_folder: Optional[Path] = None
    # Lo indica únicamente la aplicación, cuando la persona pulsa el botón.
    from_person: bool = False


@dataclass
class OperationResult:
    """Resultado normalizado de una operación."""

    output_files: List[Path]
    metadata: Dict[str, Any] = field(default_factory=dict)


class CancellationToken:
    """Token cooperativo para cancelar trabajos entre pasos costosos."""

    def __init__(self) -> None:
        self._event = Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled:
            raise RuntimeError("La operación fue cancelada por el usuario.")
