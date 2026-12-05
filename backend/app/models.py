"""Modelo de datos de RRHH DESAB.

Todo lo que pasa queda guardado ("memoria" del sistema):
- cada fichada, novedad, certificado y liquidación es un registro permanente;
- las liquidaciones cerradas son inmutables (hash de cierre);
- la tabla `auditoria` guarda quién cambió qué, antes y después, encadenada por hash.
"""
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def ahora() -> datetime:
    return datetime.now(timezone.utc)


Dinero = Numeric(14, 2)


class Sucursal(Base):
    """Sucursal de DESAB. `id` = IdSucursal de Clarion, para cruzar costos con el margen."""
    __tablename__ = "sucursales"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    nombre: Mapped[str] = mapped_column(String(80))
    localidad: Mapped[str] = mapped_column(String(80), default="")
    provincia: Mapped[str] = mapped_column(String(40), default="")
    negocio: Mapped[str] = mapped_column(String(40), default="Insumos")  # Insumos / Combustibles / Granos / Central
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    radio_m: Mapped[int] = mapped_column(Integer, default=250)
    qr_secret: Mapped[str] = mapped_column(String(64))
    activa: Mapped[bool] = mapped_column(Boolean, default=True)


class Convenio(Base):
    __tablename__ = "convenios"
    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(30), unique=True)
    nombre: Mapped[str] = mapped_column(String(120))
    jornada_mensual_horas: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("200"))
    antiguedad_pct_anual: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("1"))
    presentismo_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"))
    sindicato: Mapped[str] = mapped_column(String(80), default="")
    aporte_sindical_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"))
    cuota_solidaria_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"))
    categorias: Mapped[list["Categoria"]] = relationship(back_populates="convenio", cascade="all, delete-orphan")


class Categoria(Base):
    __tablename__ = "categorias"
    id: Mapped[int] = mapped_column(primary_key=True)
    convenio_id: Mapped[int] = mapped_column(ForeignKey("convenios.id"))
    nombre: Mapped[str] = mapped_column(String(80))
    basico: Mapped[Decimal] = mapped_column(Dinero)
    vigente_desde: Mapped[date | None] = mapped_column(Date, nullable=True)
    convenio: Mapped[Convenio] = relationship(back_populates="categorias")


class Puesto(Base):
    """Descripción de puesto + manual de procedimientos + escalón de carrera."""
    __tablename__ = "puestos"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(120))
    area: Mapped[str] = mapped_column(String(80), default="")
    nivel: Mapped[int] = mapped_column(Integer, default=1)
    objetivo: Mapped[str] = mapped_column(Text, default="")
    tareas: Mapped[str] = mapped_column(Text, default="")
    procedimientos: Mapped[str] = mapped_column(Text, default="")
    competencias: Mapped[str] = mapped_column(Text, default="")
    reporta_a_id: Mapped[int | None] = mapped_column(ForeignKey("puestos.id"), nullable=True)
    siguiente_puesto_id: Mapped[int | None] = mapped_column(ForeignKey("puestos.id"), nullable=True)
    requisitos_ascenso: Mapped[str] = mapped_column(Text, default="")


class Empleado(Base):
    __tablename__ = "empleados"
    id: Mapped[int] = mapped_column(primary_key=True)
    legajo: Mapped[str] = mapped_column(String(20), unique=True)
    apellido: Mapped[str] = mapped_column(String(80))
    nombre: Mapped[str] = mapped_column(String(80))
    # CUIL y fecha de ingreso pueden faltar en los legajos importados del organigrama: RRHH los completa antes de
    # la primera liquidación (sin ellos la persona no entra en la liquidación ni en la asistencia).
    cuil: Mapped[str | None] = mapped_column(String(11), unique=True, nullable=True)
    email: Mapped[str] = mapped_column(String(120), default="")
    telefono: Mapped[str] = mapped_column(String(40), default="")
    fecha_ingreso: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_nacimiento: Mapped[date | None] = mapped_column(Date, nullable=True)  # cumpleaños en el muro
    fecha_egreso: Mapped[date | None] = mapped_column(Date, nullable=True)
    sucursal_id: Mapped[int] = mapped_column(ForeignKey("sucursales.id"))
    puesto_id: Mapped[int | None] = mapped_column(ForeignKey("puestos.id"), nullable=True)
    convenio_id: Mapped[int | None] = mapped_column(ForeignKey("convenios.id"), nullable=True)
    categoria_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True)
    sueldo_fuera_convenio: Mapped[Decimal | None] = mapped_column(Dinero, nullable=True)
    jefe_id: Mapped[int | None] = mapped_column(ForeignKey("empleados.id"), nullable=True)
    cbu: Mapped[str] = mapped_column(String(22), default="")
    obra_social: Mapped[str] = mapped_column(String(80), default="")
    obra_social_codigo: Mapped[str] = mapped_column(String(6), default="")
    horario_entrada: Mapped[str] = mapped_column(String(5), default="08:00")
    horario_salida: Mapped[str] = mapped_column(String(5), default="17:00")
    dias_laborables: Mapped[str] = mapped_column(String(20), default="1,2,3,4,5")  # 1=lunes
    conyuge: Mapped[bool] = mapped_column(Boolean, default=False)
    hijos: Mapped[int] = mapped_column(Integer, default=0)
    clarion_usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # para medir actividad en el ERP
    clarion_vendedor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # IdVendedor en Clarion
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    organigrama_id: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)  # id en la semilla

    sucursal: Mapped[Sucursal] = relationship()
    puesto: Mapped[Puesto | None] = relationship()
    convenio: Mapped[Convenio | None] = relationship()
    categoria: Mapped[Categoria | None] = relationship()

    @property
    def nombre_completo(self) -> str:
        return f"{self.apellido}, {self.nombre}"


ROLES = ("empleado", "jefe", "gerente", "rrhh", "contable", "direccion", "admin", "kiosco")


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    rol: Mapped[str] = mapped_column(String(20), default="empleado")
    empleado_id: Mapped[int | None] = mapped_column(ForeignKey("empleados.id"), nullable=True)
    sucursal_kiosco_id: Mapped[int | None] = mapped_column(ForeignKey("sucursales.id"), nullable=True)
    sucursales_gerencia: Mapped[list] = mapped_column(JSON, default=list)  # sucursales que aprueba un gerente
    nombre: Mapped[str] = mapped_column(String(120), default="")  # para usuarios sin legajo (consultores, auditores)
    vence: Mapped[date | None] = mapped_column(Date, nullable=True)  # acceso hasta (inclusive); vacío = sin vencimiento
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_activo: Mapped[bool] = mapped_column(Boolean, default=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    debe_cambiar_clave: Mapped[bool] = mapped_column(Boolean, default=True)
    intentos_fallidos: Mapped[int] = mapped_column(Integer, default=0)
    bloqueado_hasta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    empleado: Mapped[Empleado | None] = relationship()


class Dispositivo(Base):
    __tablename__ = "dispositivos"
    __table_args__ = (UniqueConstraint("usuario_id", "device_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    device_id: Mapped[str] = mapped_column(String(64))
    descripcion: Mapped[str] = mapped_column(String(200), default="")
    aprobado: Mapped[bool] = mapped_column(Boolean, default=False)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class Fichada(Base):
    __tablename__ = "fichadas"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(1))  # E entrada / S salida
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    precision_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    sucursal_id: Mapped[int | None] = mapped_column(ForeignKey("sucursales.id"), nullable=True)
    distancia_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    dentro_geocerca: Mapped[bool] = mapped_column(Boolean, default=False)
    dispositivo_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    qr_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    metodo: Mapped[str] = mapped_column(String(10), default="app")  # app / qr / reloj / manual
    estado: Mapped[str] = mapped_column(String(10), default="ok")  # ok / revisar / anulada
    ip: Mapped[str] = mapped_column(String(64), default="")
    red_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    selfie_ruta: Mapped[str | None] = mapped_column(String(300), nullable=True)
    observacion: Mapped[str] = mapped_column(String(200), default="")
    empleado: Mapped[Empleado] = relationship()


class AgenteRed(Base):
    """Agente instalado en el router/servidor de cada sucursal que informa quién está conectado a la red
    de DESAB (RADIUS accounting del Wi-Fi corporativo, leases DHCP o la lista de clientes del access point)."""
    __tablename__ = "agentes_red"
    id: Mapped[int] = mapped_column(primary_key=True)
    sucursal_id: Mapped[int] = mapped_column(ForeignKey("sucursales.id"))
    nombre: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    redes_ip: Mapped[str] = mapped_column(String(300), default="")  # IP públicas/rangos de la sucursal (CIDR, coma)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    ultimo_contacto: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IdentificadorRed(Base):
    """Usuario del Wi-Fi corporativo (802.1X) o dirección MAC del celular registrado de cada persona."""
    __tablename__ = "identificadores_red"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(10))  # radius / mac
    valor: Mapped[str] = mapped_column(String(80), unique=True)


class PresenciaRed(Base):
    """Intervalo de conexión de una persona a la red de una sucursal (se abre y se extiende con cada aviso)."""
    __tablename__ = "presencias_red"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    sucursal_id: Mapped[int] = mapped_column(ForeignKey("sucursales.id"))
    desde: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    hasta: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    abierta: Mapped[bool] = mapped_column(Boolean, default=True)


class JornadaDia(Base):
    """Resultado del procesamiento diario: horas trabajadas por persona y día, y de dónde salieron."""
    __tablename__ = "jornadas"
    __table_args__ = (UniqueConstraint("empleado_id", "fecha"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    fecha: Mapped[date] = mapped_column(Date, index=True)
    entrada: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    salida: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    minutos_trabajados: Mapped[int] = mapped_column(Integer, default=0)
    minutos_red: Mapped[int] = mapped_column(Integer, default=0)
    minutos_teoricos: Mapped[int] = mapped_column(Integer, default=0)
    tardanza_min: Mapped[int] = mapped_column(Integer, default=0)
    extra_min: Mapped[int] = mapped_column(Integer, default=0)
    estado: Mapped[str] = mapped_column(String(20), default="ok")  # ok / ausente / licencia / feriado / incompleta / franco
    fuente: Mapped[str] = mapped_column(String(20), default="qr")  # qr / red / mixta / manual
    observacion: Mapped[str] = mapped_column(String(300), default="")


TIPOS_NOVEDAD = {
    "HE50": ("Horas extra 50%", "horas"),
    "HE100": ("Horas extra 100%", "horas"),
    "AUS_INJ": ("Ausencia injustificada", "dias"),
    "TARDANZA": ("Llegada tarde", "minutos"),
    "LIC_ENF": ("Licencia por enfermedad", "dias"),
    "LIC_VAC": ("Vacaciones", "dias"),
    "LIC_ESP": ("Licencia especial paga", "dias"),
    "PREMIO": ("Premio / bonificación remunerativa", "importe"),
    "NO_REM": ("Suma no remunerativa", "importe"),
    "ADELANTO": ("Adelanto de sueldo", "importe"),
    "EMBARGO": ("Embargo judicial", "importe"),
    "RETRO": ("Retroactivo por acuerdo paritario", "importe"),
    "FERIADO_TRAB": ("Feriado trabajado", "dias"),
    "OTRO": ("Otra novedad (informativa)", "cantidad"),
}


class Novedad(Base):
    __tablename__ = "novedades"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(10))
    fecha: Mapped[date] = mapped_column(Date, index=True)
    fecha_hasta: Mapped[date | None] = mapped_column(Date, nullable=True)
    cantidad: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"))
    importe: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    detalle: Mapped[str] = mapped_column(String(300), default="")
    origen: Mapped[str] = mapped_column(String(10), default="empleado")  # empleado / sistema / jefe / rrhh
    estado: Mapped[str] = mapped_column(String(10), default="pendiente")  # pendiente / aprobada / rechazada
    aprobado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    aprobado_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    motivo_rechazo: Mapped[str] = mapped_column(String(200), default="")
    liquidacion_id: Mapped[int | None] = mapped_column(ForeignKey("liquidaciones.id"), nullable=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    empleado: Mapped[Empleado] = relationship()

    @property
    def periodo(self) -> str:
        return self.fecha.strftime("%Y-%m")


class Certificado(Base):
    """Certificado médico. El archivo se guarda cifrado; el diagnóstico no se registra en la base."""
    __tablename__ = "certificados"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    novedad_id: Mapped[int | None] = mapped_column(ForeignKey("novedades.id"), nullable=True)
    nombre_archivo: Mapped[str] = mapped_column(String(200))
    mime: Mapped[str] = mapped_column(String(80))
    ruta: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    estado: Mapped[str] = mapped_column(String(10), default="pendiente")  # pendiente / validado / rechazado
    validado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    subido: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


ESTADOS_LIQ = ("BORRADOR", "CALCULADA", "APROBADA_GERENCIAS", "APROBADA_RRHH", "FIRMADA_DIRECCION", "CERRADA")


class Liquidacion(Base):
    __tablename__ = "liquidaciones"
    __table_args__ = (UniqueConstraint("periodo", "tipo", "numero"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    periodo: Mapped[str] = mapped_column(String(7))  # AAAA-MM
    tipo: Mapped[str] = mapped_column(String(10), default="MENSUAL")  # MENSUAL / SAC
    numero: Mapped[int] = mapped_column(Integer, default=1)
    estado: Mapped[str] = mapped_column(String(20), default="BORRADOR")
    fecha_pago: Mapped[date | None] = mapped_column(Date, nullable=True)
    creada_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    aprobada_rrhh_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    aprobada_rrhh_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    firmada_direccion_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    firmada_direccion_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hash_cierre: Mapped[str | None] = mapped_column(String(64), nullable=True)
    advertencias: Mapped[list] = mapped_column(JSON, default=list)
    banco: Mapped[str] = mapped_column(String(30), default="galicia")
    archivo_banco_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    archivo_banco_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pago_estado: Mapped[str] = mapped_column(String(20), default="pendiente")  # pendiente / enviado / conciliado / con_diferencias
    recibos: Mapped[list["Recibo"]] = relationship(back_populates="liquidacion", cascade="all, delete-orphan")


class Recibo(Base):
    __tablename__ = "recibos"
    __table_args__ = (UniqueConstraint("liquidacion_id", "empleado_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    liquidacion_id: Mapped[int] = mapped_column(ForeignKey("liquidaciones.id"), index=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    remunerativo: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    no_remunerativo: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    descuentos: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    neto: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    contribuciones: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    ganancia_neta_acumulada: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    ganancias_retenido_acumulado: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    lineas: Mapped[list] = mapped_column(JSON, default=list)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    codigo_verificacion: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    pdf_ruta: Mapped[str | None] = mapped_column(String(300), nullable=True)
    pdf_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    firma_empleador: Mapped[str | None] = mapped_column(Text, nullable=True)
    firma_directorio_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    firma_directorio_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    conformidad: Mapped[str | None] = mapped_column(String(12), nullable=True)  # FIRMADO / DISCONFORME
    conformidad_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    conformidad_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observacion_empleado: Mapped[str] = mapped_column(String(500), default="")
    liquidacion: Mapped[Liquidacion] = relationship(back_populates="recibos")
    empleado: Mapped[Empleado] = relationship()


class Parametro(Base):
    """Parámetros legales y de negocio (porcentajes, escalas, feriados, cuentas contables)."""
    __tablename__ = "parametros"
    clave: Mapped[str] = mapped_column(String(60), primary_key=True)
    valor: Mapped[dict | list] = mapped_column(JSON)
    descripcion: Mapped[str] = mapped_column(String(300), default="")
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)


class Auditoria(Base):
    __tablename__ = "auditoria"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    accion: Mapped[str] = mapped_column(String(60))
    entidad: Mapped[str] = mapped_column(String(40))
    entidad_id: Mapped[str] = mapped_column(String(40), default="")
    antes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    despues: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ip: Mapped[str] = mapped_column(String(64), default="")
    hash_prev: Mapped[str] = mapped_column(String(64), default="")
    hash: Mapped[str] = mapped_column(String(64), default="")


# ---------------------------------------------------------------- convenios colectivos y paritarias

class EscalaSalarial(Base):
    """Básico de una categoría con su vigencia. Cada acuerdo paritario agrega filas nuevas: el historial
    queda guardado y el motor toma la escala vigente al último día del período liquidado."""
    __tablename__ = "escalas_salariales"
    __table_args__ = (UniqueConstraint("categoria_id", "vigente_desde"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    categoria_id: Mapped[int] = mapped_column(ForeignKey("categorias.id"), index=True)
    vigente_desde: Mapped[date] = mapped_column(Date)
    basico: Mapped[Decimal] = mapped_column(Dinero)
    documento_id: Mapped[int | None] = mapped_column(ForeignKey("documentos_convenio.id"), nullable=True)
    categoria: Mapped[Categoria] = relationship()


class ConceptoConvenio(Base):
    """Concepto de liquidación definido por fórmula (adicionales del CCT, sumas no remunerativas de un acuerdo,
    descuentos convencionales). La fórmula se evalúa con un intérprete seguro (sin acceso al sistema)."""
    __tablename__ = "conceptos_convenio"
    id: Mapped[int] = mapped_column(primary_key=True)
    convenio_id: Mapped[int] = mapped_column(ForeignKey("convenios.id"), index=True)
    codigo: Mapped[str] = mapped_column(String(10))
    nombre: Mapped[str] = mapped_column(String(120))
    tipo: Mapped[str] = mapped_column(String(6))  # REM / NOREM / DESC
    formula: Mapped[str] = mapped_column(Text)
    condicion: Mapped[str] = mapped_column(Text, default="")
    base_legal: Mapped[str] = mapped_column(String(200), default="")
    vigente_desde: Mapped[date | None] = mapped_column(Date, nullable=True)
    vigente_hasta: Mapped[date | None] = mapped_column(Date, nullable=True)
    documento_id: Mapped[int | None] = mapped_column(ForeignKey("documentos_convenio.id"), nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)


class DocumentoConvenio(Base):
    """Texto del CCT o de un acuerdo paritario (PDF o texto), guardado con su hash y el texto extraído."""
    __tablename__ = "documentos_convenio"
    id: Mapped[int] = mapped_column(primary_key=True)
    convenio_id: Mapped[int] = mapped_column(ForeignKey("convenios.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(10))  # CCT / ACUERDO / RESOLUCION
    titulo: Mapped[str] = mapped_column(String(200))
    fecha_firma: Mapped[date | None] = mapped_column(Date, nullable=True)
    homologacion: Mapped[str] = mapped_column(String(120), default="")
    ruta: Mapped[str] = mapped_column(String(300), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="")
    texto: Mapped[str] = mapped_column(Text, default="")
    subido: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class ActualizacionConvenio(Base):
    """Propuesta de actualización (escalas y conceptos) leída de un acuerdo. No se aplica sin aprobación."""
    __tablename__ = "actualizaciones_convenio"
    id: Mapped[int] = mapped_column(primary_key=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey("documentos_convenio.id"))
    convenio_id: Mapped[int] = mapped_column(ForeignKey("convenios.id"))
    metodo: Mapped[str] = mapped_column(String(10), default="lectura")  # lectura / ia / manual
    propuesta: Mapped[dict] = mapped_column(JSON, default=dict)
    estado: Mapped[str] = mapped_column(String(10), default="pendiente")  # pendiente / aplicada / descartada
    aplicada_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    aplicada_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resultado: Mapped[dict] = mapped_column(JSON, default=dict)


class DocumentoLegajo(Base):
    """Documentación del legajo (DNI, alta temprana, contrato, títulos, constancias). Archivo cifrado."""
    __tablename__ = "documentos_legajo"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    categoria: Mapped[str] = mapped_column(String(40))  # DNI / ALTA / CONTRATO / TITULO / CBU / OTRO
    titulo: Mapped[str] = mapped_column(String(200))
    nombre_archivo: Mapped[str] = mapped_column(String(200))
    mime: Mapped[str] = mapped_column(String(80))
    ruta: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    vence: Mapped[date | None] = mapped_column(Date, nullable=True)
    subido: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class Evaluacion(Base):
    """Evaluación de desempeño anual por competencias del puesto (plan de carrera)."""
    __tablename__ = "evaluaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    periodo: Mapped[str] = mapped_column(String(10))
    evaluador_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    puntajes: Mapped[dict] = mapped_column(JSON, default=dict)  # competencia -> 1..5
    fortalezas: Mapped[str] = mapped_column(Text, default="")
    a_mejorar: Mapped[str] = mapped_column(Text, default="")
    plan_desarrollo: Mapped[str] = mapped_column(Text, default="")
    listo_para_ascenso: Mapped[bool] = mapped_column(Boolean, default=False)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class AprobacionLiquidacion(Base):
    """Cada firma del circuito: gerencias (por sucursal), RRHH/Administración y Dirección."""
    __tablename__ = "aprobaciones_liquidacion"
    id: Mapped[int] = mapped_column(primary_key=True)
    liquidacion_id: Mapped[int] = mapped_column(ForeignKey("liquidaciones.id"), index=True)
    nivel: Mapped[str] = mapped_column(String(20))  # GERENCIA / RRHH / DIRECCION / BANCO
    sucursal_id: Mapped[int | None] = mapped_column(ForeignKey("sucursales.id"), nullable=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    decision: Mapped[str] = mapped_column(String(12))  # aprobada / observada
    comentario: Mapped[str] = mapped_column(String(500), default="")
    total_neto: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class ConciliacionPago(Base):
    """Control de lo liquidado contra lo efectivamente acreditado por el banco."""
    __tablename__ = "conciliaciones_pago"
    id: Mapped[int] = mapped_column(primary_key=True)
    liquidacion_id: Mapped[int] = mapped_column(ForeignKey("liquidaciones.id"), index=True)
    fuente: Mapped[str] = mapped_column(String(20))  # extracto / rendicion / clarion
    archivo_sha256: Mapped[str] = mapped_column(String(64), default="")
    total_liquidado: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    total_pagado: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    diferencias: Mapped[int] = mapped_column(Integer, default=0)
    detalle: Mapped[list] = mapped_column(JSON, default=list)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


# ---------------------------------------------------------------- desempeño, objetivos y aporte de valor

class Objetivo(Base):
    """Objetivo de una persona. RECURRENTE = se mide todos los meses; PUNTUAL = un logro con fecha límite."""
    __tablename__ = "objetivos"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    titulo: Mapped[str] = mapped_column(String(160))
    descripcion: Mapped[str] = mapped_column(Text, default="")
    tipo: Mapped[str] = mapped_column(String(10), default="RECURRENTE")
    indicador: Mapped[str] = mapped_column(String(120), default="")
    meta: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("1"))
    unidad: Mapped[str] = mapped_column(String(30), default="")
    mayor_es_mejor: Mapped[bool] = mapped_column(Boolean, default=True)
    peso: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("1"))
    fuente: Mapped[str] = mapped_column(String(20), default="manual")  # manual / asistencia / clarion
    desde: Mapped[date] = mapped_column(Date)
    hasta: Mapped[date | None] = mapped_column(Date, nullable=True)
    creado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class AvanceObjetivo(Base):
    __tablename__ = "avances_objetivo"
    __table_args__ = (UniqueConstraint("objetivo_id", "periodo"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    objetivo_id: Mapped[int] = mapped_column(ForeignKey("objetivos.id"), index=True)
    periodo: Mapped[str] = mapped_column(String(7))
    valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    comentario: Mapped[str] = mapped_column(String(500), default="")
    cargado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    validado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    validado_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    objetivo: Mapped[Objetivo] = relationship()


class Hito(Base):
    """Logro concreto registrado por el jefe o la gerencia (cierre de una venta grande, mejora de un proceso...)."""
    __tablename__ = "hitos"
    id: Mapped[int] = mapped_column(primary_key=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id"), index=True)
    fecha: Mapped[date] = mapped_column(Date)
    titulo: Mapped[str] = mapped_column(String(160))
    descripcion: Mapped[str] = mapped_column(Text, default="")
    impacto: Mapped[int] = mapped_column(Integer, default=2)  # 1 bajo / 2 medio / 3 alto
    registrado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)


class PropuestaClarion(Base):
    """Todo lo que se va a registrar en Clarion pasa primero por acá: propuesta → aprobación contable
    (operativo: Antonela) → registración (integración a cargo de Sistemas: Patricio)."""
    __tablename__ = "propuestas_clarion"
    id: Mapped[int] = mapped_column(primary_key=True)
    liquidacion_id: Mapped[int | None] = mapped_column(ForeignKey("liquidaciones.id"), nullable=True, index=True)
    tipo: Mapped[str] = mapped_column(String(30))  # ASIENTO_DEVENGAMIENTO / ASIENTO_PAGO
    fecha: Mapped[date | None] = mapped_column(Date, nullable=True)
    descripcion: Mapped[str] = mapped_column(String(200), default="")
    lineas: Mapped[list] = mapped_column(JSON, default=list)
    avisos: Mapped[list] = mapped_column(JSON, default=list)
    total_debe: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    total_haber: Mapped[Decimal] = mapped_column(Dinero, default=Decimal("0"))
    sha256: Mapped[str] = mapped_column(String(64), default="")
    estado: Mapped[str] = mapped_column(String(20), default="propuesta")  # propuesta / aprobada / registrada / rechazada / error
    aprobado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    aprobado_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observacion: Mapped[str] = mapped_column(String(500), default="")
    registrado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    registrado_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    referencia_clarion: Mapped[str] = mapped_column(String(60), default="")  # N° de asiento devuelto por Clarion
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class PasoControl(Base):
    """Paso cumplido de un procedimiento (ingreso, egreso, mensual, SAC) para un legajo o una liquidación."""
    __tablename__ = "pasos_control"
    __table_args__ = (UniqueConstraint("procedimiento", "ref_id", "paso"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    procedimiento: Mapped[str] = mapped_column(String(20))
    ref_id: Mapped[int] = mapped_column(Integer, index=True)  # empleado_id o liquidacion_id según el ámbito
    paso: Mapped[int] = mapped_column(Integer)
    hecho: Mapped[bool] = mapped_column(Boolean, default=True)
    nota: Mapped[str] = mapped_column(String(300), default="")
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


# ---------------------------------------------------------------- reuniones

class Reunion(Base):
    """Reunión planificada (objetivo, agenda, participantes) que se graba, se transcribe con el nombre de
    quién habla, se resume en una minuta y se evalúa contra su objetivo."""
    __tablename__ = "reuniones"
    id: Mapped[int] = mapped_column(primary_key=True)
    titulo: Mapped[str] = mapped_column(String(160))
    objetivo: Mapped[str] = mapped_column(Text)
    agenda: Mapped[list] = mapped_column(JSON, default=list)  # [{tema, minutos, responsable}]
    fecha_hora: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duracion_estimada_min: Mapped[int] = mapped_column(Integer, default=60)
    modalidad: Mapped[str] = mapped_column(String(12), default="virtual")  # virtual / presencial / mixta
    lugar: Mapped[str] = mapped_column(String(160), default="")
    sala_virtual: Mapped[str] = mapped_column(String(80), default="")
    organizador_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    participantes: Mapped[list] = mapped_column(JSON, default=list)  # ids de usuario
    destinatarios_extra: Mapped[list] = mapped_column(JSON, default=list)  # emails además de la Dirección
    documentos_previos: Mapped[str] = mapped_column(Text, default="")
    reunion_anterior_id: Mapped[int | None] = mapped_column(ForeignKey("reuniones.id"), nullable=True)
    estado: Mapped[str] = mapped_column(String(12), default="programada")  # programada/en_curso/finalizada/procesada
    inicio_real: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fin_real: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    asistentes: Mapped[list] = mapped_column(JSON, default=list)  # [{usuario_id, nombre, ingreso, egreso, consentimiento}]
    transcripcion: Mapped[list] = mapped_column(JSON, default=list)  # [{t, hablante_id, hablante, texto}]
    minuta: Mapped[dict] = mapped_column(JSON, default=dict)
    juicio: Mapped[dict] = mapped_column(JSON, default=dict)
    enviada_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enviada_a: Mapped[list] = mapped_column(JSON, default=list)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class FragmentoAudio(Base):
    """Audio de UNA persona (su propio micrófono, con su usuario) o de la sala (grabación grupal)."""
    __tablename__ = "fragmentos_audio"
    id: Mapped[int] = mapped_column(primary_key=True)
    reunion_id: Mapped[int] = mapped_column(ForeignKey("reuniones.id"), index=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)  # None = micrófono de sala
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duracion_s: Mapped[float] = mapped_column(Float, default=0)
    ruta: Mapped[str] = mapped_column(String(300))
    mime: Mapped[str] = mapped_column(String(60), default="audio/webm")
    estado: Mapped[str] = mapped_column(String(12), default="pendiente")  # pendiente / transcripto / error
    segmentos: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(String(300), default="")


# ---------------------------------------------------------------- comunicación interna (muro, encuestas, celebraciones)

class Publicacion(Base):
    """Publicación del muro: post de cualquier persona, anuncio o encuesta de RRHH. `area` vacía = para todos."""
    __tablename__ = "publicaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    autor_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(10), default="post")  # post / anuncio / encuesta
    titulo: Mapped[str] = mapped_column(String(200), default="")
    cuerpo: Mapped[str] = mapped_column(Text)
    area: Mapped[str] = mapped_column(String(80), default="")
    fijada: Mapped[bool] = mapped_column(Boolean, default=False)
    creada: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)


class OpcionEncuesta(Base):
    __tablename__ = "opciones_encuesta"
    id: Mapped[int] = mapped_column(primary_key=True)
    publicacion_id: Mapped[int] = mapped_column(ForeignKey("publicaciones.id", ondelete="CASCADE"), index=True)
    texto: Mapped[str] = mapped_column(String(200))
    orden: Mapped[int] = mapped_column(Integer, default=0)


class Voto(Base):
    __tablename__ = "votos"
    __table_args__ = (UniqueConstraint("publicacion_id", "usuario_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    publicacion_id: Mapped[int] = mapped_column(ForeignKey("publicaciones.id", ondelete="CASCADE"), index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    opcion_id: Mapped[int] = mapped_column(ForeignKey("opciones_encuesta.id", ondelete="CASCADE"))


class Reaccion(Base):
    __tablename__ = "reacciones"
    __table_args__ = (UniqueConstraint("publicacion_id", "usuario_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    publicacion_id: Mapped[int] = mapped_column(ForeignKey("publicaciones.id", ondelete="CASCADE"), index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))


class Comentario(Base):
    __tablename__ = "comentarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    publicacion_id: Mapped[int] = mapped_column(ForeignKey("publicaciones.id", ondelete="CASCADE"), index=True)
    autor_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    cuerpo: Mapped[str] = mapped_column(String(2000))
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
