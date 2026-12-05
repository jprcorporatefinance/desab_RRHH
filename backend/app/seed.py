"""Carga inicial.

    python -m app.seed               → sucursales reales de Clarion, convenio de Comercio (plantilla), puestos,
                                        usuario administrador.
    python -m app.seed --demo        → además, personas y usuarios de PRUEBA (nombres ficticios) para ensayar.

El organigrama real (personas, puestos, jefes y usuarios) se carga aparte: python -m app.importar_organigrama --aplicar

Las coordenadas de las sucursales son las de cada localidad (aproximadas): RRHH debe ajustarlas a la
dirección real de cada sucursal antes de habilitar las fichadas.
Los básicos del convenio son valores DE PRUEBA: la escala real se carga subiendo el acuerdo paritario.
"""
import secrets
import sys
from datetime import date, timedelta
from decimal import Decimal

import pyotp
from sqlalchemy import select

from .db import Base, SessionLocal, engine
from .models import (Categoria, ConceptoConvenio, Convenio, Dispositivo, Empleado, EscalaSalarial, Puesto, Sucursal,
                     Usuario)
from .params import asegurar_parametros
from .security import hash_password

# IdSucursal de Clarion, nombre, localidad, provincia, negocio, lat, lon (localidad, aproximado)
SUCURSALES = [
    (1, "Piedritas", "Piedritas", "Buenos Aires", "Insumos", -34.770, -62.983),
    (2, "Rufino", "Rufino", "Santa Fe", "Insumos", -34.263, -62.711),
    (3, "Gral. Villegas", "General Villegas", "Buenos Aires", "Insumos", -35.031, -63.014),
    (4, "Venado Tuerto", "Venado Tuerto", "Santa Fe", "Insumos", -33.746, -61.969),
    (5, "Arias", "Arias", "Córdoba", "Insumos", -33.644, -62.403),
    (6, "Teodelina", "Teodelina", "Santa Fe", "Insumos", -34.191, -61.527),
    (7, "Marcos Juárez", "Marcos Juárez", "Córdoba", "Insumos", -32.697, -62.105),
    (13, "Granos – Acopio", "General Villegas", "Buenos Aires", "Granos", -35.031, -63.014),
    (18, "Corporativos", "General Villegas", "Buenos Aires", "Central", -35.031, -63.014),
    (19, "CD Gral. Villegas", "General Villegas", "Buenos Aires", "Insumos", -35.031, -63.014),
    (24, "SFC – Cuentas corrientes", "General Villegas", "Buenos Aires", "Central", -35.031, -63.014),
    (28, "RRHH", "General Villegas", "Buenos Aires", "Central", -35.031, -63.014),
    (54, "CMB Rufino", "Rufino", "Santa Fe", "Combustibles", -34.263, -62.711),
    (55, "Villa Dolores", "Villa Dolores", "Córdoba", "Insumos", -31.945, -65.190),
]


def cargar_base(db) -> None:
    for sid, nombre, loc, prov, neg, lat, lon in SUCURSALES:
        if db.get(Sucursal, sid) is None:
            db.add(Sucursal(id=sid, nombre=nombre, localidad=loc, provincia=prov, negocio=neg, lat=lat, lon=lon,
                            radio_m=300, qr_secret=pyotp.random_base32()))
    if not db.scalars(select(Convenio).where(Convenio.codigo == "CCT 130/75")).first():
        com = Convenio(codigo="CCT 130/75", nombre="Empleados de Comercio", sindicato="Sindicato de Empleados de Comercio",
                       jornada_mensual_horas=Decimal("200"), antiguedad_pct_anual=Decimal("1"),
                       presentismo_pct=Decimal("8.33"), aporte_sindical_pct=Decimal("2"),
                       cuota_solidaria_pct=Decimal("0"))
        db.add(com)
        db.flush()
        desde = date(date.today().year, date.today().month, 1)
        for nombre, basico in (("Maestranza A", "900000"), ("Administrativo A", "950000"), ("Administrativo B", "980000"),
                               ("Vendedor B", "990000"), ("Cajero A", "960000"), ("Auxiliar especializado A", "970000")):
            c = Categoria(convenio_id=com.id, nombre=nombre, basico=Decimal(basico), vigente_desde=desde)
            db.add(c)
            db.flush()
            db.add(EscalaSalarial(categoria_id=c.id, vigente_desde=desde, basico=Decimal(basico)))
        db.add(ConceptoConvenio(convenio_id=com.id, codigo="1200", nombre="Adicional por título secundario (ejemplo)",
                                tipo="REM", formula="0", condicion="", activo=False,
                                base_legal="Plantilla: completar según el CCT vigente"))
        db.add(ConceptoConvenio(convenio_id=com.id, codigo="3100", nombre="Seguro de vida convencional (ejemplo)",
                                tipo="DESC", formula="0", activo=False,
                                base_legal="Plantilla: completar según el CCT vigente"))
    if not db.scalars(select(Puesto)).first():
        db.add_all([
            Puesto(nombre="Gerente de sucursal", area="Comercial", nivel=4),
            Puesto(nombre="Vendedor técnico", area="Comercial", nivel=2,
                   requisitos_ascenso="Cumplimiento de objetivos ≥ 100% durante 2 campañas"),
            Puesto(nombre="Administrativo de sucursal", area="Administrativo", nivel=2,
                   tareas="Facturación, cobranzas, caja y control de stock de la sucursal."),
            Puesto(nombre="Operario de planta", area="Operaciones", nivel=1),
            Puesto(nombre="Playero de combustibles", area="Operaciones", nivel=1),
            Puesto(nombre="Analista de RRHH", area="RRHH", nivel=3),
        ])
    db.flush()


def crear_usuario(db, email, rol, empleado=None, clave=None, **extra) -> str:
    clave = clave or (secrets.token_urlsafe(9) + "A1")
    if not db.scalars(select(Usuario).where(Usuario.email == email)).first():
        db.add(Usuario(email=email, rol=rol, empleado_id=empleado.id if empleado else None,
                       password_hash=hash_password(clave), debe_cambiar_clave=True, **extra))
    return clave


def cargar_demo(db) -> dict:
    com = db.scalars(select(Convenio).where(Convenio.codigo == "CCT 130/75")).first()
    cats = {c.nombre: c for c in com.categorias}
    puestos = {p.nombre: p for p in db.scalars(select(Puesto))}
    hoy = date.today()
    gente = [  # personas FICTICIAS para pruebas
        ("D001", "Prueba", "Gerente Villegas", 3, "Gerente de sucursal", None, Decimal("2400000"), 9),
        ("D002", "Prueba", "Ana Administrativa", 3, "Administrativo de sucursal", "Administrativo B", None, 6),
        ("D003", "Prueba", "Bruno Vendedor", 3, "Vendedor técnico", "Vendedor B", None, 3),
        ("D004", "Prueba", "Carla Cajera", 4, "Administrativo de sucursal", "Cajero A", None, 12),
        ("D005", "Prueba", "Diego Operario", 13, "Operario de planta", "Maestranza A", None, 1),
        ("D006", "Prueba", "Eva Playera", 54, "Playero de combustibles", "Auxiliar especializado A", None, 2),
        ("D007", "Prueba", "Fabián Analista", 28, "Analista de RRHH", "Administrativo A", None, 4),
    ]
    creados = {}
    cuils = ["20111111112", "27222222226", "20333333335", "27444444449", "20555555558", "27666666661", "20777777774"]
    for (leg, ap, no, suc, puesto, cat, fuera, anios), cuil in zip(gente, cuils):
        if db.scalars(select(Empleado).where(Empleado.legajo == leg)).first():
            continue
        e = Empleado(legajo=leg, apellido=ap, nombre=no, cuil=cuil, fecha_ingreso=hoy - timedelta(days=365 * anios + 20),
                     sucursal_id=suc, puesto_id=puestos[puesto].id, convenio_id=None if fuera else com.id,
                     categoria_id=cats[cat].id if cat else None, sueldo_fuera_convenio=fuera,
                     cbu="0070999030004000000001"[:-2] + leg[-2:], obra_social="OSECAC", obra_social_codigo="126205")
        db.add(e)
        db.flush()
        creados[leg] = e
    if creados:
        for leg in ("D002", "D003"):
            creados[leg].jefe_id = creados["D001"].id
    db.flush()
    claves = {}
    if creados:
        claves["rrhh@desab.demo"] = crear_usuario(db, "rrhh@desab.demo", "rrhh", creados.get("D007"))
        claves["contable@desab.demo"] = crear_usuario(db, "contable@desab.demo", "contable")
        claves["gerente@desab.demo"] = crear_usuario(db, "gerente@desab.demo", "gerente", creados.get("D001"),
                                                     sucursales_gerencia=[3, 4, 13, 54])
        claves["direccion@desab.demo"] = crear_usuario(db, "direccion@desab.demo", "direccion")
        claves["empleado@desab.demo"] = crear_usuario(db, "empleado@desab.demo", "empleado", creados.get("D003"))
        claves["kiosco.villegas@desab.demo"] = crear_usuario(db, "kiosco.villegas@desab.demo", "kiosco",
                                                             sucursal_kiosco_id=3)
    db.flush()
    for u in db.scalars(select(Usuario).where(Usuario.email.like("%@desab.demo"))):
        if not db.scalars(select(Dispositivo).where(Dispositivo.usuario_id == u.id)).first():
            db.add(Dispositivo(usuario_id=u.id, device_id="demo-device", descripcion="Dispositivo de prueba", aprobado=True))
    return claves


def main():
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        asegurar_parametros(db)
        cargar_base(db)
        claves = {"admin@desab.local": crear_usuario(db, "admin@desab.local", "admin")}
        if "--demo" in sys.argv:
            claves.update(cargar_demo(db))
        db.commit()
        print("Usuarios creados (clave inicial, se cambia al ingresar):")
        for email, clave in claves.items():
            print(f"  {email:32s} {clave}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
