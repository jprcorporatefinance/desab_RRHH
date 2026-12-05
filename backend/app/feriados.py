"""Calendario de feriados para cualquier año, calculado (no cargado a mano).

- Nacionales inamovibles y trasladables según la Ley 27.399: los trasladables que caen martes o miércoles
  pasan al lunes anterior; los que caen jueves o viernes, al lunes siguiente.
- Carnaval (lunes y martes) y Viernes Santo se calculan desde la fecha de Pascua.
- Encima de lo calculado se aplican los ajustes del parámetro `feriados_ajustes`: días no laborables y
  puentes turísticos que decreta el Gobierno cada año, cambios por decreto, feriados provinciales y
  municipales por sucursal, y días gremiales por convenio (p. ej. 26/9, Día del Empleado de Comercio).
"""
from datetime import date, timedelta

INAMOVIBLES = [((1, 1), "Año Nuevo"), ((3, 24), "Día Nacional de la Memoria por la Verdad y la Justicia"),
               ((4, 2), "Día del Veterano y de los Caídos en Malvinas"), ((5, 1), "Día del Trabajador"),
               ((5, 25), "Revolución de Mayo"), ((6, 20), "Paso a la Inmortalidad del Gral. Belgrano"),
               ((7, 9), "Día de la Independencia"), ((12, 8), "Inmaculada Concepción de María"),
               ((12, 25), "Navidad")]
TRASLADABLES = [((6, 17), "Paso a la Inmortalidad del Gral. Güemes"),
                ((8, 17), "Paso a la Inmortalidad del Gral. San Martín"),
                ((10, 12), "Día del Respeto a la Diversidad Cultural"),
                ((11, 20), "Día de la Soberanía Nacional")]


def pascua(anio: int) -> date:
    """Algoritmo de Meeus/Jones/Butcher (calendario gregoriano)."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    mes, dia = divmod(h + l_ - 7 * m + 114, 31)
    return date(anio, mes, dia + 1)


def _trasladar(f: date) -> date:
    wd = f.weekday()  # 0 lunes
    if wd in (1, 2):
        return f - timedelta(days=wd)
    if wd in (3, 4):
        return f + timedelta(days=7 - wd)
    return f


def nacionales(anio: int) -> dict[date, str]:
    res = {date(anio, m, d): n for (m, d), n in INAMOVIBLES}
    for (m, d), n in TRASLADABLES:
        res[_trasladar(date(anio, m, d))] = n
    p = pascua(anio)
    res[p - timedelta(days=48)] = "Carnaval"
    res[p - timedelta(days=47)] = "Carnaval"
    res[p - timedelta(days=2)] = "Viernes Santo"
    return res


def calendario(anio: int, ajustes: dict, provincia: str = "", sucursal_id: int | None = None,
               convenio: str = "") -> dict[date, dict]:
    """Feriados que aplican a una persona: nacionales + ajustes por decreto + provincia + sucursal + convenio.

    ajustes = {
      "agregar": [{"fecha": "2026-07-10", "nombre": "Día no laborable con fines turísticos", "tipo": "no_laborable"}],
      "quitar": ["2026-11-23"],                       # traslados por decreto distintos de la regla
      "provinciales": {"San Luis": [{"mes_dia": "08-25", "nombre": "..."}]},
      "sucursales": {"4": [{"mes_dia": "...", "nombre": "Patrono local"}]},
      "convenios": {"CCT 130/75": [{"mes_dia": "09-26", "nombre": "Día del Empleado de Comercio"}]}
    }
    tipo: "feriado" (pago doble si se trabaja, LCT art. 166) o "no_laborable" (opcional para el empleador).
    """
    res = {f: {"nombre": n, "tipo": "feriado", "alcance": "nacional"} for f, n in nacionales(anio).items()}
    for q in ajustes.get("quitar", []):
        res.pop(date.fromisoformat(q), None)
    for a in ajustes.get("agregar", []):
        f = date.fromisoformat(a["fecha"])
        if f.year == anio:
            res[f] = {"nombre": a["nombre"], "tipo": a.get("tipo", "feriado"), "alcance": "decreto"}

    def _locales(lista, alcance):
        for item in lista or []:
            m, d = map(int, item["mes_dia"].split("-"))
            res[date(anio, m, d)] = {"nombre": item["nombre"], "tipo": item.get("tipo", "feriado"), "alcance": alcance}

    _locales(ajustes.get("provinciales", {}).get(provincia), "provincial")
    _locales(ajustes.get("sucursales", {}).get(str(sucursal_id)), "local")
    _locales(ajustes.get("convenios", {}).get(convenio), "convenio")
    return dict(sorted(res.items()))


AJUSTES_INICIALES = {
    "agregar": [],
    "quitar": [],
    "provinciales": {},
    "sucursales": {},
    "convenios": {"CCT 130/75": [{"mes_dia": "09-26", "nombre": "Día del Empleado de Comercio (Ley 26.541)"}]},
}
