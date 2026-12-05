from datetime import date
from decimal import Decimal

import pytest

from app.feriados import calendario, nacionales, pascua
from app.payroll.engine import (AcumuladoGanancias, ConceptoCalc, DatosEmpleado, NovedadCalc, dias_trabajables,
                                liquidar_mensual, liquidar_sac, numero_a_letras)
from app.payroll.formulas import FormulaInvalida, evaluar, validar
from app.payroll.lct import DatosEgreso, dias_vacaciones, liquidacion_final

PARAMS = {"aportes_empleado": {"jubilacion": 11, "ley19032": 3, "obra_social": 3},
          "contribuciones_empleador": {"seguridad_social": 18, "obra_social": 6, "art_pct": 2.5},
          "topes": {}, "ganancias": {"escala_anual": []}}


def emp(**kw):
    base = dict(legajo="1", ingreso=date(2020, 3, 1), basico=Decimal("1000000"), presentismo_pct=Decimal("8.33"),
                aporte_sindical_pct=Decimal("2"))
    base.update(kw)
    return DatosEmpleado(**base)


def linea(res, codigo):
    return next(Decimal(l["importe"]) for l in res.lineas if l["codigo"] == codigo)


def test_mes_completo_cierra():
    r = liquidar_mensual(emp(), "2026-10", [], PARAMS)
    assert linea(r, "1000") == Decimal("1000000.00")
    assert linea(r, "1010") == Decimal("60000.00")  # 6 años x 1%
    assert linea(r, "1020") == Decimal("88298.00")  # 8,33% de 1.060.000
    assert r.remunerativo == Decimal("1148298.00")
    assert linea(r, "3000") == Decimal("126312.78")
    assert r.neto == r.remunerativo + r.no_remunerativo - r.descuentos
    assert r.contribuciones == Decimal("304298.97")  # 24% + 2,5% ART
    assert any("Ganancias" in a for a in r.advertencias)


def test_ausencia_quita_presentismo_y_descuenta_dia():
    r = liquidar_mensual(emp(), "2026-10", [NovedadCalc("AUS_INJ", Decimal(1))], PARAMS)
    assert linea(r, "1060") == Decimal("-35333.33")
    assert not any(l["codigo"] == "1020" and l["tipo"] == "REM" for l in r.lineas)


def test_extras_vacaciones_y_feriado():
    r = liquidar_mensual(emp(), "2026-10", [NovedadCalc("HE50", Decimal(10)), NovedadCalc("LIC_VAC", Decimal(14)),
                                            NovedadCalc("FERIADO_TRAB", Decimal(1))], PARAMS)
    assert linea(r, "1030") == Decimal("79500.00")  # 1.060.000/200*1,5*10
    assert linea(r, "1050") == Decimal("593600.00")  # 1.060.000/25*14
    assert linea(r, "1055") == Decimal("-494666.67")
    assert linea(r, "1045") == Decimal("35333.33")


def test_ingreso_a_mitad_de_mes():
    assert dias_trabajables(emp(ingreso=date(2026, 10, 16)), "2026-10") == 15
    assert dias_trabajables(emp(ingreso=date(2026, 10, 1), egreso=date(2026, 10, 31)), "2026-10") == 30


def test_concepto_por_formula_y_descuento():
    conceptos = [ConceptoCalc("2100", "Suma acuerdo", "NOREM", "si(dias >= 30, 50000, 50000 * dias / 30)"),
                 ConceptoCalc("3100", "Seguro convencional", "DESC", "remunerativo * 0.01")]
    r = liquidar_mensual(emp(), "2026-10", [], PARAMS, conceptos=conceptos)
    assert linea(r, "2100") == Decimal("50000.00")
    assert linea(r, "3100") == Decimal("11482.98")
    assert r.neto == r.remunerativo + r.no_remunerativo - r.descuentos


def test_formulas_seguras():
    assert evaluar("min(basico * 0.1, 500)", {"basico": 10000}) == Decimal("500")
    for mala in ("__import__('os')", "basico.__class__", "open('x')", "[1][0]", "desconocida + 1"):
        with pytest.raises(FormulaInvalida):
            validar(mala)


def test_ganancias_acumulado_y_devolucion():
    p = dict(PARAMS, ganancias={"escala_anual": [{"desde": 0, "fijo": 0, "porcentaje": 10}],
                                "deducciones_anuales": {"ganancia_no_imponible": 6000000}})
    r = liquidar_mensual(emp(), "2026-01", [], p)
    assert linea(r, "3050") > 0
    r2 = liquidar_mensual(emp(), "2026-02", [NovedadCalc("AUS_INJ", Decimal(20))], p,
                          AcumuladoGanancias(r.ganancia_neta_acumulada, r.ganancias_retenido_acumulado * 3))
    assert any(l["codigo"] == "2050" for l in r2.lineas)  # devolución
    assert r2.neto == r2.remunerativo + r2.no_remunerativo + linea(r2, "2050") - r2.descuentos


def test_sac():
    r = liquidar_sac(emp(), "2026-06", [Decimal("900000"), Decimal("1200000")], 180, PARAMS)
    assert linea(r, "1100") == Decimal("600000.00")
    r = liquidar_sac(emp(), "2026-06", [Decimal("1200000")], 90, PARAMS)
    assert linea(r, "1100") == Decimal("300000.00")


def test_indemnizacion_solo_con_fecha():
    d = DatosEgreso(ingreso=date(2018, 5, 10), egreso=date(2026, 10, 15), mejor_remuneracion_anual=Decimal("1500000"),
                    remuneracion_mensual=Decimal("1500000"), mejor_remuneracion_semestre=Decimal("1500000"))
    r = liquidacion_final(d)
    assert linea(r, "4000") == Decimal("13500000.00")  # 8 años y 5 meses: la fracción > 3 meses cuenta como año
    assert linea(r, "4010") == Decimal("3000000.00")  # 2 meses: más de 5 años
    assert linea(r, "4020") == Decimal("750000.00")   # integración 15 días
    assert dias_vacaciones(date(2018, 5, 10), 2026) == 21


def test_tope_vizzoti():
    d = DatosEgreso(ingreso=date(2020, 1, 1), egreso=date(2026, 1, 31), mejor_remuneracion_anual=Decimal("3000000"),
                    remuneracion_mensual=Decimal("3000000"), mejor_remuneracion_semestre=Decimal("3000000"),
                    tope_245=Decimal("1000000"))
    assert linea(liquidacion_final(d), "4000") == Decimal("12060000.00")  # 67% x 3.000.000 x 6 años


def test_feriados_calculados():
    assert pascua(2026) == date(2026, 4, 5)
    n = nacionales(2026)
    assert date(2026, 2, 16) in n and date(2026, 4, 3) in n and date(2026, 11, 23) in n
    cal = calendario(2026, {"convenios": {"CCT 130/75": [{"mes_dia": "09-26", "nombre": "Empleado de Comercio"}]}},
                     convenio="CCT 130/75")
    assert date(2026, 9, 26) in cal


def test_letras():
    assert numero_a_letras(Decimal("1234567.89")) == "Pesos un millón doscientos treinta y cuatro mil quinientos sesenta y siete con 89/100"
    assert numero_a_letras(Decimal("21000")) == "Pesos veintiún mil con 00/100"
