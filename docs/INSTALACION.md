# RRHH DESAB — Manual técnico (instalación y operación)

Versión 1.1.0 · diciembre de 2026 · para Sistemas (TIC)

## 1. Qué es

| Pieza | Tecnología |
|---|---|
| API | Python 3.12, FastAPI, SQLAlchemy 2 (servicio `rrhh-api`, puerto interno 8000) |
| Base | PostgreSQL 16 (servicio `rrhh-db`, volumen `rrhh_db`) |
| Frontend | React + Vite, PWA (servicio `rrhh-web`: nginx en el puerto interno 80, deriva `/api/` a `rrhh-api:8000`) |
| Archivos | Volumen `rrhh_archivos` montado en `/data`: certificados y legajos **cifrados** (Fernet), recibos PDF, clave RSA del empleador (`/data/keys`) |
| Respaldos | Servicio `rrhh-respaldo`: `pg_dump` + `tar` de `/data` todos los días, 30 días (volumen `rrhh_respaldos`) |
| Procesos | Hilo nocturno dentro de la API (23:30): procesa la asistencia y el día 2 envía el informe mensual |

La app reemplaza a la app «Personas» (legajos, recibos del estudio, vacaciones, muro): sus funciones de comunicación se portaron y esa app no se instala.

## 2. Requisitos

- El mismo servidor Ubuntu de la plataforma, con Docker y Docker Compose v2.
- Unos 500 MB de disco para imágenes y lo que ocupen datos y respaldos; 1 GB de RAM alcanza.
- **HTTPS obligatorio**: sin HTTPS el celular no deja usar la ubicación ni la cámara (fichada y QR).
- **Subdominio propio** (por ejemplo `rrhh.desab.com.ar`). No se puede publicar bajo una ruta (`/rrhh`): la PWA, el service worker y las llamadas a `/api/` asumen la raíz del dominio.
- Si los empleados fichan con datos móviles, el subdominio tiene que ser accesible desde Internet (no sólo por VPN).

## 3. Variables de entorno (`.env`)

Copiar `.env.example` a `.env`. **Obligatorias:**

| Variable | Qué es |
|---|---|
| `DB_PASSWORD` | Clave de PostgreSQL (la usan `rrhh-db`, `rrhh-api` y `rrhh-respaldo`) |
| `SECRET_KEY` | Firma de las sesiones. `python3 -c "import secrets;print(secrets.token_urlsafe(48))"`. Sin ella la API no arranca con PostgreSQL |
| `FERNET_KEY` | Cifrado de certificados y documentos. `python3 -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`. **Guardarla fuera del servidor**: sin ella no se recuperan los archivos cifrados |
| `PUBLIC_BASE_URL` | URL pública HTTPS (la usan los QR de las tablets y de los recibos) |
| `EMPLEADOR_CUIT`, `EMPLEADOR_RAZON_SOCIAL`, `EMPLEADOR_DOMICILIO` | Datos del empleador en los recibos y archivos de ARCA |

**Recomendadas:** `MFA_OBLIGATORIO=1` (segundo factor para RRHH, Dirección y admin; 0 sólo en pruebas), `SMTP_*` y `MAIL_DIRECCION` (informe mensual y minutas), `CLARION_DSN` (lectura de Clarion, mismo usuario de sólo lectura que el MCP), `TZ_OFFSET_HOURS=-3`.

**Opcionales:** `ANTHROPIC_API_KEY` (lectura de acuerdos paritarios y minutas con IA), `TRANSCRIPCION_URL` (Whisper), `JITSI_URL`, `ARCA_*` (cuando haya API), `RRHH_DOMINIO` / `CLOUDFLARE_TUNNEL_TOKEN` (sólo si se instala sola), `SUITE_RED` (red externa de la suite, por defecto `desab_suite`). `DESAB_SUITE_TOKEN` (para que la Dirección lea el presupuesto de personal: ver sección 4).

## 4. Instalación con la suite DESAB (Caddy de la suite)

```bash
unzip desab-rrhh-1.1.0.zip -d /opt/desab && cd /opt/desab/desab-rrhh-1.1.0
cp .env.example .env && nano .env                 # completar lo obligatorio
docker network create desab_suite 2>/dev/null || true   # o la red que use la suite (SUITE_RED)
docker compose -f docker-compose.yml -f docker-compose.suite.yml up -d --build
```

En el Caddy de la suite, por subdominio:

```
rrhh.desab.com.ar {
    encode gzip
    header Strict-Transport-Security "max-age=31536000"
    reverse_proxy rrhh-web:80
}
```

Alternativa: si el compose de la suite usa `include:` con este `docker-compose.yml`, no hace falta `docker-compose.suite.yml` (los nombres de servicio `rrhh-*` no chocan con los de la plataforma). En ese caso los perfiles `caddy` y `tunel` de este archivo no se activan.

**Instalación sola** (sin la suite): `docker compose --profile caddy up -d --build` (Caddy propio en 80/443 con `RRHH_DOMINIO`) o `--profile tunel` (túnel de Cloudflare, sin abrir puertos).

**Presupuesto de personal para la Dirección.** Generá un token con `openssl rand -hex 32` y ponelo como `DESAB_SUITE_TOKEN`
en el `.env` de RRHH y en el `.env` de la plataforma de la Dirección (el mismo valor). Con `docker-compose.suite.yml`,
`rrhh-api` también entra a la red de la suite y la Dirección lo lee en `http://rrhh-api:8000/api/suite/personal`.
El nginx público responde 404 en `/api/suite/`: el presupuesto nunca sale por el acceso web ni por el túnel.

## 5. Carga inicial: administrador y organigrama

**Atajo:** `./ops/instalar.sh` (con la suite) o `./ops/instalar.sh --sola` hace todo lo de las secciones 3 a 5: genera `SECRET_KEY`, `FERNET_KEY` y `DB_PASSWORD` si faltan, levanta los servicios, crea el admin, importa el organigrama y deja `claves_provisorias.csv` (permisos 600). Los pasos a mano son:

```bash
# 1) sucursales (IdSucursal de Clarion), convenio de Comercio de plantilla, puestos y el usuario admin@desab.local
docker compose exec rrhh-api python -m app.seed
#    → imprime la clave provisoria del admin: anotarla y cambiarla al primer ingreso

# 2) organigrama real: prueba primero (no cambia nada) y después aplicar
docker compose exec rrhh-api python -m app.importar_organigrama
docker compose exec rrhh-api python -m app.importar_organigrama --aplicar --salida /tmp/claves.csv

# 3) bajar el CSV de claves provisorias, repartirlas en privado y BORRARLO
docker compose cp rrhh-api:/tmp/claves.csv ./claves_provisorias.csv
docker compose exec rrhh-api rm /tmp/claves.csv
```

Qué carga la importación (semilla `backend/app/semilla/organigrama_desab.json`, organigrama del 24/10/2026 + planilla de accesos):

- **119 personas** con legajo provisorio `ORG-001…`, nombre, puesto, jefe y sucursal (por centro de costo); **54 puestos** con su jerarquía; una vacante (Asistente Contable Impositivo) como puesto.
- **120 usuarios** con el usuario sugerido de la planilla de accesos y clave provisoria aleatoria (cambio obligatorio al primer ingreso):
  - `asahores` (Andrés Sahores, Director de TIC y RRHH) → **admin**;
  - `agomez` y `fsahores` (Agustina Gómez y Florencia Sahores) → **rrhh**;
  - Dirección (perfil DIR) → **direccion** (firma las liquidaciones); Contable (perfil CON) → **contable**;
  - quien tiene gente a cargo → **jefe**; el resto → **empleado**;
  - `jpr` (Juan Pablo Rossi, consultor externo) → **admin** con acceso hasta el **31/12/2026**, sin legajo.
- **No trae** DNI, CUIL, fecha de ingreso, CBU ni sueldos. Las claves no están en el paquete: se generan al importar.
- Es idempotente: se puede volver a correr; no duplica ni pisa lo que RRHH completó (sí actualiza puesto y jefe). Si el CSV de salida no se puede escribir, no carga nada.

**Datos personales** (CUIL, DNI, ingreso, CBU, convenio, sueldo): los carga RRHH en cada legajo (Personas y legajos) o se importan desde la planilla del estudio con un script ad hoc contra la API `PUT /api/empleados/{id}`. Esos archivos nunca van al repositorio ni al paquete.

**Otra fuente de organigrama:** mismo formato JSON (`personas: [{id, nombre, puesto, gerencia, sector, centro, reporta_a, usuario, perfil_plataforma}]`), copiarlo al contenedor y usar `--archivo`.

## 6. Operación

| Tarea | Cómo |
|---|---|
| Ver estado | `docker compose ps` · `curl https://rrhh.desab.com.ar/api/salud` (devuelve versión y hora) |
| Logs | `docker compose logs -f rrhh-api` |
| Actualizar versión | descomprimir la nueva versión al lado, copiar el `.env`, `docker compose up -d --build` (los volúmenes se conservan) |
| Respaldos | volumen `rrhh_respaldos`: `rrhh_AAAA-MM-DD.sql.gz` y `archivos_AAAA-MM-DD.tgz`. Copiarlos fuera del servidor. **Contienen datos personales (Ley 25.326)** |
| Restaurar | `gunzip -c rrhh_FECHA.sql.gz \| docker compose exec -T rrhh-db psql -U rrhh rrhh` y `tar xzf archivos_FECHA.tgz` dentro de `/data` (con la misma `FERNET_KEY`) |
| Blanquear una clave | pantalla Sistema → Usuarios → Blanquear clave |
| Usuario de la tablet QR | Usuarios → nuevo con rol `kiosco` (y la sucursal desde la API o el legajo); dejar la tablet logueada en la app |
| Agente de red por sucursal | `ops/agente_red.py` (RADIUS, MikroTik, UniFi o DHCP) con el token que da la pantalla de Asistencia |
| Pruebas | `docker compose exec rrhh-api python -m pytest tests` (20 pruebas, base SQLite temporal) |
| Parámetros legales | pantalla Parámetros → «Agregar vigencia» (topes ANSES, Ganancias, aportes y contribuciones) — sin tocar código |

**Base de datos y cambios de versión.** Las tablas se crean al arrancar (`create_all`). No hay migraciones automáticas: una versión futura que agregue columnas a una base con datos tiene que traer su script SQL.

## 7. Seguridad

- Claves con bcrypt; bloqueo 15 min tras 5 intentos; límite de pedidos por IP; segundo factor TOTP para RRHH, Dirección y admin.
- Usuarios con **acceso hasta** (consultores): vencido el día, no entran.
- Certificados médicos y documentos del legajo cifrados en disco; cada apertura queda auditada.
- Auditoría encadenada por hash (pantalla Auditoría muestra si alguien alteró registros).
- Recibos firmados con RSA-PSS; verificación pública por QR sin importes.
- `rrhh-api` y `rrhh-db` no publican puertos: sólo `rrhh-web` en la red del proxy.

## 8. Pendiente de definir por DESAB antes de liquidar

Convenios reales (Comercio, acopio, estaciones de servicio) y sus escalas; topes de ANSES y escala de Ganancias como vigencias; alícuota de contribuciones y ART; cuentas contables `A_COMPLETAR`; plantilla de Galicia Office probada con el banco; diseño del Libro de Sueldos Digital contra la versión vigente de ARCA; certificado/clave fiscal o API de ARCA; CUIT y domicilio legal; quién registra en Clarion (rol admin para Sistemas); dos meses en paralelo con el estudio conciliados al centavo.
