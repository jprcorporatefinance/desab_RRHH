"""Integración con ARCA (ex AFIP) — punto de conexión preparado.

Cuando esté la API/credenciales (certificado y clave del CUIT de DESAB para los web services, o el servicio
intermedio que se use), se completan estos métodos. Hasta entonces, el sistema genera los archivos para
subir a mano (Libro de Sueldos Digital, datos F.931) y lo informa en la pantalla de Integraciones.

Servicios previstos:
- padron: validar CUIL y datos de la persona al dar de alta un legajo;
- simplificacion_registral: alta y baja temprana (Mi Simplificación);
- libro_sueldos_digital: envío del archivo LSD y consulta del F.931 generado;
- siradig: descarga de las deducciones de Ganancias que cargan los empleados (F.572 web).
"""
import os


class ArcaNoConfigurada(RuntimeError):
    pass


class ArcaCliente:
    SERVICIOS = ("padron", "simplificacion_registral", "libro_sueldos_digital", "siradig")

    def __init__(self):
        self.base_url = os.getenv("ARCA_API_URL")
        self.token = os.getenv("ARCA_API_TOKEN")
        self.cert = os.getenv("ARCA_CERT_PATH")
        self.key = os.getenv("ARCA_KEY_PATH")

    @property
    def configurada(self) -> bool:
        return bool(self.base_url and (self.token or (self.cert and self.key)))

    def estado(self) -> dict:
        return {"configurada": self.configurada, "servicios": list(self.SERVICIOS),
                "modo": "api" if self.configurada else "archivos (carga manual en ARCA)"}

    def _pendiente(self, servicio: str):
        raise ArcaNoConfigurada(f"Servicio ARCA '{servicio}' pendiente: falta la API (ARCA_API_URL y credenciales).")

    def consultar_padron(self, cuil: str) -> dict:
        self._pendiente("padron")

    def alta_temprana(self, datos: dict) -> dict:
        self._pendiente("simplificacion_registral")

    def enviar_lsd(self, contenido: bytes, periodo: str) -> dict:
        self._pendiente("libro_sueldos_digital")

    def deducciones_siradig(self, cuil: str, anio: int) -> dict:
        self._pendiente("siradig")
