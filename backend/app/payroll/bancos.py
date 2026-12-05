"""Archivo de pago de haberes para cada banco y conciliación contra lo efectivamente acreditado.

Los formatos son plantillas de datos (parámetro `bancos`), no código: cuando un banco cambia su diseño, se
edita la plantilla. DESAB paga hoy los sueldos desde Banco Galicia cuenta 303-0 (Villegas): es lo que muestra
Clarion en los asientos de pago de remuneraciones del ejercicio 25/26. La plantilla de Galicia debe validarse
con el instructivo de "Pago de haberes" de Galicia Office que entregue el oficial de cuenta.

Campos disponibles en una plantilla: cuil, cbu, nombre, legajo, importe (con punto), importe_centavos,
fecha_pago (AAAAMMDD), cuit_empresa, cantidad, total_centavos, total, referencia, o un valor fijo.
"""
import csv
import io
import re
from datetime import timedelta
from decimal import Decimal

from ..config import settings
from ..models import Liquidacion

PLANTILLAS = {
    "galicia": {
        "nombre": "Banco Galicia – Galicia Office, pago de haberes (cta. 303-0 Villegas)",
        "formato": "ancho_fijo",
        "extension": "txt",
        "encabezado": [{"valor": "H"}, {"campo": "cuit_empresa", "ancho": 11, "relleno": "0", "alinear": "der"},
                       {"campo": "fecha_pago", "ancho": 8}, {"campo": "cantidad", "ancho": 6, "relleno": "0", "alinear": "der"},
                       {"campo": "total_centavos", "ancho": 15, "relleno": "0", "alinear": "der"}],
        "detalle": [{"valor": "D"}, {"campo": "cbu", "ancho": 22, "relleno": "0", "alinear": "der"},
                    {"campo": "cuil", "ancho": 11, "relleno": "0", "alinear": "der"},
                    {"campo": "importe_centavos", "ancho": 15, "relleno": "0", "alinear": "der"},
                    {"campo": "nombre", "ancho": 30}, {"campo": "referencia", "ancho": 15}],
        "pie": [],
        "validado": False,
    },
    "interbanking": {
        "nombre": "Interbanking – transferencias de haberes (CSV)",
        "formato": "csv", "separador": ";", "extension": "csv", "con_titulos": True,
        "detalle": [{"campo": "cbu"}, {"campo": "cuil"}, {"campo": "nombre"}, {"campo": "importe"},
                    {"campo": "referencia"}],
        "validado": False,
    },
    "generico": {
        "nombre": "Genérico CSV (CUIL; CBU; nombre; importe)",
        "formato": "csv", "separador": ";", "extension": "csv", "con_titulos": True,
        "detalle": [{"campo": "cuil"}, {"campo": "cbu"}, {"campo": "nombre"}, {"campo": "importe"},
                    {"campo": "legajo"}],
        "validado": True,
    },
}


def _celda(defn: dict, datos: dict) -> str:
    v = str(defn["valor"]) if "valor" in defn else str(datos.get(defn["campo"], ""))
    ancho = defn.get("ancho")
    if not ancho:
        return v
    v = v[:ancho] if defn.get("alinear") != "der" else v[-ancho:]
    return v.rjust(ancho, defn.get("relleno", " ")) if defn.get("alinear") == "der" else v.ljust(ancho, defn.get("relleno", " "))


def _sin_acentos(t: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().upper()


def generar_archivo(liq: Liquidacion, plantilla: dict) -> tuple[bytes, list[str]]:
    avisos = []
    pagables = [r for r in liq.recibos if Decimal(r.neto) > 0]
    total = sum((Decimal(r.neto) for r in pagables), Decimal(0))
    comunes = {"cuit_empresa": settings.empleador_cuit, "fecha_pago": liq.fecha_pago.strftime("%Y%m%d") if liq.fecha_pago else "",
               "cantidad": len(pagables), "total_centavos": int(total * 100), "total": f"{total:.2f}",
               "referencia": f"HABERES {liq.periodo}"}
    filas = []
    for r in sorted(pagables, key=lambda x: x.snapshot["legajo"]):
        cbu = re.sub(r"\D", "", r.snapshot.get("cbu", ""))
        if len(cbu) != 22:
            avisos.append(f"Legajo {r.snapshot['legajo']} ({r.snapshot['nombre']}): CBU inválido o faltante")
        filas.append({**comunes, "cuil": r.snapshot["cuil"], "cbu": cbu, "nombre": _sin_acentos(r.snapshot["nombre"]),
                      "legajo": r.snapshot["legajo"], "importe": f"{Decimal(r.neto):.2f}",
                      "importe_centavos": int(Decimal(r.neto) * 100)})
    if plantilla["formato"] == "csv":
        out = io.StringIO()
        w = csv.writer(out, delimiter=plantilla.get("separador", ";"))
        if plantilla.get("con_titulos"):
            w.writerow([d.get("campo", "") for d in plantilla["detalle"]])
        for f in filas:
            w.writerow([_celda(d, f) for d in plantilla["detalle"]])
        texto = out.getvalue()
    else:
        lineas = []
        if plantilla.get("encabezado"):
            lineas.append("".join(_celda(d, comunes) for d in plantilla["encabezado"]))
        lineas += ["".join(_celda(d, f) for d in plantilla["detalle"]) for f in filas]
        if plantilla.get("pie"):
            lineas.append("".join(_celda(d, comunes) for d in plantilla["pie"]))
        texto = "\r\n".join(lineas) + "\r\n"
    if not plantilla.get("validado"):
        avisos.append("Plantilla del banco sin validar: probar con un archivo de prueba antes del primer pago real.")
    return texto.encode("latin-1", errors="replace"), avisos


# ---------------------------------------------------------------- conciliación

_IMP = re.compile(r"-?\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})|-?\d+(?:[.,]\d{2})")


def _a_decimal(t: str) -> Decimal:
    t = t.strip()
    if re.search(r",\d{2}$", t):
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", "")
    return Decimal(t)


def leer_movimientos(contenido: bytes) -> list[dict]:
    """Lee un extracto o rendición del banco (CSV/TXT): por renglón toma CBU (22 dígitos) o CUIL (11 dígitos)
    y el importe. Los renglones sin identificación se guardan igual para detectar el débito total."""
    texto = contenido.decode("utf-8", errors="ignore") or contenido.decode("latin-1", errors="ignore")
    movs = []
    for linea in texto.splitlines():
        digitos = re.findall(r"(?<!\d)\d{22}(?!\d)|(?<!\d)\d{2}-?\d{8}-?\d(?!\d)", linea)
        importes = _IMP.findall(linea.replace(" ", ""))
        if not importes:
            continue
        cbu = next((d for d in digitos if len(re.sub(r"\D", "", d)) == 22), None)
        cuil = next((re.sub(r"\D", "", d) for d in digitos if len(re.sub(r"\D", "", d)) == 11), None)
        rechazado = bool(re.search(r"rechaz|devuel|error|invalid", linea, re.I))
        movs.append({"cbu": cbu, "cuil": cuil, "importe": str(abs(_a_decimal(importes[-1]))), "rechazado": rechazado,
                     "texto": linea.strip()[:160]})
    return movs


def conciliar(liq: Liquidacion, movimientos: list[dict]) -> dict:
    esperado = {}
    for r in liq.recibos:
        if Decimal(r.neto) > 0:
            esperado[r.snapshot["cuil"]] = {"cuil": r.snapshot["cuil"], "cbu": re.sub(r"\D", "", r.snapshot.get("cbu", "")),
                                            "nombre": r.snapshot["nombre"], "legajo": r.snapshot["legajo"],
                                            "liquidado": Decimal(r.neto)}
    por_cbu = {v["cbu"]: k for k, v in esperado.items() if v["cbu"]}
    pagado: dict[str, Decimal] = {}
    rechazos: set[str] = set()
    sin_identificar = []
    for m in movimientos:
        clave = m["cuil"] if m["cuil"] in esperado else por_cbu.get(m["cbu"] or "")
        if clave is None:
            if m["cbu"] or m["cuil"]:
                sin_identificar.append(m)
            continue
        if m["rechazado"]:
            rechazos.add(clave)
            continue
        pagado[clave] = pagado.get(clave, Decimal(0)) + Decimal(m["importe"])
    detalle, difs = [], 0
    for k, e in sorted(esperado.items(), key=lambda x: x[1]["legajo"]):
        p = pagado.get(k, Decimal(0))
        estado = "ok" if p == e["liquidado"] else ("rechazado" if k in rechazos else ("no_pagado" if p == 0 else "diferencia"))
        difs += estado != "ok"
        detalle.append({**{x: e[x] for x in ("legajo", "nombre", "cuil", "cbu")}, "liquidado": str(e["liquidado"]),
                        "pagado": str(p), "diferencia": str(p - e["liquidado"]), "estado": estado})
    for m in sin_identificar:
        difs += 1
        detalle.append({"legajo": "", "nombre": "Pago no liquidado", "cuil": m["cuil"] or "", "cbu": m["cbu"] or "",
                        "liquidado": "0", "pagado": m["importe"], "diferencia": m["importe"], "estado": "pagado_sin_liquidar"})
    total_liq = sum((e["liquidado"] for e in esperado.values()), Decimal(0))
    total_pag = sum(pagado.values(), Decimal(0)) + sum((Decimal(m["importe"]) for m in sin_identificar), Decimal(0))
    return {"total_liquidado": total_liq, "total_pagado": total_pag, "diferencias": difs, "detalle": detalle}


def movimientos_clarion(liq: Liquidacion, id_banco: int, id_cta: int) -> list[dict] | None:
    """Lee de Clarion (sólo lectura) las transferencias de la cuenta de sueldos alrededor de la fecha de pago."""
    from ..integraciones import clarion
    if not clarion.configurado() or not liq.fecha_pago:
        return None
    filas = clarion.consultar(
        "SELECT CBU_Destino, Importe, Fecha FROM ban_ctas_mov WHERE IdBanco=%s AND IdBan_Cta=%s "
        "AND Fecha BETWEEN %s AND %s AND IdStatus<>0",
        (id_banco, id_cta, liq.fecha_pago - timedelta(days=3), liq.fecha_pago + timedelta(days=7)))
    return [{"cbu": re.sub(r"\D", "", c or "") or None, "cuil": None, "importe": str(abs(Decimal(i))),
             "rechazado": False, "texto": f"Clarion {f}"} for c, i, f in filas]
