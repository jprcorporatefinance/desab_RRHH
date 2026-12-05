"""Requisitos de ingreso y procedimientos de RRHH (paso a paso, con quién lo hace y dónde queda la constancia).

Se editan desde Parámetros. Cada procedimiento se convierte en una lista de control que queda guardada por
legajo (ingreso / egreso) o por liquidación (mensual, SAC), con quién marcó cada paso y cuándo.
"""
REQUISITOS_INGRESO = [
    {"codigo": "DNI", "titulo": "DNI (frente y dorso)", "obligatorio": True},
    {"codigo": "CUIL", "titulo": "Constancia de CUIL", "obligatorio": True},
    {"codigo": "DOMICILIO", "titulo": "Declaración jurada de domicilio", "obligatorio": True},
    {"codigo": "CBU", "titulo": "Constancia de CBU de cuenta sueldo a su nombre", "obligatorio": True},
    {"codigo": "APTO", "titulo": "Examen preocupacional (apto médico)", "obligatorio": True},
    {"codigo": "FAMILIA", "titulo": "Datos de grupo familiar y partidas (asignaciones, obra social, Ganancias)", "obligatorio": False},
    {"codigo": "OBRA_SOCIAL", "titulo": "Opción de obra social", "obligatorio": False},
    {"codigo": "ESTUDIOS", "titulo": "Títulos o certificados de estudios exigidos por el puesto", "obligatorio": False},
    {"codigo": "LICENCIA", "titulo": "Licencia de conducir (si el puesto maneja)", "obligatorio": False},
    {"codigo": "FOTO", "titulo": "Foto carnet (para el legajo y la app)", "obligatorio": False},
    {"codigo": "ALTA", "titulo": "Constancia de alta temprana (Mi Simplificación, ARCA)", "obligatorio": True},
    {"codigo": "CONTRATO", "titulo": "Contrato / notificación de condiciones firmada", "obligatorio": True},
    {"codigo": "REGLAMENTO", "titulo": "Notificación del reglamento interno y del manual del puesto", "obligatorio": True},
    {"codigo": "ART", "titulo": "Alta en la nómina de la ART", "obligatorio": True},
]

PROCEDIMIENTOS = {
    "ingreso": {"titulo": "Ingreso de personal", "ambito": "empleado", "pasos": [
        {"paso": "Reunir la documentación de ingreso (requisitos) y escanearla en el legajo", "responsable": "RRHH"},
        {"paso": "Examen preocupacional y apto médico", "responsable": "RRHH"},
        {"paso": "Alta temprana en ARCA – Mi Simplificación, ANTES del inicio de tareas; guardar la constancia",
         "responsable": "RRHH"},
        {"paso": "Alta en la nómina de la ART", "responsable": "RRHH"},
        {"paso": "Cargar el legajo: sucursal, puesto, convenio, categoría, horario, jefe, CBU", "responsable": "RRHH"},
        {"paso": "Crear el usuario de la app y registrar su celular (y su usuario de Wi-Fi o MAC)", "responsable": "RRHH"},
        {"paso": "Notificar reglamento interno, manual del puesto y objetivos iniciales", "responsable": "Jefe"},
    ]},
    "egreso": {"titulo": "Egreso de personal", "ambito": "empleado", "pasos": [
        {"paso": "Registrar la fecha y el motivo del egreso; calcular la liquidación final en el sistema", "responsable": "RRHH"},
        {"paso": "Notificación fehaciente (telegrama o carta documento) o recepción de la renuncia", "responsable": "RRHH"},
        {"paso": "Baja en ARCA – Mi Simplificación (dentro de los 5 días del egreso); guardar la constancia",
         "responsable": "RRHH"},
        {"paso": "Liquidación final aprobada por Dirección y pagada (art. 128 LCT: plazo de pago)", "responsable": "RRHH"},
        {"paso": "Certificado de trabajo y de aportes (art. 80 LCT) entregado", "responsable": "RRHH"},
        {"paso": "Baja del usuario, celular y Wi-Fi; devolución de herramientas", "responsable": "Sistemas"},
    ]},
    "mensual": {"titulo": "Liquidación mensual, Libro de Sueldos Digital y F.931", "ambito": "liquidacion", "pasos": [
        {"paso": "Cerrar novedades del mes (aprobadas por jefes) y procesar asistencia", "responsable": "RRHH"},
        {"paso": "Calcular la liquidación y revisar advertencias", "responsable": "RRHH"},
        {"paso": "Aprobación de cada gerencia por sucursal", "responsable": "Gerencias"},
        {"paso": "Control de RRHH / Administración", "responsable": "RRHH"},
        {"paso": "Firma de la Dirección (emite recibos firmados)", "responsable": "Dirección"},
        {"paso": "Archivo del banco generado y transferencia autorizada en Galicia Office", "responsable": "Tesorería"},
        {"paso": "Conciliación del pago contra el extracto / Clarion", "responsable": "RRHH"},
        {"paso": "ARCA – Libro de Sueldos Digital: importar el TXT (registros 01-03) y validar", "responsable": "RRHH"},
        {"paso": "ARCA – completar datos del F.931 y generar la declaración jurada desde el LSD", "responsable": "RRHH"},
        {"paso": "Presentar el F.931 y guardar el acuse", "responsable": "RRHH"},
        {"paso": "Generar el VEP y pagar seguridad social antes del vencimiento (según terminación del CUIT)",
         "responsable": "Tesorería"},
        {"paso": "Pagar sindicatos, ART y retenciones de Ganancias; registrar el último depósito de aportes",
         "responsable": "Tesorería"},
        {"paso": "Asiento de sueldos y de pago aprobado por Contabilidad y registrado en Clarion", "responsable": "Contabilidad"},
        {"paso": "Rúbrica del período en el LSD y archivo de constancias", "responsable": "RRHH"},
    ]},
    "sac": {"titulo": "Sueldo anual complementario (junio y diciembre)", "ambito": "liquidacion", "pasos": [
        {"paso": "Verificar que estén aprobadas las liquidaciones mensuales del semestre", "responsable": "RRHH"},
        {"paso": "Calcular SAC (50% de la mejor remuneración del semestre, proporcional)", "responsable": "RRHH"},
        {"paso": "Mismo circuito de aprobación, banco, LSD, F.931 y Clarion que la mensual", "responsable": "RRHH"},
        {"paso": "Pagar a más tardar el 30/6 y el 18/12 (más 4 días hábiles, art. 122 LCT)", "responsable": "Tesorería"},
    ]},
}
