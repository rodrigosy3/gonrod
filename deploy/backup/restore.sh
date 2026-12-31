#!/usr/bin/env bash
# ==============================================================================
# restore.sh — Descarga, verificacion e importacion segura de respaldo PostgreSQL
# ==============================================================================
# Uso:
#   ./deploy/backup/restore.sh                            # Restaura la copia mas reciente
#   ./deploy/backup/restore.sh gonrod_backup_YYYYMMDD_HHMMSS.dump.enc

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
ENV_FILE="${ENV_FILE:-${PROJECT_ROOT}/.env}"
COMPOSE_FILE="${COMPOSE_FILE:-${PROJECT_ROOT}/docker-compose.prod.yml}"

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
REMOTE_DIR="${RCLONE_REMOTE_NAME}:${RCLONE_GDRIVE_FOLDER}"

if [[ -z "${BACKUP_ENCRYPTION_PASSPHRASE:-}" ]]; then
  echo "ERROR: BACKUP_ENCRYPTION_PASSPHRASE no esta definida." >&2
  exit 1
fi

for cmd in docker openssl rclone; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "ERROR: Comando requerido no disponible: ${cmd}" >&2
    exit 1
  fi
done

TARGET_FILE="${1:-}"
if [[ -z "${TARGET_FILE}" ]]; then
  echo "[restore] Buscando el respaldo cifrado mas reciente en ${REMOTE_DIR}..."
  TARGET_FILE="$(
    rclone lsf --files-only --include "gonrod_backup_*.dump.enc" "${REMOTE_DIR}" | sort | tail -n 1
  )"
  if [[ -z "${TARGET_FILE}" ]]; then
    echo "ERROR: No se encontraron respaldos en ${REMOTE_DIR}." >&2
    exit 1
  fi
fi

TMP_DIR="$(mktemp -d)"
chmod 700 "${TMP_DIR}"

cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

LOCAL_ENC="${TMP_DIR}/${TARGET_FILE}"
LOCAL_DUMP="${TMP_DIR}/restore.dump"

echo "[restore] Descargando ${REMOTE_DIR}/${TARGET_FILE}..."
rclone copyto "${REMOTE_DIR}/${TARGET_FILE}" "${LOCAL_ENC}"

echo "[restore] Descifrando respaldo..."
export BACKUP_ENCRYPTION_PASSPHRASE
openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 \
  -in "${LOCAL_ENC}" \
  -out "${LOCAL_DUMP}" \
  -pass env:BACKUP_ENCRYPTION_PASSPHRASE

echo "[restore] Verificando integridad del archivo con pg_restore --list (sin modificar BD)..."
docker compose -f "${COMPOSE_FILE}" exec -T postgres \
  pg_restore --list < "${LOCAL_DUMP}" > /dev/null

echo "[restore] Verificacion de integridad OK."
echo "ADVERTENCIA: Esta operacion reemplazara el contenido de la base '${POSTGRES_DB}' usando '${TARGET_FILE}'."
echo "Asegurate de haber detenido el servicio 'backend' antes de continuar (docker compose -f ${COMPOSE_FILE} stop backend)."
read -r -p "Escribe exactamente 'RESTAURAR' para continuar: " CONFIRMATION

if [[ "${CONFIRMATION}" != "RESTAURAR" ]]; then
  echo "[restore] Operacion cancelada por el usuario."
  exit 1
fi

echo "[restore] Ejecutando pg_restore --clean --if-exists sobre '${POSTGRES_DB}'..."
docker compose -f "${COMPOSE_FILE}" exec -T postgres \
  pg_restore -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" \
  --clean --if-exists --no-owner --no-acl < "${LOCAL_DUMP}"

echo "[restore] Restauracion completada. Inicia el backend y ejecuta las verificaciones del runbook."
