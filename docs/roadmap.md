# Hoja de ruta

## Próximo

- Añadir rotación, filtros y metadatos de imagen al registro visible en la GUI.
- Completar cobertura de pruebas para errores, cancelación y nombres de salida.
- Añadir una CLI opcional para automatizar operaciones por lotes.

## Después

- Sistema de plugins para que nuevas herramientas no requieran editar un único registro central.
- Perfiles de procesamiento reutilizables.
- Publicaciones firmadas para Windows y builds reproducibles para macOS/Linux.

Las nuevas utilidades deben seguir siendo locales por defecto, explicar sus dependencias y conservar el contrato `OperationRequest` / `OperationResult`.
