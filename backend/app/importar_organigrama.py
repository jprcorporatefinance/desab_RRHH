"""Importa el organigrama de DESAB: puestos, personas (legajo provisorio), jefes y usuarios con su rol.

    python -m app.importar_organigrama                  → PRUEBA: muestra qué haría, no cambia nada
    python -m app.importar_organigrama --aplicar        → carga y deja las claves provisorias en un CSV
    python -m app.importar_organigrama --aplicar --archivo /data/otro_organigrama.json --salida /tmp/claves.csv

La semilla (`app/semilla/organigrama_desab.json`) tiene sólo nombre, puesto, gerencia, sector, a quién reporta y el
usuario sugerido. NO tiene DNI, CUIL, fecha de ingreso, CBU ni sueldos: RRHH los completa en cada legajo (pantalla
Personas y legajos) antes de la primera liquidación. Mientras falten, la persona no entra en la liquidación y la
liquidación lo advierte.

Roles que asigna:
- Andrés Sahores (Director de TIC y RRHH) → admin.
- Agustina Gómez y Florencia Sahores → rrhh.
- Dirección (perfil DIR de la planilla de accesos) → direccion (firma las liquidaciones).
- Contable / Impuestos (perfil CON) → contable (aprueba los asientos para Clarion).
- Quien tiene gente a cargo en el organigrama → jefe.
- El resto → empleado.
- Además, `jpr` (Juan Pablo Rossi, consultor externo) → admin con acceso hasta el 31/12/2026, sin legajo.

Las claves NO se guardan en ningún lado del paquete: se generan al importar, se escriben en el CSV de salida
(permisos 600; por defecto en /tmp del contenedor, fuera de los respaldos) y cada persona debe cambiarla al primer ingreso. Repartirlas por un canal privado y borrar el CSV.

Es idempotente: una segunda corrida no duplica personas ni usuarios (reconoce a cada persona por su id de la
semilla) y no pisa lo que RRHH ya completó (legajo, CUIL, sucursal, datos personales). Sí actualiza puesto y jefe.
"""
import argparse
import csv
import json
import os
import secrets
import sys
import tempfile
import unicodedata
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import select

from .db import Base, SessionLocal, engine
from .models import Empleado, Puesto, Usuario
from .params import asegurar_parametros
from .security import hash_password

SEMILLA = Path(__file__).parent / "semilla" / "organigrama_desab.json"

# Centro de costo del organigrama → IdSucursal de Clarion (las de app/seed.py). Lo que no es una sucursal propia
# (Dirección, administración central, marketing, logística central) va a Corporativos (18).
CENTRO_SUCURSAL = {
    "COM_PIEDRITAS": 1, "CD_PIEDRITAS": 1, "COM_RUFINO": 2, "CD_RUFINO": 2, "COM_VILLEGAS": 3, "CD_VILLEGAS": 19,
    "COM_VENADO": 4, "CD_VENADO": 4, "COM_ARIAS": 5, "CD_ARIAS": 5, "COM_TEODELINA": 6, "CD_TEODELINA": 6,
    "COM_MJ": 7, "CD_MJ": 7, "COM_VD": 55, "CD_VD": 55, "GRA_ADM": 13, "GRA_COM": 13,
    "COMB_ADM": 54, "COMB_COM": 54, "COMB_LOG": 54, "CYC": 24, "RRHH": 28,
}
CORPORATIVOS = 18
# Sectores sin sucursal propia en la tabla de sucursales: quedan marcados para que RRHH confirme dónde fichan.
SECTORES_A_CONFIRMAR = ("chovet", "banderalo", "capital federal", "serrano")

ROLES_FIJOS = {"andres-sahores": "admin", "agustina-gomez": "rrhh", "florencia-sahores": "rrhh"}
ROL_POR_PERFIL = {"DIR": "direccion", "CON": "contable"}
CONSULTOR = {"usuario": "jpr", "nombre": "Juan Pablo Rossi (consultor externo)", "rol": "admin", "vence": date(2026, 12, 31)}


def _norm(s) -> str:
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower().strip()


def _partir_nombre(completo: str) -> tuple[str, str]:
    """«Nombre Apellido»: la última palabra va a apellido. RRHH corrige los apellidos compuestos en el legajo."""
    partes = completo.split()
    if len(partes) == 1:
        return partes[0], partes[0]
    return " ".join(partes[:-1]), partes[-1]


def _clave() -> str:
    return secrets.token_urlsafe(9) + "A1"


def _sucursal(p: dict) -> tuple[int, bool]:
    sector = _norm(p.get("sector"))
    a_confirmar = any(s in sector for s in SECTORES_A_CONFIRMAR)
    sid = CENTRO_SUCURSAL.get(p.get("centro") or "", CORPORATIVOS)
    return sid, a_confirmar


def rol_de(p: dict, con_gente: set[str]) -> str:
    if p["id"] in ROLES_FIJOS:
        return ROLES_FIJOS[p["id"]]
    if p.get("perfil_plataforma") in ROL_POR_PERFIL:
        return ROL_POR_PERFIL[p["perfil_plataforma"]]
    return "jefe" if p["id"] in con_gente else "empleado"


def importar(db, personas: list[dict], aplicar: bool, crear_usuarios: bool = True) -> dict:
    from .seed import cargar_base
    cargar_base(db)  # sucursales, convenio plantilla y puestos genéricos (no duplica)
    personas = [dict(p) for p in personas]
    por_sid = {p["id"]: p for p in personas}
    for p in personas:  # un puesto sin gerencia (vacante) hereda la de su jefe
        if not p.get("gerencia") and p.get("reporta_a") in por_sid:
            p["gerencia"] = por_sid[p["reporta_a"]].get("gerencia") or ""
    reales = [p for p in personas if not p.get("vacante") and p.get("nombre")]
    con_gente = {p["reporta_a"] for p in reales if p.get("reporta_a")}
    informe = {"puestos_nuevos": 0, "personas_nuevas": 0, "personas_actualizadas": 0, "usuarios_nuevos": 0,
               "usuarios_existentes": 0, "a_confirmar": [], "claves": [], "roles": {}}

    # 1) Puestos (uno por nombre + gerencia)
    puestos: dict[tuple[str, str], Puesto] = {(x.nombre, x.area): x for x in db.scalars(select(Puesto))}
    for p in personas:
        k = (p["puesto"], p.get("gerencia") or "")
        if k not in puestos:
            puestos[k] = Puesto(nombre=p["puesto"], area=p.get("gerencia") or "", nivel=4 if p["id"] in con_gente else 2)
            db.add(puestos[k])
            informe["puestos_nuevos"] += 1
    db.flush()

    # 2) Personas
    por_id: dict[str, Empleado] = {e.organigrama_id: e for e in db.scalars(select(Empleado).where(
        Empleado.organigrama_id.is_not(None)))}
    usados = set(db.scalars(select(Empleado.legajo)))
    n = 0
    for p in reales:
        puesto = puestos[(p["puesto"], p.get("gerencia") or "")]
        e = por_id.get(p["id"])
        if e is None:
            n += 1
            legajo = f"ORG-{n:03d}"
            while legajo in usados:
                n += 1
                legajo = f"ORG-{n:03d}"
            usados.add(legajo)
            nombre, apellido = _partir_nombre(p["nombre"])
            sid, confirmar = _sucursal(p)
            e = Empleado(legajo=legajo, nombre=nombre, apellido=apellido, cuil=None, fecha_ingreso=None,
                         sucursal_id=sid, puesto_id=puesto.id, organigrama_id=p["id"], activo=True)
            db.add(e)
            por_id[p["id"]] = e
            informe["personas_nuevas"] += 1
            if confirmar:
                informe["a_confirmar"].append(f"{p['nombre']} ({p.get('sector') or p.get('centro')}): confirmar sucursal")
        else:
            e.puesto_id = puesto.id
            informe["personas_actualizadas"] += 1
    db.flush()

    # 3) Jefes (persona y puesto)
    for p in reales:
        e = por_id[p["id"]]
        jefe = por_id.get(p.get("reporta_a")) if p.get("reporta_a") else None
        e.jefe_id = jefe.id if jefe else None
    for p in personas:
        jefe = por_id.get(p.get("reporta_a")) if p.get("reporta_a") else None
        puesto = puestos[(p["puesto"], p.get("gerencia") or "")]
        if jefe and jefe.puesto_id and jefe.puesto_id != puesto.id:
            puesto.reporta_a_id = jefe.puesto_id
    db.flush()

    # 4) Usuarios
    if crear_usuarios:
        existentes = {u.email: u for u in db.scalars(select(Usuario))}
        for p in reales:
            usuario = _norm(p.get("usuario")).replace(" ", "")
            if not usuario:
                continue
            rol = rol_de(p, con_gente)
            informe["roles"][rol] = informe["roles"].get(rol, 0) + 1
            if usuario in existentes:
                informe["usuarios_existentes"] += 1
                u = existentes[usuario]
                if u.empleado_id is None:
                    u.empleado_id = por_id[p["id"]].id
                continue
            clave = _clave()
            u = Usuario(email=usuario, rol=rol, empleado_id=por_id[p["id"]].id, nombre=p["nombre"],
                        password_hash=hash_password(clave), debe_cambiar_clave=True)
            db.add(u)
            existentes[usuario] = u
            informe["usuarios_nuevos"] += 1
            informe["claves"].append((usuario, p["nombre"], rol, "", clave))
        c = CONSULTOR
        if c["usuario"] not in existentes:
            clave = _clave()
            db.add(Usuario(email=c["usuario"], rol=c["rol"], nombre=c["nombre"], vence=c["vence"],
                           password_hash=hash_password(clave), debe_cambiar_clave=True))
            informe["usuarios_nuevos"] += 1
            informe["claves"].append((c["usuario"], c["nombre"], c["rol"], c["vence"].isoformat(), clave))
        else:
            existentes[c["usuario"]].vence = c["vence"]
            informe["usuarios_existentes"] += 1
        informe["roles"]["admin (consultor)"] = 1
    db.flush()
    if aplicar:
        db.commit()
    else:
        db.rollback()
    return informe


def escribir_claves(claves: list[tuple], salida: Path) -> Path:
    salida.parent.mkdir(parents=True, exist_ok=True)
    with open(salida, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["usuario", "nombre", "rol", "acceso hasta", "clave provisoria (se cambia al primer ingreso)"])
        w.writerows(claves)
    try:
        os.chmod(salida, 0o600)
    except OSError:
        pass
    return salida


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archivo", default=str(SEMILLA), help="JSON del organigrama (por defecto, la semilla incluida)")
    ap.add_argument("--aplicar", action="store_true", help="sin esto es una PRUEBA y no cambia nada")
    ap.add_argument("--sin-usuarios", action="store_true", help="carga el organigrama sin crear usuarios")
    ap.add_argument("--salida", default=None, help="CSV de claves provisorias (por defecto, en la carpeta temporal)")
    a = ap.parse_args(argv)
    personas = json.loads(Path(a.archivo).read_text(encoding="utf-8"))["personas"]
    # la salida de claves se prepara ANTES de cargar nada: si no se puede escribir, no se crea ningún usuario
    salida = Path(a.salida) if a.salida else Path(tempfile.gettempdir()) / f"claves_provisorias_{datetime.now():%Y%m%d_%H%M}.csv"
    if a.aplicar and not a.sin_usuarios:
        try:
            salida.parent.mkdir(parents=True, exist_ok=True)
            with open(salida, "a", encoding="utf-8"):
                pass
        except OSError as ex:
            print(f"No puedo escribir el CSV de claves en {salida}: {ex}. No se cambió nada.")
            return 2
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        asegurar_parametros(db)
        inf = importar(db, personas, a.aplicar, crear_usuarios=not a.sin_usuarios)
    finally:
        db.close()
    print(("Aplicado" if a.aplicar else "PRUEBA: no se cambió nada (para aplicar, agregar --aplicar)")
          + f" · puestos nuevos {inf['puestos_nuevos']} · personas nuevas {inf['personas_nuevas']}"
          + f" · actualizadas {inf['personas_actualizadas']} · usuarios nuevos {inf['usuarios_nuevos']}"
          + f" · ya existían {inf['usuarios_existentes']}")
    print("Roles: " + ", ".join(f"{k} {v}" for k, v in sorted(inf["roles"].items())))
    for x in inf["a_confirmar"]:
        print("  A CONFIRMAR " + x)
    print("Faltan en todos los legajos importados: CUIL, fecha de ingreso, convenio y categoría (o sueldo), CBU. "
          "Se completan en Personas y legajos antes de liquidar.")
    if a.aplicar and inf["claves"]:
        escribir_claves(inf["claves"], salida)
        print(f"Claves provisorias de {len(inf['claves'])} usuarios: {salida}  "
              "(repartirlas por un canal privado y BORRAR el archivo)")


if __name__ == "__main__":
    sys.exit(main())
