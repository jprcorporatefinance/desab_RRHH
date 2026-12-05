"""Agente de red de sucursal: informa cada 5 minutos qué celulares registrados están conectados al Wi-Fi.

Corre en un equipo de la sucursal (o en el servidor, si consulta los routers por la red). Fuentes posibles:
  - RADIUS (Wi-Fi corporativo 802.1X con usuario por persona): RECOMENDADO, no depende de la MAC.
  - MikroTik: /interface wireless registration-table o /ip dhcp-server lease (API REST de RouterOS 7).
  - UniFi: /api/s/default/stat/sta del controlador.
  - Archivo de leases DHCP (dnsmasq/isc-dhcp).
Los celulares modernos usan MAC privada por red: es estable para la misma red (Wi-Fi de DESAB), así que se
registra una vez por persona. Configurar: RRHH_URL, AGENTE_TOKEN (lo da la app al crear el agente) y FUENTE.

    python agente_red.py           # bucle cada 5 minutos
"""
import json
import os
import re
import time
import urllib.request

RRHH_URL = os.getenv("RRHH_URL", "https://rrhh.desab.com.ar")
TOKEN = os.environ["AGENTE_TOKEN"]
FUENTE = os.getenv("FUENTE", "leases")  # leases / mikrotik / unifi / radius
INTERVALO = int(os.getenv("INTERVALO_S", "300"))


def desde_leases(ruta=os.getenv("LEASES", "/var/lib/misc/dnsmasq.leases")):
    with open(ruta) as f:
        return [l.split()[1].lower() for l in f if l.strip()]


def desde_mikrotik():
    url = os.environ["MIKROTIK_URL"] + "/rest/interface/wireless/registration-table"
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Basic " + os.environ["MIKROTIK_BASIC"])
    with urllib.request.urlopen(req, timeout=20) as r:
        return [x["mac-address"].lower() for x in json.load(r)]


def desde_unifi():
    raise NotImplementedError("Completar con el controlador UniFi de la sucursal (stat/sta)")


def desde_radius(ruta=os.getenv("RADIUS_DETALLE", "/var/log/freeradius/radacct/activos.txt")):
    """Archivo con un usuario conectado por renglón, generado desde la tabla de sesiones activas de RADIUS."""
    with open(ruta) as f:
        return [re.sub(r"\s", "", l).lower() for l in f if l.strip()]


FUENTES = {"leases": desde_leases, "mikrotik": desde_mikrotik, "unifi": desde_unifi, "radius": desde_radius}


def enviar(ids):
    datos = json.dumps({"identificadores": ids}).encode()
    req = urllib.request.Request(RRHH_URL + "/api/asistencia/red/conectados", data=datos, method="POST",
                                 headers={"Content-Type": "application/json", "X-Agente-Token": TOKEN})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


if __name__ == "__main__":
    while True:
        try:
            print(time.strftime("%H:%M"), enviar(FUENTES[FUENTE]()))
        except Exception as e:  # sigue intentando
            print("error:", e)
        time.sleep(INTERVALO)
