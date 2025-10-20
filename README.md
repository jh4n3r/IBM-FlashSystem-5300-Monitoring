# IBM FlashSystem 5300 Monitoring con InfluxDB y Grafana

Este proyecto permite monitorizar un sistema **IBM FlashSystem 5300** de forma avanzada utilizando **InfluxDB v2** y **Grafana**.  
El script en Python (`fs_to_influx.py`) recolecta métricas del almacenamiento (rendimiento, capacidad, latencia, IOPS, estado de componentes, etc.) mediante la API REST del FS5300 y las envía a una base de datos InfluxDB.  
El dashboard de Grafana incluido permite visualizar en tiempo real toda la información recolectada.

---

## 1. Requisitos del sistema

- **Python 3.9 o superior**
- **InfluxDB v2**
- **Grafana**
- Acceso API al **IBM FlashSystem 5300** (puerto `7443`)
- Permisos de red y autenticación válidos en el sistema de almacenamiento

---

## 2. Instalación de InfluxDB

Instalar y habilitar InfluxDB 2:

```bash
sudo apt update
sudo apt install influxdb2 -y
sudo systemctl enable influxdb
sudo systemctl start influxdb
sudo systemctl status influxdb
```

Acceder desde el navegador a:

```
http://<ip-servidor>:8086
```

Crear los siguientes elementos dentro de la interfaz de InfluxDB:
- Una **Organización**
- Un **Bucket** (por ejemplo: `stg_ibm`)
- Un **Token de acceso** con permisos de escritura y lectura

Guarda estos valores, ya que serán utilizados en la configuración del script `fs_to_influx.py`.

---

## 3. Instalación del script de recolección

Clonar el repositorio:

```bash
git clone https://github.com/jh4n3r/IBM-FlashSystem-5300-Monitoring.git
cd ibm-fs5300-monitoring
```

Instalar las dependencias requeridas:

```bash
pip install influxdb-client requests urllib3
```

Editar el archivo `fs_to_influx.py` y configurar las credenciales del FlashSystem y de InfluxDB:

```python
# IBM FlashSystem 5300
FS_IP = "192.168.x.x"
FS_USER = "admin"
FS_PASS = "tu_contraseña"

# InfluxDB
INFLUX_URL = "http://127.0.0.1:8086"
INFLUX_TOKEN = "tu_token"
INFLUX_ORG = "tu_org"
INFLUX_BUCKET = "stg_ibm"
```

---

## 4. Prueba de ejecución manual

Ejecutar el script directamente con Python:

```bash
python3 fs_to_influx.py
```

Si la conexión es exitosa, el script comenzará a recolectar métricas del FS5300 y enviarlas al bucket configurado en InfluxDB.

Para validar que los datos se están escribiendo en InfluxDB, puedes ejecutar:

```bash
influx query 'from(bucket:"stg_ibm") |> range(start: -5m)'
```

Esto listará las últimas entradas grabadas en el bucket `stg_ibm`.

---

## 5. Configuración como servicio en Linux

Para ejecutar el script automáticamente de forma continua en segundo plano, crea un servicio del sistema.

Crear un nuevo archivo de servicio con el siguiente comando:

```bash
sudo nano /etc/systemd/system/fs_to_influx.service
```

Contenido del archivo de servicio:

```ini
[Unit]
Description=IBM FlashSystem 5300 Data Collector
After=network.target

[Service]
ExecStart=/usr/bin/python3 /ruta/fs_to_influx.py
WorkingDirectory=/ruta/
Restart=always
User=root

[Install]
WantedBy=multi-user.target
```

Guardar el archivo y habilitar el servicio con los siguientes comandos:

```bash
sudo systemctl daemon-reload
sudo systemctl enable fs_to_influx
sudo systemctl start fs_to_influx
sudo systemctl status fs_to_influx
```

Para ver los logs del servicio en tiempo real:

```bash
journalctl -u fs_to_influx -f
```

---

## 6. Instalación y configuración de Grafana

### 6.1 Instalar Grafana

Instalar Grafana con el siguiente comando:

```bash
sudo apt install grafana -y
sudo systemctl enable grafana-server
sudo systemctl start grafana-server
```

Acceder desde el navegador a la interfaz de Grafana:

```
http://<ip-servidor>:3000
```

Usuario y contraseña por defecto:

```
admin / admin
```

Luego se solicitará cambiar la contraseña en el primer inicio.

---

### 6.2 Configurar la fuente de datos (Datasource)

Dentro de Grafana, seguir los pasos:

1. Ir a **Connections → Data sources → Add data source**  
2. Seleccionar **InfluxDB**
3. Configurar los siguientes valores:

   - **URL:** `http://<ip-servidor>:8086`
   - **Token:** el token generado en InfluxDB
   - **Organization:** el nombre de la organización creada en InfluxDB
   - **Bucket:** `stg_ibm`
   - **Version:** 2.x

4. Hacer clic en **Save & Test** para validar la conexión con InfluxDB.

---

### 6.3 Importar el dashboard de monitoreo

Importar el dashboard preconfigurado incluido en este repositorio:

1. En Grafana, ir a **Dashboards → Import**  
2. Seleccionar el archivo incluido en este repositorio:
   ```
   IBM FlashSystem 5300 Monitoring (Avanzado).json
   ```
3. Elegir la fuente de datos configurada (`InfluxDB`)
4. Hacer clic en **Import**

Esto cargará automáticamente todos los paneles y visualizaciones listos para usar.

---

## 7. Paneles incluidos en el dashboard

El dashboard de Grafana está dividido en diferentes secciones para facilitar la visualización del rendimiento del FlashSystem:

### 7.1 Rendimiento global del sistema
- Uso de CPU
- IOPS y ancho de banda (Frontend / Backend)
- Latencias promedio de lectura/escritura

### 7.2 Capacidad y almacenamiento
- Pools y arrays (capacidad total, usada y libre)
- Volúmenes lógicos (VDisk)
- Discos físicos (Drive Status)

### 7.3 Salud del hardware
- Estado de PSU, baterías, enclosures y nodos
- Estado general de los componentes del sistema

### 7.4 Conectividad
- Hosts conectados
- Estado de puertos (FC, iSCSI, SAS)

### 7.5 Rendimiento por nodo
- CPU, IOPS, MBps y latencias por cada nodo del sistema

---

## 8. Verificación de datos

Puedes consultar los datos almacenados en InfluxDB directamente desde la interfaz web (`http://<ip-servidor>:8086`)  
o mediante consultas Flux, por ejemplo:

```flux
from(bucket: "stg_ibm")
  |> range(start: -15m)
  |> filter(fn: (r) => r._measurement == "fs_system_info")
  |> limit(n: 10)
```

---

## 9. Solución de problemas

- Si el script muestra `UNAUTHORIZED`, verifica usuario/contraseña del FS5300.  
- Si ves `RATE_LIMIT`, aumenta el valor de `LOOP_INTERVAL_SECONDS` en el script.  
- Si no se visualizan datos en Grafana, revisa la configuración del bucket y token en InfluxDB.

Ver logs del servicio:

```bash
journalctl -u fs_to_influx -n 50
```

---

## 10. Créditos

- Desarrollado por: **jh4n3r**  
- Proyecto: **IBM FlashSystem 5300 Monitoring**  
- Basado en: **API REST del IBM FS5300** e **InfluxDB 2.x**
