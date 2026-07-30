# Contribuir a Everend Utensils

Gracias por querer mejorar Everend Utensils. El proyecto busca reunir utilidades locales, transparentes y fáciles de usar para documentos, imágenes y audio.

## Preparar el entorno

Se recomienda Python 3.10 o superior y un entorno virtual:

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

Para trabajar en transcripción de audio instala también `pip install -e ".[audio]"` y FFmpeg.

## Flujo de cambios

1. Abre un issue o comenta en uno existente cuando el cambio sea grande.
2. Crea una rama descriptiva, por ejemplo `feat/pdf-rotate` o `fix/output-path`.
3. Añade o actualiza pruebas para el núcleo de la funcionalidad.
4. Ejecuta `python -m unittest discover -s tests -v` antes de abrir el PR.
5. Mantén los cambios enfocados y describe cualquier dependencia externa nueva.

## Diseño

Las operaciones se declaran en `src/core/operation_registry.py`, se orquestan desde `OperationService` y los procesadores no deberían depender de Qt. Consulta [docs/architecture.md](docs/architecture.md) para ampliar la suite sin acoplar la lógica a la interfaz.

## Commits y PRs

Usa mensajes claros en imperativo (`Add PDF rotation`, `Fix output naming`). Un PR debe explicar qué cambia, cómo probarlo y si modifica la experiencia de usuario.
