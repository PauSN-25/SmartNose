
#include <SPI.h>
#include <WiFi.h>
#include <bme68xLibrary.h>
#include <esp_task_wdt.h>
#include <esp_idf_version.h>
#include <esp_err.h>
#include <esp_system.h>

// =========================================================
// CONFIGURACION WIFI
// =========================================================

const char* WIFI_SSID = "Arduino_NANOESP32_SN0";
const char* WIFI_PASSWORD = "Arduino_NANOESP32_SN0";

const uint16_t TCP_PORT = 5000;

IPAddress localIP(192, 168, 4, 1);
IPAddress gateway(192, 168, 4, 1);
IPAddress subnet(255, 255, 255, 0);

WiFiServer servidor(TCP_PORT);
WiFiClient cliente;

// Buffer de recepcion TCP
char rxBuffer[128];
uint8_t rxIndex = 0;

// =========================================================
// CONFIGURACION DE SENSORES Y PINES
// =========================================================

Bme68x sensores[3];

const uint8_t pinesCS[] = { D5, D6, D7 };
bool detectado[3] = { false, false, false };

#define FAN_PIN D2
#define FAN_CHANNEL 0

const uint16_t temperaturas[] = {
  200, 250, 300, 350, 300, 250, 200
};

const uint8_t numeroPasos =
  sizeof(temperaturas) / sizeof(temperaturas[0]);

const uint16_t calentamientoMs = 150;

// =========================================================
// VARIABLES DE CONTROL DEL ENSAYO
// =========================================================

String ensayoNombre = "";
String tipoMuestra = "";
String camaraEstado = "";

bool corriendo = false;
bool solicitudStop = false;

unsigned int ensayoDuracion = 0;
unsigned long ensayoDuracionUnidades = 0;

int fanPorcentaje = 0;

unsigned long lastReadyMillis = 0;
unsigned long startMillis = 0;

int pasoGlobalEsperado = 0;

char txBuffer[256];

int pasoConfig = 0;

// =========================================================
// WATCHDOG
// =========================================================

void iniciarWatchdog() {

#if ESP_IDF_VERSION_MAJOR >= 5

  esp_task_wdt_config_t config = {};

  config.timeout_ms = 15000;
  config.idle_core_mask = 0;
  config.trigger_panic = true;

  esp_err_t resultado = esp_task_wdt_init(&config);

  if (resultado == ESP_ERR_INVALID_STATE) {
    resultado = esp_task_wdt_reconfigure(&config);
  }

  ESP_ERROR_CHECK(resultado);

#else

  ESP_ERROR_CHECK(esp_task_wdt_init(15, true));

#endif

  if (esp_task_wdt_status(NULL) != ESP_OK) {
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
  }
}

// =========================================================
// COMPROBACION DE ERRORES DE SENSORES
// =========================================================

bool comprobarError(uint8_t i) {

  if (sensores[i].checkStatus() == BME68X_ERROR) {
    return true;
  }

  return false;
}

// =========================================================
// ENVIO DE MENSAJES TCP
// =========================================================

void enviarMensaje(const char* mensaje) {

  if (cliente && cliente.connected()) {
    cliente.println(mensaje);
  }
}

// =========================================================
// RECEPCION DE LINEAS TCP
// =========================================================

void procesarLinea(String input) {

  input.trim();

  if (input.length() == 0) {
    return;
  }

  // STOP durante un ensayo
  if (input.equalsIgnoreCase("STOP")) {

    if (corriendo) {
      solicitudStop = true;
    } else {
      pasoConfig = 0;
    }

    return;
  }

  if (corriendo) {
    return;
  }

  switch (pasoConfig) {

    case 0:

      ensayoNombre = input;

      enviarMensaje("CONF");

      pasoConfig++;

      break;

    case 1:

      tipoMuestra = input;

      pasoConfig++;

      break;

    case 2:

      camaraEstado = input;

      pasoConfig++;

      break;

    case 3:

      ensayoDuracion = input.toInt();

      ensayoDuracionUnidades =
        (unsigned long)ensayoDuracion * 10UL;

      pasoConfig++;

      break;

    case 4:

      fanPorcentaje =
        constrain(input.toInt(), 0, 100);

      pasoConfig++;

      break;

    case 5:

      if (input.equalsIgnoreCase("ENTER")) {

        corriendo = true;

        solicitudStop = false;

        startMillis = millis();

        ledcWrite(
          FAN_CHANNEL,
          map(fanPorcentaje, 0, 100, 0, 255)
        );

        pasoGlobalEsperado = 0;

        enviarMensaje("INICIO");
      }

      break;
  }
}

// Lee los datos recibidos sin bloquear esperando una linea completa.
void recibirDatosTCP() {

  if (!cliente || !cliente.connected()) {
    return;
  }

  while (cliente.available()) {

    char c = cliente.read();

    if (c == '\n') {

      rxBuffer[rxIndex] = '\0';

      procesarLinea(String(rxBuffer));

      rxIndex = 0;
    }

    else if (c != '\r') {

      if (rxIndex < sizeof(rxBuffer) - 1) {
        rxBuffer[rxIndex++] = c;
      }

      else {
        // Evitar desbordamiento del buffer.
        rxIndex = 0;
      }
    }
  }
}

// =========================================================
// CONEXION WIFI
// =========================================================

void iniciarWiFi() {

  WiFi.mode(WIFI_AP);

  WiFi.softAPConfig(localIP, gateway, subnet);

  bool resultado = WiFi.softAP(
    WIFI_SSID,
    WIFI_PASSWORD
  );

  if (!resultado) {
    while (true) {
      delay(1000);
    }
  }

  servidor.begin();

  Serial.println("Red WiFi iniciada");
  Serial.print("SSID: ");
  Serial.println(WIFI_SSID);

  Serial.print("IP: ");
  Serial.println(WiFi.softAPIP());

  Serial.print("Puerto TCP: ");
  Serial.println(TCP_PORT);
}

// Aceptar una nueva conexion del PC.
void gestionarConexion() {

  if (cliente && !cliente.connected()) {

    cliente.stop();

    // Si se pierde la conexion durante un ensayo,
    // detener el ventilador y cancelar el ensayo.
    if (corriendo) {
      corriendo = false;
      solicitudStop = false;
      ledcWrite(FAN_CHANNEL, 0);
    }

    pasoConfig = 0;
    rxIndex = 0;
  }

  if (!cliente || !cliente.connected()) {

    WiFiClient nuevoCliente = servidor.accept();

    if (nuevoCliente) {

      cliente = nuevoCliente;

      cliente.setNoDelay(true);

      pasoConfig = 0;
      rxIndex = 0;

      lastReadyMillis = 0;
    }
  }
}

// =========================================================
// SETUP
// =========================================================

void setup() {

  Serial.begin(115200);

  // Ventilador
  ledcSetup(FAN_CHANNEL, 25000, 8);

  ledcAttachPin(FAN_PIN, FAN_CHANNEL);

  ledcWrite(FAN_CHANNEL, 0);

  // Deseleccionar sensores
  for (uint8_t i = 0; i < 3; i++) {

    pinMode(pinesCS[i], OUTPUT);

    digitalWrite(pinesCS[i], HIGH);
  }

  // SPI
  SPI.begin(D13, D12, D11);

  // Inicializacion BME688
  for (uint8_t i = 0; i < 3; i++) {

    sensores[i].begin(pinesCS[i], SPI);

    if (comprobarError(i)) continue;

    sensores[i].setTPH(
      BME68X_OS_8X,
      BME68X_OS_4X,
      BME68X_OS_2X
    );

    if (comprobarError(i)) continue;

    sensores[i].setFilter(BME68X_FILTER_SIZE_3);

    if (comprobarError(i)) continue;

    detectado[i] = true;
  }

  iniciarWatchdog();

  // Crear red WiFi
  iniciarWiFi();
}

// =========================================================
// LOOP
// =========================================================

void loop() {

  esp_task_wdt_reset();

  // Gestionar conexion con el PC
  gestionarConexion();

  // Si no hay cliente, esperar sin realizar ensayos.
  if (!cliente || !cliente.connected()) {
    delay(10);
    return;
  }

  // Recibir comandos TCP
  recibirDatosTCP();

  // =======================================================
  // ESPERA DE CONFIGURACION
  // =======================================================

  if (!corriendo) {

    unsigned long m = millis();

    if (pasoConfig == 0 &&
        m - lastReadyMillis >= 1000) {

      lastReadyMillis = m;

      enviarMensaje("READY");
    }

    return;
  }

  // =======================================================
  // COMPROBAR STOP
  // =======================================================

  if (solicitudStop) {

    enviarMensaje("FIN");

    corriendo = false;
    solicitudStop = false;

    pasoConfig = 0;

    ledcWrite(FAN_CHANNEL, 0);

    return;
  }

  // =======================================================
  // CONTROL DE DURACION
  // =======================================================

  unsigned long currentMillis = millis();

  int tTotal = (currentMillis - startMillis) / 100;

  if (tTotal >= ensayoDuracionUnidades) {

    enviarMensaje("FIN");

    corriendo = false;

    pasoConfig = 0;

    ledcWrite(FAN_CHANNEL, 0);

    return;
  }

  // =======================================================
  // LECTURA DE LOS TRES SENSORES
  // =======================================================

  float t[3] = { NAN, NAN, NAN };
  float h[3] = { NAN, NAN, NAN };
  float p[3] = { NAN, NAN, NAN };
  float g[3] = { NAN, NAN, NAN };

  for (uint8_t i = 0; i < 3; i++) {

    if (!detectado[i]) continue;

    sensores[i].setHeaterProf(
      temperaturas[pasoGlobalEsperado],
      calentamientoMs
    );

    if (comprobarError(i)) continue;

    sensores[i].setOpMode(BME68X_FORCED_MODE);

    if (comprobarError(i)) continue;

    uint32_t esperaMs =
      (sensores[i].getMeasDur(BME68X_FORCED_MODE) + 999UL)
      / 1000UL
      + calentamientoMs
      + 10UL;

    delay(esperaMs);

    uint8_t disponibles = sensores[i].fetchData();

    if (comprobarError(i)) continue;

    if (disponibles > 0) {

      bme68xData datos = {};

      sensores[i].getData(datos);

      bool nuevos =
        (datos.status & BME68X_NEW_DATA_MSK) != 0;

      if (nuevos) {

        bool heat_stab =
          (datos.status & BME68X_HEAT_STAB_MSK) != 0;

        bool gas_valid =
          (datos.status & BME68X_GASM_VALID_MSK) != 0;

        bool gasAceptado = heat_stab && gas_valid;

        t[i] = datos.temperature;

        h[i] = datos.humidity;

        p[i] = datos.pressure / 100.0;

        if (gasAceptado) {
          g[i] = datos.gas_resistance / 1000.0;
        }
      }
    }
  }

  // =======================================================
  // COMPROBAR SI SE HA PERDIDO LA CONEXION
  // =======================================================

  if (!cliente || !cliente.connected()) {

    corriendo = false;

    pasoConfig = 0;

    ledcWrite(FAN_CHANNEL, 0);

    return;
  }

  // =======================================================
  // ENVIO DE DATOS POR TCP
  // =======================================================

// =======================================================
  // ENVIO DE DATOS POR TCP
  // =======================================================

  float tiempo_s = (millis() - startMillis) / 1000.0;

  snprintf(
    txBuffer,
    sizeof(txBuffer),

    // Se añade un %d extra después del paso para la temperatura objetivo
    "DATA|%.3f|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%d|%d|%.2f|%.2f|%.2f|%d",

    tiempo_s,

    t[0], t[1], t[2],

    h[0], h[1], h[2],

    p[0], p[1], p[2],

    pasoGlobalEsperado,
    
    temperaturas[pasoGlobalEsperado], // <-- NUEVO DATO AÑADIDO

    g[0], g[1], g[2],

    fanPorcentaje
  );


  enviarMensaje(txBuffer);

  // =======================================================
  // AVANZAR PERFIL TERMICO
  // =======================================================

  pasoGlobalEsperado++;

  if (pasoGlobalEsperado >= numeroPasos) {

    pasoGlobalEsperado = 0;

    delay(2000);
  }

  // Comprobar comandos recibidos durante el ciclo
  recibirDatosTCP();

  if (solicitudStop) {

    enviarMensaje("FIN");

    corriendo = false;

    solicitudStop = false;

    pasoConfig = 0;

    ledcWrite(FAN_CHANNEL, 0);
  }
}
