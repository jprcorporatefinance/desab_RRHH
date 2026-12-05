#!/usr/bin/env bash
# RRHH DESAB — primera instalación en el servidor (Ubuntu + Docker Compose v2).
#   ./ops/instalar.sh            → con la suite DESAB (red externa ${SUITE_RED:-desab_suite}, la publica el Caddy de la suite)
#   ./ops/instalar.sh --sola     → sin la suite, con el Caddy propio (perfil caddy; RRHH_DOMINIO en .env)
# Genera SECRET_KEY, FERNET_KEY y DB_PASSWORD si faltan, levanta los servicios, crea el admin y carga el organigrama.
# Las claves provisorias quedan en ./claves_provisorias.csv (permisos 600): repartirlas en privado y borrar el archivo.
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || cp .env.example .env
gen() { python3 -c "$1" 2>/dev/null || docker run --rm python:3.12-slim python -c "$1"; }
completar() {  # completar() VARIABLE VALOR  → sólo si está vacía
  if grep -qE "^$1=\s*$" .env; then sed -i "s|^$1=.*|$1=$2|" .env; echo "  $1 generada"; fi
}
completar SECRET_KEY "$(gen 'import secrets;print(secrets.token_urlsafe(48))')"
completar FERNET_KEY "$(gen 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
if grep -qE '^DB_PASSWORD=(cambiar)?\s*$' .env; then sed -i "s|^DB_PASSWORD=.*|DB_PASSWORD=$(gen 'import secrets;print(secrets.token_hex(16))')|" .env; echo "  DB_PASSWORD generada"; fi
chmod 600 .env
echo "IMPORTANTE: guardá una copia de FERNET_KEY fuera del servidor (sin ella no se leen los archivos cifrados)."

if [ "${1:-}" = "--sola" ]; then
  docker compose --profile caddy up -d --build
else
  set -a; . ./.env; set +a
  docker network inspect "${SUITE_RED:-desab_suite}" >/dev/null 2>&1 || docker network create "${SUITE_RED:-desab_suite}"
  docker compose -f docker-compose.yml -f docker-compose.suite.yml up -d --build
fi

echo "Esperando a la API..."
until docker compose exec -T rrhh-api python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/salud',timeout=3)" 2>/dev/null; do sleep 3; done

docker compose exec -T rrhh-api python -m app.seed
docker compose exec -T rrhh-api python -m app.importar_organigrama --aplicar --salida /tmp/claves.csv
docker compose cp rrhh-api:/tmp/claves.csv ./claves_provisorias.csv
docker compose exec -T rrhh-api sh -c 'shred -u /tmp/claves.csv 2>/dev/null || unlink /tmp/claves.csv'
chmod 600 ./claves_provisorias.csv
echo "Listo. Claves provisorias en ./claves_provisorias.csv (repartir en privado y borrar). La clave del admin está arriba."
