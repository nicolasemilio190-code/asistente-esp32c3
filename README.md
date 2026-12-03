# Asistente de escritorio ESP32-C3 + OLED

Asistente físico controlado por **dos pulsadores** conectados a un
**ESP32-C3 SuperMini**. El ESP32 envía comandos por USB-C y una aplicación de
**Python** en la computadora responde por **voz en español**. Una pantalla
**OLED SSD1306 de 128×64** muestra de forma permanente la hora, la fecha, el
clima y la ciudad.

![ESP32-C3](https://img.shields.io/badge/ESP32--C3-SuperMini-0f172a)
![Arduino](https://img.shields.io/badge/Arduino-ESP32-00979D?logo=arduino&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![Clima](https://img.shields.io/badge/Clima-Open--Meteo-0ea5e9)
![Licencia](https://img.shields.io/badge/Licencia-MIT-green)

> Proyecto pensado para aprender a combinar un microcontrolador, una pantalla
> I2C, comunicación serie USB, APIs públicas, multimedia y síntesis de voz.

---

## Índice

- [¿Qué hace?](#qué-hace)
- [Características](#características)
- [Hardware necesario](#hardware-necesario)
- [Conexiones](#conexiones)
- [Arquitectura](#arquitectura)
- [Estructura del repositorio](#estructura-del-repositorio)
- [Instalación rápida](#instalación-rápida)
- [Uso](#uso)
- [La pantalla OLED](#la-pantalla-oled)
- [Protocolo serie](#protocolo-serie)
- [Clima y ubicación](#clima-y-ubicación)
- [Voz en español](#voz-en-español)
- [Multimedia por sistema](#multimedia-por-sistema)
- [Opciones de línea de comandos](#opciones-de-línea-de-comandos)
- [Solución de problemas](#solución-de-problemas)
- [Estado del proyecto](#estado-del-proyecto)
- [Créditos](#créditos)
- [Licencia](#licencia)

---

## ¿Qué hace?

| Botón | Acción | Comando que envía |
|---|---|---|
| **Botón 1**, 1.ª pulsación | Consulta qué música o multimedia se está reproduciendo | `CMD:MUSIC` |
| **Botón 1**, 2.ª pulsación | Consulta el clima actual | `CMD:WEATHER` |
| **Botón 1**, 3.ª pulsación | Vuelve a consultar la música | `CMD:MUSIC` |
| **Botón 2** | Consulta la hora y la fecha | `CMD:DATETIME` |

El botón 1 alterna entre **música** y **clima** en cada pulsación. El botón 2
siempre pide la hora.

La computadora recibe el comando, prepara una frase en español y la reproduce
por el altavoz. Además, envía la hora y el clima al ESP32 para mantener la OLED
actualizada.

> Este proyecto **no controla** la reproducción: solo consulta qué se está
> reproduciendo en el sistema. Para cambiar de canción o pausar, seguí usando tu
> reproductor habitual.

---

## Características

- Dos botones físicos con **antirrebote por software**.
- Comunicación por **USB serie CDC** a 115200 baudios.
- Reconexión automática si se desconecta el ESP32.
- Respuestas por **voz en español** con `pyttsx3` o `edge-tts`.
- Clima actual con **Open-Meteo**, sin API key.
- Geolocalización aproximada por IP o coordenadas manuales.
- Lectura de multimedia en **Windows, Linux y macOS**.
- Pantalla **OLED SSD1306 128×64** por I2C.
- Detección automática de la dirección I2C: **0x3C** o **0x3D**.
- La OLED muestra hora, fecha, temperatura, condición y ciudad.
- Actualización de hora cada **30 segundos** y del clima cada **10 minutos**.
- Actualización inmediata al conectar el USB o pulsar un botón.
- Protocolo de texto simple, fácil de ampliar.

---

## Hardware necesario

| Cantidad | Componente | Notas |
|---:|---|---|
| 1 | **ESP32-C3 SuperMini** | También sirve otra placa ESP32-C3 con USB CDC |
| 2 | Pulsadores | De 4 patas o de 2 patas; usan `INPUT_PULLUP` |
| 1 | **OLED SSD1306 128×64** | I2C, 4 pines: VCC, GND, SDA, SCL |
| 1 | Cable USB-C de **datos** | No sirve un cable solo de carga |
| — | Cables dupont o protoboard | Para las conexiones |
| — | 2 resistencias de **4.7 kΩ** | Solo si el módulo OLED no trae pull-ups I2C |
| — | Caja o soporte | Opcional, para el montaje final |

> **Importante:** alimentá la OLED desde **3.3 V**, no desde 5 V. La mayoría de
> los módulos SSD1306 ya incluyen las resistencias pull-up del bus I2C.

---

## Conexiones

![Diagrama de cableado](docs/cableado.svg)

| Señal | GPIO / pin | Conexión |
|---|---|---|
| Botón 1 (Música / Clima) | **GPIO4** | GPIO4 ↔ terminal 1; GND ↔ terminal 2 |
| Botón 2 (Hora / Fecha) | **GPIO5** | GPIO5 ↔ terminal 1; GND ↔ terminal 2 |
| OLED VCC | **3V3** | VCC del módulo ↔ 3.3 V |
| OLED GND | **GND** | GND del módulo ↔ GND |
| OLED SDA | **GPIO6** | SDA del módulo ↔ GPIO6 |
| OLED SCL | **GPIO7** | SCL del módulo ↔ GPIO7 |
| Alimentación | **USB-C** | Cable USB de datos a la PC |

Los botones no necesitan resistencias externas: se usan los **pull-up internos**
del ESP32 (`INPUT_PULLUP`). Al presionar, el pulsador une el GPIO con **GND**.

```
        ESP32-C3 SuperMini                 OLED SSD1306
       ┌───────────────────┐             ┌──────────────┐
       │                   │             │ VCC  ●── 3V3 │
 GPIO4 ●──────┐            │             │ GND  ●── GND │
       │   [BOTÓN 1]       │             │ SDA  ●── GPIO6
 GND   ●──────┘            │             │ SCL  ●── GPIO7
       │                   │             └──────────────┘
 GPIO5 ●──────┐            │
       │   [BOTÓN 2]       │
 GND   ●──────┘            │
       │                   │
       └────────USB-C──────┘
                 │
               a la PC
```

> Los dos botones y la OLED pueden compartir el mismo GND de la placa.
> Si usás pulsadores de 4 patas, utilizá dos patas **diagonales**: son las que
> se conectan al presionar.
>
> Si el módulo OLED no trae resistencias pull-up, agregá **4.7 kΩ** entre SDA y
> 3.3 V, y entre SCL y 3.3 V.

### Pines que conviene evitar en la SuperMini

| Pin | Motivo |
|---|---|
| **GPIO18 / GPIO19** | USB D− / D+ |
| **GPIO9** | Botón BOOT y pin de strapping |
| **GPIO8** | LED integrado y strapping |
| **GPIO2** | Pin de strapping |
| **GPIO20 / GPIO21** | UART0 de depuración |

**GPIO4, GPIO5, GPIO6 y GPIO7** son seguros y están disponibles en el header de
la placa. En este proyecto: GPIO4/5 para los botones y GPIO6/7 para el I2C.

---

## Arquitectura

```mermaid
flowchart LR
    subgraph HW["Hardware"]
        B1["Botón 1<br/>Música / Clima"]
        B2["Botón 2<br/>Hora / Fecha"]
        ESP["ESP32-C3 SuperMini"]
        OLED["OLED SSD1306<br/>128×64"]
    end

    subgraph PC["Computadora"]
        PY["asistente_pc.py"]
        TTS["Voz en español"]
        NET["Open-Meteo"]
    end

    B1 -->|GPIO4| ESP
    B2 -->|GPIO5| ESP
    ESP -->|USB CDC 115200| PY
    PY -->|CMD:MUSIC<br/>CMD:WEATHER<br/>CMD:DATETIME| ESP
    PY -->|TIME / WEATHER| ESP
    ESP -->|I2C GPIO6/GPIO7| OLED
    PY -->|pyttsx3 / edge-tts| TTS
    PY -->|HTTPS| NET
```

### Flujo de una pulsación

1. El usuario pulsa un botón.
2. El ESP32 aplica antirrebote y envía una línea como `CMD:WEATHER`.
3. Python lee el comando desde el puerto serie.
4. El comando se procesa en un hilo aparte para no bloquear la lectura.
5. Python consulta la API o el reproductor y genera una frase.
6. La frase se muestra en consola y se reproduce por voz.
7. Si corresponde, Python también envía datos a la OLED.

---

## Estructura del repositorio

```
asistente-esp32c3/
├── .gitignore
├── LICENSE
├── README.md
├── docs/
│   ├── cableado.svg
│   └── oled.svg
├── esp32/
│   └── asistente_esp32c3/
│       └── asistente_esp32c3.ino   ← firmware Arduino
└── pc/
    ├── asistente_pc.py             ← aplicación de la computadora
    └── requirements.txt
```

---

## Instalación rápida

### 1. Grabar el firmware

1. Instalá **Arduino IDE 2.x** y el core **esp32** de Espressif.
2. En **Archivo → Preferencias → Gestor de URLs adicionales de tarjetas**,
   agregá:
   ```
   https://espressif.github.io/arduino-esp32/package_esp32_index.json
   ```
3. En **Herramientas → Placa → Gestor de tarjetas**, instalá
   **esp32 by Espressif Systems**.
4. En **Herramientas → Gestionar bibliotecas**, instalá:
   - **Adafruit SSD1306**
   - **Adafruit GFX Library**
   - **Adafruit BusIO** (suele instalarse como dependencia)
5. Abrí `esp32/asistente_esp32c3/asistente_esp32c3.ino`.
6. Configurá la placa:

| Opción | Valor |
|---|---|
| Placa | **ESP32C3 Dev Module** |
| **USB CDC On Boot** | **Enabled** ← imprescindible |
| JTAG Adapter | Disabled |
| CPU Frequency | 160 MHz |
| Flash Size | 4MB (32Mb) |
| Partition Scheme | Default 4MB with spiffs |
| Upload Speed | 921600 (si falla, 460800) |
| Puerto | `/dev/ttyACM0` (Linux) o `COMx` (Windows) |

7. Pulsá **Subir**.

Si la carga falla:

1. Mantené pulsado **BOOT** (GPIO9).
2. Pulsá **RESET**.
3. Soltá **BOOT**.
4. Volvé a subir.

> Con **USB CDC On Boot** en `Disabled`, el `Serial` del sketch sale por los
> pines UART y la PC no verá los comandos por el USB-C.
>
> En algunas versiones del core también aparece **USB Mode**: elegí
> **Hardware CDC and JTAG**.

### 2. Instalar la aplicación de la PC

Requisitos:

- **Python 3.9 o superior**.
- En Windows se recomienda **Python 3.11+**, porque las versiones actuales de
  `winrt-Windows.Media.Control` lo requieren.

#### Linux

```bash
sudo apt update
sudo apt install python3-venv python3-pip espeak-ng playerctl
cd asistente-esp32c3/pc
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Permisos para el puerto serie, solo la primera vez:

```bash
sudo usermod -aG dialout "$USER"
```

Cerrá sesión y volvé a entrar para que el grupo se aplique.

#### Windows

```bat
cd asistente-esp32c3\pc
py -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Para tener una voz en español: **Configuración → Hora e idioma → Voz →
Agregar voces → Español (España o México)**.

#### macOS

```bash
brew install python
cd asistente-esp32c3/pc
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Ejecutar

Linux / macOS:

```bash
cd asistente-esp32c3/pc
source .venv/bin/activate
python asistente_pc.py
```

Windows:

```bat
cd asistente-esp32c3\pc
.venv\Scripts\activate
python asistente_pc.py
```

Cerrá el **Monitor Serie** de Arduino IDE antes de ejecutar el script: el puerto
USB solo puede estar abierto por un programa a la vez.

---

## Uso

1. Conectá el ESP32 por USB a la PC.
2. Ejecutá `python asistente_pc.py`.
3. Esperá el mensaje de conexión.
4. Pulsá los botones.

Ejemplo de consola:

```
15:37:02 INFO    Conectado a /dev/ttyACM0 a 115200 baudios.
15:37:02 INFO    ESP32: OLED:OK 0x3C
15:37:10 INFO    Comando recibido: CMD:MUSIC
15:37:10 INFO    Respuesta: Estás escuchando...
15:37:20 INFO    Comando recibido: CMD:WEATHER
15:37:20 INFO    Respuesta: Ahora mismo hace 18 grados...
```

### Probar sin el ESP32

```bash
python asistente_pc.py --test
```

Este modo genera y reproduce las tres respuestas (fecha/hora, música y clima)
sin necesidad de conectar la placa. Es útil para comprobar la voz, el lector
multimedia y la conexión a Open-Meteo.

### Elegir el puerto manualmente

El script autodetecta placas con VID de Espressif (`303A`), CH340, CP210x o
FTDI. Si hay varios puertos o no encuentra el correcto:

```bash
python asistente_pc.py --list-ports
python asistente_pc.py --port /dev/ttyACM0
```

En Windows:

```bat
python asistente_pc.py --port COM5
```

Si se desconecta el USB, el script cierra el puerto y reintenta automáticamente
cada **2 segundos**.

---

## La pantalla OLED

![Ejemplo de la OLED](docs/oled.svg)

La pantalla muestra:

```
┌──────────────────────┐
│ 14:30                │  ← hora grande (tamaño 3)
│ mie 2 dic            │  ← fecha compacta
│ 18 C                 │  ← temperatura grande (tamaño 2)
│ Parcialmente nublado │  ← condición
│ Santiago             │  ← ciudad
└──────────────────────┘
```

- La **hora** se muestra en tamaño grande para que se lea desde lejos.
- La **temperatura** también usa un tamaño mayor.
- La **fecha** se envía compacta (`mie 2 dic`) para que entre en una línea.
- La **hora y la fecha** se envían cada **30 segundos**.
- El **clima** se consulta y se envía cada **10 minutos**.
- Ambos se actualizan inmediatamente al conectar el USB.
- Al pulsar el botón de clima o de fecha, la OLED también se actualiza.
- La fuente estándar de Adafruit no incluye tildes, por eso el texto viaja sin
  acentos: `mie`, `sab`, etc.
- Si la PC no está conectada o todavía no envió datos, la OLED muestra
  `--:--` y `Sin datos`.

> La OLED no tiene RTC propia. La hora siempre proviene de la PC, así que el
> script debe quedar ejecutándose mientras quieras verla actualizada.

### Dirección I2C

El firmware prueba automáticamente las direcciones **0x3C** y **0x3D**. Al
arrancar informa por el puerto serie:

```
OLED:OK 0x3C
```

o

```
OLED:NO_DETECTADA SDA=6 SCL=7
```

Si la OLED no se detecta, el resto del asistente sigue funcionando: los botones
y la voz no dependen de la pantalla.

---

## Protocolo serie

La comunicación es texto ASCII terminado en `\n`, a **115200 baudios**.

### ESP32 → PC

```
CMD:MUSIC
CMD:WEATHER
CMD:DATETIME
```

### PC → ESP32

```
TIME:14:30|mie 2 dic
WEATHER:18|Parcialmente nublado|Santiago
```

Los campos se separan con `|`. La fecha de la OLED es compacta para que quepa
en una sola línea; la frase hablada sigue usando el día y el mes completos.

| Mensaje | Campos |
|---|---|
| `TIME:` | hora `HH:MM` + fecha compacta |
| `WEATHER:` | temperatura + condición + ciudad |

El firmware:

- Detecta la OLED en `0x3C` o `0x3D`.
- Ajusta el texto a **21 caracteres por línea**.
- Acepta líneas de hasta **200 caracteres**.
- Ignora los mensajes que no reconoce.

### Concurrencia

El script usa dos hilos:

- El hilo principal lee el puerto serie y encola los comandos.
- Un hilo de voz reproduce las respuestas.
- Un hilo `DisplayUpdater` envía hora y clima a la OLED.

La escritura y la lectura del puerto se protegen con un **lock** para que no se
pisen. Así se puede actualizar la pantalla mientras se consulta el clima o se
está hablando.

### Estado del botón 1

El estado música/clima se guarda en el ESP32 y solo se reinicia cuando la placa
se reinicia. La primera pulsación después de un reset siempre pide música.

---

## Clima y ubicación

Se usa **Open-Meteo**:

```
https://api.open-meteo.com/v1/forecast
```

No requiere clave de API. Para las coordenadas se intenta primero una
geolocalización aproximada por IP con `ipwho.is` y, si falla, con `ipapi.co`.

Si preferís no usar geolocalización por IP o la ciudad detectada no es la
correcta, indicá las coordenadas manualmente:

```bash
python asistente_pc.py --lat -33.4489 --lon -70.6693 --place "Santiago"
```

También se puede configurar por variables de entorno:

```bash
export WEATHER_LAT=-33.4489
export WEATHER_LON=-70.6693
export WEATHER_PLACE="Santiago"
python asistente_pc.py
```

La frase resultante es del estilo:

> Ahora mismo hace 18 grados en Santiago, con cielo parcialmente nublado.

Si la temperatura aparente difiere mucho de la real, agrega una frase sobre la
sensación térmica.

> **Privacidad:** la geolocalización por IP consulta servicios externos. Si no
> querés compartir tu ubicación aproximada, usá `--lat` y `--lon`.

---

## Voz en español

### Voz local con pyttsx3

Es la opción predeterminada y funciona sin internet:

| Sistema | Motor |
|---|---|
| Windows | SAPI5 |
| macOS | NSSpeechSynthesizer |
| Linux | espeak-ng |

Elegir una voz concreta:

```bash
python asistente_pc.py --voice Helena      # Windows
python asistente_pc.py --voice Monica      # macOS
python asistente_pc.py --voice spanish     # Linux / espeak
python asistente_pc.py --rate 160          # más lento que 170
```

Si no se indica voz, el script busca automáticamente una voz en español. Si no
hay ninguna instalada, avisa por consola y usa la voz predeterminada.

### Voz neuronal opcional con edge-tts

Suena más natural, pero requiere internet y un reproductor (`mpv` o `ffplay`):

```bash
# Linux
sudo apt install mpv
pip install edge-tts

# Windows: descargar mpv y agregar mpv.exe al PATH
pip install edge-tts

# macOS
brew install mpv
pip install edge-tts
```

Uso:

```bash
python asistente_pc.py --tts edge --voice es-ES-ElviraNeural
```

Voces latinas de ejemplo:

- `es-MX-DaliaNeural`
- `es-AR-ElenaNeural`
- `es-CO-SalomeNeural`

Lista de voces disponibles:

```bash
edge-tts --list-voices | grep es-
```

Si `edge-tts` falla, el script vuelve automáticamente a la voz local.

---

## Multimedia por sistema

| Sistema | Método | Limitaciones |
|---|---|---|
| **Windows 10/11** | Sesiones SMTC: navegadores, Spotify, reproductores modernos | Algunas apps antiguas no publican metadatos |
| **Linux** | MPRIS mediante `playerctl`: Spotify, VLC, Rhythmbox, Firefox/Chromium con audio | Requiere `playerctl`; algunos reproductores no exponen MPRIS |
| **macOS** | Spotify y app Música por AppleScript | No detecta navegadores ni otras apps |

La frase de música queda así:

> Estás escuchando *Nombre de la canción*, de *Artista*.

Si no hay nada sonando:

> No hay nada reproduciéndose en este momento.

En Linux podés comprobar qué ve `playerctl`:

```bash
playerctl -l
playerctl -a metadata --format '{{playerName}} | {{status}} | {{artist}} | {{title}}'
```

---

## Opciones de línea de comandos

| Opción | Descripción |
|---|---|
| `--port` | Puerto serie, por ejemplo `COM5` o `/dev/ttyACM0` |
| `--lat` | Latitud para Open-Meteo |
| `--lon` | Longitud para Open-Meteo |
| `--place` | Nombre de la ciudad que se dice en la frase |
| `--tts` | `pyttsx3` (local) o `edge` (neuronal) |
| `--voice` | Parte del nombre/id de la voz, o voz de edge-tts |
| `--rate` | Velocidad de habla de pyttsx3 (por defecto 170) |
| `--test` | Prueba las respuestas sin conectar el ESP32 |
| `--list-ports` | Lista los puertos serie disponibles |
| `--debug` | Muestra información detallada de depuración |

### Variables de entorno

| Variable | Equivalente |
|---|---|
| `ESP32_PORT` | `--port` |
| `WEATHER_LAT` | `--lat` |
| `WEATHER_LON` | `--lon` |
| `WEATHER_PLACE` | `--place` |
| `TTS_BACKEND` | `--tts` |
| `TTS_VOICE` | `--voice` |
| `TTS_RATE` | `--rate` |

Ejemplo:

```bash
export ESP32_PORT=/dev/ttyACM0
export WEATHER_LAT=-33.4489
export WEATHER_LON=-70.6693
export WEATHER_PLACE="Santiago"
python asistente_pc.py
```

---

## Solución de problemas

### No aparece ningún puerto serie

- Usá un cable USB de **datos**, no uno solo de carga.
- Probá otro puerto USB.
- Ejecutá `python asistente_pc.py --list-ports`.
- En Linux, comprobá el grupo `dialout` y volvé a iniciar sesión.
- En Windows, revisá el Administrador de dispositivos.

### `Permission denied` en Linux

```bash
sudo usermod -aG dialout "$USER"
```

Cerrá sesión y entrá de nuevo. También podés probar temporalmente con `sudo`,
aunque no es recomendable.

### El puerto está ocupado

Cerrá el Monitor Serie de Arduino IDE, PuTTY, VS Code u otro programa que tenga
abierto el mismo puerto.

### No suena la voz o suena en inglés

- Windows: instalá la voz española en Configuración → Voz.
- Linux: instalá `espeak-ng`.
- Forzá una voz con `--voice`.
- Probá `python asistente_pc.py --test`.

### La OLED no enciende o se queda en el mensaje de bienvenida

- Verificá el cableado: VCC a **3V3**, GND a GND, SDA a **GPIO6** y SCL a
  **GPIO7**.
- Comprobá en el Monitor Serie que aparezca `OLED:OK 0x3C` o `0x3D`. Si dice
  `OLED:NO_DETECTADA`, revisá las conexiones y las resistencias pull-up I2C.
- Instalá **Adafruit SSD1306** y **Adafruit GFX Library** desde el Gestor de
  librerías.
- Si la pantalla muestra `--:--` y `Sin datos`, la OLED funciona pero el script
  de Python no está conectado o no pudo obtener el clima.
- Algunos módulos de 1.3" usan el controlador **SH1106**, no SSD1306. En ese
  caso hay que cambiar la librería por `Adafruit SH110X`.

### No detecta la música

- Linux: comprobá que `playerctl` vea el reproductor.
- Windows: la app debe estar reproduciendo y aparecer en los controles
  multimedia de Windows.
- macOS: solo Spotify y Música.
- Los navegadores suelen publicar metadatos solo mientras hay una pestaña
  reproduciendo audio.

### El clima falla o da una ciudad equivocada

- Comprobá la conexión a internet.
- Indicá las coordenadas con `--lat`, `--lon` y `--place`.

### No carga el sketch

- Mantené BOOT, pulsá RESET, soltá BOOT y volvé a subir.
- Bajá la velocidad de carga a 460800.
- Verificá que **USB CDC On Boot** esté en `Enabled`.

---

## Estado del proyecto

- [x] Firmware con dos botones y antirrebote.
- [x] Comunicación USB serie y reconexión automática.
- [x] Respuestas por voz en español.
- [x] Clima con Open-Meteo.
- [x] Lectura de multimedia en Windows, Linux y macOS.
- [x] Pantalla OLED con hora, fecha, clima y ciudad.
- [x] Protocolo bidireccional PC ↔ ESP32.
- [x] Compilación verificada con el core ESP32 3.3.12.
- [ ] Validación final en hardware real y audio del entorno del usuario.
- [ ] Caja o soporte impreso en 3D.

### Verificación de compilación

El sketch compila con:

- Placa: **ESP32C3 Dev Module**
- `USB CDC On Boot`: **Enabled**
- Core ESP32: **3.3.12**
- Adafruit SSD1306: **2.5.18**
- Adafruit GFX Library: **2.0.0**

Resultado aproximado:

```
341138 bytes (26%) de flash
15420 bytes (4%) de RAM
```

El script de Python se probó de forma simulada: generación de frases, clima,
protocolo OLED, reconexión y actualizador de pantalla. La prueba con hardware
real, micrófono/altavoz y la OLED física queda pendiente de validación.

---

## Créditos

- [Espressif](https://www.espressif.com/) por el ESP32-C3 y el core de Arduino.
- [Adafruit](https://www.adafruit.com/) por las librerías SSD1306 y GFX.
- [Open-Meteo](https://open-meteo.com/) por la API de clima sin clave.
- [ipwho.is](https://ipwho.is/) e [ipapi.co](https://ipapi.co/) por la
  geolocalización aproximada.
- [pyttsx3](https://pypi.org/project/pyttsx3/) y
  [edge-tts](https://pypi.org/project/edge-tts/) por la síntesis de voz.
- [playerctl](https://github.com/altdesktop/playerctl) por el control MPRIS en
  Linux.

---

## Licencia

Este proyecto se distribuye bajo la licencia **MIT**. Consultá el archivo
[LICENSE](LICENSE) para más detalles.
