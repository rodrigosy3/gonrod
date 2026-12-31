#!/usr/bin/env bash
# ==============================================================================
# backup.sh — Respaldo cifrado AES-256 de PostgreSQL hacia Google Drive (rclone)
# ==============================================================================
# Conserva exactamente las ultimas BACKUP_RETENTION_COUNT (10) copias cifradas.
# La clave BACKUP_ENCRYPTION_PASSPHRASE se lee desde entorno (env:), nunca como
# argumento CLI visible en `ps`.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
ENV_FILE="${ENV_FILE:-${PROJECT_ROOT}/.env}"
COMPOSE_FILE="${COMPOSE_FILE:-${PROJECT_ROOT}/docker-compose.prod.yml}"

# Cargar variables desde .env si existe y no fueron inyectadas externamente
if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

POSTGRES_DB="${POSTGRES_DB:-gonrod}"
POSTGRES_USER="${POSTGRES_USER:-gonrod}"
RCLONE_REMOTE_NAME="${RCLONE_REMOTE_NAME:-gdrive}"
RCLONE_GDRIVE_FOLDER="${RCLONE_GDRIVE_FOLDER:-gonrod-backups}"
BACKUP_RETENTION_COUNT="${BACKUP_RETENTION_COUNT:-10}"
BACKUP_TIMEZONE="${BACKUP_TIMEZONE:-America/Lima}"

if [[ -z "${BACKUP_ENCRYPTION_PASSPHRASE:-}" ]]; then
  echo "ERROR: BACKUP_ENCRYPTION_PASSPHRASE no esta definida." >&2
  exit 1
fi

if ! [[ "${BACKUP_RETENTION_COUNT}" =~ ^[1-9][0-9]*$ ]]; then
  echo "ERROR: BACKUP_RETENTION_COUNT debe ser un entero positivo." >&2
  exit 1
fi

for cmd in docker openssl rclone; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "ERROR: Comando requerido no disponible: ${cmd}" >&2
    exit 1
  fi
done

TMP_DIR="$(mktemp -d)"
chmod 700 "${TMP_DIR}"

cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

TIMESTAMP="$(TZ="${BACKUP_TIMEZONE}" date +%Y%m%d_%H%M%S)"
DUMP_FILENAME="gonrod_backup_${TIMESTAMP}.dump"
ENC_FILENAME="${DUMP_FILENAME}.enc"
LOCAL_DUMP="${TMP_DIR}/${DUMP_FILENAME}"
LOCAL_ENC="${TMP_DIR}/${ENC_FILENAME}"
REMOTE_DIR="${RCLONE_REMOTE_NAME}:${RCLONE_GDRIVE_FOLDER}"

echo "[backup] Generando dump PostgreSQL (${DUMP_FILENAME})..."
docker compose -f "${COMPOSE_FILE}" exec -T postgres \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Fc --no-owner --no-acl \
  > "${LOCAL_DUMP}"

if [[ ! -s "${LOCAL_DUMP}" ]]; then
  echo "ERROR: El archivo dump generado esta vacio." >&2
  exit 1
fi

echo "[backup] Cifrando respaldo con AES-256-CBC (PBKDF2 100k iteraciones)..."
export BACKUP_ENCRYPTION_PASSPHRASE
openssl enc -aes-256-cbc -pbkdf2 -iter 100000 -salt \
  -in "${LOCAL_DUMP}" \
  -out "${LOCAL_ENC}" \
  -pass env:BACKUP_ENCRYPTION_PASSPHRASE

# Eliminar dump sin cifrar inmediatamente antes de subir
rm -f "${LOCAL_DUMP}"

echo "[backup] Subiendo ${ENC_FILENAME} a ${REMOTE_DIR}..."
rclone copyto "${LOCAL_ENC}" "${REMOTE_DIR}/${ENC_FILENAME}"

# Rotacion segura: solo se ejecuta tras exito confirmado (exit 0) en la subida
echo "[backup] Aplicando retencion rotativa (ultimas ${BACKUP_RETENTION_COUNT} copias)..."
mapfile -t REMOTE_FILES < <(
  rclone lsf --files-only --include "gonrod_backup_*.dump.enc" "${REMOTE_DIR}" | sort
)

TOTAL_FILES="${#REMOTE_FILES[@]}"
if (( TOTAL_FILES > BACKUP_RETENTION_COUNT )); then
  DELETE_COUNT=$(( TOTAL_FILES - BACKUP_RETENTION_COUNT ))
  for (( i = 0; i < DELETE_COUNT; i++ )); do
    OLD_FILE="${REMOTE_FILES[i]}"
    echo "[backup] Eliminando respaldo antiguo: ${OLD_FILE}"
    rclone deletefile "${REMOTE_DIR}/${OLD_FILE}"
  done
fi

echo "[backup] Respaldo completado correctamente: ${REMOTE_DIR}/${ENC_FILENAME}"
