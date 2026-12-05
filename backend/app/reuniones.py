"""Reuniones: grabación, transcripción con identificación de quién habla, minuta, juicio y envío por mail.

Identificación de quién habla (método elegido):
  • Modo "cada uno conectado" (recomendado): cada participante entra a la reunión desde la app con su usuario;
    la app graba SU micrófono y lo sube en tramos con su usuario y la hora. Cada frase queda atribuida a esa
    persona sin adivinar voces. Sirve igual si están en la misma sala, cada uno con su celular o notebook.
  • Modo "grabación de sala": un solo micrófono para el grupo. El servicio de transcripción separa voces
    (Hablante 1, 2…) y el organizador asigna cada voz a un participante desde la app.
Transcripción: servicio compatible con la API de audio de OpenAI (/v1/audio/transcriptions, p. ej. Whisper
alojado en el servidor de DESAB con faster-whisper-server, o un proveedor externo). Variables:
TRANSCRIPCION_URL, TRANSCRIPCION_API_KEY, TRANSCRIPCION_MODELO.
Minuta y juicio: ANTHROPIC_API_KEY (Claude). Sin clave, se arma una minuta básica con la agenda y la
transcripción, y el juicio queda para que lo complete la Dirección.
Mail: SMTP_HOST, SMTP_PUERTO, SMTP_USUARIO, SMTP_CLAVE, SMTP_REMITENTE, MAIL_DIRECCION (lista separada por comas).
"""
import json
import os
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import FragmentoAudio, Reunion, Usuario
from .security import descifrar


def _nombre(db: Session, uid: int | None) -> str:
    if uid is None:
        return "Sala"
    u = db.get(Usuario, uid)
    return u.empleado.nombre_completo if u and u.empleado else (u.email if u else f"Usuario {uid}")


def transcribir_fragmento(db: Session, f: FragmentoAudio) -> None:
    url = os.getenv("TRANSCRIPCION_URL")
    if not url:
        f.estado, f.error = "pendiente", "Servicio de transcripción no configurado (TRANSCRIPCION_URL)"
        return
    import httpx
    audio = descifrar(Path(f.ruta).read_bytes())
    try:
        r = httpx.post(url.rstrip("/") + "/v1/audio/transcriptions", timeout=600,
                       headers={"Authorization": f"Bearer {os.getenv('TRANSCRIPCION_API_KEY', '')}"},
                       data={"model": os.getenv("TRANSCRIPCION_MODELO", "whisper-1"), "language": "es",
                             "response_format": "verbose_json"},
                       files={"file": (f"tramo_{f.id}.webm", audio, f.mime)})
        r.raise_for_status()
        datos = r.json()
        segs = datos.get("segments") or [{"start": 0, "end": f.duracion_s, "text": datos.get("text", "")}]
        f.segmentos = [{"desde": float(s.get("start", 0)), "hasta": float(s.get("end", 0)),
                        "texto": (s.get("text") or "").strip(), "voz": s.get("speaker")} for s in segs if s.get("text")]
        f.estado, f.error = "transcripto", ""
    except Exception as e:  # noqa: BLE001
        f.estado, f.error = "error", str(e)[:300]


def armar_transcripcion(db: Session, reu: Reunion, voces: dict | None = None) -> list[dict]:
    """Une los tramos de todos en orden de tiempo, cada frase con el nombre de quien la dijo."""
    voces = voces or {}
    linea = []
    for f in db.scalars(select(FragmentoAudio).where(FragmentoAudio.reunion_id == reu.id,
                                                     FragmentoAudio.estado == "transcripto")):
        for s in f.segmentos:
            momento = f.inicio + timedelta(seconds=s["desde"])
            uid = f.usuario_id if f.usuario_id is not None else voces.get(str(s.get("voz")))
            linea.append({"t": momento.isoformat(), "hablante_id": uid,
                          "hablante": _nombre(db, uid) if uid is not None else f"Voz {s.get('voz') or '?'}",
                          "texto": s["texto"]})
    linea.sort(key=lambda x: x["t"])
    return linea


def _texto_transcripcion(reu: Reunion) -> str:
    return "\n".join(f"[{x['t'][11:19]}] {x['hablante']}: {x['texto']}" for x in reu.transcripcion)


def generar_minuta(db: Session, reu: Reunion) -> None:
    duracion = int((reu.fin_real - reu.inicio_real).total_seconds() // 60) if reu.inicio_real and reu.fin_real else None
    base = {"titulo": reu.titulo, "fecha": reu.fecha_hora.isoformat(), "duracion_real_min": duracion,
            "duracion_estimada_min": reu.duracion_estimada_min,
            "asistentes": [a["nombre"] for a in reu.asistentes],
            "ausentes": [_nombre(db, u) for u in reu.participantes if u not in {a["usuario_id"] for a in reu.asistentes}],
            "agenda": reu.agenda}
    clave = os.getenv("ANTHROPIC_API_KEY")
    if clave and reu.transcripcion:
        import httpx
        instruccion = (
            "Sos secretario de actas de DESAB. Con la reunión de abajo devolvé SOLO un JSON con: "
            "resumen (5 a 10 líneas), temas (lista de {tema de la agenda, tratado: si|parcial|no, conclusiones}), "
            "decisiones (lista), tareas (lista de {tarea, responsable, fecha_limite o null}), "
            "temas_fuera_de_agenda (lista), aportes_por_persona (lista de {persona, aportes clave}), "
            "riesgos_o_pendientes (lista), y juicio: {objetivo_cumplido: si|parcial|no, puntaje 1 a 10, fundamento, "
            "uso_del_tiempo (comparar duración real con la estimada), recomendaciones}. Usá sólo lo que se dijo; "
            "si algo no surge de la transcripción, decilo.\n\n"
            f"OBJETIVO: {reu.objetivo}\nDATOS: {json.dumps(base, ensure_ascii=False)}\n\nTRANSCRIPCIÓN:\n"
            + _texto_transcripcion(reu)[:150000])
        try:
            r = httpx.post("https://api.anthropic.com/v1/messages", timeout=300, headers={
                "x-api-key": clave, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5"), "max_tokens": 8000,
                      "messages": [{"role": "user", "content": instruccion}]})
            r.raise_for_status()
            texto = "".join(b.get("text", "") for b in r.json().get("content", []))
            datos = json.loads(texto[texto.find("{"): texto.rfind("}") + 1])
            reu.juicio = datos.pop("juicio", {})
            reu.minuta = {**base, **datos, "generada_por": "IA (revisar antes de dar por válida)"}
            return
        except Exception as e:  # noqa: BLE001
            base["aviso"] = f"No se pudo generar con IA: {str(e)[:120]}"
    reu.minuta = {**base, "resumen": "Minuta básica: completar el resumen y las decisiones.",
                  "temas": [{"tema": t.get("tema"), "tratado": "a confirmar", "conclusiones": ""} for t in reu.agenda],
                  "decisiones": [], "tareas": [], "generada_por": "sistema"}
    reu.juicio = reu.juicio or {"objetivo_cumplido": "a evaluar por la Dirección"}


def destinatarios(db: Session, reu: Reunion) -> list[str]:
    direccion = [m.strip() for m in os.getenv("MAIL_DIRECCION", "").split(",") if m.strip()]
    direccion += [u.email for u in db.scalars(select(Usuario).where(Usuario.rol == "direccion", Usuario.activo)) if "@" in u.email]
    return sorted(set(direccion + list(reu.destinatarios_extra or [])))


def html_minuta(reu: Reunion) -> str:
    m, j = reu.minuta or {}, reu.juicio or {}
    li = lambda xs: "".join(f"<li>{x if isinstance(x, str) else ' — '.join(str(v) for v in x.values() if v)}</li>" for x in xs or [])
    return (f"<h2>{reu.titulo}</h2><p><b>Objetivo:</b> {reu.objetivo}</p>"
            f"<p><b>Juicio:</b> objetivo {j.get('objetivo_cumplido', '—')} · puntaje {j.get('puntaje', '—')}<br>"
            f"{j.get('fundamento', '')}</p><p><b>Duración:</b> {m.get('duracion_real_min', '—')} min "
            f"(estimada {m.get('duracion_estimada_min', '—')})</p>"
            f"<p><b>Asistentes:</b> {', '.join(m.get('asistentes', []))}<br><b>Ausentes:</b> {', '.join(m.get('ausentes', []))}</p>"
            f"<h3>Resumen</h3><p>{m.get('resumen', '')}</p><h3>Temas</h3><ul>{li(m.get('temas'))}</ul>"
            f"<h3>Decisiones</h3><ul>{li(m.get('decisiones'))}</ul><h3>Tareas</h3><ul>{li(m.get('tareas'))}</ul>"
            f"<p style='color:#666'>La transcripción completa con el nombre de quién habla va adjunta.</p>")


def enviar(db: Session, reu: Reunion) -> list[str]:
    para = destinatarios(db, reu)
    host = os.getenv("SMTP_HOST")
    if not host:
        raise RuntimeError("Correo no configurado (SMTP_HOST).")
    if not para:
        raise RuntimeError("No hay destinatarios: configure MAIL_DIRECCION o usuarios de Dirección.")
    msg = EmailMessage()
    msg["Subject"] = f"Minuta: {reu.titulo} ({reu.fecha_hora:%d/%m/%Y})"
    msg["From"] = os.getenv("SMTP_REMITENTE", "rrhh@desab.com.ar")
    msg["To"] = ", ".join(para)
    msg.set_content("Ver la minuta en formato HTML.")
    msg.add_alternative(html_minuta(reu), subtype="html")
    msg.add_attachment(_texto_transcripcion(reu).encode("utf-8"), maintype="text", subtype="plain",
                       filename=f"transcripcion_reunion_{reu.id}.txt")
    with smtplib.SMTP(host, int(os.getenv("SMTP_PUERTO", "587")), timeout=30) as s:
        s.starttls()
        if os.getenv("SMTP_USUARIO"):
            s.login(os.getenv("SMTP_USUARIO"), os.getenv("SMTP_CLAVE", ""))
        s.send_message(msg)
    return para
