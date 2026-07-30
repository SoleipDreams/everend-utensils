# 🎙️ Guía de Instalación - Funcionalidad de Audio

Esta guía te ayudará a configurar la funcionalidad de transcripción de audio a texto usando OpenAI Whisper.

## 📋 Requisitos Previos

Antes de comenzar, asegúrate de tener instalado:
- Python 3.8 o superior
- pip actualizado

## 🔧 Pasos de Instalación

### 1. Instalar Dependencias de Python

Abre una terminal en la carpeta del proyecto y ejecuta:

```bash
pip install -r requirements.txt
```

Esto instalará:
- `openai-whisper` - Motor de transcripción de IA
- `pydub` - Procesamiento de audio
- `pyperclip` - Gestión del portapapeles

### 2. Instalar FFmpeg (CRÍTICO en desarrollo)

FFmpeg es necesario para procesar archivos de audio.

#### Windows

**Para desarrollo:**
1. Ve a: https://www.gyan.dev/ffmpeg/builds/
2. Descarga `ffmpeg-release-essentials.zip`
3. Extrae el archivo ZIP a `C:\ffmpeg\`
4. Añade `C:\ffmpeg\bin` al PATH del sistema si quieres ejecutar la aplicación desde el entorno virtual:
   - Busca "Variables de entorno" en Windows
   - Click en "Variables de entorno..."
   - En "Variables del sistema", selecciona "Path" → Editar
   - Añade nueva entrada: `C:\ffmpeg\bin`
   - Click OK y reinicia la terminal/PowerShell

**Opción alternativa con Chocolatey:**
```powershell
choco install ffmpeg
```

**Verificación:**
```bash
ffmpeg -version
```

#### macOS

```bash
brew install ffmpeg
```

#### Linux (Ubuntu/Debian)

```bash
sudo apt-get update
sudo apt-get install ffmpeg
```

### 3. Verificar la Instalación

Ejecuta estos comandos para verificar que todo esté instalado:

```bash
# Verificar FFmpeg
ffmpeg -version

# Verificar Python y dependencias
python -c "import whisper; import pydub; import pyperclip; print('✅ Todas las dependencias instaladas correctamente')"
```

## 🚀 Primera Ejecución

### Descarga del Modelo Whisper

La primera vez que uses la transcripción de audio, Whisper descargará automáticamente el modelo de IA:

```
Modelo: base
Tamaño: ~140 MB
Tiempo de descarga: 1-5 minutos (depende de tu conexión)
```

El modelo se cachea localmente en:
- **Windows:** `%LOCALAPPDATA%\Everend Utensils\whisper\`
- **Linux/Mac:** `~/.cache/whisper/`

⚠️ **IMPORTANTE:** La primera transcripción puede tardar varios minutos. Las siguientes serán más rápidas.

## 🎯 Uso Rápido

1. Inicia la aplicación:
   ```bash
   python main.py
   ```

2. Arrastra un archivo de audio (ej: mensaje de WhatsApp .opus)

3. Selecciona la herramienta **Transcribir audio**

4. Selecciona el idioma (Español/Inglés)

5. Ejecuta la operación

6. Espera la transcripción (barra de progreso)

7. El texto se copia automáticamente al portapapeles y se guarda en:
   ```
   Documentos/Everend Utensils/Output/Texts/YYYYMMDD_HHMMSS_nombrearchivo_transcrito.txt
   ```

## 📂 Formatos de Audio Soportados

✅ MP3 (`.mp3`)
✅ WAV (`.wav`)
✅ OPUS (`.opus`) - **WhatsApp**
✅ OGG (`.ogg`)
✅ M4A (`.m4a`)
✅ AAC (`.aac`)
✅ FLAC (`.flac`)

## 🐛 Solución de Problemas

### Error: "FFmpeg not found"

**Causa:** FFmpeg no está instalado o no se encontró en los recursos de la aplicación/PATH.

**Solución:**
1. Verifica que FFmpeg esté instalado: `ffmpeg -version`
2. Si no funciona, reinstala FFmpeg siguiendo el paso 2
3. En el instalador completo, coloca `ffmpeg.exe` en `resources/ffmpeg/`; en desarrollo, añade su carpeta al PATH.

### Error: "Import whisper could not be resolved"

**Causa:** La librería openai-whisper no está instalada.

**Solución:**
```bash
pip install --upgrade openai-whisper
```

### La transcripción da texto en blanco o incorrecto

**Causas posibles:**
- Archivo de audio corrupto o vacío
- Audio de muy baja calidad
- Idioma seleccionado incorrecto

**Solución:**
1. Verifica que el archivo de audio se escuche correctamente
2. Asegúrate de seleccionar el idioma correcto
3. Prueba con otro archivo de audio

### La primera transcripción tarda mucho

**Causa:** Whisper está descargando el modelo por primera vez.

**Solución:**
- Es normal, espera a que termine la descarga (~140 MB)
- Las siguientes transcripciones serán mucho más rápidas
- Puedes ver el progreso en la terminal/consola

### Error de memoria (MemoryError)

**Causa:** El modelo Whisper requiere RAM suficiente.

**Solución:**
1. Cierra otras aplicaciones
2. Si persiste, puedes cambiar a un modelo más pequeño editando `src/utils/config.py`:
   ```python
   self._default_whisper_model = "tiny"  # Cambiar de "base" a "tiny"
   ```

## 🎛️ Configuración Avanzada

### Cambiar el Modelo de Whisper

Los modelos disponibles son (de más rápido/menos preciso a más lento/más preciso):

- `tiny` (~39 MB) - Más rápido, menos preciso
- `base` (~74 MB) - **Por defecto**, buen equilibrio
- `small` (~244 MB) - Más preciso, más lento
- `medium` (~769 MB) - Muy preciso, muy lento
- `large` (~1.5 GB) - Máxima precisión, muy lento

Para cambiar el modelo, edita `src/utils/config.py`:
```python
self._default_whisper_model = "small"  # Cambiar según preferencia
```

### Cambiar el Idioma por Defecto

En `src/utils/config.py`:
```python
self._default_whisper_language = "en"  # Para inglés por defecto
```

## 📊 Rendimiento Esperado

**Hardware mínimo recomendado:**
- CPU: 2+ cores
- RAM: 4 GB
- Espacio: 500 MB libres

**Tiempos de transcripción estimados (modelo base):**
- Audio de 30 segundos: ~5-10 segundos
- Audio de 2 minutos: ~20-30 segundos
- Audio de 5 minutos: ~45-60 segundos

*Los tiempos varían según el hardware*

## 💡 Consejos

1. **Audio claro = mejor transcripción**
   - Evita audios con mucho ruido de fondo
   - Habla clara y pausada funciona mejor

2. **Idioma correcto es importante**
   - Selecciona el idioma correcto en la interfaz
   - Whisper puede detectar automáticamente, pero es menos preciso

3. **Audios largos**
   - Para audios >5 minutos, sé paciente
   - La aplicación no se ha congelado, solo está procesando

4. **Privacidad**
   - Toda la transcripción ocurre **localmente** en tu computadora
   - No se envía nada a internet (después de descargar el modelo)
   - Tus audios permanecen privados

## 🎉 ¡Listo!

Ya puedes transcribir tus mensajes de voz de WhatsApp y otros audios a texto.

Si tienes problemas, revisa la sección de **Solución de Problemas** arriba.

---

**¿Preguntas?** Abre un issue en el repositorio o consulta la documentación oficial de Whisper: https://github.com/openai/whisper
