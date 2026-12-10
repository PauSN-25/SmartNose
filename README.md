# SmartNose  
### Nariz Electrónica para la Estimación de la Calidad del Aceite de Oliva (Metodologías de Machine Learning)

Este repositorio alberga el proyecto de investigación **SmartNose**, un prototipo de nariz electrónica diseñado para la **estimación de la calidad del Aceite de Oliva** mediante la medición de gases volátiles.

El sistema utiliza sensores **BME688** y metodologías de **Machine Learning** para el análisis.  
Sus aplicaciones potenciales abarcan cualquier caso de investigación que requiera analizar y comparar perfiles volátiles en una amplia variedad de muestras, tanto dentro como fuera del sector oleícola.

---

## 1. Guía de Configuración Completa

Toda la documentación detallada para la instalación, montaje y uso del prototipo se encuentra en la **Wiki** del repositorio.

**[Comienza aquí](https://github.com/PauSN-25/SmartNose/wiki)**

La Wiki contiene todos los pasos necesarios para la puesta en marcha del software y hardware:

- **Instalación del software:** Guía para instalar el **Arduino IDE** (con soporte para ESP32 y las librerías necesarias) y **Python** (incluyendo las dependencias mediante `pip`).  
- **Montaje del hardware:** Lista de materiales, diagrama de conexión y tabla de pines.  
- **Flujo de comunicación:** Explicación detallada de cómo interactúan de forma inalámbrica mediante **Wi-Fi (sockets TCP)** el firmware del **ESP32** (`SN0_Wifi.ino` / `SN0_Wifi.ino`) y el script de **Python** (`SN0-WIFI-DERIVA.py`).

---

## 2. Acondicionamiento y Estabilización de Sensores

Los sensores **BME688**, especialmente los sensores de gas (MOX), requieren un periodo inicial de funcionamiento continuo (conocido como *burn-in* o *acondicionamiento*) cuando son nuevos, para estabilizar sus lecturas.

Para este propósito, se incluye el código `ACOND.ino` en la carpeta **ACOND**:

| Código       | Descripción                                                                 | Requisitos |
|---------------|------------------------------------------------------------------------------|-------------|
| `ACOND.ino`  | Código para la operación continua de los sensores, esencial para el acondicionamiento inicial (mínimo 24 horas). | Instalación completa del Arduino IDE, librerías necesarias y montaje del circuito (ver sección 1 de la Wiki). |

### Instrucciones de uso
1. Asegúrate de que el hardware y el entorno Arduino estén configurados (según la Wiki).  
2. Carga el código `ACOND.ino` en el **ESP32**.  
3. Abre el **Monitor Serie** del Arduino IDE (configurado a 115200 baudios) para verificar la comunicación directa de los datos.  

> Este código admite entre **1 y 3 sensores** conectados simultáneamente.  
> Si se utilizan menos de tres sensores, los valores correspondientes a los sensores no conectados mostrarán **NaN** (*Not a Number*) en el **Monitor Serie**, pero el código continuará funcionando correctamente con los sensores disponibles.

---

## 3. Guía para la Ejecución de Ensayos

Esta sección proporciona el protocolo operativo y las recomendaciones para la **preparación y manejo físico de la cámara y las muestras** durante la experimentación con la última versión del prototipo (`SmartNose.codes.3`).

Se recomienda leer el apartado **4.1: Flujo de comunicación y ensayo** en la Wiki para conocer los detalles de la conexión Wi-Fi y la información intercambiada por el código.

---

### 3.1 Protocolo Diario y Manejo Físico del Prototipo

- **Ensayo de Acondicionamiento Diario (Inicio de jornada):**  
  Al comenzar la jornada de trabajo, antes de analizar ninguna muestra, se debe realizar un **ensayo de acondicionamiento independiente**. Para ello, configura únicamente una **fase de ventilación de 30 minutos** y establece la **fase de medición en 0 minutos** (sin muestra). Esto permite que los calefactores de los sensores alcancen su régimen térmico estable y se limpie por completo la cámara.

- **Fase de Ventilación (Fase 0 - Parada automática por deriva):**  
  El sistema activa el ventilador al **100 %** para purgar la cámara con aire limpio. Durante toda esta fase deben mantenerse las siguientes condiciones físicas:
  - **Tapa de la cámara:** Abierta.
  - **Obturador del ventilador:** Abierto.
  - **Compuerta de los sensores:** Cerrada.
  
  **Tiempos y corte automático:** Actualmente se configura una duración máxima de **20 minutos**. No obstante, el script monitoriza en tiempo real la deriva de la resistencia de gas (Paso 0 a 200 °C) de los tres sensores; **cuando los tres sensores mantienen una deriva absoluta inferior al 2,0 %/min durante 30 segundos consecutivos** (en una ventana de 120 s), el programa detiene automáticamente la ventilación antes de agotar los 20 minutos.

- **Fase de Medición (Fase 1 - Exposición a la muestra):**  
  Cuando finalice la ventilación, el sistema apaga el ventilador (**0 %**) y solicita preparar la muestra. Antes de iniciar la lectura, sigue este orden exacto:
  1. **Cierra el obturador del ventilador.**
  2. **Introduce la muestra** en la cámara.
  3. **Cierra la tapa** de la cámara.
  4. **Abre la compuerta de los sensores** exactamente **al mismo tiempo que pulsas `ENTER`** en la consola para arrancar la medición.
  
  **Duración recomendada:** Se establece un tiempo **mínimo de 5 minutos**, aunque dependiendo del tipo de muestra y del caso de estudio puede ser conveniente aumentar este tiempo para garantizar una correcta acumulación y estabilización de los compuestos volátiles.

---

## Estructura del Repositorio

| Carpeta / Archivo        | Descripción |
|--------------------------|-------------|
| `ACOND/`                 | Contiene el código de acondicionamiento inicial de sensores nuevos (`ACOND.ino`). |
| `SmartNose.codes.1/`     | Incluye el firmware principal (`SN.ino`) y el script de Python (`SmartNose.py`) correspondientes a la versión 1 del proyecto. |
| `SmartNose.codes.2/`     | Versión con configuración de **perfiles térmicos** por cable serie. Incluye el firmware (`SN_HP.ino`) y dos scripts de Python: <br><br> 🔹 `SN_Python_Adq_HP.py`: Script para la adquisición de datos y configuración de los ensayos con fases de ventilación y medición. <br> 🔹 `SN_Python_Analisis_HP.py`: Script de procesamiento y análisis masivo de datos. Lee múltiples archivos CSV, realiza control de calidad (filtrando señales anómalas por correlación), normaliza y promedia repeticiones para generar curvas maestras. Extrae un vector de 120 parámetros característicos por muestra (4 parámetros × 30 variables) para realizar análisis de Componentes Principales (PCA), cálculo de distancias euclídeas y evaluación de la importancia/carga de cada variable. |
| `SmartNose.codes.3/`     | Versión actual con **comunicación inalámbrica Wi-Fi (sockets TCP)**, **perfiles térmicos** y **corte automático de ventilación por control de deriva**: |
| ├── `SN0-WIFI-DERIVA.py` | Script de Python que se conecta vía TCP al punto de acceso Wi-Fi del ESP32, gestiona las fases del ensayo, muestra el progreso gráfico en tiempo real, calcula la deriva porcentual (`%/min`) de los sensores para detener automáticamente la purga al estabilizarse y guarda los datos y metadatos en formato CSV. |
| ├── `SN0_Wifi/`          | Carpeta que aloja el firmware de la placa ESP32-S3 (`SN0_Wifi.ino`), encargado de crear la red Wi-Fi (*Access Point*), gestionar el servidor TCP, controlar el ventilador por PWM y ejecutar los ciclos de calentamiento de los tres sensores BME688. |
| `SN.Docs/`               | Carpeta que contiene la documentación técnica y académica del proyecto: |
| ├── `TFG_MEMORIA.pdf`    | Memoria completa del TFG que incluye el desarrollo de hardware y software, resultados experimentales, análisis económico y planos del diseño mecánico. |
| ├── `TFG-DEFENSA.pdf`    | Presentación de la defensa del TFG (sirve como un resumen visual del proyecto). |
| ├── `SN.Slides-06.11.25.pdf` | Diapositivas con la explicación del diseño del prototipo y los resultados obtenidos en fases previas. |
| ├── `BME688.Datasheet.pdf` | Documento técnico oficial del sensor BME688. |
| ├── `ACEITES.PERÚ.xlsx`  | Archivo Excel con los datos brutos (*raw data*) y el análisis de separabilidad de muestras con aceites de Perú. |
| ├── `Informe_Analisis_CE8/` | Carpeta con el informe en Excel del Caso de Estudio 8 (desarrollado en la memoria) e imágenes de los gráficos generados en dicho análisis. |
| `LICENSE`                | Contrato de licencia para el uso del código (Licencia MIT). |
| `README.md`              | Documento de introducción y guía principal del repositorio. |

---

## Autor y Contacto

**Desarrollado por:** Paula Molina Gómez  
**Versión actual:** v1.1.0  
**Fecha de actualización:** 2026-12-10  

**Contacto para soporte o dudas:**  
**paula.molinagomez01@gmail.com**

---

## Licencia

Este proyecto está distribuido bajo la **Licencia MIT**.  
Consulta el archivo [`LICENSE`](https://github.com/PauSN-25/SmartNose/blob/main/LICENSE) para más detalles.
