"""Archivos de salida de una liquidación.

- Libro de Sueldos Digital (ARCA): registros 01, 02 y 03 de ancho fijo. Los códigos de concepto son los
  internos de DESAB; se asocian una única vez a los conceptos de ARCA en el aplicativo LSD.
  El diseño de registro está centralizado en LAYOUT_LSD para ajustarlo si ARCA publica una nueva versión.
  ANTES DEL PRIMER ENVÍO: validar el archivo con el diseño de registro vigente y con el contador.
- Datos para el F.931 (control), pago bancario, asiento contable para Clarion, sindicatos,
  retenciones de Ganancias y nómina para la ART.
"""
import csv
import io
import zipfile
from collections import defaultdict
from decimal import Decimal

from ..config import settings
from ..models import Liquidacion

LAYOUT_LSD = {
    "01": [("tipo", 2), ("cuit", 11), ("envio", 2), ("periodo", 6), ("tipo_liq", 1), ("numero", 5),
           ("dias_base", 2), ("cantidad", 6)],
    "02": [("tipo", 2), ("cuil", 11), ("legajo", 10), ("dependencia", 50), ("cbu", 22), ("dias_tope", 3),
           ("fecha_pago", 8), ("fecha_rubrica", 8), ("forma_pago", 1)],
    "03": [("tipo", 2), ("cuil", 11), ("concepto", 10), ("cantidad", 5), ("unidades", 1), ("importe", 15),
           ("debito_credito", 1), ("periodo_ajuste", 6)],
}
_NUMERICOS = {"cuit", "cuil", "periodo", "numero", "dias_base", "cantidad", "dias_tope", "fecha_pago", "importe"}
_UNIDADES = {"días": "D", "horas": "H", "%": "P", "años": "A"}


def _campo(nombre: str, valor, ancho: int) -> str:
    v = "" if valor is None else str(valor)
    if nombre in _NUMERICOS:
        return v.rjust(ancho, "0")[-ancho:]
    return v[:ancho].ljust(ancho)


def _registro(tipo: str, **valores) -> str:
    return "".join(_campo(n, valores.get(n, tipo if n == "tipo" else ""), w) for n, w in LAYOUT_LSD[tipo])


def _centavos(x) -> int:
    return int((Decimal(str(x)) * 100).to_integral_value())


def libro_sueldos_digital(liq: Liquidacion) -> str:
    periodo = liq.periodo.replace("-", "")
    lineas = [_registro("01", cuit=settings.empleador_cuit, envio="SJ", periodo=periodo,
                        tipo_liq="S" if liq.tipo == "SAC" else "M", numero=liq.numero, dias_base=30,
                        cantidad=len(liq.recibos))]
    fecha_pago = liq.fecha_pago.strftime("%Y%m%d") if liq.fecha_pago else ""
    for r in sorted(liq.recibos, key=lambda x: x.snapshot["legajo"]):
        s = r.snapshot
        lineas.append(_registro("02", cuil=s["cuil"], legajo=s["legajo"], dependencia=s.get("sucursal", ""),
                                cbu=s.get("cbu", ""), dias_tope=30, fecha_pago=fecha_pago, forma_pago="3"))
        for l in r.lineas:
            if l["tipo"] == "INFO":
                continue
            imp = Decimal(l["importe"])
            debito = l["tipo"] == "DESC" or imp < 0
            cant = Decimal(l["cantidad"]) if l["cantidad"] else Decimal(0)
            lineas.append(_registro("03", cuil=s["cuil"], concepto=l["codigo"], cantidad=_centavos(cant) // 1,
                                    unidades=_UNIDADES.get(l["unidad"], ""), importe=_centavos(abs(imp)),
                                    debito_credito="D" if debito else "C"))
    return "\r\n".join(lineas) + "\r\n"


def _csv(filas: list[dict]) -> str:
    if not filas:
        return ""
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=list(filas[0].keys()), delimiter=";")
    w.writeheader()
    w.writerows(filas)
    return out.getvalue()


def _suma(r, codigos: tuple[str, ...]) -> Decimal:
    return sum((Decimal(l["importe"]) for l in r.lineas if l["codigo"] in codigos), Decimal(0))


def datos_f931(liq: Liquidacion) -> str:
    return _csv([{"cuil": r.snapshot["cuil"], "legajo": r.snapshot["legajo"], "nombre": r.snapshot["nombre"],
                  "conyuge": int(bool(r.snapshot.get("conyuge"))), "hijos": r.snapshot.get("hijos", 0),
                  "obra_social_codigo": r.snapshot.get("obra_social_codigo", ""),
                  "remuneracion_bruta": r.remunerativo, "no_remunerativo": r.no_remunerativo,
                  "aporte_jubilacion": _suma(r, ("3000",)), "aporte_ley19032": _suma(r, ("3010",)),
                  "aporte_obra_social": _suma(r, ("3020",)), "contribuciones": r.contribuciones}
                 for r in liq.recibos])


def pago_bancario(liq: Liquidacion) -> str:
    return _csv([{"cuil": r.snapshot["cuil"], "nombre": r.snapshot["nombre"], "cbu": r.snapshot.get("cbu", ""),
                  "importe": r.neto, "referencia": f"HABERES {liq.periodo}"} for r in liq.recibos if r.neto > 0])


CREDITOS = [  # (clave de cuenta en Parámetros, códigos de concepto que van a esa cuenta, detalle)
    ("aportes_a_depositar", ("3000", "3010", "3020"), "Aportes jubilación, PAMI y obra social a depositar"),
    ("sindicato_a_pagar", ("3030", "3040"), "Aportes sindicales y cuota solidaria a pagar"),
    ("ganancias_a_depositar", ("3050",), "Retenciones de Ganancias a depositar"),
    ("embargos_a_depositar", ("3070",), "Embargos judiciales a depositar"),
    ("adelantos_al_personal", ("3060",), "Cancelación de adelantos al personal"),
]


def asiento_lineas(liq: Liquidacion, cuentas: dict) -> tuple[list[dict], list[str]]:
    """Asiento de sueldos automático, por sucursal (debe) y por destino de cada descuento (haber).

    Debe: sueldos (remunerativo + no remunerativo + devolución de Ganancias) y contribuciones de cada sucursal,
    en las cuentas de Clarion de esa sucursal. Haber: netos a pagar, aportes, sindicato, Ganancias, embargos,
    adelantos y contribuciones a pagar. Siempre balancea: si algo no cierra, se informa.
    """
    faltantes: list[str] = []
    debe: dict[str, Decimal] = defaultdict(Decimal)
    otros_desc = Decimal(0)
    for r in liq.recibos:
        suc = str(r.snapshot.get("sucursal_id"))
        cta_s = cuentas.get("sueldos", {}).get(suc)
        cta_c = cuentas.get("contribuciones", {}).get(suc)
        if not cta_s or not cta_c:
            faltantes.append(f"Sucursal {suc} ({r.snapshot.get('sucursal')}) sin cuenta contable asignada")
        debe[cta_s or f"SIN_CUENTA_SUELDOS_{suc}"] += Decimal(r.remunerativo) + Decimal(r.no_remunerativo) + _suma(r, ("2050",))
        debe[cta_c or f"SIN_CUENTA_CONTRIB_{suc}"] += Decimal(r.contribuciones)
        conocidos = sum((_suma(r, cods) for _, cods, _ in CREDITOS), Decimal(0))
        otros_desc += Decimal(r.descuentos) - conocidos
    lineas = [{"cuenta": c, "debe": v, "haber": Decimal(0), "detalle": f"Sueldos y cargas {liq.periodo}"}
              for c, v in sorted(debe.items()) if v]
    neto = sum((Decimal(r.neto) for r in liq.recibos), Decimal(0))
    lineas.append({"cuenta": cuentas.get("remuneraciones_a_pagar", "A_COMPLETAR"), "debe": Decimal(0),
                   "haber": neto, "detalle": "Netos a pagar"})
    for clave, cods, detalle in CREDITOS:
        imp = sum((_suma(r, cods) for r in liq.recibos), Decimal(0))
        if imp:
            lineas.append({"cuenta": cuentas.get(clave, "A_COMPLETAR"), "debe": Decimal(0), "haber": imp, "detalle": detalle})
    if otros_desc:
        lineas.append({"cuenta": cuentas.get("otros_descuentos", "A_COMPLETAR"), "debe": Decimal(0),
                       "haber": otros_desc, "detalle": "Otros descuentos de convenio"})
    contrib = sum((Decimal(r.contribuciones) for r in liq.recibos), Decimal(0))
    if contrib:
        lineas.append({"cuenta": cuentas.get("cargas_sociales_a_pagar", "A_COMPLETAR"), "debe": Decimal(0),
                       "haber": contrib, "detalle": "Contribuciones patronales a pagar"})
    td = sum((l["debe"] for l in lineas), Decimal(0))
    th = sum((l["haber"] for l in lineas), Decimal(0))
    if td != th:
        faltantes.append(f"El asiento no balancea: debe {td} / haber {th}")
    for l in lineas:
        if "A_COMPLETAR" in l["cuenta"] or "SIN_CUENTA" in l["cuenta"]:
            faltantes.append(f"Cuenta sin definir para: {l['detalle']}")
    return lineas, sorted(set(faltantes))


def asiento_clarion(liq: Liquidacion, cuentas: dict) -> tuple[str, list[str]]:
    lineas, faltantes = asiento_lineas(liq, cuentas)
    return _csv([{"fecha": liq.fecha_pago.isoformat() if liq.fecha_pago else "", "cuenta": l["cuenta"],
                  "debe": f"{l['debe']:.2f}", "haber": f"{l['haber']:.2f}", "detalle": l["detalle"]} for l in lineas]), faltantes


def sindicatos(liq: Liquidacion) -> str:
    return _csv([{"sindicato": r.snapshot.get("sindicato", ""), "cuil": r.snapshot["cuil"],
                  "nombre": r.snapshot["nombre"], "remuneracion": r.remunerativo,
                  "aporte_sindical": _suma(r, ("3030",)), "cuota_solidaria": _suma(r, ("3040",))}
                 for r in liq.recibos if _suma(r, ("3030", "3040"))])


def ganancias(liq: Liquidacion) -> str:
    return _csv([{"cuil": r.snapshot["cuil"], "nombre": r.snapshot["nombre"],
                  "retencion_mes": _suma(r, ("3050",)) - _suma(r, ("2050",)),
                  "ganancia_neta_acumulada": r.ganancia_neta_acumulada,
                  "retenido_acumulado": r.ganancias_retenido_acumulado} for r in liq.recibos])


def nomina_art(liq: Liquidacion) -> str:
    return _csv([{"cuil": r.snapshot["cuil"], "nombre": r.snapshot["nombre"], "sucursal": r.snapshot.get("sucursal"),
                  "puesto": r.snapshot.get("puesto"), "remuneracion": r.remunerativo} for r in liq.recibos])


def paquete_zip(liq: Liquidacion, cuentas: dict) -> tuple[bytes, list[str]]:
    asiento, faltantes = asiento_clarion(liq, cuentas)
    archivos = {
        f"LSD_{liq.periodo}_{liq.tipo}_{liq.numero}.txt": libro_sueldos_digital(liq),
        "F931_datos_control.csv": datos_f931(liq),
        "pago_bancario.csv": pago_bancario(liq),
        "asiento_clarion.csv": asiento,
        "sindicatos.csv": sindicatos(liq),
        "ganancias_retenciones.csv": ganancias(liq),
        "nomina_art.csv": nomina_art(liq),
        "LEEME.txt": ("Archivos generados por RRHH DESAB.\n"
                      "LSD: registros 01-03; validar contra el diseño de registro vigente de ARCA antes de enviar.\n"
                      "Asiento: importar en Clarion; revisar cuentas marcadas A_COMPLETAR o SIN_CUENTA.\n"
                      + ("\n".join(faltantes) if faltantes else "")),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, contenido in archivos.items():
            z.writestr(nombre, contenido)
    return buf.getvalue(), faltantes
