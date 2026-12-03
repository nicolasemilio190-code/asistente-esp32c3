#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Asistente de escritorio controlado por un ESP32-C3 SuperMini.

Escucha por USB serie los comandos que envía el microcontrolador:

    CMD:MUSIC     -> qué música/multimedia se está reproduciendo
    CMD:WEATHER   -> clima actual con Open-Meteo (sin clave)
    CMD:DATETIME  -> hora y fecha actuales del sistema

Cada respuesta se muestra en la consola y se reproduce por voz en español.
Además, envía la hora/fecha y el clima a la pantalla OLED SSD1306 del ESP32
(la OLED los mantiene visibles de forma permanente).

Requisitos principales (ver requirements.txt):
    pip install pyserial requests pyttsx3
    # Windows, además:
    pip install winrt-Windows.Media.Control

Uso:
    python asistente_pc.py
    python asistente_pc.py --port COM5
    python asistente_pc.py --test
    python asistente_pc.py --list-ports
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import logging
import os
import platform
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass
from typing import Optional

import requests
import serial
from serial.tools import list_ports

# ---------------------------------------------------------------------------
# Configuración general
# ---------------------------------------------------------------------------

BAUD_RATE = 115200
SERIAL_RECONNECT_S = 2.0
HTTP_TIMEOUT_S = 8.0
USER_AGENT = "AsistenteESP32C3/1.0 (uso personal)"
MAX_TTS_QUEUE = 6
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

# VIDs habituales de placas ESP32 y conversores USB-serie.
SERIAL_VIDS = {
    0x303A,  # Espressif (USB CDC nativo del C3)
    0x1A86,  # CH340 / CH341
    0x10C4,  # CP210x
    0x0403,  # FTDI
}

DIAS_SEMANA = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)
MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
# Versiones compactas para la OLED: la pantalla tiene solo 128x64 px.
DIAS_SEMANA_CORTOS = ("lun", "mar", "mie", "jue", "vie", "sab", "dom")
MESES_CORTOS = (
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
)

# Códigos WMO que devuelve Open-Meteo -> descripción en español.
WMO_ES = {
    0: "cielo despejado",
    1: "cielo mayormente despejado",
    2: "cielo parcialmente nublado",
    3: "cielo nublado",
    45: "niebla",
    48: "niebla con escarcha",
    51: "llovizna ligera",
    53: "llovizna moderada",
    55: "llovizna densa",
    56: "llovizna helada ligera",
    57: "llovizna helada densa",
    61: "lluvia ligera",
    63: "lluvia moderada",
    65: "lluvia fuerte",
    66: "lluvia helada ligera",
    67: "lluvia helada fuerte",
    71: "nieve ligera",
    73: "nieve moderada",
    75: "nieve fuerte",
    77: "granos de nieve",
    80: "chubascos ligeros",
    81: "chubascos moderados",
    82: "chubascos fuertes",
    85: "chubascos de nieve ligeros",
    86: "chubascos de nieve fuertes",
    95: "tormenta",
    96: "tormenta con granizo ligero",
    99: "tormenta con granizo fuerte",
}

LOG = logging.getLogger("asistente")


# ---------------------------------------------------------------------------
# Modelos de datos
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NowPlaying:
    title: str
    artist: str = ""
    app: str = ""


@dataclass(frozen=True)
class Location:
    latitude: float
    longitude: float
    place: str = ""


@dataclass(frozen=True)
class Weather:
    temperature: int
    apparent: Optional[int]
    code: int
    description: str
    place: str


class Config:
    """Configuración que se conserva durante toda la ejecución."""

    def __init__(
        self,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        place: Optional[str] = None,
    ) -> None:
        self.latitude = latitude
        self.longitude = longitude
        self.place = (place or "").strip()
        self._location: Optional[Location] = None

    def get_location(self) -> Location:
        """Devuelve coordenadas configuradas o detectadas por IP (con caché)."""
        if self._location is not None:
            return self._location

        if self.latitude is not None and self.longitude is not None:
            self._location = Location(self.latitude, self.longitude, self.place)
            return self._location

        detected = detect_location_by_ip()
        if self.place:
            detected = Location(detected.latitude, detected.longitude, self.place)
        self._location = detected
        return detected


# ---------------------------------------------------------------------------
# Utilidades de texto
# ---------------------------------------------------------------------------


def clean_text(value: object, limit: int) -> str:
    """Normaliza espacios, elimina caracteres de control y recorta el texto."""
    text = " ".join(str(value or "").replace("\x00", " ").split())
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return text


def ascii_fold(text: object) -> str:
    """
    Quita tildes y caracteres no ASCII para la fuente estándar de la OLED.
    Ejemplo: "miércoles" -> "miercoles".
    """
    normalized = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(
        ch for ch in normalized if not unicodedata.combining(ch) and ord(ch) < 128
    )


def grado_texto(valor: int) -> str:
    """Concordancia singular/plural para la temperatura."""
    return "grado" if abs(valor) == 1 else "grados"


def temperatura_texto(valor: int) -> str:
    """Temperatura lista para hablar: evita que el TTS lea el signo menos."""
    if valor < 0:
        return f"menos {abs(valor)} {grado_texto(valor)}"
    return f"{valor} {grado_texto(valor)}"


# ---------------------------------------------------------------------------
# Hora y fecha
# ---------------------------------------------------------------------------


def get_datetime_phrase() -> str:
    """
    Genera una frase natural, por ejemplo:
    "Son las 14:30 del miércoles 2 de diciembre."
    """
    now = dt.datetime.now()
    dia = DIAS_SEMANA[now.weekday()]
    mes = MESES[now.month - 1]
    hora = f"{now.hour}:{now.minute:02d}"
    verbo = "Es la" if now.hour == 1 else "Son las"
    return f"{verbo} {hora} del {dia} {now.day} de {mes}."


def get_oled_datetime() -> tuple[str, str]:
    """Hora y fecha compactas y sin tildes para la pantalla OLED."""
    now = dt.datetime.now()
    hora = now.strftime("%H:%M")
    fecha = (
        f"{DIAS_SEMANA_CORTOS[now.weekday()]} "
        f"{now.day} {MESES_CORTOS[now.month - 1]}"
    )
    return hora, ascii_fold(fecha)


def time_to_oled() -> str:
    """Línea que entiende el firmware: TIME:14:30|mie 2 dic"""
    hora, fecha = get_oled_datetime()
    return f"TIME:{hora}|{fecha}"


# ---------------------------------------------------------------------------
# Clima: Open-Meteo + geolocalización por IP
# ---------------------------------------------------------------------------


def _parse_ipwhois(data: dict) -> tuple[Optional[float], Optional[float], str]:
    if data.get("success") is False:
        raise ValueError(data.get("message", "respuesta no válida de ipwho.is"))
    place = data.get("city") or data.get("region") or ""
    return data.get("latitude"), data.get("longitude"), place


def _parse_ipapi(data: dict) -> tuple[Optional[float], Optional[float], str]:
    if data.get("error"):
        raise ValueError(data.get("reason", "respuesta no válida de ipapi.co"))
    place = data.get("city") or data.get("region") or ""
    return data.get("latitude"), data.get("longitude"), place


def detect_location_by_ip() -> Location:
    """
    Obtiene coordenadas aproximadas sin API key.
    Si falla, se deben pasar --lat/--lon manualmente.
    """
    attempts = (
        ("https://ipwho.is/", _parse_ipwhois),
        ("https://ipapi.co/json/", _parse_ipapi),
    )
    headers = {"User-Agent": USER_AGENT}
    errors = []

    for url, parser in attempts:
        try:
            response = requests.get(url, timeout=5.0, headers=headers)
            response.raise_for_status()
            lat, lon, place = parser(response.json())
            if lat is None or lon is None:
                raise ValueError("la respuesta no contiene latitud/longitud")
            location = Location(float(lat), float(lon), clean_text(place, 60))
            LOG.info(
                "Ubicación detectada: %s (%.4f, %.4f)",
                location.place or "sin nombre",
                location.latitude,
                location.longitude,
            )
            return location
        except Exception as exc:  # noqa: BLE001 - se prueba el siguiente servicio
            errors.append(f"{url}: {exc}")
            LOG.debug("Geolocalización fallida con %s: %s", url, exc)

    raise RuntimeError(
        "No se pudo detectar la ubicación. Usa --lat y --lon. "
        + " | ".join(errors)
    )


def fetch_weather(cfg: Config) -> Weather:
    """Consulta Open-Meteo y devuelve los datos actuales del clima."""
    location = cfg.get_location()
    params = {
        "latitude": location.latitude,
        "longitude": location.longitude,
        "current": "temperature_2m,apparent_temperature,weather_code",
        "timezone": "auto",
        "forecast_days": 1,
    }
    response = requests.get(
        OPEN_METEO_URL,
        params=params,
        timeout=HTTP_TIMEOUT_S,
        headers={"User-Agent": USER_AGENT},
    )
    response.raise_for_status()
    current = response.json().get("current") or {}

    temperature = current.get("temperature_2m")
    code = current.get("weather_code")
    if temperature is None or code is None:
        raise RuntimeError("Open-Meteo no devolvió temperatura o condición")

    temp_i = int(round(float(temperature)))
    apparent = current.get("apparent_temperature")
    apparent_i = int(round(float(apparent))) if apparent is not None else None

    return Weather(
        temperature=temp_i,
        apparent=apparent_i,
        code=int(code),
        description=WMO_ES.get(int(code), "condiciones variables"),
        place=location.place,
    )


def weather_phrase(weather: Weather) -> str:
    """Convierte los datos del clima en una frase natural para hablar."""
    place = f" en {weather.place}" if weather.place else ""
    phrase = (
        f"Ahora mismo hace {temperatura_texto(weather.temperature)}"
        f"{place}, con {weather.description}."
    )

    if weather.apparent is not None:
        if abs(weather.apparent - weather.temperature) >= 4:
            phrase += (
                f" La sensación térmica es de "
                f"{temperatura_texto(weather.apparent)}."
            )

    return phrase


def get_weather_phrase(cfg: Config) -> str:
    """Consulta el clima y devuelve una frase, incluso si hay un error."""
    try:
        return weather_phrase(fetch_weather(cfg))
    except Exception as exc:  # noqa: BLE001 - la frase debe existir siempre
        LOG.warning("No se pudo consultar el clima: %s", exc)
        return "No pude consultar el clima en este momento."


def weather_to_oled(weather: Weather) -> str:
    """
    Línea compacta para la OLED:
    WEATHER:18|Parcialmente nublado|Santiago
    """
    condition = weather.description
    if condition.startswith("cielo "):
        condition = condition[len("cielo ") :]

    condition = ascii_fold(condition).replace("|", "/").capitalize()
    place = ascii_fold(weather.place).replace("|", "/")

    return (
        f"WEATHER:{weather.temperature}|"
        f"{clean_text(condition, 32)}|{clean_text(place, 24)}"
    )


# ---------------------------------------------------------------------------
# Música / multimedia del sistema
# ---------------------------------------------------------------------------


def get_now_playing() -> Optional[NowPlaying]:
    """Devuelve lo que se está reproduciendo o None si no hay nada sonando."""
    system = platform.system()

    if system == "Linux":
        return _linux_now_playing()
    if system == "Windows":
        return _windows_now_playing()
    if system == "Darwin":
        return _macos_now_playing()

    raise RuntimeError(f"Sistema operativo no soportado: {system}")


def _linux_now_playing() -> Optional[NowPlaying]:
    """
    Usa playerctl (MPRIS). Funciona con Spotify, VLC, Rhythmbox, audacious,
    Chromium/Chrome y Firefox cuando exponen una sesión multimedia activa.
    """
    playerctl = shutil.which("playerctl")
    if not playerctl:
        raise RuntimeError(
            "playerctl no está instalado. En Debian/Ubuntu: "
            "sudo apt install playerctl"
        )

    result = subprocess.run(
        [
            playerctl,
            "-a",
            "metadata",
            "--format",
            "{{playerName}}\t{{status}}\t{{artist}}\t{{title}}",
        ],
        capture_output=True,
        text=True,
        timeout=4.0,
        check=False,
    )

    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        app, status, artist, title = (part.strip() for part in parts[:4])
        if status.lower() == "playing" and title:
            return NowPlaying(title=title, artist=artist, app=app)

    return None


def _windows_now_playing() -> Optional[NowPlaying]:
    """
    Usa las sesiones SMTC de Windows 10/11. Requiere el paquete pywinrt
    winrt-Windows.Media.Control (o winsdk, si ya estaba instalado).
    """
    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as MediaManager,
        )
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
        )
    except ImportError:
        try:
            from winsdk.windows.media.control import (  # type: ignore[no-redef]
                GlobalSystemMediaTransportControlsSessionManager as MediaManager,
            )
            from winsdk.windows.media.control import (  # type: ignore[no-redef]
                GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
            )
        except ImportError as exc:
            raise RuntimeError(
                "Falta el lector multimedia de Windows. Instala con: "
                "pip install winrt-Windows.Media.Control"
            ) from exc

    return asyncio.run(_windows_now_playing_async(MediaManager, PlaybackStatus))


async def _windows_now_playing_async(media_manager, playback_status):
    manager = await media_manager.request_async()
    if manager is None:
        return None

    for session in manager.get_sessions():
        try:
            info = session.get_playback_info()
            if info is None or info.playback_status != playback_status.PLAYING:
                continue

            properties = await session.try_get_media_properties_async()
            if properties is None:
                continue

            title = (properties.title or "").strip()
            if not title:
                continue

            return NowPlaying(
                title=title,
                artist=(properties.artist or "").strip(),
                app=(session.source_app_user_model_id or "").strip(),
            )
        except Exception as exc:  # noqa: BLE001 - una sesión rota no debe cortar
            LOG.debug("Sesión multimedia omitida: %s", exc)

    return None


def _macos_now_playing() -> Optional[NowPlaying]:
    """Consulta Spotify y Música mediante AppleScript (no cubre navegadores)."""
    scripts = (
        (
            "Spotify",
            """
            if application "Spotify" is running then
                tell application "Spotify"
                    if player state is playing then
                        return (name of current track) & "\t" & (artist of current track)
                    end if
                end tell
            end if
            """,
        ),
        (
            "Music",
            """
            if application "Music" is running then
                tell application "Music"
                    if player state is playing then
                        return (name of current track) & "\t" & (artist of current track)
                    end if
                end tell
            end if
            """,
        ),
    )

    for app_name, script in scripts:
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=4.0,
                check=False,
            )
            output = result.stdout.strip()
            if result.returncode != 0 or not output or output == "missing value":
                continue
            title, _, artist = output.partition("\t")
            if title.strip():
                return NowPlaying(
                    title=title.strip(),
                    artist=artist.strip(),
                    app=app_name,
                )
        except Exception as exc:  # noqa: BLE001
            LOG.debug("AppleScript falló para %s: %s", app_name, exc)

    return None


def get_music_phrase() -> str:
    """Construye la frase con título y artista, o avisa de que no hay audio."""
    try:
        playing = get_now_playing()
    except Exception as exc:  # noqa: BLE001
        LOG.warning("No se pudo leer el reproductor: %s", exc)
        return "No pude consultar qué se está reproduciendo en este momento."

    if playing is None:
        return "No hay nada reproduciéndose en este momento."

    title = clean_text(playing.title, 140)
    artist = clean_text(playing.artist, 100)

    if not title:
        return "No hay nada reproduciéndose en este momento."
    if artist:
        return f"Estás escuchando {title}, de {artist}."
    return f"Estás escuchando {title}."


# ---------------------------------------------------------------------------
# Síntesis de voz
# ---------------------------------------------------------------------------


class Speaker:
    """
    Cola de voz en un hilo aparte.

    El hilo principal puede seguir leyendo el puerto serie mientras se habla.
    Se usa pyttsx3 (SAPI5 en Windows, NSSpeechSynthesizer en macOS y
    espeak-ng en Linux). Opcionalmente se puede usar edge-tts (voz neuronal).
    """

    def __init__(
        self,
        backend: str = "pyttsx3",
        voice_hint: Optional[str] = None,
        rate: int = 170,
    ) -> None:
        self.backend = backend
        self.voice_hint = voice_hint
        self.rate = rate
        self._queue: "queue.Queue[Optional[str]]" = queue.Queue(maxsize=MAX_TTS_QUEUE)
        self._lock = threading.Lock()
        self._pending = 0
        self._thread = threading.Thread(target=self._worker, name="tts", daemon=True)
        self._thread.start()

    def say(self, text: str) -> None:
        """Encola una frase. Si la cola está llena, descarta la más antigua."""
        text = " ".join(str(text or "").split())
        if not text:
            return

        with self._lock:
            self._pending += 1

        try:
            self._queue.put_nowait(text)
            return
        except queue.Full:
            pass

        # Cola llena: quitamos la frase más antigua para priorizar la nueva.
        try:
            self._queue.get_nowait()
        except queue.Empty:
            pass
        else:
            with self._lock:
                self._pending -= 1

        try:
            self._queue.put_nowait(text)
        except queue.Full:
            with self._lock:
                self._pending -= 1

    def wait_idle(self, timeout: float = 60.0) -> None:
        """Espera a que se terminen de reproducir las frases encoladas."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if self._pending == 0:
                    return
            time.sleep(0.05)

    def stop(self) -> None:
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass

    # ----------------------------- interno ---------------------------------

    def _worker(self) -> None:
        engine = None
        while True:
            text = self._queue.get()
            if text is None:
                return

            try:
                if self.backend == "edge":
                    try:
                        self._speak_edge(text)
                    except Exception as exc:  # noqa: BLE001
                        LOG.error(
                            "edge-tts no está disponible (%s). "
                            "Continuaré con la voz local.",
                            exc,
                        )
                        self.backend = "pyttsx3"
                        engine = self._ensure_pyttsx3(engine)
                        engine.say(text)
                        engine.runAndWait()
                else:
                    engine = self._ensure_pyttsx3(engine)
                    engine.say(text)
                    engine.runAndWait()
            except Exception as exc:  # noqa: BLE001
                LOG.error("Error al reproducir la voz: %s", exc)
                engine = None
            finally:
                with self._lock:
                    self._pending -= 1

    def _ensure_pyttsx3(self, engine):
        if engine is not None:
            return engine

        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", int(self.rate))
        engine.setProperty("volume", 1.0)

        voice = self._pick_spanish_voice(engine)
        if voice is not None:
            engine.setProperty("voice", voice.id)
            LOG.info("Voz TTS: %s", voice.name)
        else:
            LOG.warning(
                "No se encontró una voz en español instalada; "
                "se usará la voz predeterminada del sistema."
            )

        return engine

    def _pick_spanish_voice(self, engine):
        voices = engine.getProperty("voices") or []
        hint = (self.voice_hint or "").strip().lower()

        if hint:
            for voice in voices:
                blob = f"{getattr(voice, 'id', '')} {getattr(voice, 'name', '')}".lower()
                if hint in blob:
                    return voice
            LOG.warning(
                "No se encontró la voz '%s'; buscaré una voz en español.",
                self.voice_hint,
            )

        best = None
        best_score = 0

        for voice in voices:
            blob = (
                f"{getattr(voice, 'id', '')} "
                f"{getattr(voice, 'name', '')} "
                f"{getattr(voice, 'languages', '')}"
            ).lower()

            score = 0
            if "es-es" in blob or "es_es" in blob:
                score += 10
            if "spanish" in blob or "español" in blob:
                score += 6
            if "es-" in blob or "es_" in blob:
                score += 3
            if any(
                token in blob
                for token in (
                    "helena",
                    "sabina",
                    "laura",
                    "monica",
                    "mónica",
                    "dalia",
                    "elvira",
                    "pablo",
                    "raul",
                    "raúl",
                )
            ):
                score += 2
            if "english" in blob or "en-us" in blob or "en_us" in blob:
                score -= 4

            if score > best_score:
                best_score = score
                best = voice

        return best

    def _speak_edge(self, text: str) -> None:
        """Voz neuronal opcional. Requiere edge-tts y mpv o ffplay."""
        import edge_tts

        player = shutil.which("mpv") or shutil.which("ffplay")
        if not player:
            raise RuntimeError("edge-tts requiere mpv o ffplay instalados")

        voice = self.voice_hint or os.environ.get(
            "EDGE_VOICE", "es-ES-ElviraNeural"
        )

        fd, path = tempfile.mkstemp(suffix=".mp3", prefix="asistente_")
        os.close(fd)
        try:
            asyncio.run(edge_tts.Communicate(text, voice).save(path))

            if os.path.basename(player) == "mpv":
                command = [player, "--no-video", "--no-terminal", path]
            else:
                command = [player, "-nodisp", "-autoexit", "-loglevel", "quiet", path]
            subprocess.run(command, check=False, timeout=60.0)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Puerto serie
# ---------------------------------------------------------------------------


def port_candidates() -> list[str]:
    """Busca puertos de placas ESP32 o conversores USB-serie habituales."""
    found: list[str] = []

    for port in list_ports.comports():
        description = " ".join(
            filter(
                None,
                [
                    getattr(port, "description", ""),
                    getattr(port, "manufacturer", ""),
                    getattr(port, "product", ""),
                ],
            )
        ).lower()

        if "bluetooth" in description:
            continue

        if (
            port.vid in SERIAL_VIDS
            or "esp32" in description
            or "jtag" in description
        ):
            found.append(port.device)

    # Elimina duplicados conservando el orden.
    return list(dict.fromkeys(found))


def pick_port() -> Optional[str]:
    candidates = port_candidates()
    if not candidates:
        return None
    if len(candidates) > 1:
        LOG.info(
            "Varios puertos candidatos: %s. Usaré %s. "
            "Puedes forzar otro con --port.",
            ", ".join(candidates),
            candidates[0],
        )
    return candidates[0]


def open_serial(port: str) -> serial.Serial:
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = BAUD_RATE
    ser.timeout = 1.0
    ser.write_timeout = 1.0
    ser.open()

    # En varias placas DTR/RTS están cableados al reset. Como aquí solo
    # recibimos datos, los dejamos en bajo para no reiniciar el ESP32 al abrir.
    try:
        ser.dtr = False
        ser.rts = False
    except (serial.SerialException, OSError):
        pass

    ser.reset_input_buffer()
    return ser


class SerialLink:
    """
    Conexión serie compartida.

    El hilo principal lee los comandos y el actualizador de la OLED escribe
    hora/clima. Un lock evita que ambos usen el puerto a la vez.
    """

    def __init__(self) -> None:
        self._ser: Optional[serial.Serial] = None
        self._lock = threading.Lock()

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._ser is not None

    def attach(self, ser: serial.Serial) -> None:
        with self._lock:
            self._ser = ser

    def detach(self, ser: Optional[serial.Serial] = None) -> None:
        with self._lock:
            if ser is None or self._ser is ser:
                self._ser = None

    def send(self, line: str) -> bool:
        """Envía una línea ASCII al ESP32. Devuelve False si no hay conexión."""
        data = (line + "\n").encode("ascii", errors="replace")

        with self._lock:
            if self._ser is None:
                return False
            try:
                self._ser.write(data)
                return True
            except (serial.SerialException, OSError) as exc:
                LOG.warning("No se pudo escribir en el puerto serie: %s", exc)
                self._ser = None
                return False


class DisplayUpdater:
    """
    Mantiene la hora y el clima al día en la OLED.

    - Hora/fecha: cada 30 segundos (y al reconectar).
    - Clima: cada 10 minutos (y al reconectar).
    """

    TIME_INTERVAL_S = 30.0
    WEATHER_INTERVAL_S = 600.0

    def __init__(self, link: SerialLink, cfg: Config) -> None:
        self.link = link
        self.cfg = cfg
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name="oled",
            daemon=True,
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        last_time = 0.0
        last_weather = 0.0
        was_connected = False

        while not self._stop.is_set():
            connected = self.link.connected
            now = time.monotonic()

            if connected:
                # Al conectar se envía todo de inmediato.
                if not was_connected or (now - last_time) >= self.TIME_INTERVAL_S:
                    self.link.send(time_to_oled())
                    last_time = now

                if not was_connected or (now - last_weather) >= self.WEATHER_INTERVAL_S:
                    self._send_weather()
                    last_weather = now

            was_connected = connected
            self._stop.wait(1.0)

    def _send_weather(self) -> None:
        try:
            line = weather_to_oled(fetch_weather(self.cfg))
        except Exception as exc:  # noqa: BLE001
            LOG.warning("No se pudo actualizar el clima en la OLED: %s", exc)
            line = "WEATHER:--|Sin datos|"

        self.link.send(line)


def print_ports() -> None:
    ports = list(list_ports.comports())
    if not ports:
        print("No se encontraron puertos serie.")
        return

    print(f"{'PUERTO':<20} {'VID:PID':<12} DESCRIPCIÓN")
    print("-" * 70)
    for port in ports:
        if port.vid is not None and port.pid is not None:
            vid_pid = f"{port.vid:04X}:{port.pid:04X}"
        else:
            vid_pid = "-"
        print(f"{port.device:<20} {vid_pid:<12} {port.description}")


def serial_loop(
    args: argparse.Namespace,
    commands: "queue.Queue[str]",
    link: SerialLink,
) -> None:
    """Lee el puerto serie para siempre, reconectando si se desconecta."""
    while True:
        port = args.port or pick_port()

        if not port:
            LOG.warning(
                "No se encontró el ESP32. Conéctalo por USB y revisa "
                "que el cable sea de datos. Reintentando en 3 s..."
            )
            time.sleep(3.0)
            continue

        try:
            ser = open_serial(port)
        except (serial.SerialException, OSError) as exc:
            LOG.warning("No se pudo abrir %s: %s. Reintentando...", port, exc)
            time.sleep(SERIAL_RECONNECT_S)
            continue

        link.attach(ser)
        LOG.info("Conectado a %s a %d baudios.", port, BAUD_RATE)

        try:
            while True:
                raw = ser.readline()
                if not raw:
                    continue

                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue

                if line.startswith("CMD:"):
                    command = line.split()[0].upper()
                    if command in {"CMD:MUSIC", "CMD:WEATHER", "CMD:DATETIME"}:
                        LOG.info("Comando recibido: %s", command)
                        try:
                            commands.put_nowait(command)
                        except queue.Full:
                            LOG.warning("Cola ocupada; comando descartado: %s", command)
                    else:
                        LOG.warning("Comando desconocido: %s", line)
                elif line.startswith("OLED:"):
                    if "NO_DETECTADA" in line:
                        LOG.warning("ESP32: %s", line)
                    else:
                        LOG.info("ESP32: %s", line)
                elif "READY" in line:
                    LOG.info("ESP32: %s", line)
                else:
                    LOG.debug("ESP32: %s", line)

        except (serial.SerialException, OSError) as exc:
            LOG.warning("Se perdió la conexión con %s: %s", port, exc)
        finally:
            link.detach(ser)
            try:
                ser.close()
            except Exception:  # noqa: BLE001
                pass

        LOG.info("Reconectando en %.0f s...", SERIAL_RECONNECT_S)
        time.sleep(SERIAL_RECONNECT_S)


# ---------------------------------------------------------------------------
# Procesamiento de comandos
# ---------------------------------------------------------------------------


def command_worker(
    commands: "queue.Queue[str]",
    speaker: Speaker,
    cfg: Config,
    link: SerialLink,
) -> None:
    def weather_handler() -> str:
        try:
            weather = fetch_weather(cfg)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("No se pudo consultar el clima: %s", exc)
            link.send("WEATHER:--|Sin datos|")
            return "No pude consultar el clima en este momento."

        link.send(weather_to_oled(weather))
        return weather_phrase(weather)

    def datetime_handler() -> str:
        link.send(time_to_oled())
        return get_datetime_phrase()

    handlers = {
        "CMD:MUSIC": get_music_phrase,
        "CMD:WEATHER": weather_handler,
        "CMD:DATETIME": datetime_handler,
    }

    while True:
        command = commands.get()
        try:
            handler = handlers.get(command)
            if handler is None:
                continue

            phrase = handler()
            LOG.info("Respuesta: %s", phrase)
            speaker.say(phrase)
        except Exception:  # noqa: BLE001
            LOG.exception("Error procesando %s", command)
            speaker.say("Lo siento, ocurrió un error al preparar la respuesta.")
        finally:
            commands.task_done()


# ---------------------------------------------------------------------------
# Modo de prueba y CLI
# ---------------------------------------------------------------------------


def run_self_test(cfg: Config, speaker: Speaker) -> None:
    """Prueba las tres respuestas sin necesidad de conectar el ESP32."""
    LOG.info("Modo de prueba: generando las tres respuestas...")

    phrases = [
        get_datetime_phrase(),
        get_music_phrase(),
        get_weather_phrase(cfg),
    ]

    for phrase in phrases:
        print(f"» {phrase}")
        speaker.say(phrase)

    speaker.wait_idle(timeout=90.0)


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def env_float(name: str) -> Optional[float]:
    value = os.environ.get(name)
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        LOG.warning("La variable %s no es un número válido: %s", name, value)
        return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Asistente con ESP32-C3: música, clima, fecha y pantalla OLED.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--port",
        default=os.environ.get("ESP32_PORT"),
        help="Puerto serie (ej. COM5 o /dev/ttyACM0). Si se omite, autodetecta.",
    )
    parser.add_argument(
        "--lat",
        type=float,
        default=env_float("WEATHER_LAT"),
        help="Latitud para Open-Meteo (evita la geolocalización por IP).",
    )
    parser.add_argument(
        "--lon",
        type=float,
        default=env_float("WEATHER_LON"),
        help="Longitud para Open-Meteo.",
    )
    parser.add_argument(
        "--place",
        default=os.environ.get("WEATHER_PLACE"),
        help="Nombre de la ciudad que se dirá en la frase del clima.",
    )
    parser.add_argument(
        "--tts",
        choices=("pyttsx3", "edge"),
        default=os.environ.get("TTS_BACKEND", "pyttsx3"),
        help="Motor de voz: local (pyttsx3) o neuronal (edge-tts).",
    )
    parser.add_argument(
        "--voice",
        default=os.environ.get("TTS_VOICE"),
        help="Parte del nombre/id de la voz, o voz de edge-tts.",
    )
    parser.add_argument(
        "--rate",
        type=int,
        default=env_int("TTS_RATE", 170),
        help="Velocidad de habla de pyttsx3 (palabras por minuto).",
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Prueba las tres respuestas sin conectar el ESP32.",
    )
    parser.add_argument(
        "--list-ports",
        action="store_true",
        help="Muestra los puertos serie disponibles y termina.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Muestra información detallada de depuración.",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.list_ports:
        print_ports()
        return 0

    if (args.lat is None) != (args.lon is None):
        parser.error("--lat y --lon deben indicarse juntos")

    cfg = Config(
        latitude=args.lat,
        longitude=args.lon,
        place=args.place,
    )
    speaker = Speaker(
        backend=args.tts,
        voice_hint=args.voice,
        rate=args.rate,
    )
    display: Optional[DisplayUpdater] = None

    try:
        if args.test:
            run_self_test(cfg, speaker)
            return 0

        link = SerialLink()
        display = DisplayUpdater(link, cfg)
        display.start()

        commands: "queue.Queue[str]" = queue.Queue(maxsize=8)
        worker = threading.Thread(
            target=command_worker,
            args=(commands, speaker, cfg, link),
            name="comandos",
            daemon=True,
        )
        worker.start()

        serial_loop(args, commands, link)
    except KeyboardInterrupt:
        LOG.info("Cerrando asistente...")
    finally:
        if display is not None:
            display.stop()
        speaker.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
