"""Recorrido completo: fichada con QR → proceso del día → novedades → liquidación con todas las firmas →
recibo firmado → banco → conciliación → propuesta contable para Clarion → egreso → permisos."""
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

_tmp = tempfile.mkdtemp()
os.environ.update(DATABASE_URL=f"sqlite:///{_tmp}/t.db", STORAGE_DIR=f"{_tmp}/st",
                  SIGNING_KEY_PATH=f"{_tmp}/st/k.pem", HABILITAR_SCHEDULER="0")

import pyotp  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.asistencia import TZ, codigo_qr  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Empleado, Fichada, Parametro, Sucursal, Usuario  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.seed import cargar_base, cargar_demo, crear_usuario  # noqa: E402

CLAVE = "ClaveSegura2026"


def _preparar():
    with TestClient(app):
        pass
    db = SessionLocal()
    cargar_base(db)
    cargar_demo(db)
    crear_usuario(db, "admin@desab.local", "admin")
    db.flush()
    for u in db.scalars(select(Usuario)):
        u.password_hash, u.debe_cambiar_clave = hash_password(CLAVE), False
    p = db.get(Parametro, "cuentas_contables")
    p.valor = {**p.valor, "aportes_a_depositar": "2.1.01.03.002.000", "cargas_sociales_a_pagar": "2.1.01.03.003.000",
               "sindicato_a_pagar": "2.1.01.03.004.000", "ganancias_a_depositar": "2.1.01.03.005.000",
               "embargos_a_depositar": "2.1.01.03.006.000", "otros_descuentos": "2.1.01.03.007.000",
               "sueldos": {**p.valor["sueldos"], "18": "5.1.01.05.001.018", "28": "5.1.01.05.001.028",
                           "13": "5.1.02.02.001.013", "54": "5.1.09.02.001.054"},
               "contribuciones": {**p.valor["contribuciones"], "18": "5.1.01.05.003.018", "28": "5.1.01.05.003.028",
                                  "13": "5.1.02.02.003.013", "54": "5.1.09.02.003.054"}}
    db.commit()
    db.close()


_preparar()
client = TestClient(app)


def login(email):
    from app import security
    security._intentos.clear()  # el límite por IP aplica a la misma IP del cliente de prueba
    r = client.post("/api/auth/login", json={"email": email, "password": CLAVE, "device_id": "demo-device"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_recorrido_completo():
    emp_h, rrhh_h, ger_h = login("empleado@desab.demo"), login("rrhh@desab.demo"), login("gerente@desab.demo")
    dir_h, cont_h, adm_h = login("direccion@desab.demo"), login("contable@desab.demo"), login("admin@desab.local")
    db = SessionLocal()
    suc = db.get(Sucursal, 3)

    # 1) fichada con QR rotativo y GPS dentro de la geocerca
    r = client.post("/api/asistencia/fichar", headers=emp_h, json={
        "tipo": "E", "lat": suc.lat + 0.0005, "lon": suc.lon, "precision_m": 20, "sucursal_qr": 3,
        "codigo_qr": codigo_qr(suc), "device_id": "demo-device"})
    assert r.status_code == 200 and r.json()["estado"] == "ok", r.text
    # sin QR y lejos: queda a revisar
    r = client.post("/api/asistencia/fichar", headers=emp_h, json={"tipo": "S", "lat": -34.0, "lon": -60.0,
                                                                   "device_id": "demo-device"})
    assert r.json()["estado"] == "revisar"
    # kiosco ve el QR de su sucursal y no el de otra
    k_h = login("kiosco.villegas@desab.demo")
    assert client.get("/api/asistencia/qr/3", headers=k_h).status_code == 200
    assert client.get("/api/asistencia/qr/4", headers=k_h).status_code == 403

    # 2) proceso de un día laborable pasado: ausencias automáticas para quienes no ficharon
    ayer = date.today() - timedelta(days=1)
    while ayer.isoweekday() > 5:
        ayer -= timedelta(days=1)
    bruno = db.scalars(select(Empleado).where(Empleado.legajo == "D003")).first()
    entrada = datetime.combine(ayer, datetime.strptime("08:25", "%H:%M").time(), TZ).astimezone(timezone.utc)
    db.add_all([Fichada(empleado_id=bruno.id, tipo="E", ts=entrada, estado="ok"),
                Fichada(empleado_id=bruno.id, tipo="S", ts=entrada + timedelta(hours=11), estado="ok")])
    db.commit()
    r = client.post(f"/api/asistencia/procesar?fecha={ayer}", headers=rrhh_h)
    assert r.status_code == 200, r.text
    nov = client.get("/api/novedades?estado=pendiente", headers=rrhh_h).json()
    tipos = {(n["empleado"], n["tipo"]) for n in nov}
    assert ("Prueba, Bruno Vendedor", "TARDANZA") in tipos and ("Prueba, Bruno Vendedor", "HE50") in tipos
    assert any(t == "AUS_INJ" for _, t in tipos)

    # el jefe/gerente aprueba las extras de su equipo
    he = next(n for n in nov if n["tipo"] == "HE50")
    assert client.post(f"/api/novedades/{he['id']}/decidir", headers=ger_h, json={"aprobar": True}).status_code == 200

    # 3) licencia que cruza de mes → se parte en dos tramos; certificado médico cifrado
    r = client.post("/api/novedades", headers=emp_h, json={"tipo": "LIC_ENF", "fecha": "2026-10-30", "fecha_hasta": "2026-11-02"})
    assert len(r.json()["novedades"]) == 2
    r = client.post("/api/novedades/certificados", headers=emp_h, data={"novedad_id": r.json()["novedades"][0]["id"]},
                    files={"archivo": ("cert.pdf", b"%PDF-1.4 prueba", "application/pdf")})
    assert r.status_code == 200
    assert client.get("/api/novedades/certificados", headers=ger_h).json() == []  # el gerente no ve datos de salud

    # 4) liquidación con circuito de firmas
    periodo = ayer.strftime("%Y-%m")
    rc = client.get(f"/api/tablero/recorrido?periodo={periodo}", headers=rrhh_h).json()
    assert rc["liquidacion"] is None and rc["nodos"][1]["e"] == "pend" and len(rc["nodos"]) == 9
    liq = client.post("/api/liquidaciones", headers=rrhh_h, json={"periodo": periodo, "fecha_pago": str(date.today())}).json()
    r = client.post(f"/api/liquidaciones/{liq['id']}/calcular", headers=rrhh_h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["personas"] == 7 and d["estado"] == "CALCULADA"
    rc = {n["id"]: n for n in client.get(f"/api/tablero/recorrido?periodo={periodo}", headers=ger_h).json()["nodos"]}
    assert rc["calculo"]["e"] == "ok" and rc["gerencias"]["e"] == "av" and rc["direccion"]["e"] == "pend"
    # la Dirección no puede saltear a las gerencias
    assert client.post(f"/api/liquidaciones/{liq['id']}/avanzar", headers=dir_h,
                       json={"destino": "FIRMADA_DIRECCION"}).status_code == 409
    for sid in d["sucursales_pendientes"]:
        quien = ger_h if sid in (3, 4, 13, 54) else adm_h
        r = client.post(f"/api/liquidaciones/{liq['id']}/gerencia", headers=quien, json={"sucursal_id": sid})
        assert r.status_code == 200, r.text
    assert r.json()["estado"] == "APROBADA_GERENCIAS"
    assert client.post(f"/api/liquidaciones/{liq['id']}/avanzar", headers=rrhh_h,
                       json={"destino": "APROBADA_RRHH"}).status_code == 200
    r = client.post(f"/api/liquidaciones/{liq['id']}/avanzar", headers=dir_h, json={"destino": "FIRMADA_DIRECCION"})
    assert r.status_code == 200, r.text

    # 5) recibo firmado: el empleado lo ve, lo firma con su clave y el QR lo verifica
    mios = client.get("/api/liquidaciones/recibos/mios", headers=emp_h).json()
    assert len(mios) == 1 and mios[0]["pdf"]
    assert client.get(f"/api/liquidaciones/recibos/{mios[0]['id']}/pdf", headers=emp_h).content[:4] == b"%PDF"
    r = client.post(f"/api/liquidaciones/recibos/{mios[0]['id']}/conformidad", headers=emp_h,
                    json={"conforme": True, "password": CLAVE})
    assert r.json()["conformidad"] == "FIRMADO"
    v = client.get(f"/api/publico/verificar/{mios[0]['codigo_verificacion']}").json()
    assert v["valido"] is True and v["conformidad_empleado"] == "FIRMADO"

    # 6) archivos: ARCA/Clarion/banco; asiento balanceado
    z = client.get(f"/api/liquidaciones/{liq['id']}/exportar", headers=rrhh_h)
    assert z.status_code == 200 and z.content[:2] == b"PK"
    a = client.get(f"/api/liquidaciones/{liq['id']}/asiento", headers=rrhh_h).json()
    assert a["total_debe"] == a["total_haber"]
    banco = client.get(f"/api/liquidaciones/{liq['id']}/archivo-banco", headers=rrhh_h)
    assert banco.status_code == 200 and banco.text.startswith("H")

    # 7) conciliación: extracto con todos los netos menos uno pagado de menos
    recs = client.get(f"/api/liquidaciones/{liq['id']}/recibos", headers=rrhh_h).json()
    lineas = [f"{r['legajo']};{db.get(Empleado, r['empleado_id']).cbu};{r['neto']}" for r in recs]
    lineas[0] = lineas[0].rsplit(";", 1)[0] + ";1000.00"
    r = client.post(f"/api/liquidaciones/{liq['id']}/conciliar", headers=rrhh_h,
                    files={"archivo": ("extracto.csv", "\n".join(lineas).encode(), "text/csv")})
    assert r.json()["diferencias"] == 1 and r.json()["pago_estado"] == "con_diferencias"
    lineas = [f"{r['legajo']};{db.get(Empleado, r['empleado_id']).cbu};{r['neto']}" for r in recs]
    r = client.post(f"/api/liquidaciones/{liq['id']}/conciliar", headers=rrhh_h,
                    files={"archivo": ("extracto.csv", "\n".join(lineas).encode(), "text/csv")})
    assert r.json()["diferencias"] == 0 and r.json()["pago_estado"] == "conciliado"
    rc = client.get(f"/api/tablero/recorrido?periodo={periodo}", headers=dir_h).json()
    est = {n["id"]: n["e"] for n in rc["nodos"]}
    assert est["direccion"] == "ok" and est["banco"] == "ok" and est["arca"] == "av" and rc["actual"] in ("novedades", "arca")
    assert client.post(f"/api/procedimientos/mensual/{liq['id']}/7", headers=rrhh_h, json={"hecho": True}).status_code == 200
    arca = next(n for n in client.get(f"/api/tablero/recorrido?periodo={periodo}", headers=rrhh_h).json()["nodos"] if n["id"] == "arca")
    assert arca["t"].startswith("1 de 5") and arca["pasos"][0]["hecho"]

    # 8) propuestas a Clarion: Contabilidad aprueba, Sistemas registra con el N° de asiento
    props = client.get("/api/clarion/propuestas", headers=cont_h).json()
    assert {p["tipo"] for p in props} == {"ASIENTO_DEVENGAMIENTO", "ASIENTO_PAGO"}
    dev = next(p for p in props if p["tipo"] == "ASIENTO_DEVENGAMIENTO")
    assert dev["balancea"], dev["avisos"]
    assert client.post(f"/api/clarion/propuestas/{dev['id']}/registrar", headers=adm_h, json={}).status_code == 409
    r = client.post(f"/api/clarion/propuestas/{dev['id']}/decidir", headers=cont_h, json={"aprobar": True})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/clarion/propuestas/{dev['id']}/registrar", headers=adm_h, json={})
    assert r.status_code == 409  # canal automático no habilitado: queda para Sistemas
    r = client.post(f"/api/clarion/propuestas/{dev['id']}/registrar", headers=adm_h, json={"referencia_clarion": "170001"})
    assert r.json()["estado"] == "registrada"

    # 9) egreso: con la fecha alcanza
    r = client.post(f"/api/empleados/{bruno.id}/egreso", headers=rrhh_h, json={"fecha_egreso": str(date.today())})
    assert r.status_code == 200 and any(l["codigo"] == "4000" for l in r.json()["lineas"])

    # 10) permisos: el índice de aporte de valor es sólo de la Dirección
    assert client.get(f"/api/desempeno/aporte-de-valor?periodo={periodo}", headers=rrhh_h).status_code == 403
    assert client.get(f"/api/desempeno/aporte-de-valor?periodo={periodo}", headers=dir_h).status_code == 200
    # objetivos definidos por la gerencia
    r = client.post("/api/desempeno/objetivos", headers=ger_h, json={
        "empleado_ids": [bruno.id], "titulo": "Presentismo", "tipo": "RECURRENTE", "indicador": "presentismo",
        "meta": 95, "unidad": "%", "fuente": "asistencia", "desde": f"{periodo}-01"})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/desempeno/objetivos?periodo={periodo}&empleado_id={bruno.id}", headers=ger_h).status_code == 200

    # 11) tablero en vivo, Gantt y auditoría íntegra
    vivo = client.get("/api/tablero/en-vivo", headers=dir_h).json()
    assert vivo["resumen"]["total"] >= 6
    assert client.get(f"/api/novedades/vacaciones/gantt?desde={periodo}-01&hasta=2026-12-31", headers=rrhh_h).status_code == 200
    aud = client.get("/api/auditoria", headers=dir_h).json()
    assert aud["integridad_ok"] is True
    db.close()


def test_login_bloqueo_y_totp():
    for _ in range(5):
        client.post("/api/auth/login", json={"email": "contable@desab.demo", "password": "mala"})
    assert client.post("/api/auth/login", json={"email": "contable@desab.demo", "password": CLAVE}).status_code == 423
    h = login("direccion@desab.demo")
    sec = client.post("/api/auth/totp/iniciar", headers=h).json()["secreto"]
    assert client.post("/api/auth/totp/activar", headers=h, json={"codigo": pyotp.TOTP(sec).now()}).status_code == 200
    r = client.post("/api/auth/login", json={"email": "direccion@desab.demo", "password": CLAVE})
    assert r.json() == {"requiere_totp": True}


def test_reunion_minuta_basica():
    h = login("gerente@desab.demo")
    cand = client.get("/api/reuniones/participantes", headers=h).json()
    otro = next(c for c in cand if c["rol"] == "empleado")
    r = client.post("/api/reuniones", headers=h, json={
        "titulo": "Campaña gruesa", "objetivo": "Definir precios y metas de venta por vendedor",
        "agenda": [{"tema": "Precios", "minutos": 20}], "fecha_hora": "2026-11-20T10:00:00-03:00",
        "participantes": [otro["id"]]}).json()
    eh = login("empleado@desab.demo")
    assert client.post(f"/api/reuniones/{r['id']}/ingresar", headers=eh, json={"consentimiento": False}).status_code == 400
    assert client.post(f"/api/reuniones/{r['id']}/ingresar", headers=eh, json={"consentimiento": True}).status_code == 200
    up = client.post(f"/api/reuniones/{r['id']}/audio", headers=eh, data={"inicio": "2026-11-20T13:01:00Z", "duracion_s": 30},
                     files={"archivo": ("t.webm", b"\x1aE\xdf\xa3audio", "audio/webm")})
    assert up.status_code == 200
    assert client.post(f"/api/reuniones/{r['id']}/finalizar", headers=eh).status_code == 403
    assert client.post(f"/api/reuniones/{r['id']}/finalizar", headers=h).status_code == 200
    d = client.post(f"/api/reuniones/{r['id']}/procesar", headers=h, json={}).json()
    assert d["estado"] == "procesada" and d["minuta"]["generada_por"] == "sistema"
    assert d["tramos"][0]["hablante"] == "Prueba, Bruno Vendedor"
    assert client.post(f"/api/reuniones/{r['id']}/enviar", headers=h).status_code == 409  # sin SMTP configurado


def test_informe_mensual_solo_direccion():
    p = date.today().strftime("%Y-%m")
    assert client.get(f"/api/desempeno/informe-mensual?periodo={p}", headers=login("rrhh@desab.demo")).status_code == 403
    r = client.get(f"/api/desempeno/informe-mensual?periodo={p}", headers=login("admin@desab.local"))
    assert r.status_code == 200 and r.json()["personas"] and "semaforo" in r.json()["personas"][0]


# ---------------------------------------------------------------- entrega definitiva (1.1.0)

def test_parametros_con_vigencia():
    from app.params import valor_vigente, vigencia_de
    v = {"vigencias": [{"desde": "2026-01", "valor": {"base_maxima": 100}},
                       {"desde": "2026-11", "norma": "Res. ANSES X", "valor": {"base_maxima": 200}}]}
    assert valor_vigente(v, "2026-10")["base_maxima"] == 100
    assert valor_vigente(v, "2026-11")["base_maxima"] == 200
    assert valor_vigente(v, "2027-03")["base_maxima"] == 200
    assert vigencia_de(v, "2025-12")["anterior_a_toda_vigencia"] is True
    assert valor_vigente({"jubilacion": 11}, "2026-01") == {"jubilacion": 11}  # formato anterior, sin vigencias
    h = login("rrhh@desab.demo")
    r = client.put("/api/parametros/topes", json={"valor": {"vigencias": [{"desde": "2026-13", "valor": {}}]}}, headers=h)
    assert r.status_code == 400
    r = client.put("/api/parametros/topes", headers=h, json={"valor": {"vigencias": [
        {"desde": "2026-01", "valor": {"base_maxima": None, "base_minima": None}},
        {"desde": "2026-12", "norma": "prueba", "valor": {"base_maxima": 99999999, "base_minima": None}}]}})
    assert r.status_code == 200, r.text
    params = client.get("/api/parametros", headers=h).json()
    assert any(p["clave"] == "ganancias" and "vigencias" in p["valor"] for p in params)


def test_muro_encuestas_y_organigrama():
    emp_h, rrhh_h = login("empleado@desab.demo"), login("rrhh@desab.demo")
    assert client.post("/api/muro", json={"tipo": "anuncio", "cuerpo": "x"}, headers=emp_h).status_code == 403
    pid = client.post("/api/muro", json={"cuerpo": "Hola equipo"}, headers=emp_h).json()["id"]
    enc = client.post("/api/muro", json={"tipo": "encuesta", "titulo": "Almuerzo", "cuerpo": "¿Qué día?",
                                         "opciones": ["Viernes", "Sábado"]}, headers=rrhh_h).json()["id"]
    muro = client.get("/api/muro", headers=emp_h).json()["publicaciones"]
    op = next(p for p in muro if p["id"] == enc)["opciones"][0]["id"]
    assert client.post(f"/api/muro/{enc}/votar", json={"opcion_id": op}, headers=emp_h).status_code == 200
    assert client.post(f"/api/muro/{pid}/me-gusta", headers=rrhh_h).json()["me_gusto"] is True
    assert client.post(f"/api/muro/{pid}/comentarios", json={"cuerpo": "¡Bienvenido!"}, headers=rrhh_h).status_code == 200
    muro = {p["id"]: p for p in client.get("/api/muro", headers=emp_h).json()["publicaciones"]}
    assert muro[enc]["mi_voto"] == op and muro[enc]["opciones"][0]["votos"] == 1
    assert muro[pid]["me_gusta"] == 1 and len(muro[pid]["comentarios"]) == 1
    assert client.delete(f"/api/muro/{pid}", headers=login("gerente@desab.demo")).status_code == 403
    assert client.delete(f"/api/muro/{pid}", headers=emp_h).status_code == 200
    assert "cumpleanios" in client.get("/api/celebraciones", headers=emp_h).json()
    org = client.get("/api/organigrama", headers=emp_h).json()
    assert org and all("cuil" not in x and "cbu" not in x for x in org)


def test_usuario_con_vencimiento_y_blanqueo():
    adm = login("admin@desab.local")
    r = client.post("/api/usuarios", json={"email": "auditor", "rol": "rrhh", "nombre": "Auditor externo",
                                          "vence": (date.today() - timedelta(days=1)).isoformat()}, headers=adm)
    assert r.status_code == 200, r.text
    from app import security
    security._intentos.clear()
    r2 = client.post("/api/auth/login", json={"email": "auditor", "password": r.json()["clave_inicial"]})
    assert r2.status_code == 403
    usuarios = client.get("/api/usuarios", headers=adm).json()
    uid = next(x["id"] for x in usuarios if x["usuario"] == "auditor")
    assert client.put(f"/api/usuarios/{uid}", json={"quitar_vencimiento": True}, headers=adm).status_code == 200
    nueva = client.post(f"/api/usuarios/{uid}/blanquear", headers=adm).json()["clave_inicial"]
    security._intentos.clear()
    r3 = client.post("/api/auth/login", json={"email": "auditor", "password": nueva})
    assert r3.status_code == 200 and r3.json()["usuario"]["debe_cambiar_clave"] is True
    # RRHH no puede tocar usuarios de Dirección/admin
    assert client.put(f"/api/usuarios/{uid}", json={"rol": "admin"}, headers=login("rrhh@desab.demo")).status_code == 403


def test_importar_organigrama():
    import json
    from app.importar_organigrama import SEMILLA, importar
    personas = json.loads(SEMILLA.read_text(encoding="utf-8"))["personas"]
    db = SessionLocal()
    try:
        inf = importar(db, personas, aplicar=True)
        assert inf["personas_nuevas"] == 119 and inf["usuarios_nuevos"] == 120
        assert inf["roles"]["rrhh"] == 2 and inf["roles"]["admin"] == 1
        usu = {u.email: u for u in db.scalars(select(Usuario))}
        assert usu["asahores"].rol == "admin" and usu["jpr"].rol == "admin" and usu["jpr"].vence == date(2026, 12, 31)
        assert usu["jpr"].empleado_id is None and all(u.debe_cambiar_clave for k, u in usu.items() if k in ("jpr", "asahores"))
        flor = db.scalars(select(Empleado).where(Empleado.organigrama_id == "florencia-sahores")).one()
        andres = db.scalars(select(Empleado).where(Empleado.organigrama_id == "andres-sahores")).one()
        assert flor.jefe_id == andres.id and flor.cuil is None and flor.fecha_ingreso is None
        assert all(len(c[-1]) >= 12 for c in inf["claves"])  # claves generadas, no fijas
        inf2 = importar(db, personas, aplicar=True)  # idempotente
        assert inf2["personas_nuevas"] == 0 and inf2["usuarios_nuevos"] == 0
    finally:
        db.close()
    # un legajo importado sin CUIL no rompe la liquidación: queda advertido
    h = login("rrhh@desab.demo")
    r = client.post("/api/liquidaciones", json={"periodo": "2027-02"}, headers=h)
    assert r.status_code in (200, 201), r.text
    lid = r.json()["id"]
    r = client.post(f"/api/liquidaciones/{lid}/calcular", headers=h)
    assert r.status_code == 200, r.text
    adv = " ".join(client.get(f"/api/liquidaciones/{lid}", headers=h).json()["advertencias"])
    assert "legajo(s) sin fecha de ingreso" in adv


def test_presupuesto_de_personal():
    """Propuesta desde la última liquidación, ajuste de una celda, aprobación de la Dirección (bloquea cambios), reapertura
    y comparación contra lo liquidado en el mismo mes."""
    from app.presupuesto import ejercicio_de, meses_ejercicio
    db = SessionLocal()   # otro usuario de la Dirección: el de la demo ya tiene segundo factor (test_login_bloqueo_y_totp)
    if not db.scalars(select(Usuario).where(Usuario.email == "dir.ppto@desab.local")).first():
        crear_usuario(db, "dir.ppto@desab.local", "direccion")
        db.flush()
        u = db.scalars(select(Usuario).where(Usuario.email == "dir.ppto@desab.local")).first()
        u.password_hash, u.debe_cambiar_clave = hash_password(CLAVE), False
        db.commit()
    db.close()
    rrhh_h, dir_h, ger_h = login("rrhh@desab.demo"), login("dir.ppto@desab.local"), login("gerente@desab.demo")
    periodo = "2026-09"
    liq = client.post("/api/liquidaciones", headers=rrhh_h, json={"periodo": periodo, "fecha_pago": "2026-10-05"}).json()
    assert client.post(f"/api/liquidaciones/{liq['id']}/calcular", headers=rrhh_h).status_code == 200
    ej = ejercicio_de(periodo)
    assert ej == 2027 and meses_ejercicio(ej)[0] == "2026-07" and meses_ejercicio(ej)[-1] == "2027-06"
    # sin presupuesto: se ve lo real, nada para aprobar
    v = client.get(f"/api/presupuesto/personal?ejercicio={ej}", headers=dir_h).json()
    assert v["estado"] is None and v["total"]["real"] > 0
    assert client.post("/api/presupuesto/personal/aprobar", headers=dir_h, json={"ejercicio": ej}).status_code == 409
    # el gerente no propone; RRHH sí, con un aumento de 10 % en enero
    assert client.post("/api/presupuesto/personal/proponer", headers=ger_h, json={"ejercicio": ej}).status_code == 403
    r = client.post("/api/presupuesto/personal/proponer", headers=rrhh_h,
                    json={"ejercicio": ej, "aumentos": {"2027-01": 10}, "base": periodo})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["estado"] == "borrador" and v["base"] == periodo
    t = v["por_mes"]
    # con la base en septiembre y sin aumentos antes, el presupuesto de septiembre es lo liquidado de la dotación activa
    assert abs(t["2026-07"]["ppto"] - t["2026-09"]["ppto"]) < 0.01
    assert abs(t["2027-01"]["ppto"] / t["2026-11"]["ppto"] - 1.10) < 1e-6        # aumento de enero
    assert abs(t["2026-12"]["ppto"] / t["2026-11"]["ppto"] - 1.50) < 1e-6        # aguinaldo de diciembre
    assert periodo in v["meses_con_real"]
    assert abs(v["total"]["ppto"] - sum(t[m]["ppto"] for m in v["meses_con_real"])) < 0.01   # mismos meses que lo real
    assert v["total"]["anual"] > t["2026-07"]["ppto"] * 12   # aumentos y aguinaldos
    # ajuste de una celda, con auditoría
    s0 = v["sucursales"][0]
    r = client.post("/api/presupuesto/personal/celda", headers=rrhh_h,
                    json={"ejercicio": ej, "periodo": periodo, "sucursal_id": s0["id"], "personas": 9, "costo": 1000})
    assert r.status_code == 200
    s1 = next(s for s in r.json()["sucursales"] if s["id"] == s0["id"])
    assert s1["meses"][periodo]["ppto_personas"] == 9 and s1["meses"][periodo]["ppto_costo"] == 1000
    assert s1["desvio"] == round(s1["real"] - s1["ppto"], 2)
    # la pantalla genérica de parámetros no lo puede tocar
    assert client.put("/api/parametros/presupuesto_personal", headers=rrhh_h, json={"valor": {}}).status_code == 409
    # aprueba la Dirección; aprobado no se cambia; sólo la Dirección lo reabre, con motivo
    assert client.post("/api/presupuesto/personal/aprobar", headers=rrhh_h, json={"ejercicio": ej}).status_code == 403
    r = client.post("/api/presupuesto/personal/aprobar", headers=dir_h, json={"ejercicio": ej})
    assert r.json()["estado"] == "aprobado" and r.json()["aprobado_por"] == "dir.ppto@desab.local"
    assert client.post("/api/presupuesto/personal/celda", headers=rrhh_h,
                       json={"ejercicio": ej, "periodo": periodo, "sucursal_id": s0["id"], "costo": 5}).status_code == 409
    assert client.post("/api/presupuesto/personal/proponer", headers=rrhh_h, json={"ejercicio": ej}).status_code == 409
    assert client.post("/api/presupuesto/personal/reabrir", headers=dir_h, json={"ejercicio": ej}).status_code == 422
    r = client.post("/api/presupuesto/personal/reabrir", headers=dir_h, json={"ejercicio": ej, "motivo": "Paritaria nueva"})
    assert r.json()["estado"] == "borrador"
    # el tablero del mes trae el presupuesto de cada sucursal
    m = client.get(f"/api/tablero/mes?periodo={periodo}", headers=dir_h).json()
    f = next(x for x in m["sucursales"] if x["sucursal_id"] == s0["id"])
    assert f["costo_ppto"] == 1000 and f["personas_ppto"] == 9 and f["personas"] == (s1["meses"][periodo]["real_personas"] or 0)
    # el gerente ve sólo sus sucursales
    vg = client.get(f"/api/presupuesto/personal?ejercicio={ej}", headers=ger_h).json()
    assert vg["puede_editar"] is False and {s["id"] for s in vg["sucursales"]} <= {3, 4, 13, 54}
    assert client.get("/api/auditoria", headers=dir_h).json()["integridad_ok"] is True


def test_suite_personal_para_la_direccion():
    """La Dirección lee el presupuesto de personal sólo con el token de la suite y sin pasar por el proxy público."""
    from app.config import settings
    viejo = settings.suite_token
    try:
        settings.suite_token = None
        assert client.get("/api/suite/personal?ejercicio=2027").status_code == 503
        settings.suite_token = "t" * 32
        assert client.get("/api/suite/personal?ejercicio=2027").status_code == 401
        assert client.get("/api/suite/personal?ejercicio=2027", headers={"X-Suite-Token": "malo"}).status_code == 401
        assert client.get("/api/suite/personal?ejercicio=2027",
                          headers={"X-Suite-Token": "t" * 32, "X-Forwarded-For": "1.2.3.4"}).status_code == 404
        r = client.get("/api/suite/personal?ejercicio=2027", headers={"X-Suite-Token": "t" * 32})
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["ejercicio"] == 2027 and len(v["meses"]) == 12 and "sucursales" in v and "puede_editar" not in v
        if v["sucursales"]:
            s = v["sucursales"][0]
            assert {"id", "nombre", "negocio", "meses", "ppto", "real"} <= set(s) and "empleados" not in s
    finally:
        settings.suite_token = viejo
