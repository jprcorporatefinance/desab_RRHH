"""Reglas de la Ley de Contrato de Trabajo (20.744) que aplican sobre cualquier convenio.

Incluye: días de vacaciones (art. 150), liquidación final por despido sin causa (arts. 231, 232, 233, 245,
156, 121-123) con el criterio Vizzoti para el tope del art. 245, y renuncia (art. 156, 123).
Valores que dependen de reformas (período de prueba, tope del art. 245) son parámetros, no constantes.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .engine import CERO, D, Resultado, r2


def dias_vacaciones(ingreso: date, anio: int) -> int:
    """Art. 150 LCT: antigüedad computada al 31 de diciembre del año de las vacaciones."""
    al = date(anio, 12, 31)
    anios = al.year - ingreso.year - ((al.month, al.day) < (ingreso.month, ingreso.day))
    if anios < 5:
        return 14
    if anios < 10:
        return 21
    if anios < 20:
        return 28
    return 35


@dataclass
class DatosEgreso:
    ingreso: date
    egreso: date
    mejor_remuneracion_anual: Decimal  # mejor remuneración mensual normal y habitual del último año
    remuneracion_mensual: Decimal      # remuneración del mes del egreso (base preaviso / integración)
    mejor_remuneracion_semestre: Decimal
    dias_vacaciones_gozados_anio: int = 0
    motivo: str = "despido_sin_causa"  # despido_sin_causa / renuncia
    preaviso_otorgado: bool = False
    tope_245: Decimal | None = None   # 3 veces el promedio de remuneraciones del convenio (si existe)
    periodo_prueba_meses: int = 6


def _anios_245(ingreso: date, egreso: date) -> int:
    meses = (egreso.year - ingreso.year) * 12 + (egreso.month - ingreso.month) - (egreso.day < ingreso.day)
    anios, resto = divmod(max(meses, 0), 12)
    return max(1, anios + (1 if resto > 3 else 0))


def liquidacion_final(d: DatosEgreso) -> Resultado:
    res = Resultado()
    meses_antig = (d.egreso.year - d.ingreso.year) * 12 + (d.egreso.month - d.ingreso.month)
    valor_dia = d.remuneracion_mensual / 30

    if d.motivo == "despido_sin_causa":
        # Art. 245 con criterio Vizzoti: el tope no puede reducir la base en más del 33%.
        base = d.mejor_remuneracion_anual
        if d.tope_245 and base > d.tope_245:
            base = max(D(d.tope_245), base * Decimal("0.67"))
        anios = _anios_245(d.ingreso, d.egreso)
        if meses_antig >= d.periodo_prueba_meses:
            res.linea("4000", "Indemnización por antigüedad", "NOREM", base * anios, D(anios), "años",
                      "LCT art. 245 (CSJN Vizzoti)")
        if not d.preaviso_otorgado:
            if meses_antig < d.periodo_prueba_meses:
                pre = valor_dia * 15
                cant, unidad = D(15), "días"
            else:
                meses = 1 if meses_antig < 60 else 2
                pre = d.remuneracion_mensual * meses
                cant, unidad = D(meses), "meses"
            res.linea("4010", "Indemnización sustitutiva de preaviso", "NOREM", pre, cant, unidad, "LCT arts. 231 y 232")
            res.linea("4015", "SAC sobre preaviso", "NOREM", pre / 12, fuente="LCT art. 121")
            ultimo = 31 if d.egreso.month in (1, 3, 5, 7, 8, 10, 12) else (30 if d.egreso.month != 2 else 28)
            restantes = max(0, min(ultimo, 30) - d.egreso.day)
            if restantes and meses_antig >= d.periodo_prueba_meses:
                integ = valor_dia * restantes
                res.linea("4020", "Integración mes de despido", "NOREM", integ, D(restantes), "días", "LCT art. 233")
                res.linea("4025", "SAC sobre integración", "NOREM", integ / 12, fuente="LCT art. 121")

    # Vacaciones no gozadas proporcionales (art. 156) y SAC proporcional (art. 123): en todo egreso.
    anuales = dias_vacaciones(d.ingreso, d.egreso.year)
    inicio_anio = max(date(d.egreso.year, 1, 1), d.ingreso)
    trabajados = (d.egreso - inicio_anio).days + 1
    prop = max(D(0), D(anuales) * D(trabajados) / D(365) - D(d.dias_vacaciones_gozados_anio))
    vac = d.remuneracion_mensual / 25 * prop
    res.linea("4030", "Vacaciones no gozadas", "REM", vac, r2(prop), "días", "LCT art. 156")
    res.linea("4035", "SAC sobre vacaciones no gozadas", "REM", vac / 12, fuente="LCT art. 121")
    inicio_sem = date(d.egreso.year, 1 if d.egreso.month <= 6 else 7, 1)
    dias_sem = (d.egreso - max(inicio_sem, d.ingreso)).days + 1
    res.linea("4040", "SAC proporcional", "REM", d.mejor_remuneracion_semestre / 2 * D(dias_sem) / D(180),
              D(dias_sem), "días", "LCT art. 123")

    res.remunerativo = r2(sum((D(l["importe"]) for l in res.lineas if l["tipo"] == "REM"), CERO))
    res.no_remunerativo = r2(sum((D(l["importe"]) for l in res.lineas if l["tipo"] == "NOREM"), CERO))
    res.neto = r2(res.remunerativo + res.no_remunerativo)
    res.advertencias.append("Simulación bruta: los aportes sobre conceptos remunerativos y Ganancias se aplican "
                            "al liquidar el mes del egreso.")
    return res
