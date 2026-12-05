"""Motor de liquidación de sueldos (funciones puras, sin base de datos: fácil de testear y auditar).

Convenciones:
- mes de 30 días; valor día = (básico + antigüedad) / 30; valor día de vacaciones = / 25 (art. 155 LCT);
- valor hora = (básico + antigüedad) / jornada mensual del convenio; extras al 50% y al 100%;
- Ganancias por método acumulado anual, con la escala y deducciones que se carguen en Parámetros.
Todos los importes se redondean a centavos (ROUND_HALF_UP) recién en cada línea.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

CERO = Decimal("0")
CIEN = Decimal("100")


def r2(x: Decimal) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def D(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x if x is not None else 0))


@dataclass
class DatosEmpleado:
    legajo: str
    ingreso: date
    basico: Decimal
    jornada_mensual: Decimal = Decimal("200")
    antiguedad_pct_anual: Decimal = Decimal("1")
    presentismo_pct: Decimal = CERO
    aporte_sindical_pct: Decimal = CERO
    cuota_solidaria_pct: Decimal = CERO
    egreso: date | None = None
    conyuge: bool = False
    hijos: int = 0


@dataclass
class NovedadCalc:
    tipo: str
    cantidad: Decimal = CERO
    importe: Decimal = CERO
    detalle: str = ""


@dataclass
class ConceptoCalc:
    """Concepto de convenio definido por fórmula (ver formulas.py)."""
    codigo: str
    nombre: str
    tipo: str  # REM / NOREM / DESC
    formula: str
    condicion: str = ""
    base_legal: str = ""


@dataclass
class AcumuladoGanancias:
    ganancia_neta: Decimal = CERO
    retenido: Decimal = CERO


@dataclass
class Resultado:
    lineas: list[dict] = field(default_factory=list)
    remunerativo: Decimal = CERO
    no_remunerativo: Decimal = CERO
    descuentos: Decimal = CERO
    neto: Decimal = CERO
    contribuciones: Decimal = CERO
    ganancia_neta_acumulada: Decimal = CERO
    ganancias_retenido_acumulado: Decimal = CERO
    advertencias: list[str] = field(default_factory=list)

    def linea(self, codigo: str, descripcion: str, tipo: str, importe: Decimal, cantidad: Decimal | None = None,
              unidad: str = "", fuente: str = "") -> None:
        importe = r2(importe)
        if importe == 0 and tipo != "INFO":
            return
        self.lineas.append({"codigo": codigo, "descripcion": descripcion, "tipo": tipo,
                            "cantidad": str(cantidad) if cantidad is not None else "", "unidad": unidad,
                            "importe": str(importe), "fuente": fuente})


def _fin_de_mes(periodo: str) -> date:
    anio, mes = map(int, periodo.split("-"))
    siguiente = date(anio + (mes == 12), 1 if mes == 12 else mes + 1, 1)
    return date.fromordinal(siguiente.toordinal() - 1)


def dias_trabajables(emp: DatosEmpleado, periodo: str) -> int:
    anio, mes = map(int, periodo.split("-"))
    inicio, fin = date(anio, mes, 1), _fin_de_mes(periodo)
    if emp.ingreso > fin or (emp.egreso and emp.egreso < inicio):
        return 0
    desde = 1 if emp.ingreso <= inicio else emp.ingreso.day
    hasta = 30 if not emp.egreso or emp.egreso >= fin else min(emp.egreso.day, 30)
    return max(0, min(30, hasta) - desde + 1)


def anios_antiguedad(ingreso: date, al: date) -> int:
    anios = al.year - ingreso.year - ((al.month, al.day) < (ingreso.month, ingreso.day))
    return max(0, anios)


def _sumar(novedades: list[NovedadCalc], tipo: str, campo: str = "cantidad") -> Decimal:
    return sum((D(getattr(n, campo)) for n in novedades if n.tipo == tipo), CERO)


def impuesto_escala(base: Decimal, escala: list[dict], factor: Decimal) -> Decimal:
    """Impuesto de la escala anual prorrateada (factor = meses transcurridos / 12)."""
    if base <= 0 or not escala:
        return CERO
    tramos = sorted(escala, key=lambda t: D(t["desde"]))
    aplicable = tramos[0]
    for t in tramos:
        if D(t["desde"]) * factor <= base:
            aplicable = t
    desde = D(aplicable["desde"]) * factor
    return D(aplicable.get("fijo", 0)) * factor + (base - desde) * D(aplicable["porcentaje"]) / CIEN


def _aportes_y_contribuciones(res: Resultado, emp: DatosEmpleado, params: dict) -> Decimal:
    ap = params["aportes_empleado"]
    co = params["contribuciones_empleador"]
    topes = params.get("topes", {})
    base = res.remunerativo
    if topes.get("base_maxima"):
        base = min(base, D(topes["base_maxima"]))
    if topes.get("base_minima") and base > 0:
        base = max(base, D(topes["base_minima"]))
    deduc = CERO
    for codigo, clave, nombre in (("3000", "jubilacion", "Jubilación"), ("3010", "ley19032", "Ley 19.032 (PAMI)"),
                                  ("3020", "obra_social", "Obra social")):
        imp = r2(base * D(ap[clave]) / CIEN)
        res.linea(codigo, f"{nombre} {ap[clave]}%", "DESC", imp, D(ap[clave]), "%",
                  {"jubilacion": "Ley 24.241", "ley19032": "Ley 19.032", "obra_social": "Ley 23.660"}[clave])
        deduc += imp
    if emp.aporte_sindical_pct:
        imp = r2(res.remunerativo * emp.aporte_sindical_pct / CIEN)
        res.linea("3030", f"Aporte sindical {emp.aporte_sindical_pct}%", "DESC", imp, emp.aporte_sindical_pct, "%")
        deduc += imp
    if emp.cuota_solidaria_pct:
        imp = r2(res.remunerativo * emp.cuota_solidaria_pct / CIEN)
        res.linea("3040", f"Cuota solidaria {emp.cuota_solidaria_pct}%", "DESC", imp, emp.cuota_solidaria_pct, "%")
        deduc += imp
    contrib = (r2(base * D(co["seguridad_social"]) / CIEN) + r2(base * D(co["obra_social"]) / CIEN)
               + r2(res.remunerativo * D(co.get("art_pct", 0)) / CIEN) + D(co.get("art_fijo", 0))
               + D(co.get("seguro_vida_fijo", 0)))
    res.contribuciones = r2(contrib)
    return deduc


def _ganancias(res: Resultado, emp: DatosEmpleado, periodo: str, params: dict, acum: AcumuladoGanancias,
               deducciones_mes: Decimal) -> Decimal:
    g = params.get("ganancias", {})
    escala = g.get("escala_anual") or []
    mes = int(periodo.split("-")[1])
    factor = D(mes) / D(12)
    neta = acum.ganancia_neta + res.remunerativo + res.no_remunerativo - deducciones_mes
    res.ganancia_neta_acumulada = r2(neta)
    if not escala:
        res.ganancias_retenido_acumulado = acum.retenido
        res.advertencias.append("Escala de Ganancias sin cargar: no se calculó retención.")
        return CERO
    ded = g.get("deducciones_anuales", {})
    personales = (D(ded.get("ganancia_no_imponible", 0)) + D(ded.get("especial", 0))
                  + (D(ded.get("conyuge", 0)) if emp.conyuge else CERO) + D(ded.get("hijo", 0)) * emp.hijos)
    sujeta = max(CERO, neta - personales * factor)
    impuesto = r2(impuesto_escala(sujeta, escala, factor))
    retencion = impuesto - acum.retenido
    if retencion < 0:  # devolución, nunca más de lo retenido
        retencion = max(retencion, -acum.retenido)
    res.ganancias_retenido_acumulado = r2(acum.retenido + retencion)
    if retencion > 0:
        res.linea("3050", "Impuesto a las Ganancias", "DESC", retencion, fuente="Ley 20.628, 4ta categoría")
    elif retencion < 0:
        res.linea("2050", "Devolución Impuesto a las Ganancias", "NOREM_DEV", -retencion)
    return r2(retencion)


def _cerrar(res: Resultado, retencion: Decimal, otros_desc: Decimal, deduc: Decimal) -> Resultado:
    devolucion = -retencion if retencion < 0 else CERO
    res.descuentos = r2(deduc + max(retencion, CERO) + otros_desc)
    res.neto = r2(res.remunerativo + res.no_remunerativo + devolucion - res.descuentos)
    if res.neto < 0:
        res.advertencias.append(f"Legajo con neto negativo ({res.neto}): revisar adelantos y embargos.")
    return res


def _aplicar_conceptos(res: Resultado, conceptos: list[ConceptoCalc], variables: dict,
                       tipos: tuple[str, ...]) -> Decimal:
    """Evalúa los conceptos de convenio de los tipos pedidos, en orden de código."""
    from .formulas import FormulaInvalida, condicion_cumplida, evaluar
    total = CERO
    for c in sorted(conceptos, key=lambda x: x.codigo):
        if c.tipo not in tipos:
            continue
        variables["remunerativo"] = sum((D(l["importe"]) for l in res.lineas if l["tipo"] == "REM"), CERO)
        variables["no_remunerativo"] = sum((D(l["importe"]) for l in res.lineas if l["tipo"] == "NOREM"), CERO)
        try:
            if not condicion_cumplida(c.condicion, variables):
                continue
            importe = r2(evaluar(c.formula, variables))
        except (FormulaInvalida, ArithmeticError) as e:
            res.advertencias.append(f"Concepto {c.codigo} ({c.nombre}): {e}")
            continue
        res.linea(c.codigo, c.nombre, c.tipo, importe, fuente=c.base_legal)
        if c.tipo == "DESC":
            total += importe
    return r2(total)


def liquidar_mensual(emp: DatosEmpleado, periodo: str, novedades: list[NovedadCalc], params: dict,
                     acum: AcumuladoGanancias | None = None, conceptos: list[ConceptoCalc] | None = None) -> Resultado:
    res = Resultado()
    acum = acum or AcumuladoGanancias()
    dias = dias_trabajables(emp, periodo)
    if dias == 0:
        res.advertencias.append(f"Legajo {emp.legajo}: sin días trabajables en {periodo}.")
        return res
    fin = _fin_de_mes(periodo)
    basico = emp.basico * dias / 30
    anios = anios_antiguedad(emp.ingreso, fin)
    antig = basico * emp.antiguedad_pct_anual * anios / CIEN
    res.linea("1000", "Sueldo básico", "REM", basico, D(dias), "días", "Escala del convenio vigente")
    res.linea("1010", f"Antigüedad ({anios} años)", "REM", antig, D(anios), "años", "Convenio colectivo")

    mensual_pleno = emp.basico * (1 + emp.antiguedad_pct_anual * anios / CIEN)
    valor_dia = mensual_pleno / 30
    valor_hora = mensual_pleno / (emp.jornada_mensual or Decimal("200"))

    aus = _sumar(novedades, "AUS_INJ")
    desc_aus = r2(valor_dia * aus)
    res.linea("1060", "Descuento ausencias injustificadas", "REM", -desc_aus, aus, "días", "LCT art. 103 (remuneración por trabajo prestado)")

    vac = _sumar(novedades, "LIC_VAC")
    if vac:
        res.linea("1050", "Vacaciones", "REM", mensual_pleno / 25 * vac, vac, "días", "LCT art. 155 (valor día = mensual / 25)")
        res.linea("1055", "Descuento días gozados de vacaciones", "REM", -(valor_dia * vac), vac, "días", "LCT art. 155")

    if emp.presentismo_pct:
        if aus == 0:
            base_pres = r2(basico) + r2(antig)
            res.linea("1020", f"Presentismo {emp.presentismo_pct}%", "REM", base_pres * emp.presentismo_pct / CIEN,
                      emp.presentismo_pct, "%", "Convenio colectivo")
        else:
            res.linea("1020", "Presentismo (no corresponde por ausencias)", "INFO", CERO)

    for tipo, cod, nombre, recargo in (("HE50", "1030", "Horas extra 50%", Decimal("1.5")),
                                       ("HE100", "1040", "Horas extra 100%", Decimal("2"))):
        horas = _sumar(novedades, tipo)
        if horas:
            res.linea(cod, nombre, "REM", valor_hora * recargo * horas, horas, "horas", "LCT art. 201 y Ley 11.544")

    enf = _sumar(novedades, "LIC_ENF")
    if enf:
        res.linea("1080", "Licencia por enfermedad (paga)", "INFO", CERO, enf, "días", "LCT art. 208")
    esp = _sumar(novedades, "LIC_ESP")
    if esp:
        res.linea("1085", "Licencia especial paga", "INFO", CERO, esp, "días", "LCT art. 158")

    premio = _sumar(novedades, "PREMIO", "importe")
    res.linea("1070", "Premio / bonificación", "REM", premio)
    fer = _sumar(novedades, "FERIADO_TRAB")
    if fer:
        res.linea("1045", "Feriado trabajado (adicional)", "REM", valor_dia * fer, fer, "días",
                  "LCT art. 166 (se paga doble)")
    retro = _sumar(novedades, "RETRO", "importe")
    res.linea("1090", "Retroactivo acuerdo paritario", "REM", retro, fuente="Acuerdo homologado")
    norem = _sumar(novedades, "NO_REM", "importe")
    res.linea("2000", "Suma no remunerativa", "NOREM", norem)

    variables = {
        "basico": emp.basico, "basico_prop": r2(basico), "antiguedad": r2(antig), "antiguedad_anios": anios,
        "dias": dias, "jornada": emp.jornada_mensual, "valor_dia": valor_dia, "valor_hora": valor_hora,
        "ausencias": aus, "tardanzas_min": _sumar(novedades, "TARDANZA"), "dias_enfermedad": enf,
        "dias_vacaciones": vac, "horas_extra_50": _sumar(novedades, "HE50"),
        "horas_extra_100": _sumar(novedades, "HE100"), "hijos": emp.hijos, "conyuge": int(emp.conyuge),
        "mes": int(periodo.split("-")[1]),
    }
    _aplicar_conceptos(res, conceptos or [], variables, ("REM", "NOREM"))

    res.remunerativo = r2(sum((D(l["importe"]) for l in res.lineas if l["tipo"] == "REM"), CERO))
    res.no_remunerativo = r2(sum((D(l["importe"]) for l in res.lineas if l["tipo"] == "NOREM"), CERO))

    deduc = _aportes_y_contribuciones(res, emp, params)
    deduc += _aplicar_conceptos(res, conceptos or [], variables, ("DESC",))
    retencion = _ganancias(res, emp, periodo, params, acum, deduc)

    adelanto = _sumar(novedades, "ADELANTO", "importe")
    embargo = _sumar(novedades, "EMBARGO", "importe")
    res.linea("3060", "Adelanto de sueldo", "DESC", adelanto)
    res.linea("3070", "Embargo judicial", "DESC", embargo)
    return _cerrar(res, retencion, r2(adelanto) + r2(embargo), deduc)


def liquidar_sac(emp: DatosEmpleado, periodo: str, remuneraciones_semestre: list[Decimal], dias_semestre: int,
                 params: dict, acum: AcumuladoGanancias | None = None) -> Resultado:
    """SAC = 50% de la mayor remuneración mensual del semestre, proporcional a los días trabajados (/180)."""
    res = Resultado()
    acum = acum or AcumuladoGanancias()
    if not remuneraciones_semestre:
        res.advertencias.append(f"Legajo {emp.legajo}: sin remuneraciones en el semestre, no hay SAC.")
        return res
    mejor = max(remuneraciones_semestre)
    proporcion = min(D(dias_semestre), D(180)) / D(180)
    res.linea("1100", "Sueldo anual complementario", "REM", mejor / 2 * proporcion, D(dias_semestre), "días",
              "LCT arts. 121 y 122 (50% de la mejor remuneración del semestre)")
    res.remunerativo = r2(sum((D(l["importe"]) for l in res.lineas if l["tipo"] == "REM"), CERO))
    deduc = _aportes_y_contribuciones(res, emp, params)
    retencion = _ganancias(res, emp, periodo, params, acum, deduc)
    return _cerrar(res, retencion, CERO, deduc)


# ---------------------------------------------------------------- importe en letras (recibo)

_UNI = ["", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce",
        "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte",
        "veintiuno", "veintidós", "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete",
        "veintiocho", "veintinueve"]
_DEC = ["", "", "", "treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"]
_CEN = ["", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos", "setecientos",
        "ochocientos", "novecientos"]


def _menor_mil(n: int) -> str:
    if n == 0:
        return ""
    if n == 100:
        return "cien"
    c, resto = divmod(n, 100)
    partes = [_CEN[c]] if c else []
    if resto < 30:
        partes.append(_UNI[resto])
    else:
        d, u = divmod(resto, 10)
        partes.append(_DEC[d] + (f" y {_UNI[u]}" if u else ""))
    return " ".join(p for p in partes if p)


def numero_a_letras(importe: Decimal) -> str:
    importe = r2(importe)
    entero = int(importe)
    centavos = int((importe - entero) * 100)
    if entero == 0:
        texto = "cero"
    else:
        millones, resto = divmod(entero, 1_000_000)
        miles, unidades = divmod(resto, 1000)
        partes = []
        if millones:
            partes.append("un millón" if millones == 1 else f"{_menor_mil(millones)} millones")
        if miles:
            partes.append("mil" if miles == 1 else f"{_menor_mil(miles)} mil")
        if unidades:
            partes.append(_menor_mil(unidades))
        texto = " ".join(partes)
    texto = texto.replace("veintiuno mil", "veintiún mil").replace("uno mil", "un mil")
    return f"Pesos {texto} con {centavos:02d}/100"
