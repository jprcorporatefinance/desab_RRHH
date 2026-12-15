"""Parámetros por defecto. Todos se editan desde la pantalla de Parámetros (rol RRHH/admin).

IMPORTANTE: los porcentajes legales son valores de referencia y deben validarse con el contador
(Antonela) antes de la primera liquidación real. La escala de Ganancias se carga vacía a propósito:
mientras esté vacía, el sistema no retiene y lo advierte en cada liquidación.
"""
from sqlalchemy.orm import Session

from .feriados import AJUSTES_INICIALES
from .integraciones.clarion import AVISO_MARGEN, CONSULTAS
from .payroll.bancos import PLANTILLAS
from .procedimientos import PROCEDIMIENTOS, REQUISITOS_INGRESO
from .models import Parametro

# Sufijo de cuenta contable de Clarion por IdSucursal (tomado del plan de cuentas de Clarion).
_SUF_SUELDOS = {1: "001", 2: "002", 3: "003", 4: "004", 5: "005", 6: "006", 7: "007", 10: "010", 11: "011",
                40: "012", 12: "013", 20: "014", 17: "015", 41: "016", 42: "017", 43: "018", 47: "019",
                48: "020", 49: "021", 50: "022", 51: "023", 52: "024", 53: "025", 55: "026", 58: "027"}
_SUF_CONTRIB = {1: "001", 2: "002", 3: "003", 4: "004", 5: "005", 6: "006", 7: "007", 44: "008", 36: "009",
                10: "010", 11: "011", 40: "012", 12: "013", 20: "014", 17: "015", 41: "016", 42: "017",
                43: "018", 47: "019", 48: "020", 49: "021", 50: "022", 51: "023", 52: "024", 53: "025",
                46: "026", 55: "027", 58: "028"}

VIGENCIA_INICIAL = "2026-01"
CON_VIGENCIA = ("aportes_empleado", "contribuciones_empleador", "topes", "ganancias")


def _vig(valor: dict, norma: str) -> dict:
    return {"vigencias": [{"desde": VIGENCIA_INICIAL, "norma": norma, "valor": valor}]}


DEFAULTS: dict[str, tuple[object, str]] = {
    # Parámetros legales CON VIGENCIA: cada cambio normativo (ANSES, ARCA, ley) se agrega como una vigencia nueva
    # {"desde": "AAAA-MM", "norma": "...", "valor": {...}} desde la pantalla Parámetros; el motor toma, para cada
    # período, la última vigencia con "desde" <= período. Así se reliquida el pasado con los valores de entonces.
    "aportes_empleado": (_vig({"jubilacion": 11.0, "ley19032": 3.0, "obra_social": 3.0},
                              "Ley 24.241 art. 11; Ley 19.032 art. 8; Ley 23.660 art. 16"),
                         "Aportes del trabajador en % de la remuneración imponible, por vigencia."),
    "contribuciones_empleador": (_vig({"seguridad_social": 18.0, "obra_social": 6.0, "art_pct": 2.5,
                                       "art_fijo": 0.0, "seguro_vida_fijo": 0.0},
                                      "Dto. 814/01 y Ley 27.430 (referencia; validar con el contador)"),
                                 "Contribuciones patronales por vigencia. Validar con el contador la alícuota de DESAB y "
                                 "la ART contratada."),
    "topes": (_vig({"base_maxima": None, "base_minima": None}, "Resolución ANSES de movilidad del período: A COMPLETAR"),
              "Topes de la base imponible de aportes por vigencia (vacío = sin tope y la liquidación lo advierte). "
              "ANSES los actualiza cada mes: agregar una vigencia por resolución."),
    "ganancias": (_vig({"escala_anual": [], "deducciones_anuales": {"ganancia_no_imponible": 0, "especial": 0,
                                                                     "conyuge": 0, "hijo": 0}},
                       "Ley 20.628 arts. 30 y 94 y tablas ARCA del año: A COMPLETAR"),
                  "Ganancias 4ª categoría por vigencia. Escala anual: lista de tramos {desde, fijo, porcentaje}. "
                  "Vacía = no se retiene (la liquidación lo advierte)."),
    "asistencia": ({"tolerancia_min": 10, "umbral_extra_min": 30, "precision_max_m": 150,
                    "requiere_qr": True, "sabado_100_desde": "13:00", "selfie_aleatoria_pct": 10,
                    "salida_automatica_por_red": True, "minutos_sin_red_para_salida": 20},
                   "Reglas de fichada y de generación automática de novedades."),
    "feriados_ajustes": (AJUSTES_INICIALES,
                         "Ajustes al calendario calculado: no laborables y puentes por decreto, traslados, "
                         "feriados provinciales, locales por sucursal y gremiales por convenio."),
    "cuentas_contables": ({
        "sueldos": {str(k): f"5.1.01.06.001.{v}" for k, v in _SUF_SUELDOS.items()},
        "contribuciones": {str(k): f"5.1.01.06.003.{v}" for k, v in _SUF_CONTRIB.items()},
        "remuneraciones_a_pagar": "2.1.01.03.001.000",
        "aportes_a_depositar": "A_COMPLETAR",
        "cargas_sociales_a_pagar": "A_COMPLETAR",
        "sindicato_a_pagar": "A_COMPLETAR",
        "ganancias_a_depositar": "A_COMPLETAR",
        "embargos_a_depositar": "A_COMPLETAR",
        "adelantos_al_personal": "1.1.03.03.001.045",
        "banco_sueldos": "1.1.01.02.001.004",
        "otros_descuentos": "A_COMPLETAR",
    }, "Cuentas de Clarion para el asiento de sueldos (por IdSucursal). Validar con Contabilidad."),
    "egresos": ({"periodo_prueba_meses": 6, "topes_245": {}},
                "Período de prueba (LCT art. 92 bis, según reforma vigente) y tope del art. 245 por convenio "
                "(3 veces el promedio de remuneraciones del CCT, publicado por el Ministerio de Trabajo)."),
    "bancos": ({"predeterminado": "galicia", "plantillas": PLANTILLAS,
                 "clarion_cuenta_sueldos": {"id_banco": 3, "id_cta": 1, "descripcion": "Banco Galicia 303-0 Villegas"}},
               "Formatos de archivo de pago de haberes por banco y cuenta de Clarion desde la que se pagan los sueldos."),
    "margen_bruto": ({}, "Margen bruto por período y sucursal {\"2026-11\": {\"4\": 123456.78}} para medir costo "
                         "laboral / margen contra el objetivo de 11%. Se carga desde Clarion."),
    "presupuesto_personal": ({}, "Presupuesto de personal por ejercicio (julio a junio): dotación y costo laboral por sucursal y "
                                 "mes. Se propone desde la última liquidación en Presupuesto de personal y lo aprueba la Dirección."),
    "indice_valor": ({"pesos": {"objetivos": 50, "asistencia": 15, "productividad": 20, "hitos": 15},
                      "puestos_con_actividad_erp": ["Administrativo", "Facturación", "Tesorería", "Compras", "Cuentas corrientes"]},
                     "Ponderación del índice de aporte de valor (visible sólo para la Dirección)."),
    "clarion_consultas": (CONSULTAS, "Consultas de sólo lectura a Clarion (sucursales, margen bruto, usuarios). "
                                     + AVISO_MARGEN),
    "requisitos_ingreso": (REQUISITOS_INGRESO, "Documentación que debe presentar cada persona al ingresar (se "
                                              "controla contra los documentos escaneados del legajo)."),
    "procedimientos": (PROCEDIMIENTOS, "Procedimientos de RRHH paso a paso (ingreso, egreso, liquidación, SAC)."),
    "ultimo_deposito_aportes": ({"periodo": "", "fecha": "", "banco": ""},
                                "Leyenda obligatoria del recibo: último depósito de aportes."),
}


def get_param(db: Session, clave: str):
    p = db.get(Parametro, clave)
    if p is None:
        valor, desc = DEFAULTS[clave]
        p = Parametro(clave=clave, valor=valor, descripcion=desc)
        db.add(p)
        db.flush()
    return p.valor


def asegurar_parametros(db: Session) -> None:
    for clave in DEFAULTS:
        get_param(db, clave)
    db.commit()


def valor_vigente(valor, periodo: str | None):
    """Si el parámetro tiene vigencias, devuelve el valor de la última con desde <= período (AAAA-MM).
    Un valor sin vigencias (formato anterior) se usa tal cual."""
    if not (isinstance(valor, dict) and isinstance(valor.get("vigencias"), list)):
        return valor
    vig = sorted((v for v in valor["vigencias"] if isinstance(v, dict) and "desde" in v), key=lambda v: str(v["desde"]))
    if not vig:
        return {}
    if periodo is None:
        return vig[-1].get("valor", {})
    aplicables = [v for v in vig if str(v["desde"])[:7] <= periodo[:7]]
    return (aplicables[-1] if aplicables else vig[0]).get("valor", {})


def vigencia_de(valor, periodo: str) -> dict | None:
    """La vigencia (desde y norma) que se aplicó a un período, para dejarla en la liquidación."""
    if not (isinstance(valor, dict) and isinstance(valor.get("vigencias"), list)):
        return None
    vig = sorted((v for v in valor["vigencias"] if isinstance(v, dict) and "desde" in v), key=lambda v: str(v["desde"]))
    aplicables = [v for v in vig if str(v["desde"])[:7] <= periodo[:7]]
    v = aplicables[-1] if aplicables else (vig[0] if vig else None)
    return None if v is None else {"desde": v.get("desde"), "norma": v.get("norma", ""), "anterior_a_toda_vigencia": not aplicables}


def param_vigente(db: Session, clave: str, periodo: str | None):
    return valor_vigente(get_param(db, clave), periodo)


def validar_vigencias(valor) -> None:
    """Controla el formato al guardar desde la pantalla de Parámetros."""
    if not (isinstance(valor, dict) and "vigencias" in valor):
        return
    vig = valor["vigencias"]
    if not isinstance(vig, list) or not vig:
        raise ValueError("«vigencias» debe ser una lista con al menos una vigencia")
    vistos = set()
    for v in vig:
        if not isinstance(v, dict) or "desde" not in v or "valor" not in v:
            raise ValueError("cada vigencia necesita «desde» (AAAA-MM) y «valor»")
        d = str(v["desde"])
        if len(d) != 7 or d[4] != "-" or not (d[:4].isdigit() and d[5:].isdigit()) or not 1 <= int(d[5:]) <= 12:
            raise ValueError(f"«desde» inválido: {d} (usar AAAA-MM)")
        if d in vistos:
            raise ValueError(f"hay dos vigencias desde {d}")
        vistos.add(d)
