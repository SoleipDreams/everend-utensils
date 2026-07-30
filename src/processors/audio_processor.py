"""
Procesador de operaciones con audio.
Incluye: transcripción de audio a texto usando OpenAI Whisper.
"""
from pathlib import Path
from typing import Dict, List, Optional
import tempfile
import os
import importlib.util
import shutil
import sys


class AudioProcessor:
    """Procesador de operaciones con audio."""
    
    # Variable de clase para cachear el modelo Whisper
    _whisper_model = None
    _current_model_name = None
    
    @staticmethod
    def _load_whisper_model(model_name: str = "base"):
        """
        Carga el modelo de Whisper (lazy loading con caché).
        
        Args:
            model_name: Nombre del modelo (tiny, base, small, medium, large)
        
        Returns:
            Modelo de Whisper cargado
        """
        try:
            import whisper
            
            # Si ya tenemos el modelo cargado y es el mismo, reutilizarlo
            if AudioProcessor._whisper_model is not None and AudioProcessor._current_model_name == model_name:
                return AudioProcessor._whisper_model
            
            # Cargar nuevo modelo
            from ..utils.config import Config
            AudioProcessor._whisper_model = whisper.load_model(
                model_name,
                download_root=str(Config.get_cache_folder() / "whisper"),
            )
            AudioProcessor._current_model_name = model_name
            
            return AudioProcessor._whisper_model
        except Exception as e:
            raise Exception(f"Error al cargar modelo Whisper '{model_name}': {str(e)}")
    
    @staticmethod
    def _convert_to_compatible_format(input_path: Path) -> Path:
        """
        Convierte audio a formato compatible con Whisper si es necesario.
        
        Args:
            input_path: Ruta del archivo de audio original
        
        Returns:
            Path del archivo convertido (o el original si no necesita conversión)
        """
        try:
            from pydub import AudioSegment
            AudioProcessor.configure_ffmpeg(AudioSegment)
            
            # Formatos que necesitan conversión
            need_conversion = ['.opus', '.ogg', '.m4a', '.aac', '.wma']
            
            if input_path.suffix.lower() not in need_conversion:
                # El formato es compatible, usar el archivo original
                return input_path
            
            # Crear archivo temporal WAV
            temp_wav = tempfile.NamedTemporaryFile(delete=False, suffix='.wav')
            temp_wav.close()
            temp_wav_path = Path(temp_wav.name)
            
            # Convertir a WAV
            audio = AudioSegment.from_file(input_path)
            audio.export(temp_wav_path, format='wav')
            
            return temp_wav_path
        except Exception as e:
            raise Exception(f"Error al convertir formato de audio: {str(e)}")

    @staticmethod
    def _bundled_ffmpeg() -> Optional[Path]:
        """Busca FFmpeg incluido en una distribución o disponible en PATH."""
        executable = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        candidates = []
        if getattr(sys, "frozen", False):
            base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
            candidates.extend([base / executable, base / "ffmpeg" / executable, base / "resources" / "ffmpeg" / executable])
        app_root = Path(__file__).resolve().parents[2]
        candidates.extend([app_root / "resources" / "ffmpeg" / executable, app_root / "bin" / executable])
        which = shutil.which("ffmpeg")
        if which:
            candidates.append(Path(which))
        return next((path for path in candidates if path.exists()), None)

    @staticmethod
    def configure_ffmpeg(audio_segment=None) -> Optional[Path]:
        """Configura pydub para usar FFmpeg sin depender del PATH del usuario."""
        ffmpeg = AudioProcessor._bundled_ffmpeg()
        if ffmpeg and audio_segment is not None:
            audio_segment.converter = str(ffmpeg)
            audio_segment.ffmpeg = str(ffmpeg)
        return ffmpeg

    @staticmethod
    def missing_dependencies() -> List[str]:
        """Devuelve dependencias faltantes para mostrar un diagnóstico accionable."""
        missing = []
        for module, label in (("whisper", "openai-whisper"), ("pydub", "pydub"), ("pyperclip", "pyperclip")):
            if importlib.util.find_spec(module) is None:
                missing.append(label)
        if AudioProcessor._bundled_ffmpeg() is None:
            missing.append("FFmpeg")
        return missing
    
    @staticmethod
    def transcribe_audio(input_path: Path, output_path: Path, 
                        language: str = 'es', 
                        model_name: str = 'base') -> Dict:
        """
        Transcribe un archivo de audio a texto usando OpenAI Whisper.
        
        Args:
            input_path: Ruta del archivo de audio original
            output_path: Ruta del archivo de texto de salida (.txt)
            language: Código de idioma (es, en, etc.)
            model_name: Modelo de Whisper a utilizar (tiny, base, small, medium, large)
        
        Returns:
            Dict con:
                - text: Texto transcrito
                - output_path: Path del archivo de texto guardado
                - language: Idioma detectado/usado
                - segments: Número de segmentos procesados
        """
        temp_file_to_delete = None
        
        try:
            # Validar que el archivo existe
            if not input_path.exists():
                raise FileNotFoundError(f"Archivo de audio no encontrado: {input_path}")
            
            # Cargar modelo de Whisper
            model = AudioProcessor._load_whisper_model(model_name)
            
            # Convertir a formato compatible si es necesario
            audio_path = AudioProcessor._convert_to_compatible_format(input_path)
            
            # Guardar referencia si se creó archivo temporal
            if audio_path != input_path:
                temp_file_to_delete = audio_path
            
            # Transcribir audio
            result = model.transcribe(
                str(audio_path),
                language=language,
                fp16=False  # Desactivar fp16 para compatibilidad en CPU
            )
            
            # Extraer texto transcrito
            transcribed_text = result['text'].strip()
            
            # Verificar que se obtuvo texto
            if not transcribed_text:
                raise Exception("No se pudo transcribir el audio. El archivo puede estar vacío o corrupto.")
            
            # Guardar texto en archivo
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(transcribed_text)
            
            # Preparar resultado
            return {
                'text': transcribed_text,
                'output_path': output_path,
                'language': result.get('language', language),
                'segments': len(result.get('segments', []))
            }
            
        except Exception as e:
            raise Exception(f"Error al transcribir audio: {str(e)}")
        
        finally:
            # Limpiar archivo temporal si se creó
            if temp_file_to_delete and temp_file_to_delete.exists():
                try:
                    os.unlink(temp_file_to_delete)
                except:
                    pass  # Ignorar errores al eliminar temporal
