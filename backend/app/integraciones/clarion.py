"""Integración con Clarion (ERP de DESAB, MySQL) — SÓLO LECTURA.

Se configura con CLARION_DSN=mysql://usuario:clave@host:3306/gestion (el mismo usuario de sólo lectura que
usa el MCP). Las consultas están en el parámetro `clarion_consultas`, así se ajustan sin tocar código.

Qué trae de Clarion:
- sucursales (nombre e IdSucursal, que es la clave común con este sistema);
- margen bruto por sucursal y mes, para medir costo laboral / margen contra el objetivo de 11%;
- actividad por usuario (operaciones registradas por día), para productividad y controles cruzados;
- transferencias de la cuenta de sueldos (Galicia 303-0), para conciliar el pago.
Qué le devuelve a Clarion: el asiento de sueldos en CSV (Clarion no se escribe desde acá).
"""
from contextlib import contextmanager
from datetime import date
from urllib.parse import unquote, urlparse

from ..config import settings

CONSULTAS = {
    "sucursales": "SELECT IdSucursal, Descripcion FROM sucursales WHERE IdEmpresa = 1",
    "margen_bruto": (
        "SELECT IdSucursal, ROUND(SUM(CASE WHEN Tipo_Mov = 'NC' THEN -1 ELSE 1 END * (Precio - Costo) * Cantidad "
        "* IF(CotizacionM2 > 0, CotizacionM2, 1)), 2) AS margen FROM cbtesitems "
        "WHERE Fecha >= %(desde)s AND Fecha < %(hasta)s AND Tipo_Mov IN ('FC', 'NC') AND IdStatus <> 0 "
        "GROUP BY IdSucursal"),
    "usuarios": "SELECT * FROM seg_user",
}
AVISO_MARGEN = ("Consulta de margen por sucursal a validar con Contabilidad (precio y costo unitarios de cbtesitems "
                "por la cotización del comprobante). Debe coincidir con el margen del balance por negocio.")


def configurado() -> bool:
    return bool(settings.clarion_dsn)


@contextmanager
def conexion():
    import pymysql
    u = urlparse(settings.clarion_dsn)
    con = pymysql.connect(host=u.hostname, port=u.port or 3306, user=unquote(u.username or ""),
                          password=unquote(u.password or ""), database=u.path.lstrip("/"), connect_timeout=10,
                          read_timeout=180, charset="utf8mb4", autocommit=True)
    try:
        with con.cursor() as cur:  # garantía adicional: la sesión no puede escribir
            cur.execute("SET SESSION TRANSACTION READ ONLY")
        yield con
    finally:
        con.close()


def consultar(sql: str, params=None) -> list[tuple]:
    if not configurado():
        raise RuntimeError("Clarion no configurado (CLARION_DSN)")
    with conexion() as con, con.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def estado() -> dict:
    if not configurado():
        return {"configurado": False}
    try:
        fila = consultar("SELECT NOW(), VERSION()")[0]
        return {"configurado": True, "conectado": True, "hora_servidor": str(fila[0]), "version": fila[1]}
    except Exception as e:  # noqa: BLE001 - se informa el motivo
        return {"configurado": True, "conectado": False, "error": str(e)[:200]}


def sucursales(consultas: dict) -> list[dict]:
    return [{"id": int(i), "nombre": (d or "").strip()} for i, d in consultar(consultas.get("sucursales", CONSULTAS["sucursales"]))]


def margen_bruto(consultas: dict, periodo: str) -> dict[str, str]:
    anio, mes = map(int, periodo.split("-"))
    desde = date(anio, mes, 1)
    hasta = date(anio + (mes == 12), 1 if mes == 12 else mes + 1, 1)
    filas = consultar(consultas.get("margen_bruto", CONSULTAS["margen_bruto"]), {"desde": desde, "hasta": hasta})
    return {str(int(s)): str(m) for s, m in filas if m is not None}


# ---------------------------------------------------------------- vendedores

_VENTAS = ("FROM cbtesitems i JOIN cbtes c ON c.IdTransaccion = i.IdTransaccion "
           "WHERE i.IdVendedor = %(v)s AND i.Tipo_Mov IN ('FC', 'NC') AND i.IdStatus <> 0 ")
_SIGNO = "CASE WHEN i.Tipo_Mov = 'NC' THEN -1 ELSE 1 END"
_COT = "IF(i.CotizacionM2 > 0, i.CotizacionM2, 1)"


def _desplazar(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    return date(d.year + m // 12, m % 12 + 1, 1)


def metricas_vendedor(vendedor_id: int, periodo: str) -> dict:
    """Ventas, margen y cartera de clientes de un vendedor en el mes.

    nuevos: compraron este mes y no le habían comprado a DESAB en los 12 meses anteriores.
    retenidos: le compraron al vendedor en los 12 meses anteriores y volvieron a comprar este mes.
    perdidos: le compraron en los 12 meses anteriores al trimestre y no compraron en el último trimestre.
    """
    anio, mes = map(int, periodo.split("-"))
    ini = date(anio, mes, 1)
    fin = _desplazar(ini, 1)
    hace12, tri = _desplazar(ini, -12), _desplazar(ini, -2)
    p = {"v": vendedor_id, "ini": ini, "fin": fin, "hace12": hace12, "tri": tri, "tri12": _desplazar(tri, -12)}
    tot = consultar(f"SELECT ROUND(SUM({_SIGNO} * i.Precio * i.Cantidad * {_COT}), 2), "
                    f"ROUND(SUM({_SIGNO} * (i.Precio - i.Costo) * i.Cantidad * {_COT}), 2), "
                    f"COUNT(DISTINCT i.IdTransaccion), COUNT(DISTINCT c.IdCliente) "
                    + _VENTAS + "AND i.Fecha >= %(ini)s AND i.Fecha < %(fin)s", p)[0]
    del_mes = {r[0] for r in consultar("SELECT DISTINCT c.IdCliente " + _VENTAS + "AND i.Fecha >= %(ini)s AND i.Fecha < %(fin)s", p)}
    previos_vend = {r[0] for r in consultar("SELECT DISTINCT c.IdCliente " + _VENTAS + "AND i.Fecha >= %(hace12)s AND i.Fecha < %(ini)s", p)}
    previos_todos = {r[0] for r in consultar(
        "SELECT DISTINCT c.IdCliente FROM cbtes c JOIN cbtesitems i ON i.IdTransaccion = c.IdTransaccion "
        "WHERE i.Tipo_Mov = 'FC' AND i.IdStatus <> 0 AND i.Fecha >= %(hace12)s AND i.Fecha < %(ini)s", p)}
    base_perd = {r[0] for r in consultar("SELECT DISTINCT c.IdCliente " + _VENTAS + "AND i.Fecha >= %(tri12)s AND i.Fecha < %(tri)s", p)}
    trimestre = {r[0] for r in consultar(
        "SELECT DISTINCT c.IdCliente FROM cbtes c JOIN cbtesitems i ON i.IdTransaccion = c.IdTransaccion "
        "WHERE i.Tipo_Mov = 'FC' AND i.IdStatus <> 0 AND i.Fecha >= %(tri)s AND i.Fecha < %(fin)s", p)}
    ventas, margen = float(tot[0] or 0), float(tot[1] or 0)
    retenidos = len(del_mes & previos_vend)
    return {"ventas": round(ventas, 2), "margen": round(margen, 2),
            "margen_pct": round(100 * margen / ventas, 2) if ventas else None, "comprobantes": int(tot[2] or 0),
            "clientes_activos": len(del_mes), "clientes_nuevos": len(del_mes - previos_todos),
            "clientes_retenidos": retenidos, "clientes_perdidos": len(base_perd - trimestre),
            "retencion_pct": round(100 * retenidos / len(previos_vend), 1) if previos_vend else None,
            "cartera_12m": len(previos_vend)}
