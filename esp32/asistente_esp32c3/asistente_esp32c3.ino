/*
 * ============================================================================
 *  Asistente de escritorio con 2 botones + pantalla OLED
 *  Placa: ESP32-C3 SuperMini (ESP32C3 Dev Module)
 * ============================================================================
 *
 *  CONEXIONES
 *
 *    Botón 1 (Música / Clima)
 *      GPIO4  ──────── terminal 1 del botón
 *      GND    ──────── terminal 2 del botón
 *
 *    Botón 2 (Fecha / Hora)
 *      GPIO5  ──────── terminal 1 del botón
 *      GND    ──────── terminal 2 del botón
 *
 *    Pantalla OLED SSD1306 128x64 (I2C)
 *      VCC    ──────── 3V3
 *      GND    ──────── GND
 *      SDA    ──────── GPIO6
 *      SCL    ──────── GPIO7
 *
 *  Los botones usan INPUT_PULLUP; no necesitan resistencias externas.
 *  El módulo OLED suele traer sus propias resistencias pull-up I2C. Si no
 *  las trae, agrega 4.7 kΩ entre SDA/SCL y 3.3 V.
 *
 *  PINES SEGUROS EN LA SUPERMINI:
 *    - Botones: GPIO4 y GPIO5.
 *    - OLED I2C: GPIO6 (SDA) y GPIO7 (SCL).
 *    - Evitar GPIO18/19 (USB), GPIO9 (BOOT), GPIO8 (LED), GPIO2/8/9
 *      (strapping) y GPIO20/21 (UART0).
 *
 *  LIBRERÍAS DE ARDUINO (Gestor de librerías):
 *    - "Adafruit SSD1306"
 *    - "Adafruit GFX Library"
 *    - "Adafruit BusIO" (se instala como dependencia)
 *
 *  CONFIGURACIÓN DE ARDUINO IDE:
 *    Placa:                "ESP32C3 Dev Module"
 *    USB CDC On Boot:      "Enabled"   <-- IMPRESCINDIBLE
 *    JTAG Adapter:         "Disabled"
 *    Flash Size:           "4MB (32Mb)"
 *    Partition Scheme:     "Default 4MB with spiffs"
 *    Upload Speed:         921600 (o 460800 si falla)
 *    Puerto:               /dev/ttyACM0 (Linux) o COMx (Windows)
 *
 *  Si la carga falla: mantener pulsado BOOT (GPIO9), pulsar RESET, soltar
 *  BOOT y volver a cargar.
 *
 *  PROTOCOLO
 *
 *    ESP32 -> PC (órdenes de los botones):
 *      CMD:MUSIC
 *      CMD:WEATHER
 *      CMD:DATETIME
 *
 *    PC -> ESP32 (datos para la OLED, una línea por mensaje):
 *      TIME:14:30|mie 2 dic
 *      WEATHER:18|Parcialmente nublado|Santiago
 *
 *    La PC envía la hora cada 30 s y el clima cada 10 minutos. También los
 *    actualiza al arrancar y cuando se pulsa el botón correspondiente.
 *    El ESP32 no tiene RTC: si la PC no está conectada, muestra "--:--".
 * ============================================================================
 */

#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

namespace {

// ------------------------------- PINES -------------------------------------
constexpr uint8_t PIN_BOTON_CICLO = 4;  // Botón 1: alterna Música / Clima
constexpr uint8_t PIN_BOTON_FECHA = 5;  // Botón 2: Hora y fecha

constexpr uint8_t PIN_I2C_SDA = 6;      // OLED SDA
constexpr uint8_t PIN_I2C_SCL = 7;      // OLED SCL

// ---------------------------- OLED SSD1306 ---------------------------------
constexpr uint8_t OLED_ANCHO = 128;
constexpr uint8_t OLED_ALTO  = 64;
constexpr int8_t  OLED_RESET = -1;      // El módulo no usa pin de reset
constexpr uint8_t OLED_DIRECCIONES[] = {0x3C, 0x3D};

Adafruit_SSD1306 oled(OLED_ANCHO, OLED_ALTO, &Wire, OLED_RESET);
bool oledOk = false;
uint8_t oledDireccion = 0;

// ---------------------------- PARÁMETROS -----------------------------------
constexpr uint32_t DEBOUNCE_MS    = 30;    // Antirrebote por software
constexpr uint32_t SERIAL_BAUDIOS = 115200;
constexpr uint32_t ESPERA_HOST_MS = 2000;  // Espera máxima al abrir el USB

// ------------------------- DATOS MOSTRADOS ---------------------------------
String hora       = "--:--";
String fecha      = "";
String climaTemp  = "--";
String climaCond  = "Sin datos";
String climaLugar = "";
String lineaSerie = "";

/**
 * Botón con antirrebote.
 *
 * La clase muestrea el pin y solo acepta un cambio de estado cuando este se
 * mantiene estable durante "debounceMs". Devuelve true una única vez, en el
 * flanco de bajada (pulsación), que con INPUT_PULLUP corresponde a LOW.
 */
class BotonDebounce {
 public:
  BotonDebounce(uint8_t pin, uint32_t debounceMs)
      : pin_(pin),
        debounceMs_(debounceMs),
        estadoEstable_(HIGH),
        ultimaLectura_(HIGH),
        ultimoCambio_(0) {}

  void begin() {
    pinMode(pin_, INPUT_PULLUP);
    estadoEstable_ = digitalRead(pin_);
    ultimaLectura_ = estadoEstable_;
    ultimoCambio_ = millis();
  }

  bool presionado() {
    const bool lectura = digitalRead(pin_);

    // Cada vez que la lectura cambia, reiniciamos el temporizador.
    if (lectura != ultimaLectura_) {
      ultimaLectura_ = lectura;
      ultimoCambio_ = millis();
    }

    // Solo aceptamos el nuevo estado si se mantuvo estable el tiempo mínimo.
    // La resta con millis() es segura aunque millis() desborde.
    if ((millis() - ultimoCambio_) >= debounceMs_ &&
        lectura != estadoEstable_) {
      estadoEstable_ = lectura;
      if (estadoEstable_ == LOW) {
        return true;  // Flanco de bajada = pulsación
      }
    }

    return false;
  }

 private:
  uint8_t  pin_;
  uint32_t debounceMs_;
  bool     estadoEstable_;
  bool     ultimaLectura_;
  uint32_t ultimoCambio_;
};

BotonDebounce botonCiclo(PIN_BOTON_CICLO, DEBOUNCE_MS);
BotonDebounce botonFecha(PIN_BOTON_FECHA, DEBOUNCE_MS);

// Estado del botón 1: false -> la próxima pulsación pide MÚSICA.
//                        true  -> la próxima pulsación pide CLIMA.
bool siguienteEsClima = false;

// ---------------------------------------------------------------------------
// Pantalla OLED
// ---------------------------------------------------------------------------

bool iniciarOLED() {
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  Wire.setClock(400000);

  // Algunos módulos usan 0x3C y otros 0x3D. Detectamos cuál responde.
  for (uint8_t i = 0; i < sizeof(OLED_DIRECCIONES); ++i) {
    Wire.beginTransmission(OLED_DIRECCIONES[i]);
    if (Wire.endTransmission() == 0) {
      oledDireccion = OLED_DIRECCIONES[i];
      break;
    }
  }

  if (oledDireccion == 0) {
    return false;
  }

  // El último parámetro (false) evita que la librería vuelva a llamar a
  // Wire.begin() y pise los pines 6/7 que acabamos de configurar.
  if (!oled.begin(SSD1306_SWITCHCAPVCC, oledDireccion, true, false)) {
    return false;
  }

  oled.setTextWrap(false);
  oled.setTextColor(SSD1306_WHITE);
  oled.dim(false);  // Asegura el brillo máximo del panel.
  oled.clearDisplay();
  oled.display();
  return true;
}

void mostrarSplash() {
  if (!oledOk) {
    return;
  }

  oled.clearDisplay();
  oled.setTextSize(1);
  oled.setCursor(0, 0);
  oled.println(F("Asistente ESP32-C3"));
  oled.print(F("OLED 0x"));
  oled.println(oledDireccion, HEX);
  oled.println(F("SDA=6  SCL=7"));
  oled.println();
  oled.println(F("Esperando a la PC..."));
  oled.display();
}

String recortar(const String &texto, size_t maximo) {
  if (texto.length() <= maximo) {
    return texto;
  }
  return texto.substring(0, maximo);
}

/**
 * Imprime un texto con ajuste de línea manual.
 * Devuelve la coordenada Y de la línea siguiente.
 */
int imprimirAjustado(const String &texto, int x, int y, int columnas,
                     int maxLineas, int altoLinea) {
  size_t inicio = 0;
  int linea = 0;

  while (inicio < texto.length() && linea < maxLineas) {
    size_t fin = inicio + columnas;

    if (fin >= texto.length()) {
      fin = texto.length();
    } else {
      int espacio = texto.lastIndexOf(' ', static_cast<int>(fin));
      if (espacio > static_cast<int>(inicio)) {
        fin = static_cast<size_t>(espacio);
      }
    }

    String trozo = texto.substring(inicio, fin);
    trozo.trim();
    if (trozo.length() > 0) {
      oled.setCursor(x, y + linea * altoLinea);
      oled.print(trozo);
      ++linea;
    }

    inicio = fin;
    while (inicio < texto.length() && texto.charAt(inicio) == ' ') {
      ++inicio;
    }
  }

  return y + linea * altoLinea;
}

void dibujarPantalla() {
  if (!oledOk) {
    return;
  }

  oled.clearDisplay();

  // Hora grande: "HH:MM" ocupa 90 px de ancho y 24 px de alto.
  oled.setTextSize(3);
  oled.setCursor(0, 0);
  oled.print(hora.length() > 0 ? hora : String("--:--"));

  // Fecha compacta en una sola línea: "mie 2 dic".
  oled.setTextSize(1);
  oled.setCursor(0, 24);
  oled.print(recortar(fecha, 21));

  // Temperatura grande: "18 C" o "-3 C".
  oled.setTextSize(2);
  oled.setCursor(0, 32);
  oled.print(recortar(climaTemp + " C", 5));

  // Condición del clima, a todo el ancho.
  oled.setTextSize(1);
  oled.setCursor(0, 48);
  oled.print(recortar(climaCond, 21));

  // Ciudad, en la última línea.
  oled.setCursor(0, 56);
  oled.print(recortar(climaLugar, 21));

  oled.display();
}

// ---------------------------------------------------------------------------
// Comunicación serie
// ---------------------------------------------------------------------------

void enviarComando(const __FlashStringHelper *comando) {
  Serial.println(comando);
}

void procesarLinea(const String &linea) {
  // Hora y fecha: "TIME:14:30|mie 2 dic"
  if (linea.startsWith("TIME:")) {
    String datos = linea.substring(5);
    int separador = datos.indexOf('|');

    if (separador >= 0) {
      hora = datos.substring(0, separador);
      fecha = datos.substring(separador + 1);
    } else {
      hora = datos;
      fecha = "";
    }

    hora.trim();
    fecha.trim();
    dibujarPantalla();
    return;
  }

  // Clima: "WEATHER:18|Parcialmente nublado|Santiago"
  if (linea.startsWith("WEATHER:")) {
    String datos = linea.substring(8);
    int sep1 = datos.indexOf('|');

    if (sep1 < 0) {
      climaTemp = datos;
      climaCond = "";
      climaLugar = "";
    } else {
      climaTemp = datos.substring(0, sep1);
      String resto = datos.substring(sep1 + 1);
      int sep2 = resto.indexOf('|');

      if (sep2 < 0) {
        climaCond = resto;
        climaLugar = "";
      } else {
        climaCond = resto.substring(0, sep2);
        climaLugar = resto.substring(sep2 + 1);
      }
    }

    climaTemp.trim();
    climaCond.trim();
    climaLugar.trim();
    dibujarPantalla();
  }
}

void leerSerial() {
  while (Serial.available() > 0) {
    const char c = static_cast<char>(Serial.read());

    if (c == '\r') {
      continue;
    }

    if (c == '\n') {
      if (lineaSerie.length() > 0) {
        procesarLinea(lineaSerie);
        lineaSerie = "";
      }
    } else if (lineaSerie.length() < 200) {
      lineaSerie += c;
    }
  }
}

}  // namespace

void setup() {
  // Con "USB CDC On Boot: Enabled", Serial es el puerto USB-C nativo.
  Serial.begin(SERIAL_BAUDIOS);

  // Esperamos un breve instante a que el host abra el puerto. Si no está
  // conectado, no bloqueamos el arranque: los botones deben funcionar igual.
  const uint32_t inicio = millis();
  while (!Serial && (millis() - inicio) < ESPERA_HOST_MS) {
    delay(10);
  }

  oledOk = iniciarOLED();
  if (oledOk) {
    mostrarSplash();
  }

  botonCiclo.begin();
  botonFecha.begin();

  delay(50);  // Deja estabilizar los pull-ups internos.

  Serial.println();
  Serial.println(F("READY:ESP32-C3-ASISTENTE"));
  if (oledOk) {
    Serial.print(F("OLED:OK 0x"));
    Serial.println(oledDireccion, HEX);
  } else {
    Serial.println(F("OLED:NO_DETECTADA SDA=6 SCL=7"));
  }
}

void loop() {
  // Datos que envía la PC para la OLED.
  leerSerial();

  // Botón 1: alterna Música -> Clima -> Música -> Clima...
  if (botonCiclo.presionado()) {
    if (siguienteEsClima) {
      enviarComando(F("CMD:WEATHER"));
    } else {
      enviarComando(F("CMD:MUSIC"));
    }
    siguienteEsClima = !siguienteEsClima;
  }

  // Botón 2: siempre pide la hora y la fecha.
  if (botonFecha.presionado()) {
    enviarComando(F("CMD:DATETIME"));
  }

  delay(2);  // Pequeña pausa para no saturar el loop.
}
