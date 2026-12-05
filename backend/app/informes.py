"""Informe mensual de cada persona para la Dirección.

Junta todo lo que el sistema sabe del mes y lo compara con los objetivos fijados: asistencia y horas,
novedades, objetivos (meta vs. logrado), hitos, controles cruzados, métricas comerciales si es vendedor
(ventas, margen, clientes nuevos / retenidos / perdidos), costo laboral e índice de aporte de valor.
Cada persona sale con un semáforo y las observaciones que explican el color, para que la Dirección mire
sólo lo que necesita atención. Se envía por mail el día 2 de cada mes (MAIL_DIRECCION / usuarios Dirección).
"""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .desempeno import _mes, controles_cruzados, indice_valor, resumen_objetivos
from .models import Empleado, JornadaDia, Novedad


def informe_mensual(db: Session, periodo: str) -> dict:
    ini, fin = _mes(periodo)
    indices = {f["empleado_id"]: f for f in indice_valor(db, periodo)}
    alertas = controles_cruzados(db, ini, fin - timedelta(days=1), None)
    from .integraciones import clarion
    personas = []
    for e in db.scalars(select(Empleado).where(Empleado.activo).order_by(Empleado.sucursal_id, Empleado.apellido)):
        js = list(db.scalars(select(JornadaDia).where(JornadaDia.empleado_id == e.id, JornadaDia.fecha >= ini,
                                                      JornadaDia.fecha < fin)))
        esperados = [j for j in js if j.minutos_teoricos]
        nov = list(db.scalars(select(Novedad).where(Novedad.empleado_id == e.id, Novedad.fecha >= ini, Novedad.fecha < fin,
                                                    Novedad.estado != "rechazada")))
        asis = {"dias_esperados": len(esperados), "ausencias": sum(1 for j in esperados if j.estado == "ausente"),
                "tardanzas": sum(1 for j in js if j.tardanza_min), "horas": round(sum(j.minutos_trabajados for j in js) / 60, 1),
                "horas_teoricas": round(sum(j.minutos_teoricos for j in js) / 60, 1),
                "horas_extra": round(sum(j.extra_min for j in js) / 60, 1),
                "dias_licencia": float(sum((n.cantidad for n in nov if n.tipo.startswith("LIC")), Decimal(0)))}
        obj = resumen_objetivos(db, e.id, periodo)
        comercial = None
        if e.clarion_vendedor_id and clarion.configurado():
            try:
                comercial = clarion.metricas_vendedor(e.clarion_vendedor_id, periodo)
            except Exception:  # noqa: BLE001
                comercial = {"error": "No se pudo leer Clarion"}
        mis_alertas = [a for a in alertas if a["empleado_id"] == e.id]
        idx = indices.get(e.id, {})
        obs, color = [], "verde"
        cumpl = obj["cumplimiento_ponderado_pct"]
        if not obj["objetivos"]:
            obs.append("Sin objetivos definidos para el mes"); color = "amarillo"
        elif cumpl is not None and cumpl < 80:
            obs.append(f"Cumplió {cumpl}% de sus objetivos"); color = "rojo"
        elif cumpl is not None and cumpl < 100:
            obs.append(f"Cumplió {cumpl}% de sus objetivos"); color = "amarillo"
        sin_inf = [o["titulo"] for o in obj["objetivos"] if o["valor"] is None]
        if sin_inf:
            obs.append("Objetivos sin informar: " + ", ".join(sin_inf)); color = "amarillo" if color == "verde" else color
        if asis["ausencias"]:
            obs.append(f"{asis['ausencias']} ausencia(s) injustificada(s)")
            color = "rojo" if asis["ausencias"] > 1 or color == "rojo" else "amarillo"
        if asis["tardanzas"] >= 3:
            obs.append(f"{asis['tardanzas']} llegadas tarde"); color = "amarillo" if color == "verde" else color
        graves = [a for a in mis_alertas if a["gravedad"] == "alta"]
        if graves:
            obs.append(f"{len(graves)} control(es) cruzado(s) grave(s): " + graves[0]["control"]); color = "rojo"
        if comercial and comercial.get("clientes_perdidos"):
            obs.append(f"{comercial['clientes_perdidos']} cliente(s) perdido(s) en el trimestre")
        personas.append({"empleado_id": e.id, "nombre": e.nombre_completo, "legajo": e.legajo, "sucursal": e.sucursal.nombre,
                         "puesto": e.puesto.nombre if e.puesto else "", "semaforo": color, "observaciones": obs,
                         "asistencia": asis, "objetivos": obj, "comercial": comercial,
                         "controles": mis_alertas, "indice": idx.get("indice"), "costo_laboral": idx.get("costo_laboral"),
                         "hitos": idx.get("hitos", 0)})
    orden = {"rojo": 0, "amarillo": 1, "verde": 2}
    personas.sort(key=lambda p: (orden[p["semaforo"]], p["sucursal"], p["nombre"]))
    return {"periodo": periodo, "generado": date.today().isoformat(),
            "resumen": {c: sum(1 for p in personas if p["semaforo"] == c) for c in ("rojo", "amarillo", "verde")},
            "personas": personas}


def informe_html(inf: dict) -> str:
    color = {"rojo": "#b3261e", "amarillo": "#b26b00", "verde": "#1e7a46"}
    filas = []
    for p in inf["personas"]:
        c = p["comercial"] or {}
        com = (f"Ventas ${c.get('ventas', 0):,.0f} · margen {c.get('margen_pct', '—')}% · nuevos {c.get('clientes_nuevos', 0)}"
               f" · retenidos {c.get('clientes_retenidos', 0)} · perdidos {c.get('clientes_perdidos', 0)}") if c and "ventas" in c else ""
        objetivos = "".join(f"<li>{o['titulo']}: {o['valor'] or 'sin informar'} / meta {o['meta']} {o['unidad']} "
                            f"({o['cumplimiento_pct'] if o['cumplimiento_pct'] is not None else '—'}%)</li>"
                            for o in p["objetivos"]["objetivos"])
        filas.append(f"<tr><td><b style='color:{color[p['semaforo']]}'>●</b> {p['nombre']}<br><small>{p['puesto']} · "
                     f"{p['sucursal']}</small></td><td>{p['objetivos']['cumplimiento_ponderado_pct'] or '—'}%<ul>{objetivos}</ul></td>"
                     f"<td>{p['asistencia']['horas']} h · {p['asistencia']['ausencias']} aus. · {p['asistencia']['tardanzas']} tard."
                     f"<br>{com}</td><td>{p['indice'] or '—'}</td><td>{'<br>'.join(p['observaciones'])}</td></tr>")
    r = inf["resumen"]
    return (f"<h2>Informe mensual de personal — {inf['periodo']}</h2><p>Requieren atención: <b>{r['rojo']}</b> en rojo, "
            f"<b>{r['amarillo']}</b> en amarillo; {r['verde']} en verde.</p><table border='1' cellpadding='6' "
            "style='border-collapse:collapse;font-family:Arial;font-size:13px'><tr><th>Persona</th><th>Objetivos</th>"
            "<th>Asistencia y comercial</th><th>Índice de valor</th><th>Observaciones</th></tr>" + "".join(filas) + "</table>")


def enviar_informe(db: Session, periodo: str) -> list[str]:
    import os
    import smtplib
    from email.message import EmailMessage
    from .models import Usuario
    para = [m.strip() for m in os.getenv("MAIL_DIRECCION", "").split(",") if m.strip()]
    para += [u.email for u in db.scalars(select(Usuario).where(Usuario.rol == "direccion", Usuario.activo)) if "@" in u.email]
    para = sorted(set(para))
    if not os.getenv("SMTP_HOST") or not para:
        raise RuntimeError("Correo no configurado o sin destinatarios de Dirección")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = (f"Informe mensual de personal {periodo}",
                                             os.getenv("SMTP_REMITENTE", "rrhh@desab.com.ar"), ", ".join(para))
    msg.set_content("Ver el informe en HTML.")
    msg.add_alternative(informe_html(informe_mensual(db, periodo)), subtype="html")
    with smtplib.SMTP(os.getenv("SMTP_HOST"), int(os.getenv("SMTP_PUERTO", "587")), timeout=30) as s:
        s.starttls()
        if os.getenv("SMTP_USUARIO"):
            s.login(os.getenv("SMTP_USUARIO"), os.getenv("SMTP_CLAVE", ""))
        s.send_message(msg)
    return para
