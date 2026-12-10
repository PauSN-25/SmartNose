import socket
import matplotlib
import multiprocessing
import queue
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
import csv
from datetime import datetime
import time
import platform
import os
import re
import math

# ================================================================
# ---------------- CONFIGURACIÓN DEL DISPOSITIVO ----------------
# ================================================================
IP_ESP32 = "192.168.4.2"
PUERTO_TCP = 5000
TIMEOUT = 0.5
TIEMPO_RECONEXION = 5

NOMBRE_DISPOSITIVO = "SN-0"
FREQ_BEEP = 2000
POS_X = 1000
POS_Y = 20

ID_SENSOR_1 = "A"
ID_SENSOR_2 = "B"
ID_SENSOR_3 = "C"

FREQ_BEEP_ERROR = 500
LIMITE_SATURACION = 10200
TIMEOUT_DATOS_SEC = 10.0

# --- CONFIGURACIÓN DE ESTABILIZACIÓN ---
VENTANA_DERIVA_SEC = 120.0  # Ventana de tiempo de 2 minutos
LIMITE_DERIVA_PCT = 2.0     # Límite estricto de deriva absoluta en %/min
TIEMPO_ESTABLE_SEC = 30.0  # Persistencia antes de ordenar STOP

# ================================================================
RUTA_BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(RUTA_BASE)


def beep(n=1, freq=FREQ_BEEP, dur=500):
    try:
        if platform.system() == "Windows":
            import winsound
            for _ in range(n):
                winsound.Beep(freq, dur)
                time.sleep(0.1)
        else:
            for _ in range(n):
                print("\a")
                time.sleep(0.1)
    except Exception:
        pass


def beep_error(n=3):
    beep(n, freq=FREQ_BEEP_ERROR, dur=200)


def calcular_deriva(t_list, y_list):
    """Devuelve 100 * pendiente/media en %/min; tiempos de entrada en segundos."""
    if len(t_list) < 2 or len(t_list) != len(y_list):
        return float('inf')
    try:
        t_list = [float(t) for t in t_list]
        y_list = [float(y) for y in y_list]
    except (TypeError, ValueError):
        return float('inf')
    if not all(math.isfinite(x) for x in t_list + y_list):
        return float('inf')
    if any(b <= a for a, b in zip(t_list, t_list[1:])):
        return float('inf')
        
    n = len(t_list)
    sum_t = sum(t_list)
    sum_y = sum(y_list)
    
    # Calcular sumatorios para mínimos cuadrados
    sum_t2 = sum(t * t for t in t_list)
    sum_ty = sum(t * y for t, y in zip(t_list, y_list))
    
    denominador = (n * sum_t2 - sum_t**2)
    if denominador == 0:
        return float('inf')
        
    pendiente = (n * sum_ty - sum_t * sum_y) / denominador
    media = sum_y / n
    
    if media <= 0:
        return float('inf')
    
    print((pendiente / media) * 100.0 * 60.0)
        
    return (pendiente / media) * 100.0 * 60.0


def actualizar_estabilidad(t_actual, derivas, estable_desde, ultima_evaluacion):
    """Exige 120 s de evaluaciones válidas consecutivas para A/B/C.

    Un incumplimiento o hueco mayor de TIMEOUT_DATOS_SEC reinicia la cuenta
    La continuidad se comprueba en cada lectura del paso 0, no entre lecturas.
    """
    if ultima_evaluacion is not None and (
            t_actual <= ultima_evaluacion or
            t_actual - ultima_evaluacion > TIMEOUT_DATOS_SEC):
        estable_desde = None
    if len(derivas) != 3 or not all(
            math.isfinite(x) and abs(x) < LIMITE_DERIVA_PCT for x in derivas):
        return None, False
    if estable_desde is None:
        estable_desde = t_actual
    return estable_desde, t_actual - estable_desde >= TIEMPO_ESTABLE_SEC


class ConexionTCP:
    def __init__(self, sock):
        self.sock = sock
        self.sock.settimeout(TIMEOUT)
        self.buffer = bytearray()

    def enviar_linea(self, texto):
        datos = (str(texto) + "\n").encode("utf-8")
        self.sock.sendall(datos)

    def readline(self):
        while True:
            posicion = self.buffer.find(b"\n")
            if posicion >= 0:
                linea = bytes(self.buffer[:posicion])
                del self.buffer[:posicion + 1]
                return linea.decode("utf-8", errors="ignore").strip()

            try:
                bloque = self.sock.recv(4096)
            except socket.timeout:
                return None

            if not bloque:
                raise ConnectionError("El ESP32 ha cerrado la conexion TCP.")

            self.buffer.extend(bloque)
            if len(self.buffer) > 8192:
                self.buffer.clear()
                raise ConnectionError("Buffer TCP desbordado.")

    def cerrar(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def teclado_stop(conexion):
    try:
        import msvcrt
        if msvcrt.kbhit():
            key = msvcrt.getch().decode(errors="ignore").lower()
            if key == 's':
                conexion.enviar_linea("STOP")
                print("⛔ STOP DE EMERGENCIA ENVIADO AL ESP32")
                return True
    except ImportError:
        pass
    return False


def esperar_ready(conexion):
    print("🔄 Esperando conexion Wi-Fi con el ESP32 ...")
    while True:
        linea = conexion.readline()
        if linea == "READY":
            print("✅ ESP32 listo.")
            break


def esperar_conf(conexion):
    while True:
        linea = conexion.readline()
        if linea == "CONF":
            print("✅ El ESP32 ha recibido la configuracion inicial.")
            break

def limpiar_nombre(texto):
    return re.sub(r'[\\/*?:"<>|]', "", str(texto)).strip().replace(" ", "_")


def preparar_archivo_csv(nombre_carpeta, nombre_ensayo, nombre_muestra):
    carpeta_destino = os.path.join(RUTA_BASE, nombre_carpeta)
    os.makedirs(carpeta_destino, exist_ok=True)
    fecha_obj = datetime.now()
    timestamp = fecha_obj.strftime("%Y.%m.%d_%H.%M.%S")
    nombre_archivo = f"{timestamp}_{nombre_ensayo}_{nombre_muestra}.csv"
    return os.path.join(carpeta_destino, nombre_archivo), timestamp


def parse_float_nan(val_str):
    val_str = val_str.strip()
    if val_str.upper() == "NAN" or not val_str:
        return ""
    try:
        return float(val_str)
    except ValueError:
        return ""


# ================================================================
# GRÁFICA EN PROCESO INDEPENDIENTE
# ================================================================

COLA_GRAFICO = None
PROCESO_GRAFICO = None


def proceso_grafico_progreso(cola):
    import matplotlib.pyplot as plt
    plt.ion()
    fig, ax = plt.subplots(figsize=(7, 6))
    fig.canvas.manager.set_window_title("Progreso del ensayo")

    try:
        fig.canvas.manager.window.wm_geometry(f"+{POS_X}+{POS_Y}")
    except Exception:
        pass

    plt.show(block=False)
    ultimo_dato = None

    while plt.fignum_exists(fig.number):
        try:
            dato = cola.get(timeout=0.2)
            if dato == "CERRAR":
                break
            ultimo_dato = dato
            while True:
                try:
                    nuevo_dato = cola.get_nowait()
                    if nuevo_dato == "CERRAR":
                        ultimo_dato = "CERRAR"
                        break
                    ultimo_dato = nuevo_dato
                except queue.Empty:
                    break
            if ultimo_dato == "CERRAR":
                break
        except queue.Empty:
            pass

        if ultimo_dato is not None:
            tiempo_transcurrido, tiempo_total, fase_nombre = ultimo_dato

            if tiempo_total > 0:
                porcentaje = min(max(tiempo_transcurrido / tiempo_total * 100, 0), 100)
                restante = max(100 - porcentaje, 0)

                if fase_nombre.upper() == "VENTILACION":
                    color_activo = "#70CBCB"
                elif fase_nombre.upper() == "MEDICION":
                    color_activo = "#8ECB70"
                else:
                    color_activo = "#C94D42"

                ax.clear()
                ax.pie(
                    [porcentaje, restante],
                    labels=[
                        f"Transcurrido:\n{tiempo_transcurrido:.1f}s",
                        f"Restante:\n{max(tiempo_total - tiempo_transcurrido, 0):.1f}s"
                    ],
                    colors=[color_activo, "#E0E0E0"],
                    autopct="%1.1f%%",
                    startangle=90,
                    counterclock=False,
                    wedgeprops={"edgecolor": "white", "linewidth": 1}
                )

                ax.set_title(
                    f"Fase: {fase_nombre.upper()}\n{NOMBRE_DISPOSITIVO}\nDuración Total: {tiempo_total:.0f}s",
                    fontsize=12
                )
                ax.axis("equal")
                fig.canvas.draw_idle()

        plt.pause(0.01)
    plt.close(fig)


def iniciar_grafico_progreso():
    global COLA_GRAFICO, PROCESO_GRAFICO
    cerrar_grafico_progreso()
    contexto = multiprocessing.get_context("spawn")
    COLA_GRAFICO = contexto.Queue(maxsize=1)
    PROCESO_GRAFICO = contexto.Process(
        target=proceso_grafico_progreso,
        args=(COLA_GRAFICO,),
        daemon=True
    )
    PROCESO_GRAFICO.start()


def actualizar_grafico_progreso(tiempo_transcurrido, tiempo_total, fase_nombre):
    global COLA_GRAFICO
    if COLA_GRAFICO is None:
        return
    dato = (tiempo_transcurrido, tiempo_total, fase_nombre)
    try:
        COLA_GRAFICO.put_nowait(dato)
    except queue.Full:
        try:
            COLA_GRAFICO.get_nowait()
        except queue.Empty:
            pass
        try:
            COLA_GRAFICO.put_nowait(dato)
        except queue.Full:
            pass
    except (OSError, ValueError):
        pass


def cerrar_grafico_progreso():
    global COLA_GRAFICO, PROCESO_GRAFICO
    if COLA_GRAFICO is not None:
        try:
            COLA_GRAFICO.put_nowait("CERRAR")
        except Exception:
            pass
    if PROCESO_GRAFICO is not None:
        PROCESO_GRAFICO.join(timeout=2)
        if PROCESO_GRAFICO.is_alive():
            PROCESO_GRAFICO.terminate()
            PROCESO_GRAFICO.join(timeout=1)
    if COLA_GRAFICO is not None:
        try:
            COLA_GRAFICO.close()
        except Exception:
            pass
    COLA_GRAFICO = None
    PROCESO_GRAFICO = None


# ================================================================
# PROCESAMIENTO DE TRAMAS DATA
# ================================================================

def procesar_trama_data(linea, fase, tiempo_acumulado_base, tiempo_total_fase_segundos, writer, f_append):
    campos = linea.split("|")
    if len(campos) != 17:
        print(f"⚠️ Trama DATA incorrecta: {linea}")
        return None

    try:
        t_raw = float(campos[1])
        t_local = t_raw
        t_global = t_local + tiempo_acumulado_base

        valores_str = campos[2:11]
        paso_val = int(campos[11])
        temp_obj_val = int(campos[12])
        valores_str += campos[13:16]

        valores_float = list(map(parse_float_nan, valores_str))
        pwm_val = int(campos[16])

        if len(valores_float) != 12:
            return None

        fila_csv = [
            fase['nombre'], round(t_global, 3), pwm_val, paso_val, temp_obj_val
        ] + valores_float

        writer.writerow(fila_csv)
        f_append.flush()

        # Retornamos los datos clave de esta trama
        return {
            't_local': t_local,
            'paso': paso_val,
            'gas_a': valores_float[9],
            'gas_b': valores_float[10],
            'gas_c': valores_float[11]
        }

    except (ValueError, IndexError) as e:
        print(f"⚠️ Error procesando trama: {e} | Línea: {linea}")
        beep_error(2)
        return None

# ================================================================
# EJECUCIÓN DEL ENSAYO
# ================================================================

def ejecutar_ensayo(conexion):
    print("\n" + "=" * 40)
    print("   NUEVO ENSAYO SmartNose - 0")
    print("=" * 40)

    nombre_carpeta = input("1. Nombre de la Carpeta: ").strip() or "Datos_Generales"
    nombre_carpeta = limpiar_nombre(nombre_carpeta).upper()
    nombre_ensayo = input("2. Nombre del Ensayo: ").strip() or "Ensayo_General"
    nombre_ensayo = limpiar_nombre(nombre_ensayo).upper()
    usuario = input("3. Usuario / Investigador: ").strip() or "Anonimo"
    usuario = limpiar_nombre(usuario).upper()

    print("\n--- Configuración FASE 0: VENTILACIÓN ---")
    try:
        dur_vent = float(input("   Duración Ventilación (minutos): "))
    except ValueError:
        dur_vent = 1.0

    print("\n--- Configuración FASE 1: MEDICIÓN ---")
    nombre_muestra = input("   Nombre de la Muestra: ").strip() or "Muestra_X"
    nombre_muestra = limpiar_nombre(nombre_muestra).upper()
    try:
        dur_med = float(input("   Duración Medición (minutos): "))
    except ValueError:
        dur_med = 10.0

    lista_fases = [
        {
            "nombre": "VENTILACION",
            "tipo_muestra": "AIRE_LIMPIO",
            "camara_estado": "ABIERTA",
            "duracion": dur_vent,
            "ventilador": 100,
            "vent_str": "ON"
        },
        {
            "nombre": "MEDICION",
            "tipo_muestra": nombre_muestra,
            "camara_estado": "CERRADA",
            "duracion": dur_med,
            "ventilador": 0,
            "vent_str": "OFF"
        }
    ]

    ruta_csv, timestamp_str = preparar_archivo_csv(nombre_carpeta, nombre_ensayo, nombre_muestra)
    ahora = datetime.now()

    columnas = [
        "Fase", "Tiempo_Global_s", "PWM", "Paso", "Temp_Objetivo",
        f"Temp_{ID_SENSOR_1}", f"Temp_{ID_SENSOR_2}", f"Temp_{ID_SENSOR_3}",
        f"Hum_{ID_SENSOR_1}", f"Hum_{ID_SENSOR_2}", f"Hum_{ID_SENSOR_3}",
        f"Pres_{ID_SENSOR_1}", f"Pres_{ID_SENSOR_2}", f"Pres_{ID_SENSOR_3}",
        f"Gas_{ID_SENSOR_1}", f"Gas_{ID_SENSOR_2}", f"Gas_{ID_SENSOR_3}"
    ]
    
    header_metadata = [
        "# --- METADATA ENSAYO SN-0---",
        f"# Carpeta: {nombre_carpeta}",
        f"# Nombre Ensayo: {nombre_ensayo}",
        f"# Fecha y Hora de creacion archivo: {ahora.strftime('%Y-%m-%d %H:%M:%S')}",
        f"# Usuario: {usuario}",
        "# --- CONFIGURACION FASE 0 (VENTILACION) ---",
        f"# Duracion (min): {dur_vent}",
        f"# Ventilador: {lista_fases[0]['vent_str']} | Camara: {lista_fases[0]['camara_estado']}",
        "# --- CONFIGURACION FASE 1 (MEDICION) ---",
        f"# Muestra: {nombre_muestra}",
        f"# Duracion (min): {dur_med}",
        f"# Ventilador: {lista_fases[1]['vent_str']} | Camara: {lista_fases[1]['camara_estado']}",
        "# -----------------------"
    ]

    with open(ruta_csv, mode='w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        for linea_meta in header_metadata:
            f.write(linea_meta + "\n")
        writer.writerow(columnas)

    iniciar_grafico_progreso()
    tiempo_acumulado_base = 0

    for idx, fase in enumerate(lista_fases):
        print(f"\n🚀 INICIANDO FASE: {fase['nombre'].upper()}")
        conexion.enviar_linea(nombre_ensayo)
        esperar_conf(conexion)
        conexion.enviar_linea(fase['tipo_muestra'])
        time.sleep(0.05)
        conexion.enviar_linea(fase['camara_estado'])
        time.sleep(0.05)
        conexion.enviar_linea(int(fase['duracion'] * 60))
        time.sleep(0.05)
        conexion.enviar_linea(fase['ventilador'])
        time.sleep(0.05)

        if idx == 0:
            print("🔴 FASE VENTILACIÓN: Asegúrate de que la CÁMARA y el OBTURADOR ESTÉN ABIERTOS.")
        else:
            print("\n" + "!" * 50)
            print(f"🛑 ¡ATENCIÓN! CIERRE EL OBTURADOR, INTRODUZCA MUESTRA '{nombre_muestra}' Y CIERRE LA CÁMARA.")
            print("!" * 50)
            beep(1)

        input(f"👉 Presiona ENTER para arrancar fase {fase['nombre']}... ")
        hora_arranque = datetime.now().strftime('%H:%M:%S')
        conexion.enviar_linea("ENTER")

        print(f"⏳ Midiendo en tiempo real... (Iniciado a las {hora_arranque})")

        fase_activa = True
        tiempo_total_fase_segundos = fase['duracion'] * 60
        actualizar_grafico_progreso(0, tiempo_total_fase_segundos, fase['nombre'])

        ultimo_tiempo_datos = time.time()
        ultimo_tiempo_grafico = time.time()
        ultimo_aviso_timeout = 0
        ultimo_print_deriva = time.time()  # NUEVO: Temporizador para los logs de deriva

        # --- Variables de control para la Deriva del Paso 0 ---
        historial_paso0_t = []
        historial_paso0_gA = []
        historial_paso0_gB = []
        historial_paso0_gC = []
        estable_desde = None
        ultima_evaluacion_deriva = None
        parada_estabilidad_enviada = False

        with open(ruta_csv, mode='a', newline='', encoding='utf-8') as f_append:
            f_append.write(f"# --- INICIO REAL FASE {fase['nombre']}: {hora_arranque} ---\n")
            writer = csv.writer(f_append)

            while fase_activa:
                if teclado_stop(conexion):
                    fase_activa = False
                    break

                tiempo_sin_datos = time.time() - ultimo_tiempo_datos
                if tiempo_sin_datos > TIMEOUT_DATOS_SEC:
                    if time.time() - ultimo_aviso_timeout > TIMEOUT_DATOS_SEC:
                        print(f"\n🚨 ERROR CRÍTICO: No se reciben datos del Arduino desde hace {TIMEOUT_DATOS_SEC}s.")
                        beep_error(4)
                        ultimo_aviso_timeout = time.time()

                try:
                    linea = conexion.readline()
                except (OSError, ConnectionError) as e:
                    print(f"\n🚨 ERROR DE COMUNICACION Wi-Fi/TCP: {e}")
                    raise

                if linea is None or not linea:
                    continue

                if linea.startswith("DATA|"):
                    ultimo_tiempo_datos = time.time()
                    resultado = procesar_trama_data(linea, fase, tiempo_acumulado_base, tiempo_total_fase_segundos, writer, f_append)

                    if resultado is not None:
                        t_local = resultado['t_local']
                        
                        # LOGICA DE ESTABILIZACION PASO 0
                        if resultado['paso'] == 0 and not parada_estabilidad_enviada:
                            # No conservar una ventana que atraviese un hueco de datos.
                            if historial_paso0_t and (
                                    t_local <= historial_paso0_t[-1] or
                                    t_local - historial_paso0_t[-1] > TIMEOUT_DATOS_SEC):
                                historial_paso0_t.clear()
                                historial_paso0_gA.clear()
                                historial_paso0_gB.clear()
                                historial_paso0_gC.clear()
                                estable_desde = None
                                ultima_evaluacion_deriva = None
                            historial_paso0_t.append(t_local)
                            historial_paso0_gA.append(resultado['gas_a'])
                            historial_paso0_gB.append(resultado['gas_b'])
                            historial_paso0_gC.append(resultado['gas_c'])
                            
                            # Limpiar datos más antiguos de la ventana (120 seg)
                            tiempo_corte = t_local - VENTANA_DERIVA_SEC
                            while len(historial_paso0_t) > 0 and historial_paso0_t[0] < tiempo_corte:
                                historial_paso0_t.pop(0)
                                historial_paso0_gA.pop(0)
                                historial_paso0_gB.pop(0)
                                historial_paso0_gC.pop(0)
                            
                            # Evaluar corte automático solo si estamos en VENTILACION
                            if fase['nombre'] == "VENTILACION":
                                # Solo calcular si ya hay una ventana llena (al menos 115 segundos para dar margen)
                                if ((t_local >= VENTANA_DERIVA_SEC) and
                                        len(historial_paso0_t) > 5 and
                                        historial_paso0_t[-1] - historial_paso0_t[0] >= 115.0):
                                    deriva_a = calcular_deriva(historial_paso0_t, historial_paso0_gA)
                                    deriva_b = calcular_deriva(historial_paso0_t, historial_paso0_gB)
                                    deriva_c = calcular_deriva(historial_paso0_t, historial_paso0_gC)
                                    
                                    estable_desde, cortar = actualizar_estabilidad(
                                        t_local, [deriva_a, deriva_b, deriva_c],
                                        estable_desde, ultima_evaluacion_deriva
                                    )
                                    ultima_evaluacion_deriva = t_local
                                    
                                    # --- MODIFICACIÓN: Mostrar derivas 1 vez por segundo ---
                                    if time.time() - ultimo_print_deriva >= 1.0:
                                        tiempo_estable = (t_local - estable_desde) if estable_desde else 0.0
                                        print(f"📊 Derivas (%/min) -> A: {deriva_a:>6.2f} | B: {deriva_b:>6.2f} | C: {deriva_c:>6.2f} "
                                              f"| Estabilidad: {tiempo_estable:>3.0f}/{TIEMPO_ESTABLE_SEC}s")
                                        ultimo_print_deriva = time.time()
                                    # -------------------------------------------------------
                                    
                                    if cortar:
                                        print("\nESTABILIZACIÓN ALCANZADA: paso 0 de A/B/C con |deriva| < 2 %/min durante 120 s. Cortando ventilación...")
                                        conexion.enviar_linea("STOP")
                                        parada_estabilidad_enviada = True
                                        beep(3)
                                else:
                                    estable_desde = None
                                    ultima_evaluacion_deriva = None

                        if time.time() - ultimo_tiempo_grafico > 1.0:
                            actualizar_grafico_progreso(t_local, tiempo_total_fase_segundos, fase['nombre'])
                            ultimo_tiempo_grafico = time.time()

                elif linea in ["FIN", "STOPPED", "READY", "CONF"]:
                    if linea == "FIN":
                        print(f"✅ Fase {fase['nombre']} terminada por tiempo.")
                        actualizar_grafico_progreso(tiempo_total_fase_segundos, tiempo_total_fase_segundos, fase['nombre'])
                        fase_activa = False
                        tiempo_acumulado_base += tiempo_total_fase_segundos
                    elif linea == "STOPPED":
                        print(f"⚠️ Fase {fase['nombre']} detenida por estabilización o comando manual.")
                        fase_activa = False
                        tiempo_acumulado_base += tiempo_total_fase_segundos
                else:
                    print(f"🔎 RECIBIDO: {linea}")

    print("\n✅ ENSAYO COMPLETO.")
    beep(3)
    print(f"💾 Datos guardados en: {ruta_csv}")
    cerrar_grafico_progreso()


# ================================================================
# PROGRAMA PRINCIPAL Y RECONEXIÓN
# ================================================================

def main():
    conexion = None
    while True:
        try:
            if conexion is None:
                print(f"📡 Conectando con ESP32 en {IP_ESP32}:{PUERTO_TCP}...")
                sock = socket.create_connection((IP_ESP32, PUERTO_TCP), timeout=5)
                conexion = ConexionTCP(sock)
                print("✅ Conexion TCP establecida.")
                esperar_ready(conexion)
            ejecutar_ensayo(conexion)
        except (OSError, ConnectionError) as e:
            cerrar_grafico_progreso()
            print(f"\n❌ Error de conexion Wi-Fi/TCP: {e}")
            beep_error(3)
            if conexion is not None:
                conexion.cerrar()
            conexion = None
            print(f"🔄 Intentando reconectar en {TIEMPO_RECONEXION} segundos...")
            time.sleep(TIEMPO_RECONEXION)
        except KeyboardInterrupt:
            cerrar_grafico_progreso()
            print("\n👋 Programa terminado por usuario.")
            if conexion is not None:
                conexion.cerrar()
            break
        except Exception as e:
            cerrar_grafico_progreso()
            print(f"\n❌ Error inesperado: {e}")
            beep_error(3)
            if conexion is not None:
                conexion.cerrar()
                conexion = None
            time.sleep(TIEMPO_RECONEXION)

if __name__ == "__main__":
    main()
