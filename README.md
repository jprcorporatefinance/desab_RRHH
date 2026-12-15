# RRHH DESAB — liquidación de sueldos y gestión de personas

Aplicación web y móvil (PWA: se instala desde el navegador del celular) para que DESAB liquide los sueldos sin estudio externo y gestione a su gente: asistencia por QR y GPS, novedades automáticas, certificados, vacaciones, convenios y paritarias, recibos firmados, banco, ARCA, Clarion, desempeño, reuniones e informes para la Dirección.

Se instala con Docker en el servidor de DESAB, igual que el resto de la plataforma.

---

## 1. Cómo "recuerda" todo (la memoria del sistema)

| Qué | Dónde queda | Para qué |
|---|---|---|
| Legajos, fichadas, jornadas, novedades, liquidaciones, recibos, objetivos, reuniones | PostgreSQL (volumen `db`) | Historia completa, nada se pisa |
| Certificados, legajo escaneado, selfies, grabaciones de reuniones | Disco (volumen `archivos`), **cifrados** (Fernet/AES) | Documentación y datos sensibles |
| Recibos PDF | Disco, con huella SHA-256 y firma RSA del empleador | Verificación pública por QR |
| Quién hizo qué | Tabla `auditoria`, **encadenada por hash** | Si alguien altera un registro, la cadena se rompe y se ve en Auditoría |
| Liquidaciones cerradas | Hash de cierre | Inmutables |
| Escalas de cada paritaria | `escalas_salariales` con vigencia | El motor toma la escala vigente de cada mes: se puede reliquidar el pasado |
| Copias de seguridad | Servicio `respaldo`: base y archivos todos los días, 30 días | Recuperación |

---

## 2. Asistencia: horas automáticas y control de la persona

Cada fichada se valida con **cuatro pruebas independientes**:

1. **QR rotativo.** Una tablet por sucursal (usuario rol `kiosco`) muestra un QR que cambia cada 30 s. La persona lo escanea con la cámara y se abre la app lista para fichar. Una foto vieja o un código mandado por WhatsApp no sirven.
2. **GPS.** La posición tiene que estar dentro del radio de la sucursal y con buena precisión.
3. **Celular registrado.** El primer celular queda vinculado al legajo. Uno nuevo queda "a revisar" hasta que RRHH lo aprueba.
4. **Selfie aleatoria.** Se pide en el porcentaje de fichadas configurado y se guarda cifrada.

**Horas automáticas por la red de DESAB.** Un agente en cada sucursal (`ops/agente_red.py`) informa cada 5 minutos qué celulares registrados están conectados al Wi-Fi. La fuente recomendada es RADIUS con usuario por persona; también sirven MikroTik, UniFi o los leases DHCP. Con eso:

- si alguien se olvida de fichar la salida, se toma su última conexión;
- se detecta quien estuvo en la sucursal sin fichar, o fichó sin estar en la red.

**Proceso nocturno (23:30).** Calcula las horas de cada persona y genera solas las novedades del día, que quedan para que apruebe el jefe:

- ausencias;
- llegadas tarde;
- horas extra al 50% o al 100% (sábado desde las 13 h, domingo, franco);
- feriados trabajados.

**Feriados.** Se calculan para cualquier año:

- inamovibles;
- trasladables (Ley 27.399);
- Carnaval y Viernes Santo, desde la fecha de Pascua.

A eso se suman los ajustes del parámetro `feriados_ajustes`: no laborables por decreto, provinciales, locales por sucursal y gremiales por convenio (el 26/9 de Comercio ya viene cargado).

---

## 3. Liquidación

**Motor** (`backend/app/payroll/engine.py`), con la base legal en cada línea del recibo:

- básico (escala vigente) y antigüedad;
- presentismo (se pierde con ausencias);
- horas extra (LCT art. 201);
- vacaciones (arts. 150 y 155, valor día /25);
- feriado trabajado (art. 166);
- licencias pagas (arts. 158 y 208);
- retroactivos;
- aportes (jubilación, Ley 19.032, obra social, sindicato) y contribuciones patronales;
- Ganancias por el método acumulado anual;
- adelantos y embargos.

**Fórmulas propias de cada convenio.** Se cargan como expresiones, por ejemplo `si(ausencias == 0, basico * 0.1, 0)`. Las evalúa un intérprete seguro que no puede ejecutar nada más.

**SAC.** 50% de la mejor remuneración del semestre, proporcional a los días trabajados.

**Egreso.** Con sólo la fecha calcula:

- indemnización art. 245, con el criterio Vizzoti para el tope;
- preaviso;
- integración del mes;
- vacaciones no gozadas;
- SAC proporcional.

**Paritarias.** Se sube el PDF del acuerdo firmado y el sistema propone la nueva escala, por lectura automática o, con `ANTHROPIC_API_KEY`, con IA. RRHH revisa y aprueba. Recién entonces se crean las escalas con su vigencia y los **retroactivos** de los meses ya liquidados.

**Circuito de firmas**, sin saltos posibles:

1. Calculada.
2. Cada **gerente** aprueba sus sucursales.
3. **RRHH / Administración** controla.
4. La **Dirección** firma con segundo factor. Quien aprobó en RRHH no puede firmar por la Dirección.
5. Se emiten los recibos PDF firmados.
6. Se genera el archivo del banco.
7. Se concilia contra el extracto o contra Clarion.
8. Se cierra.

**Recibos.** El empleado los ve en el celular y los firma con su clave (conforme o en disconformidad); se registran fecha, hora e IP. Un QR permite verificar el recibo sin mostrar importes.

**Banco.** Según Clarion, DESAB paga los sueldos desde **Banco Galicia, cta. 303-0 Villegas**. Los formatos son plantillas editables (parámetro `bancos`): Galicia, Interbanking y uno genérico. La conciliación compara persona por persona lo liquidado contra lo acreditado y marca las diferencias, los rechazos y los pagos no liquidados.

**Archivos para ARCA y otros organismos** (ZIP):

- Libro de Sueldos Digital (registros 01–03);
- datos de control del F.931;
- sindicatos;
- retenciones de Ganancias;
- nómina para la ART;
- asiento contable.

---

## 4. Clarion

- **Lectura** (`CLARION_DSN`, mismo usuario de sólo lectura que el MCP): sucursales, margen bruto por sucursal (para el costo laboral contra el objetivo de 11%), actividad por usuario, ventas y cartera de cada vendedor, y transferencias de la cuenta de sueldos.
- **Registración**: todo lo que va a Clarion pasa por tres pasos.
  1. **Propuesta.** El asiento de devengamiento sale solo al firmar la Dirección; el de pago, al conciliar.
  2. **Aprobación contable.** La hace Antonela, rol `contable`, con segundo factor. El sistema no deja aprobar si el asiento no balancea o si tiene cuentas sin definir.
  3. **Registración.** La hace Sistemas (Patricio, rol `admin`).

  El canal automático está preparado en `backend/app/integraciones/clarion_registro.py`, con las tres opciones y la lista de validaciones. Mientras no esté habilitado, se descarga el archivo de importación y se informa el N° de asiento.

---

## 5. Gestión y desempeño

- **Objetivos.** La gerencia o el jefe los define: mensuales recurrentes o puntuales, para una persona o un equipo. Se miden de forma manual (informa la persona y valida el jefe) o automática (asistencia, o ventas, margen y clientes del vendedor desde Clarion).
- **Controles cruzados.** Se comparan fichada, red, actividad en Clarion y novedades para detectar:
  - fichadas sin presencia en la red;
  - presencia sin fichada;
  - actividad en Clarion un día de licencia;
  - horas extra que no se ven en ninguna fuente.
- **Índice de aporte de valor** y **informe mensual** de cada persona, con semáforo. **Sólo los ve la Dirección**, y se envía por mail el día 2 de cada mes.
- **Vendedores**: ventas, margen, clientes nuevos, retenidos y perdidos, y tasa de retención.
- **Legajo completo**: documentación escaneada, requisitos de ingreso, puesto y manual de procedimientos, plan de carrera, evaluaciones, recibos e historial.
- **Procedimientos con lista de control**: ingreso (alta temprana), egreso (baja), liquidación mensual (LSD, F.931, VEP) y SAC.
- **Presupuesto de personal** (pantalla «Presupuesto de personal»): dotación y costo laboral por sucursal y mes del ejercicio (julio a junio), contra lo liquidado.
  - RRHH lo propone desde datos reales: la dotación activa de cada sucursal por el costo por persona de una liquidación mensual, con los aumentos de paritaria mes a mes y medio mes de aguinaldo en junio y diciembre. Después lo ajusta celda por celda.
  - La Dirección lo aprueba. Aprobado no se modifica; sólo la Dirección lo reabre, con motivo. Todo queda en la auditoría.
  - Se compara en los mismos meses (los que tienen liquidación): costo liquidado contra presupuestado, desvío y personas con recibo contra presupuestadas. El tablero «Mes por sucursal» muestra el presupuesto de cada sucursal.
  - La plataforma de la Dirección lo lee por la red interna de la suite (`GET /api/suite/personal`, directo a `rrhh-api:8000`) con el token `DESAB_SUITE_TOKEN`, el mismo valor en el `.env` de las dos apps. El nginx público no deja pasar `/api/suite/`. Así la Dirección toma la dotación y el costo de RRHH en su presupuesto y su control.
- **Reuniones**: se cargan con objetivo, agenda, duración y participantes.
  - Cada participante entra con su usuario y la app graba **su** micrófono, así cada frase de la transcripción queda a su nombre. También se puede grabar la sala con un solo micrófono y asignar las voces después.
  - La transcripción usa Whisper, idealmente alojado en el servidor de DESAB.
  - Con eso se arma la minuta y el **juicio sobre si se cumplió el objetivo**.
  - La minuta y la transcripción completa se envían a la Dirección y a los destinatarios configurados.
  - Para participar hay que aceptar expresamente la grabación.

---

## 6. Seguridad

- Claves con bcrypt; bloqueo de 15 minutos tras 5 intentos fallidos; límite de pedidos por IP.
- **Segundo factor obligatorio** para RRHH, contable, Dirección y administración, y para cada firma.
- Permisos por rol y por equipo: un jefe ve a su gente, un gerente ve sus sucursales.
- Datos de salud (certificados): sólo RRHH, cifrados, y cada apertura queda auditada (Ley 25.326).
- HTTPS obligatorio (Caddy). Sin HTTPS, el celular no permite usar el GPS ni la cámara.

---

## 7. Instalación

Guía completa en [`docs/INSTALACION.md`](docs/INSTALACION.md). Resumen:

```bash
cp .env.example .env                       # SECRET_KEY, FERNET_KEY, DB_PASSWORD, PUBLIC_BASE_URL, EMPLEADOR_*
docker compose up -d --build               # con la suite DESAB: agregar -f docker-compose.suite.yml
docker compose exec rrhh-api python -m app.seed                       # sucursales, convenio plantilla, admin
docker compose exec rrhh-api python -m app.importar_organigrama --aplicar --salida /tmp/claves.csv
docker compose cp rrhh-api:/tmp/claves.csv ./claves_provisorias.csv    # repartir en privado y borrar
```

- **Servicio que publica el proxy:** `rrhh-web`, puerto interno **80** (nginx: PWA + `/api/` hacia `rrhh-api:8000`).
- **Organigrama:** la semilla `backend/app/semilla/organigrama_desab.json` carga 119 personas, 54 puestos, los jefes y
  120 usuarios (incluye `jpr`, consultor externo, admin hasta el 31/12/2026). No trae DNI, CUIL, ingreso, CBU ni sueldos:
  se completan en cada legajo. Las claves se generan al importar y se cambian al primer ingreso.
- **Pruebas:** `cd backend && python -m pytest tests` (22 pruebas: motor, egreso, feriados, fórmulas, recorrido de punta
  a punta, vigencias de parámetros, muro, vencimiento de usuarios, importación del organigrama, presupuesto de personal y su lectura desde la Dirección).
- Para probar sin datos reales: `python -m app.seed --demo` (personas ficticias).

---

## 7 bis. Comunidad: muro, encuestas, cumpleaños y organigrama

Portado de la app «Personas» (que queda reemplazada por ésta):

- **Muro**: cualquiera publica y comenta; RRHH publica anuncios (se pueden fijar arriba y dirigir a un área) y encuestas.
- **Cumpleaños y aniversarios** de los próximos 14 días (fecha de nacimiento e ingreso del legajo).
- **Organigrama** desplegable por jefe directo, con buscador. Sólo muestra nombre, puesto, área, sucursal y email laboral.

## 7 ter. Parámetros legales con vigencia

Aportes, contribuciones, topes de ANSES y Ganancias se guardan como una lista de **vigencias**
(`{"desde": "AAAA-MM", "norma": "...", "valor": {...}}`). En **Sistema → Parámetros → Agregar vigencia** se suma una
nueva (copia de la anterior) sin tocar código. Cada liquidación usa la última vigencia con «desde» igual o anterior a su
período, así que reliquidar un mes viejo usa los valores de entonces. Si faltan topes o la escala de Ganancias, la
liquidación lo advierte.

---

## 8. Link web (https://rrhh.desab.com.ar)

Los empleados fichan desde su celular con datos móviles, así que la app tiene que tener un link público con HTTPS. Una VPN no sirve para ellos. Hay dos caminos:

**A. Túnel de Cloudflare (recomendado).** No se abre ningún puerto del servidor de DESAB, el certificado HTTPS es automático y no tiene costo.

1. Pasar el DNS de `desab.com.ar` a Cloudflare, o crear ahí un subdominio delegado.
2. En Cloudflare Zero Trust → Networks → Tunnels: crear el túnel `rrhh-desab` y copiar el token.
3. En el túnel: Public hostname `rrhh.desab.com.ar` → servicio `http://web:80`.
4. En `.env`: completar `CLOUDFLARE_TUNNEL_TOKEN` y `PUBLIC_BASE_URL=https://rrhh.desab.com.ar`.
5. Levantar: `docker compose --profile tunel up -d --build`.

Recomendado además, en Cloudflare: reglas WAF y de límite de pedidos sobre `/api/auth/login`. Opcional: Cloudflare Access sólo para los usuarios de RRHH, Dirección y administración.

**B. Puertos abiertos con Caddy.** DNS `rrhh.desab.com.ar` → IP pública del servidor, puertos 80 y 443 abiertos en el router hacia el servidor, y `docker compose --profile caddy up -d --build`. Caddy obtiene el certificado solo.

Con cualquiera de los dos:

- **QR de las tablets:** apunta a `PUBLIC_BASE_URL`.
- **Celulares:** los empleados abren el link y tocan "Agregar a pantalla de inicio". Queda como una app.
- **Dirección:** entra desde cualquier lugar, con clave y segundo factor.

## 9. Antes de la primera liquidación real (validar con Antonela y Patricio)

- [ ] Porcentajes de aportes y contribuciones, topes, ART y seguro de vida (parámetros `aportes_empleado`, `contribuciones_empleador`, `topes`).
- [ ] Escala y deducciones de Ganancias del año, como vigencia nueva (mientras estén vacías no se retiene, y la liquidación lo advierte).
- [ ] Convenios reales de DESAB (Comercio, acopio de granos, estaciones de servicio), con sus adicionales como conceptos por fórmula.
- [ ] Diseño de registro del **Libro de Sueldos Digital** contra la versión vigente de ARCA, y asociación de los códigos de concepto en el aplicativo.
- [ ] Plantilla de **Galicia Office**: archivo de prueba con el banco.
- [ ] Cuentas contables marcadas `A_COMPLETAR` (aportes, cargas, sindicato, Ganancias, embargos).
- [ ] Consulta de margen bruto por sucursal (`clarion_consultas`) contra el balance.
- [ ] Período de prueba y tope del art. 245 por convenio (parámetro `egresos`).
- [ ] Dos meses de liquidación en paralelo con el estudio, conciliados al centavo.
- [ ] Integración ARCA cuando esté la API (`backend/app/integraciones/arca.py`).
