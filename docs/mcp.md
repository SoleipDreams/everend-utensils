# MCP local

Everend Utensils puede exponer sus operaciones por Model Context Protocol (MCP) para que clientes locales como Codex, Claude Code y otras aplicaciones compatibles trabajen con el motor instalado. Las operaciones siguen ejecutándose con los procesadores reales de la aplicación.

## Requisitos

- Python 3.11 o superior.
- La dependencia `mcp` instalada con el proyecto (`pip install -e .`).
- El motor de Everend Utensils disponible.

El servidor HTTP está desactivado por defecto. Se configura desde **Configuración → MCP**.

## Transportes

### STDIO

El cliente MCP inicia su propio proceso local. Copia el bloque de configuración que muestra la pestaña MCP y pégalo en la configuración del cliente. STDIO es útil para herramientas que administran servidores MCP como subprocesos.

En desarrollo, el bloque incluye la ruta de Python del entorno virtual y `PYTHONPATH` del repositorio. En la aplicación instalada, apunta al sidecar empaquetado.

### Streamable HTTP

Al activar **Streamable HTTP**, la aplicación inicia un endpoint solo de loopback, por defecto:

```text
http://127.0.0.1:8765/mcp
```

El puerto se puede cambiar desde la misma pestaña. El servidor escucha en `127.0.0.1`; comprueba `Host` y rechaza los encabezados `Origin` que no correspondan a localhost. No se configura acceso remoto, túnel ni autenticación para redes externas.

## Herramientas expuestas

El catálogo crea un MCP tool `run_<operation_id>` para cada operación por lotes del registro. El editor PDF interactivo no se expone. Los argumentos y sus validaciones se generan desde el catálogo; las rutas de entrada deben pertenecer a una carpeta aprobada.

Herramientas compartidas:

- `list_approved_folders`: muestra las carpetas aprobadas desde la app.
- `list_approved_files`: lista rutas y metadatos dentro de una carpeta aprobada; no devuelve contenidos de archivos.
- `list_jobs`, `get_job` y `cancel_job`: consultan o cancelan trabajos de la cola local.

Una operación devuelve un identificador de trabajo en cuanto entra a la cola. Consulta su estado con `get_job` o `list_jobs`; los estados guardados son `queued`, `running`, `completed`, `failed`, `cancelled` e `interrupted`.

## Archivos y cola

1. Abre **Configuración → MCP**.
2. Usa **Autorizar carpeta** y selecciona una carpeta que contenga archivos de demostración u otros archivos que quieras procesar.
3. Copia la ruta de salida configurada en **Resultados**; los MCP tools escriben en esa carpeta.
4. Desde el cliente, llama primero a `list_approved_folders` y `list_approved_files` para descubrir entradas válidas.
5. Ejecuta la herramienta deseada. El trabajo se añade a una cola persistente FIFO que permite un único trabajo activo entre la aplicación y los servidores MCP locales.

El historial conserva parámetros, estado, rutas y resultados, no copias de los archivos. Cerrar la ventana la oculta en la bandeja y mantiene el motor disponible. Seleccionar **Salir** en el menú contextual detiene el motor; los trabajos pendientes o activos quedan marcados como interrumpidos y no se reanudan automáticamente al iniciar otra vez.

## Inicio de Windows

La opción **Inicio de Windows** está en la pestaña de preferencias generales. Permanece desactivada por defecto. Cuando se activa en la aplicación instalada, Windows abre Everend Utensils minimizada en la bandeja. Esta opción no se habilita en la compilación de desarrollo.

## Resolución de problemas

- **SDK MCP no instalado**: instala las dependencias del proyecto en el mismo entorno Python que usa la aplicación. La línea de dependencias es `mcp>=2.2,<3`.
- **No se pudo abrir el puerto**: revisa si otro proceso está usando ese puerto o selecciona otro entre 1024 y 65535.
- **No se encuentra el archivo**: confirma que su carpeta siga aprobada y que la ruta devuelta por `list_approved_files` sea la que envías.
- **Trabajo interrumpido**: reinicia la operación desde el cliente; el motor no repite trabajos automáticamente.
