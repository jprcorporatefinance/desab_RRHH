"""Intérprete seguro de fórmulas de liquidación.

Las fórmulas son expresiones aritméticas sobre variables del legajo y del período, por ejemplo:
    basico * 0.01 * antiguedad_anios                  (antigüedad 1% por año)
    si(ausencias == 0 and tardanzas_min <= 30, (basico + antiguedad) / 12, 0)
    min(remunerativo * 0.02, 50000)
Sólo se admiten números, variables conocidas, + - * / // % **, comparaciones, and/or/not y las funciones
si, min, max, redondear, abs. Cualquier otra cosa (atributos, llamadas, índices, imports) se rechaza.
"""
import ast
from decimal import Decimal

VARIABLES_DOC = {
    "basico": "Básico de la categoría vigente (mes completo)",
    "basico_prop": "Básico proporcional a los días trabajables del mes",
    "antiguedad": "Importe de antigüedad del mes",
    "antiguedad_anios": "Años completos de antigüedad al último día del período",
    "dias": "Días trabajables del mes (base 30)",
    "jornada": "Horas mensuales de la jornada del convenio",
    "valor_dia": "(básico + antigüedad) / 30",
    "valor_hora": "(básico + antigüedad) / jornada",
    "ausencias": "Días de ausencia injustificada aprobados",
    "tardanzas_min": "Minutos de llegada tarde aprobados",
    "dias_enfermedad": "Días de licencia por enfermedad",
    "dias_vacaciones": "Días de vacaciones gozados en el mes",
    "horas_extra_50": "Horas extra al 50%",
    "horas_extra_100": "Horas extra al 100%",
    "remunerativo": "Total remunerativo calculado hasta este concepto",
    "no_remunerativo": "Total no remunerativo calculado hasta este concepto",
    "hijos": "Cantidad de hijos declarados",
    "conyuge": "1 si declara cónyuge, 0 si no",
    "mes": "Mes del período (1 a 12)",
}

_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd,
        ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.And, ast.Or, ast.Not)
_FUNCIONES = {"si", "min", "max", "redondear", "abs"}


class FormulaInvalida(ValueError):
    pass


def validar(formula: str, variables: set[str] | None = None) -> ast.Expression:
    variables = variables if variables is not None else set(VARIABLES_DOC)
    try:
        arbol = ast.parse(formula.strip() or "0", mode="eval")
    except SyntaxError as e:
        raise FormulaInvalida(f"Sintaxis inválida: {e.msg}")
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Load)) \
                or isinstance(nodo, _OPS):
            continue
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, (int, float)) and not isinstance(nodo.value, bool):
            continue
        if isinstance(nodo, ast.Name):
            if nodo.id not in variables and nodo.id not in _FUNCIONES:
                raise FormulaInvalida(f"Variable desconocida: {nodo.id}")
            continue
        if isinstance(nodo, ast.Call):
            if not isinstance(nodo.func, ast.Name) or nodo.func.id not in _FUNCIONES or nodo.keywords:
                raise FormulaInvalida("Sólo se permiten las funciones si, min, max, redondear y abs")
            continue
        if isinstance(nodo, ast.Pow):
            continue
        raise FormulaInvalida(f"Elemento no permitido: {type(nodo).__name__}")
    return arbol


def _ev(n, v: dict):
    if isinstance(n, ast.Expression):
        return _ev(n.body, v)
    if isinstance(n, ast.Constant):
        return Decimal(str(n.value))
    if isinstance(n, ast.Name):
        return v[n.id]
    if isinstance(n, ast.UnaryOp):
        x = _ev(n.operand, v)
        return -x if isinstance(n.op, ast.USub) else (x if isinstance(n.op, ast.UAdd) else (not x))
    if isinstance(n, ast.BinOp):
        a, b = _ev(n.left, v), _ev(n.right, v)
        op = n.op
        if isinstance(op, ast.Pow):
            if abs(b) > 10:
                raise FormulaInvalida("Exponente demasiado grande")
            return a ** b
        if isinstance(op, (ast.Div, ast.FloorDiv, ast.Mod)) and b == 0:
            return Decimal(0)
        return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b,
                ast.FloorDiv: lambda: a // b, ast.Mod: lambda: a % b}[type(op)]()
    if isinstance(n, ast.BoolOp):
        valores = [_ev(x, v) for x in n.values]
        return all(valores) if isinstance(n.op, ast.And) else any(valores)
    if isinstance(n, ast.Compare):
        izq = _ev(n.left, v)
        for op, der in zip(n.ops, n.comparators):
            d = _ev(der, v)
            ok = {ast.Eq: izq == d, ast.NotEq: izq != d, ast.Lt: izq < d, ast.LtE: izq <= d, ast.Gt: izq > d,
                  ast.GtE: izq >= d}[type(op)]
            if not ok:
                return False
            izq = d
        return True
    if isinstance(n, ast.Call):
        f = n.func.id
        if f == "si":
            if len(n.args) != 3:
                raise FormulaInvalida("si(condición, valor_si, valor_no) lleva 3 argumentos")
            return _ev(n.args[1], v) if _ev(n.args[0], v) else _ev(n.args[2], v)
        args = [_ev(a, v) for a in n.args]
        if f == "min":
            return min(args)
        if f == "max":
            return max(args)
        if f == "abs":
            return abs(args[0])
        if f == "redondear":
            dec = int(args[1]) if len(args) > 1 else 2
            return Decimal(args[0]).quantize(Decimal(1).scaleb(-dec))
    raise FormulaInvalida(f"No se puede evaluar {type(n).__name__}")


def evaluar(formula: str, variables: dict) -> Decimal:
    arbol = validar(formula, set(variables))
    valores = {k: (Decimal(str(int(x))) if isinstance(x, bool) else Decimal(str(x))) for k, x in variables.items()}
    resultado = _ev(arbol, valores)
    if isinstance(resultado, bool):
        return Decimal(int(resultado))
    return Decimal(resultado)


def condicion_cumplida(condicion: str, variables: dict) -> bool:
    if not condicion or not condicion.strip():
        return True
    return evaluar(condicion, variables) != 0
