"""Registración en Clarion de las propuestas aprobadas por Contabilidad.

PREPARADO PARA SISTEMAS (Patricio): la registración automática necesita un canal de escritura que hoy no
existe (la conexión actual es de sólo lectura, y así debe seguir para todo lo demás). Opciones, de más a
menos recomendada:
  1. "importacion": se genera el archivo de asiento en el formato de importación de Clarion y Sistemas lo
     importa con la herramienta del proveedor; luego se informa acá el N° de asiento (registro manual asistido).
  2. "api": el proveedor de Clarion expone un servicio para crear asientos; se completa `_registrar_api`.
  3. "sql": un usuario MySQL distinto, con permiso de INSERT sólo sobre asientos/asientos_items, y un
     procedimiento almacenado del proveedor que numere el asiento. Nunca INSERT directo sin el proveedor.
Variables: CLARION_REGISTRO_MODO=importacion|api|sql, CLARION_REGISTRO_URL / CLARION_REGISTRO_DSN.
Checklist de validación (Patricio + Antonela) antes de habilitar api/sql:
  [ ] asiento de prueba en una base de test de Clarion, con numeración y ejercicio correctos;
  [ ] el asiento balancea y las cuentas existen y son imputables;
  [ ] idempotencia: la misma propuesta no se registra dos veces (se usa su sha256 como referencia);
  [ ] el N° de asiento vuelve y queda guardado en la propuesta;
  [ ] reversa documentada (contraasiento) si hubo error.
"""
import csv
import io
import os

MODO = os.getenv("CLARION_REGISTRO_MODO", "importacion")


class RegistroNoHabilitado(RuntimeError):
    pass


def archivo_importacion(propuesta) -> bytes:
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["referencia", "fecha", "cuenta", "debe", "haber", "detalle"])
    for l in propuesta.lineas:
        w.writerow([propuesta.sha256[:16], propuesta.fecha.isoformat() if propuesta.fecha else "", l["cuenta"],
                    l["debe"], l["haber"], l["detalle"]])
    return out.getvalue().encode("utf-8")


def registrar(propuesta) -> str:
    """Devuelve el N° de asiento de Clarion. En modo 'importacion' no registra: lo hace Sistemas a mano."""
    if MODO == "api":
        return _registrar_api(propuesta)
    if MODO == "sql":
        return _registrar_sql(propuesta)
    raise RegistroNoHabilitado("Registración automática no habilitada: descargue el archivo de importación, "
                               "impórtelo en Clarion e informe el N° de asiento.")


def _registrar_api(propuesta) -> str:  # a completar por Sistemas con el servicio del proveedor
    raise RegistroNoHabilitado("Modo api pendiente de implementar por Sistemas (ver checklist en este archivo).")


def _registrar_sql(propuesta) -> str:  # a completar por Sistemas con el procedimiento del proveedor
    raise RegistroNoHabilitado("Modo sql pendiente de implementar por Sistemas (ver checklist en este archivo).")
