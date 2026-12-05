"""Asistencia: fichada por celular con QR rotativo + GPS + dispositivo registrado, presencia en la red de la
sucursal, y procesamiento diario que calcula horas y genera las novedades automáticamente.

Cómo se controla que la persona esté y sea quien dice:
1. QR rotativo: una tablet en cada sucursal muestra un código que cambia cada 30 s (TOTP). Escanearlo con la
   cámara abre la app ya con el código: no sirve una foto vieja ni un código mandado por WhatsApp.
2. GPS: la posición tiene que caer dentro del radio de la sucursal y con precisión suficiente.
3. Dispositivo: el celular queda vinculado al legajo; un celular nuevo queda "a revisar" hasta que RRHH lo apruebe.
4. Red: si la fichada viene desde la red de la sucursal, suma una prueba más.
5. Selfie aleatoria: un porcentaje configurable de las fichadas pide una foto (se guarda cifrada).
Horas automáticas: el agente de red informa cada pocos minutos qué celulares registrados están conectados al
Wi-Fi de la sucursal; con eso se cierra sola la salida que alguien se olvidó de fichar y se detectan
presencias sin fichada.
"""
import ipaddress
import math
from datetime import date, datetime, time, timedelta, timezone

import pyotp
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .feriados import calendario
from .models import (AgenteRed, Empleado, Fichada, IdentificadorRed, JornadaDia, Novedad, PresenciaRed, Sucursal)
from .params import get_param

TZ = timezone(timedelta(hours=settings.tz_offset_hours))


def distancia_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def sucursal_mas_cercana(db: Session, lat: float, lon: float) -> tuple[Sucursal | None, float | None]:
    mejor, dmin = None, None
    for s in db.scalars(select(Sucursal).where(Sucursal.activa, Sucursal.lat.is_not(None))):
        d = distancia_m(lat, lon, s.lat, s.lon)
        if dmin is None or d < dmin:
            mejor, dmin = s, d
    return mejor, dmin


def codigo_qr(s: Sucursal) -> str:
    return pyotp.TOTP(s.qr_secret, interval=30).now()


def qr_valido(s: Sucursal, codigo: str | None) -> bool:
    return bool(codigo) and pyotp.TOTP(s.qr_secret, interval=30).verify(codigo, valid_window=1)


def ip_en_red_de(db: Session, ip: str, sucursal_id: int | None) -> bool:
    if not ip or sucursal_id is None:
        return False
    try:
        dir_ip = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for ag in db.scalars(select(AgenteRed).where(AgenteRed.sucursal_id == sucursal_id, AgenteRed.activo)):
        for red in filter(None, (x.strip() for x in ag.redes_ip.split(","))):
            try:
                if dir_ip in ipaddress.ip_network(red, strict=False):
                    return True
            except ValueError:
                continue
    return False


# ---------------------------------------------------------------- presencia en la red

def registrar_conectados(db: Session, agente: AgenteRed, identificadores: list[str], momento: datetime,
                         cerrar_ausentes: bool = True) -> dict:
    """Foto de quiénes están conectados ahora: extiende o abre intervalos y cierra los que ya no están."""
    ids = {i.strip().lower() for i in identificadores if i}
    mapa = {r.valor.lower(): r.empleado_id for r in db.scalars(select(IdentificadorRed))}
    presentes = {mapa[i] for i in ids if i in mapa}
    abiertas = {p.empleado_id: p for p in db.scalars(select(PresenciaRed).where(
        PresenciaRed.sucursal_id == agente.sucursal_id, PresenciaRed.abierta))}
    hueco = timedelta(minutes=int(get_param(db, "asistencia").get("minutos_sin_red_para_salida", 20)))
    for emp_id in presentes:
        p = abiertas.get(emp_id)
        if p and momento - _aware(p.hasta) <= hueco:
            p.hasta = momento
        else:
            if p:
                p.abierta = False
            db.add(PresenciaRed(empleado_id=emp_id, sucursal_id=agente.sucursal_id, desde=momento, hasta=momento))
    if cerrar_ausentes:
        for emp_id, p in abiertas.items():
            if emp_id not in presentes and momento - _aware(p.hasta) > hueco:
                p.abierta = False
    agente.ultimo_contacto = momento
    return {"reconocidos": len(presentes), "desconocidos": sorted(i for i in ids if i not in mapa)}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- procesamiento diario

def _hm(txt: str) -> time:
    h, m = map(int, txt.split(":"))
    return time(h, m)


def feriado_de(db: Session, emp: Empleado, dia: date) -> dict | None:
    cal = calendario(dia.year, get_param(db, "feriados_ajustes"), emp.sucursal.provincia if emp.sucursal else "",
                     emp.sucursal_id, emp.convenio.codigo if emp.convenio else "")
    return cal.get(dia)


def _licencia(db: Session, emp_id: int, dia: date) -> Novedad | None:
    return db.scalars(select(Novedad).where(
        Novedad.empleado_id == emp_id, Novedad.estado.in_(["aprobada", "pendiente"]),
        Novedad.tipo.in_(["LIC_ENF", "LIC_VAC", "LIC_ESP"]), Novedad.fecha <= dia,
        ((Novedad.fecha_hasta.is_(None)) & (Novedad.fecha == dia)) | (Novedad.fecha_hasta >= dia))).first()


def _novedad_sistema(db: Session, emp_id: int, dia: date, tipo: str, cantidad, detalle: str) -> None:
    existe = db.scalar(select(Novedad.id).where(Novedad.empleado_id == emp_id, Novedad.fecha == dia,
                                                Novedad.tipo == tipo, Novedad.origen == "sistema"))
    if not existe:
        db.add(Novedad(empleado_id=emp_id, fecha=dia, tipo=tipo, cantidad=cantidad, detalle=detalle,
                       origen="sistema", estado="pendiente"))


def procesar_dia(db: Session, dia: date) -> dict:
    reglas = get_param(db, "asistencia")
    tol = int(reglas.get("tolerancia_min", 10))
    umbral = int(reglas.get("umbral_extra_min", 30))
    sab100 = _hm(reglas.get("sabado_100_desde", "13:00"))
    ini_utc = datetime.combine(dia, time(0), TZ).astimezone(timezone.utc)
    fin_utc = ini_utc + timedelta(days=1)
    resumen = {"procesados": 0, "ausentes": 0, "tardanzas": 0, "extras": 0, "salidas_por_red": 0}

    for emp in db.scalars(select(Empleado).where(Empleado.activo, Empleado.fecha_ingreso <= dia)):
        if emp.fecha_egreso and emp.fecha_egreso < dia:
            continue
        resumen["procesados"] += 1
        fer = feriado_de(db, emp, dia)
        laborable = str(dia.isoweekday()) in emp.dias_laborables.split(",") and not fer
        fichadas = list(db.scalars(select(Fichada).where(
            Fichada.empleado_id == emp.id, Fichada.ts >= ini_utc, Fichada.ts < fin_utc,
            Fichada.estado != "anulada").order_by(Fichada.ts)))
        red = list(db.scalars(select(PresenciaRed).where(
            PresenciaRed.empleado_id == emp.id, PresenciaRed.desde < fin_utc, PresenciaRed.hasta >= ini_utc)))
        min_red = int(sum(((min(_aware(p.hasta), fin_utc) - max(_aware(p.desde), ini_utc)).total_seconds()
                           for p in red), 0) // 60)
        entradas = [f for f in fichadas if f.tipo == "E"]
        salidas = [f for f in fichadas if f.tipo == "S"]
        entrada = _aware(entradas[0].ts) if entradas else None
        salida = _aware(salidas[-1].ts) if salidas and (not entrada or _aware(salidas[-1].ts) > entrada) else None
        fuente, obs = "qr", []
        if entrada and not salida and red and reglas.get("salida_automatica_por_red", True):
            ultima = max(_aware(p.hasta) for p in red)
            if ultima > entrada:
                salida, fuente = ultima, "mixta"
                obs.append("Salida tomada de la última conexión a la red (no fichó salida)")
                resumen["salidas_por_red"] += 1
        h_in, h_out = _hm(emp.horario_entrada), _hm(emp.horario_salida)
        teoricos = (datetime.combine(dia, h_out) - datetime.combine(dia, h_in)).seconds // 60 if laborable else 0
        trabajados = int((salida - entrada).total_seconds() // 60) if entrada and salida else 0
        lic = _licencia(db, emp.id, dia)
        tardanza = extra = 0
        if lic:
            estado = "licencia"
        elif fer and not entrada:
            estado = "feriado"
        elif not laborable and not entrada:
            estado = "franco"
        elif not entrada and min_red >= 60:
            estado, fuente = "incompleta", "red"
            obs.append(f"Conectado {min_red} min a la red sin fichar: revisar")
        elif not entrada:
            estado = "ausente"
            _novedad_sistema(db, emp.id, dia, "AUS_INJ", 1, "Sin fichada ni licencia (generada automáticamente)")
            resumen["ausentes"] += 1
        else:
            estado = "ok" if salida else "incompleta"
            if not salida:
                obs.append("Falta la fichada de salida")
            if laborable:
                llegada = entrada.astimezone(TZ)
                limite = datetime.combine(dia, h_in, TZ) + timedelta(minutes=tol)
                if llegada > limite:
                    tardanza = int((llegada - datetime.combine(dia, h_in, TZ)).total_seconds() // 60)
                    _novedad_sistema(db, emp.id, dia, "TARDANZA", tardanza, f"Entrada {llegada:%H:%M}")
                    resumen["tardanzas"] += 1
            if fer and entrada:
                _novedad_sistema(db, emp.id, dia, "FERIADO_TRAB", 1, f"Trabajó en feriado: {fer['nombre']}")
            elif salida and trabajados - teoricos >= umbral:
                extra = trabajados - teoricos
                horas = math.floor(extra / 30) / 2
                tipo = "HE100" if dia.isoweekday() == 7 or not laborable or (
                    dia.isoweekday() == 6 and salida.astimezone(TZ).time() > sab100) else "HE50"
                _novedad_sistema(db, emp.id, dia, tipo, horas, f"{trabajados} min trabajados vs {teoricos} teóricos")
                resumen["extras"] += 1
        j = db.scalars(select(JornadaDia).where(JornadaDia.empleado_id == emp.id, JornadaDia.fecha == dia)).first()
        if j is None:
            j = JornadaDia(empleado_id=emp.id, fecha=dia)
            db.add(j)
        j.entrada, j.salida, j.minutos_trabajados, j.minutos_red = entrada, salida, trabajados, min_red
        j.minutos_teoricos, j.tardanza_min, j.extra_min, j.estado, j.fuente = teoricos, tardanza, extra, estado, fuente
        j.observacion = "; ".join(obs)[:300]
    db.flush()
    return resumen
