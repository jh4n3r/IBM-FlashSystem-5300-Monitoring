#!/usr/bin/env python3
# ==============================================================================
# Colector de datos IBM FS5300 by jh4n3r
# ==============================================================================
import requests
import sys
import time
import re
from datetime import datetime
import urllib3
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS
import json

# --- Desactivar warnings de certificados no verificados ---
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# --- CONFIGURACIÓN DE DEBUG ---
DEBUG = True  # Cambiar a False en producción

# --- Configuración del IBM FlashSystem 5300 ---
FS_IP = "IP-FS5300"
FS_USER = "user"
FS_PASS = "pass*"
BASE_URL = f"https://{FS_IP}:7443/rest/v1"

# --- Configuración de InfluxDB v2 ---
INFLUX_URL = "http://influxip:8086"
INFLUX_TOKEN = "token"
INFLUX_ORG = "ORG"
INFLUX_BUCKET = "buketname"

# --- Configuración del bucle ---
LOOP_INTERVAL_SECONDS = 10  # Aumentado para evitar rate limits; ajusta si necesitas más frecuencia

# ==============================================================================
# FUNCIONES AUXILIARES
# ==============================================================================

def get_fs_token():
    """Obtiene el token de autenticación de la API del FlashSystem."""
    url = f"{BASE_URL}/auth"
    headers = {"X-Auth-Username": FS_USER, "X-Auth-Password": FS_PASS}
    try:
        response = requests.post(url, headers=headers, verify=False, timeout=20)
        response.raise_for_status()
        token = response.json().get("token")
        if not token:
            print("❌ Error: No se pudo obtener el token de la respuesta.")
            return None
        if DEBUG:
            print("DEBUG: Token obtenido exitosamente.")
        return token
    except requests.exceptions.Timeout:
        print(f"❌ Timeout al autenticar con el FlashSystem {FS_IP}.")
        return None
    except requests.exceptions.RequestException as e:
        print(f"❌ Error fatal al autenticar con el FlashSystem: {e}")
        return None

def fs_api_post(token, endpoint, payload=None):
    """Función genérica para realizar llamadas POST a la API del FlashSystem."""
    url = f"{BASE_URL}/{endpoint}"
    headers = {"X-Auth-Token": token}
    response = None
    try:
        if DEBUG:
            print(f"DEBUG: Llamando a endpoint '{endpoint}' con payload: {payload}")
        response = requests.post(url, headers=headers, json=payload or {}, verify=False, timeout=60)
        response.raise_for_status()

        if not response.content:
            if DEBUG:
                print(f"DEBUG: Respuesta vacía de '{endpoint}'.")
            return []

        try:
            data = response.json()
            
            # DEBUG: Mostrar estructura de respuesta para endpoints críticos
            if DEBUG and endpoint in ["lssystem", "lssystemstats", "lsnode", "lsnodestats", "lsmdiskgrp", "lsvdisk", "lsarray", "lshost", "lsenclosurebattery", "lsenclosurepsu", "lsenclosure", "lsportfc", "lsportethernet"]:
                print(f"\n   📋 DEBUG [{endpoint}] - Estructura de respuesta:")
                if isinstance(data, list) and len(data) > 0:
                    print(f"      └─ Tipo: LIST ({len(data)} elementos)")
                    print(f"      └─ Primer elemento (muestra): {json.dumps(data[0], indent=8)}")
                elif isinstance(data, dict):
                    print(f"      └─ Tipo: DICT (diccionario único)")
                    print(f"      └─ Contenido: {json.dumps(data, indent=8)}")
                else:
                    print(f"      └─ Tipo: {type(data).__name__}")
                    print(f"      └─ Contenido: {data}")
            
            return data
            
        except requests.exceptions.JSONDecodeError:
            print(f"   ⚠️ Respuesta NO JSON en '{endpoint}' con código 200 OK.")
            print(f"   └─ Tipo Contenido: {response.headers.get('Content-Type')}")
            print(f"   └─ Inicio Respuesta: {response.text[:200]}")
            return None

    except requests.exceptions.HTTPError as e:
        response = e.response
        if response.status_code == 429:
            print(f"   ⏳ Rate limit en '{endpoint}'. Esperando 3s...")
            time.sleep(3)
            return "RATE_LIMIT"
        elif response.status_code == 401:
            print(f"   🔐 Error 401 (No autorizado) en '{endpoint}'. Token expirado?")
            return "UNAUTHORIZED"
        elif response.status_code == 403:
            print(f"   🚫 Error 403 (Prohibido) en '{endpoint}'. Permisos usuario '{FS_USER}'?")
            return None
        elif response.status_code == 404:
            if DEBUG:
                print(f"DEBUG: Endpoint '{endpoint}' no encontrado (404).")
            return None
        else:
            print(f"   ⚠️ Error HTTP {response.status_code} en '{endpoint}'.")
            try:
                error_details = response.json()
                print(f"   └─ Detalles: {error_details}")
            except:
                print(f"   └─ Respuesta: {response.text[:200]}")
            return None
    except requests.exceptions.Timeout:
        print(f"   ⏱️ Timeout (>60s) esperando respuesta de '{endpoint}'.")
        return None
    except requests.exceptions.RequestException as e:
        print(f"   ⚠️ Error de Conexión/Red en '{endpoint}': {e}")
        return None

def ensure_list(response, endpoint="unknown"):
    """Convierte respuesta API a lista, independientemente del formato."""
    if response is None or response == "RATE_LIMIT" or response == "UNAUTHORIZED":
        return response
    
    if isinstance(response, list):
        return response
    elif isinstance(response, dict):
        return [response]
    else:
        if DEBUG:
            print(f"   ⚠️ Tipo inesperado en ensure_list [{endpoint}]: {type(response).__name__}")
        return []

def to_float(value, default=0.0):
    """Convierte valores a float con debugging mejorado."""
    if value is None:
        if DEBUG:
            print(f"      ✗ to_float(None) → {default}")
        return default
    
    try:
        # Si ya es número
        if isinstance(value, (int, float)):
            result = float(value)
            if DEBUG:
                print(f"      ✓ to_float({value}) → {result}")
            return result
        
        # Si es string
        if isinstance(value, str):
            cleaned = value.strip().lower()
            
            # Soporte para unidades como TB, GB, MB
            multiplier = 1
            if 'tb' in cleaned:
                cleaned = cleaned.replace('tb', '').strip()
                multiplier = 1024 ** 4 / 1024 ** 4  # 1 TB = 1 (pero ajusta si necesitas bytes)
            elif 'gb' in cleaned:
                cleaned = cleaned.replace('gb', '').strip()
                multiplier = 1024 ** 3 / 1024 ** 3
            elif 'mb' in cleaned:
                cleaned = cleaned.replace('mb', '').strip()
                multiplier = 1024 ** 2 / 1024 ** 2
            elif 'kb' in cleaned:
                cleaned = cleaned.replace('kb', '').strip()
                multiplier = 1024 / 1024
            elif 'gb/s' in cleaned:
                cleaned = cleaned.replace('gb/s', '').strip()
                multiplier = 1000  # Gb/s to Mbps? Adjust if needed
            elif 'mbps' in cleaned:
                cleaned = cleaned.replace('mbps', '').strip()
                multiplier = 1
            
            # Extrae número
            match = re.search(r'-?\d+\.?\d*', cleaned)
            if match:
                result = float(match.group()) * multiplier
                if DEBUG:
                    print(f"      ✓ to_float({repr(value)}) → {result}")
                return result
            
            if DEBUG:
                print(f"      ✗ No se pudo parsear: {repr(value)}")
            return default
        
        if DEBUG:
            print(f"      ✗ Tipo inesperado en to_float: {type(value).__name__}")
        return default
    except ValueError:
        if DEBUG:
            print(f"      ✗ Error de conversión en to_float: {repr(value)}")
        return default

# ==============================================================================
# FUNCIONES DE RECOLECCIÓN DE MÉTRICAS
# ==============================================================================

def collect_system_metrics(token):
    """Recolecta métricas generales del sistema y rendimiento global."""
    points = []
    
    system_info = fs_api_post(token, "lssystem")
    if system_info == "UNAUTHORIZED": return "UNAUTHORIZED"
    system_info = ensure_list(system_info, "lssystem")
    
    if system_info != "RATE_LIMIT" and system_info and isinstance(system_info[0], dict):
        system_data = system_info[0]
        
        # Capacidad total y libre (convertir a TB)
        total_capacity_tb = to_float(system_data.get("total_mdisk_capacity", 0))
        free_capacity_tb = to_float(system_data.get("total_free_space", 0))
        
        system_stats = fs_api_post(token, "lssystemstats")
        if system_stats == "UNAUTHORIZED": return "UNAUTHORIZED"
        system_stats = ensure_list(system_stats, "lssystemstats")
        
        stats_map = {stat.get("stat_name"): stat for stat in system_stats if isinstance(stat, dict)}
        
        if DEBUG:
            print("DEBUG: Claves disponibles en stats_map para system: ", list(stats_map.keys()))
            for key, value in stats_map.items():
                print(f"DEBUG: stats_map[{key}] = {value}")
        
        # CPU global
        cpu_usage = to_float(stats_map.get("cpu_pc", {}).get("stat_current", 0))
        
        # Frontend (vdisk/volúmenes IOPS, bandwidth, latencies)
        vdisk_read_iops = to_float(stats_map.get("vdisk_r_io", {}).get("stat_current", 0))
        vdisk_write_iops = to_float(stats_map.get("vdisk_w_io", {}).get("stat_current", 0))
        vdisk_total_iops = vdisk_read_iops + vdisk_write_iops
        vdisk_read_mbps = to_float(stats_map.get("vdisk_r_mb", {}).get("stat_current", 0))
        vdisk_write_mbps = to_float(stats_map.get("vdisk_w_mb", {}).get("stat_current", 0))
        vdisk_total_mbps = vdisk_read_mbps + vdisk_write_mbps
        vdisk_read_latency_ms = to_float(stats_map.get("vdisk_r_ms", {}).get("stat_current", 0))
        vdisk_write_latency_ms = to_float(stats_map.get("vdisk_w_ms", {}).get("stat_current", 0))
        
        # Backend (mdisk IOPS, bandwidth, latencies)
        mdisk_read_iops = to_float(stats_map.get("mdisk_r_io", {}).get("stat_current", 0))
        mdisk_write_iops = to_float(stats_map.get("mdisk_w_io", {}).get("stat_current", 0))
        mdisk_total_iops = mdisk_read_iops + mdisk_write_iops
        mdisk_read_mbps = to_float(stats_map.get("mdisk_r_mb", {}).get("stat_current", 0))
        mdisk_write_mbps = to_float(stats_map.get("mdisk_w_mb", {}).get("stat_current", 0))
        mdisk_total_mbps = mdisk_read_mbps + mdisk_write_mbps
        mdisk_read_latency_ms = to_float(stats_map.get("mdisk_r_ms", {}).get("stat_current", 0))
        mdisk_write_latency_ms = to_float(stats_map.get("mdisk_w_ms", {}).get("stat_current", 0))
        
        # IOPS y MBps por tipo de puerto (global)
        fc_iops = to_float(stats_map.get("fc_io", {}).get("stat_current", 0))
        iscsi_iops = to_float(stats_map.get("iscsi_io", {}).get("stat_current", 0))
        sas_iops = to_float(stats_map.get("sas_io", {}).get("stat_current", 0))
        fc_mbps = to_float(stats_map.get("fc_mb", {}).get("stat_current", 0))
        iscsi_mbps = to_float(stats_map.get("iscsi_mb", {}).get("stat_current", 0))
        sas_mbps = to_float(stats_map.get("sas_mb", {}).get("stat_current", 0))
        
        if DEBUG:
            print(f"DEBUG: Valores recolectados para IOPS global: vdisk_read_iops={vdisk_read_iops}, vdisk_write_iops={vdisk_write_iops}, vdisk_total_iops={vdisk_total_iops}")
            print(f"DEBUG: Valores recolectados para MDisk IOPS: mdisk_read_iops={mdisk_read_iops}, mdisk_write_iops={mdisk_write_iops}, mdisk_total_iops={mdisk_total_iops}")
            print(f"DEBUG: Valores recolectados para puerto IOPS: fc_iops={fc_iops}, iscsi_iops={iscsi_iops}, sas_iops={sas_iops}")
        
        point = Point("fs_system_info")
        point.tag("system_name", system_data.get("name", "unknown"))
        point.field("code_level", system_data.get("code_level", "unknown"))
        point.field("total_capacity_tb", total_capacity_tb)
        point.field("free_capacity_tb", free_capacity_tb)
        
        point.field("cpu_usage_percent", cpu_usage)
        
        # Frontend
        point.field("vdisk_read_iops", vdisk_read_iops)
        point.field("vdisk_write_iops", vdisk_write_iops)
        point.field("vdisk_total_iops", vdisk_total_iops)
        point.field("vdisk_read_mbps", vdisk_read_mbps)
        point.field("vdisk_write_mbps", vdisk_write_mbps)
        point.field("vdisk_total_mbps", vdisk_total_mbps)
        point.field("vdisk_read_latency_ms", vdisk_read_latency_ms)
        point.field("vdisk_write_latency_ms", vdisk_write_latency_ms)
        
        # Backend
        point.field("mdisk_read_iops", mdisk_read_iops)
        point.field("mdisk_write_iops", mdisk_write_iops)
        point.field("mdisk_total_iops", mdisk_total_iops)
        point.field("mdisk_read_mbps", mdisk_read_mbps)
        point.field("mdisk_write_mbps", mdisk_write_mbps)
        point.field("mdisk_total_mbps", mdisk_total_mbps)
        point.field("mdisk_read_latency_ms", mdisk_read_latency_ms)
        point.field("mdisk_write_latency_ms", mdisk_write_latency_ms)
        
        # Por puerto
        point.field("fc_iops", fc_iops)
        point.field("iscsi_iops", iscsi_iops)
        point.field("sas_iops", sas_iops)
        point.field("fc_mbps", fc_mbps)
        point.field("iscsi_mbps", iscsi_mbps)
        point.field("sas_mbps", sas_mbps)
        
        points.append(point.time(datetime.utcnow(), WritePrecision.NS))
    
    return points

def collect_pool_metrics(token):
    """Recolecta métricas de capacidad de pools."""
    points = []
    
    pools = fs_api_post(token, "lsmdiskgrp")
    if pools == "UNAUTHORIZED": return "UNAUTHORIZED"
    pools = ensure_list(pools, "lsmdiskgrp")
    
    if pools != "RATE_LIMIT" and pools and isinstance(pools, list):
        for pool in pools:
            if isinstance(pool, dict):
                capacity_tb = to_float(pool.get("capacity"))
                used_tb = to_float(pool.get("used_capacity"))
                free_tb = to_float(pool.get("free_capacity"))
                
                if DEBUG:
                    print(f"DEBUG: Pool {pool.get('name')}: capacity_tb={capacity_tb}, used_tb={used_tb}, free_tb={free_tb}")
                
                point = Point("fs_pool")
                point.tag("pool_name", pool.get("name", "unknown"))
                point.field("capacity_tb", capacity_tb)
                point.field("used_tb", used_tb)
                point.field("free_tb", free_tb)
                point.field("status_online", 1 if pool.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))
    
    return points

def collect_array_metrics(token):
    """Recolecta estado de arrays RAID."""
    points = []
    
    arrays = fs_api_post(token, "lsarray")
    if arrays == "UNAUTHORIZED": return "UNAUTHORIZED"
    arrays = ensure_list(arrays, "lsarray")
    
    if arrays != "RATE_LIMIT" and arrays and isinstance(arrays, list):
        for array in arrays:
            if isinstance(array, dict):
                capacity_tb = to_float(array.get("capacity"))
                
                if DEBUG:
                    print(f"DEBUG: Array {array.get('name')}: capacity_tb={capacity_tb}")
                
                point = Point("fs_array")
                point.tag("array_name", array.get("name", "unknown"))
                point.field("capacity_tb", capacity_tb)
                point.field("status_online", 1 if array.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))
    
    return points

def collect_volume_capacity_metrics(token):
    """Recolecta métricas de capacidad de volúmenes."""
    points = []
    
    volumes = fs_api_post(token, "lsvdisk")
    if volumes == "UNAUTHORIZED": return "UNAUTHORIZED"
    volumes = ensure_list(volumes, "lsvdisk")
    
    if volumes != "RATE_LIMIT" and volumes and isinstance(volumes, list):
        for vol in volumes:
            if isinstance(vol, dict):
                capacity_tb = to_float(vol.get("capacity"))
                
                if DEBUG:
                    print(f"DEBUG: Volume {vol.get('name')}: capacity_tb={capacity_tb}")
                
                point = Point("fs_volume")
                point.tag("volume_name", vol.get("name", "unknown"))
                point.field("capacity_tb", capacity_tb)
                point.field("status_online", 1 if vol.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))
    
    return points

def collect_node_metrics(token):
    """Recolecta métricas de nodos y rendimiento por nodo."""
    points = []
    
    nodes = fs_api_post(token, "lsnode")
    if nodes == "UNAUTHORIZED": return "UNAUTHORIZED"
    nodes = ensure_list(nodes, "lsnode")
    
    if nodes != "RATE_LIMIT" and nodes and isinstance(nodes, list):
        for node in nodes:
            if isinstance(node, dict):
                node_name = node.get("name", "unknown")
                node_id = node.get("id")
                
                if DEBUG:
                    print(f"DEBUG: Procesando nodo {node_name} (ID: {node_id})")
                
                node_stats = fs_api_post(token, f"lsnodestats/{node_id}")
                if node_stats == "UNAUTHORIZED": return "UNAUTHORIZED"
                node_stats = ensure_list(node_stats, "lsnodestats")
                
                stats_map = {stat.get("stat_name"): stat for stat in node_stats if isinstance(stat, dict)}
                
                if DEBUG:
                    print("DEBUG: Claves disponibles en stats_map para nodo {node_name}: ", list(stats_map.keys()))
                    for key, value in stats_map.items():
                        print(f"DEBUG: stats_map[{key}] = {value}")
                
                # CPU por nodo
                cpu_usage = to_float(stats_map.get("cpu_pc", {}).get("stat_current", 0))
                
                # Frontend (vdisk/volúmenes IOPS, bandwidth, latencies)
                vdisk_read_iops = to_float(stats_map.get("vdisk_r_io", {}).get("stat_current", 0))
                vdisk_write_iops = to_float(stats_map.get("vdisk_w_io", {}).get("stat_current", 0))
                vdisk_total_iops = vdisk_read_iops + vdisk_write_iops
                vdisk_read_mbps = to_float(stats_map.get("vdisk_r_mb", {}).get("stat_current", 0))
                vdisk_write_mbps = to_float(stats_map.get("vdisk_w_mb", {}).get("stat_current", 0))
                vdisk_total_mbps = vdisk_read_mbps + vdisk_write_mbps
                vdisk_read_latency_ms = to_float(stats_map.get("vdisk_r_ms", {}).get("stat_current", 0))
                vdisk_write_latency_ms = to_float(stats_map.get("vdisk_w_ms", {}).get("stat_current", 0))
                
                # Backend (mdisk IOPS, bandwidth, latencies)
                mdisk_read_iops = to_float(stats_map.get("mdisk_r_io", {}).get("stat_current", 0))
                mdisk_write_iops = to_float(stats_map.get("mdisk_w_io", {}).get("stat_current", 0))
                mdisk_total_iops = mdisk_read_iops + mdisk_write_iops
                mdisk_read_mbps = to_float(stats_map.get("mdisk_r_mb", {}).get("stat_current", 0))
                mdisk_write_mbps = to_float(stats_map.get("mdisk_w_mb", {}).get("stat_current", 0))
                mdisk_total_mbps = mdisk_read_mbps + mdisk_write_mbps
                mdisk_read_latency_ms = to_float(stats_map.get("mdisk_r_ms", {}).get("stat_current", 0))
                mdisk_write_latency_ms = to_float(stats_map.get("mdisk_w_ms", {}).get("stat_current", 0))
                
                # IOPS y MBps por tipo de puerto (global)
                fc_iops = to_float(stats_map.get("fc_io", {}).get("stat_current", 0))
                iscsi_iops = to_float(stats_map.get("iscsi_io", {}).get("stat_current", 0))
                sas_iops = to_float(stats_map.get("sas_io", {}).get("stat_current", 0))
                fc_mbps = to_float(stats_map.get("fc_mb", {}).get("stat_current", 0))
                iscsi_mbps = to_float(stats_map.get("iscsi_mb", {}).get("stat_current", 0))
                sas_mbps = to_float(stats_map.get("sas_mb", {}).get("stat_current", 0))
                
                if DEBUG:
                    print(f"DEBUG: Valores recolectados para nodo {node_name}: cpu={cpu_usage}, vdisk_total_iops={vdisk_total_iops}, mdisk_total_iops={mdisk_total_iops}, fc_iops={fc_iops}")
                
                point = Point("fs_node_performance")
                point.tag("name", node_name)
                point.field("cpu_usage_percent", cpu_usage)
                
                # Frontend
                point.field("vdisk_read_iops", vdisk_read_iops)
                point.field("vdisk_write_iops", vdisk_write_iops)
                point.field("vdisk_total_iops", vdisk_total_iops)
                point.field("vdisk_read_mbps", vdisk_read_mbps)
                point.field("vdisk_write_mbps", vdisk_write_mbps)
                point.field("vdisk_total_mbps", vdisk_total_mbps)
                point.field("vdisk_read_latency_ms", vdisk_read_latency_ms)
                point.field("vdisk_write_latency_ms", vdisk_write_latency_ms)
                
                # Backend
                point.field("mdisk_read_iops", mdisk_read_iops)
                point.field("mdisk_write_iops", mdisk_write_iops)
                point.field("mdisk_total_iops", mdisk_total_iops)
                point.field("mdisk_read_mbps", mdisk_read_mbps)
                point.field("mdisk_write_mbps", mdisk_write_mbps)
                point.field("mdisk_total_mbps", mdisk_total_mbps)
                point.field("mdisk_read_latency_ms", mdisk_read_latency_ms)
                point.field("mdisk_write_latency_ms", mdisk_write_latency_ms)
                
                # Por puerto
                point.field("fc_iops", fc_iops)
                point.field("iscsi_iops", iscsi_iops)
                point.field("sas_iops", sas_iops)
                point.field("fc_mbps", fc_mbps)
                point.field("iscsi_mbps", iscsi_mbps)
                point.field("sas_mbps", sas_mbps)
                
                point.field("status_online", 1 if node.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))
    
    return points

def collect_drive_metrics(token):
    """Recolecta estado de discos físicos."""
    points = []
    
    drives = fs_api_post(token, "lsdrive")
    if drives == "UNAUTHORIZED": return "UNAUTHORIZED"
    drives = ensure_list(drives, "lsdrive")
    
    if drives != "RATE_LIMIT" and drives and isinstance(drives, list):
        for drive in drives:
            if isinstance(drive, dict):
                if DEBUG:
                    print(f"DEBUG: Drive ID {drive.get('id')}: status={drive.get('status')}")
                
                point = Point("fs_drive")
                point.tag("id", drive.get("id", "unknown"))
                point.field("status_online", 1 if drive.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))
    
    return points

def collect_host_metrics(token):
    """Recolecta estado de hosts conectados."""
    points = []
    
    hosts = fs_api_post(token, "lshost")
    if hosts == "UNAUTHORIZED": return "UNAUTHORIZED"
    hosts = ensure_list(hosts, "lshost")
    
    if hosts != "RATE_LIMIT" and hosts and isinstance(hosts, list):
        for host in hosts:
            if isinstance(host, dict):
                if DEBUG:
                    print(f"DEBUG: Host {host.get('name')}: status={host.get('status')}")
                
                point = Point("fs_host")
                point.tag("name", host.get("name", "unknown"))
                point.field("status_online", 1 if host.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))
    
    return points

def collect_component_health_metrics(token):
    """Recolecta salud de componentes físicos (baterías, PSUs, enclosures)."""
    points = []
    
    batteries = fs_api_post(token, "lsenclosurebattery")
    if batteries == "UNAUTHORIZED": return "UNAUTHORIZED"
    batteries = ensure_list(batteries, "lsenclosurebattery")
    
    if batteries != "RATE_LIMIT" and batteries and isinstance(batteries, list):
        for bat in batteries:
            if isinstance(bat, dict):
                if DEBUG:
                    print(f"DEBUG: Battery ID {bat.get('battery_id')}: status={bat.get('status')}")
                
                point = Point("fs_battery")
                point.tag("battery_id", bat.get("battery_id", "unknown"))
                point.tag("enclosure_id", bat.get("enclosure_id", "unknown"))
                point.field("status_online", 1 if bat.get("status") == "online" else 0)
                point.field("percent_charged", to_float(bat.get("percent_charged", 0)))
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))
    
    time.sleep(0.05)
    psus = fs_api_post(token, "lsenclosurepsu")
    if psus == "UNAUTHORIZED": return "UNAUTHORIZED"
    psus = ensure_list(psus, "lsenclosurepsu")
    
    if psus != "RATE_LIMIT" and psus and isinstance(psus, list):
        for psu in psus:
            if isinstance(psu, dict):
                if DEBUG:
                    print(f"DEBUG: PSU ID {psu.get('PSU_id')}: status={psu.get('status')}")
                
                point = Point("fs_psu")
                point.tag("psu_id", psu.get("PSU_id", "unknown"))
                point.tag("enclosure_id", psu.get("enclosure_id", "unknown"))
                point.field("status_online", 1 if psu.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))

    time.sleep(0.05)
    enclosures = fs_api_post(token, "lsenclosure")
    if enclosures == "UNAUTHORIZED": return "UNAUTHORIZED"
    enclosures = ensure_list(enclosures, "lsenclosure")
    
    if enclosures != "RATE_LIMIT" and enclosures and isinstance(enclosures, list):
        for enc in enclosures:
            if isinstance(enc, dict):
                if DEBUG:
                    print(f"DEBUG: Enclosure ID {enc.get('id')}: status={enc.get('status')}")
                
                point = Point("fs_enclosure")
                point.tag("id", enc.get("id", "unknown"))
                point.field("status_online", 1 if enc.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))

    return points

def collect_port_metrics(token):
    """Recolecta métricas de puertos de red."""
    points = []
    
    fc_ports = fs_api_post(token, "lsportfc")
    if fc_ports == "UNAUTHORIZED": return "UNAUTHORIZED"
    fc_ports = ensure_list(fc_ports, "lsportfc")
    
    if fc_ports != "RATE_LIMIT" and fc_ports and isinstance(fc_ports, list):
        for port in fc_ports:
            if isinstance(port, dict):
                speed = to_float(port.get("port_speed"))
                if DEBUG:
                    print(f"DEBUG: FC Port {port.get('id')} on {port.get('node_name')}: status={port.get('status')}, speed={speed}")
                
                point = Point("fs_port_fc")
                point.tag("node_name", port.get("node_name", "unknown"))
                point.tag("port_id", port.get("id", "unknown"))
                point.field("status", 1 if port.get("status") == "active" else 0)
                point.field("speed_gbps", speed)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))

    time.sleep(0.05)
    eth_ports = fs_api_post(token, "lsportethernet")
    if eth_ports == "UNAUTHORIZED": return "UNAUTHORIZED"
    eth_ports = ensure_list(eth_ports, "lsportethernet")
    
    if eth_ports != "RATE_LIMIT" and eth_ports and isinstance(eth_ports, list):
        for port in eth_ports:
            if isinstance(port, dict):
                speed = to_float(port.get("speed"))
                if DEBUG:
                    print(f"DEBUG: Ethernet Port {port.get('port_id')} on {port.get('node_name')}: status={port.get('link_state')}, speed={speed}")
                
                point = Point("fs_port_ethernet")
                point.tag("node_name", port.get("node_name", "unknown"))
                point.tag("port_id", port.get("port_id", "unknown"))
                point.field("status", 1 if port.get("link_state") == "active" else 0)
                point.field("speed_mbps", speed)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))

    return points

def collect_component_status_metrics(token):
    """Recolecta estado de componentes físicos (discos, baterías, PSUs) para Grafana."""
    points = []
    
    drives = fs_api_post(token, "lsdrive")
    if drives == "UNAUTHORIZED": return "UNAUTHORIZED"
    drives = ensure_list(drives, "lsdrive")
    
    if drives != "RATE_LIMIT" and drives and isinstance(drives, list):
        for drive in drives:
            if isinstance(drive, dict):
                if DEBUG:
                    print(f"DEBUG: Drive ID {drive.get('id')}: status={drive.get('status')}, enclosure_id={drive.get('enclosure_id')}, slot_id={drive.get('slot_id')}")
                
                point = Point("fs_component_status")
                point.tag("component_type", "discos")
                point.tag("component_id", drive.get("id", "unknown"))
                point.tag("enclosure_id", drive.get("enclosure_id", "unknown"))
                point.tag("slot_id", drive.get("slot_id", "unknown"))
                point.field("status_online", 1 if drive.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))

    time.sleep(0.05)
    batteries = fs_api_post(token, "lsenclosurebattery")
    if batteries == "UNAUTHORIZED": return "UNAUTHORIZED"
    batteries = ensure_list(batteries, "lsenclosurebattery")
    
    if batteries != "RATE_LIMIT" and batteries and isinstance(batteries, list):
        for bat in batteries:
            if isinstance(bat, dict):
                if DEBUG:
                    print(f"DEBUG: Battery ID {bat.get('battery_id')}: status={bat.get('status')}, enclosure_id={bat.get('enclosure_id')}")
                
                point = Point("fs_component_status")
                point.tag("component_type", "baterias")
                point.tag("component_id", bat.get("battery_id", "unknown"))
                point.tag("enclosure_id", bat.get("enclosure_id", "unknown"))
                point.field("status_online", 1 if bat.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))

    time.sleep(0.05)
    psus = fs_api_post(token, "lsenclosurepsu")
    if psus == "UNAUTHORIZED": return "UNAUTHORIZED"
    psus = ensure_list(psus, "lsenclosurepsu")
    
    if psus != "RATE_LIMIT" and psus and isinstance(psus, list):
        for psu in psus:
            if isinstance(psu, dict):
                if DEBUG:
                    print(f"DEBUG: PSU ID {psu.get('PSU_id')}: status={psu.get('status')}, enclosure_id={psu.get('enclosure_id')}")
                
                point = Point("fs_component_status")
                point.tag("component_type", "psus")
                point.tag("component_id", psu.get("PSU_id", "unknown"))
                point.tag("enclosure_id", psu.get("enclosure_id", "unknown"))
                point.field("status_online", 1 if psu.get("status") == "online" else 0)
                points.append(point.time(datetime.utcnow(), WritePrecision.NS))

    return points

# ==============================================================================
# FUNCIÓN PRINCIPAL
# ==============================================================================

def main():
    collection_tasks = {
        "Sistema y Rendimiento Global": collect_system_metrics,
        "Pools (Capacidad)": collect_pool_metrics,
        "Arrays RAID (Estado)": collect_array_metrics,
        "Volúmenes (Capacidad)": collect_volume_capacity_metrics,
        "Nodos y Rendimiento por Nodo (CPU)": collect_node_metrics,
        "Discos Físicos (Estado)": collect_drive_metrics,
        "Hosts Conectados (Estado)": collect_host_metrics,
        "Salud de Componentes (Baterías, PSUs)": collect_component_health_metrics,
        "Puertos de Red (Estado)": collect_port_metrics,
        "Estado de Componentes Físicos": collect_component_status_metrics
    }
    
    token = None
    last_successful_write_time = time.time()

    while True:
        cycle_start_time = time.time()
        print(f"\n{'='*80}")
        print(f"{datetime.now()} --- INICIANDO CICLO DE RECOLECCIÓN ---")
        print(f"{'='*80}")

        if not token:
            if DEBUG:
                print("DEBUG: No hay token, obteniendo uno nuevo...")
            token = get_fs_token()
            if not token:
                print(f"⚠️ No se pudo obtener token. Reintentando en {LOOP_INTERVAL_SECONDS}s...")
                time.sleep(LOOP_INTERVAL_SECONDS)
                continue
            else:
                print("✅ Nuevo token obtenido.")

        all_points = []
        token_expired_during_collection = False

        for name, task in collection_tasks.items():
            task_start_time = time.time()
            if DEBUG:
                print(f"\n🔄 Ejecutando: '{name}'...")

            result = task(token)

            task_elapsed = time.time() - task_start_time

            if result == "UNAUTHORIZED":
                print(f"   🔐 Token expirado en '{name}'.")
                token = None
                token_expired_during_collection = True
                break
            elif result == "RATE_LIMIT":
                print(f"   ⏳ Rate limit en '{name}'.")
            elif isinstance(result, list):
                if result:
                    all_points.extend(result)
                    print(f"   ✅ Obtenidos {len(result)} puntos de '{name}' ({task_elapsed:.2f}s)")
            elif result is None:
                print(f"   ⚠️ Tarea '{name}' falló o sin datos JSON válidos.")
            else:
                print(f"   ❌ Respuesta inesperada de '{name}': {type(result)}")

        if token_expired_during_collection:
            print("\n--- Token expirado durante recolección, saltando escritura ---")
        elif all_points:
            print(f"\n📊 Intentando escribir {len(all_points)} puntos en InfluxDB...")
            if DEBUG:
                print("DEBUG: Puntos a escribir (primeros 5):")
                for p in all_points[:5]:
                    print(p.to_line_protocol())
            try:
                if time.time() - last_successful_write_time > 300:
                    print(f"⚠️ >5 min sin escribir en InfluxDB. Verificar conexión/estado.")

                with InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG, timeout=20_000) as client:
                    write_api = client.write_api(write_options=SYNCHRONOUS)
                    write_api.write(bucket=INFLUX_BUCKET, org=INFLUX_ORG, record=all_points)
                print(f"✅ Se enviaron {len(all_points)} puntos a InfluxDB correctamente.")
                last_successful_write_time = time.time()
            except Exception as e:
                print(f"❌ Error al escribir en InfluxDB ({type(e).__name__}): {e}")
                if DEBUG:
                    print("   └─ Detalles de error: ", str(e))
                    print("   └─ Puntos intentados (muestra): ", [p.to_line_protocol() for p in all_points[:3]])
                print("   └─ Forzando renovación de token de FS.")
                token = None
        else:
            print(f"   ℹ️ No se recopilaron puntos válidos en este ciclo.")

        elapsed_time = time.time() - cycle_start_time
        wait_time = max(0.1, LOOP_INTERVAL_SECONDS - elapsed_time)
        print(f"\n⏱️ Ciclo completado en {elapsed_time:.2f}s. Esperando {wait_time:.2f}s...")
        time.sleep(wait_time)

if __name__ == "__main__":
    main()