#!/usr/bin/env bash
# ==============================================================================
# Sagittariuz Connect — Automated PostgreSQL & Object Storage Backup Script
# Usage: ./scripts/backup.sh [output_directory]
# ==============================================================================
set -euo pipefail

BACKUP_ROOT="${1:-./backups}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TARGET_DIR="${BACKUP_ROOT}/${TIMESTAMP}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"

PG_CONTAINER="${PG_CONTAINER:-sgz-postgres}"
PG_USER="${POSTGRES_USER:-sagittariuz}"
PG_DB="${POSTGRES_DB:-sagittariuz_connect}"

MINIO_CONTAINER="${MINIO_CONTAINER:-sgz-minio}"
S3_BUCKET="${S3_BUCKET_NAME:-sagittariuz-private}"
S3_USER="${S3_ACCESS_KEY:-sagittariuz_minio}"
S3_PASS="${S3_SECRET_KEY:-sagittariuz_minio_secret}"

mkdir -p "${TARGET_DIR}"

echo "[1/4] Dumping PostgreSQL database (${PG_DB})..."
if docker ps --format '{{.Names}}' | grep -qx "${PG_CONTAINER}"; then
  docker exec "${PG_CONTAINER}" pg_dump -U "${PG_USER}" -Fc "${PG_DB}" > "${TARGET_DIR}/postgres_${PG_DB}.dump"
else
  PGPASSWORD="${POSTGRES_PASSWORD:-sagittariuz_dev_pw}" pg_dump \
    -h "${POSTGRES_HOST:-localhost}" \
    -p "${POSTGRES_PORT:-5432}" \
    -U "${PG_USER}" -Fc "${PG_DB}" > "${TARGET_DIR}/postgres_${PG_DB}.dump"
fi

echo "[2/4] Backing up private S3/MinIO bucket (${S3_BUCKET})..."
if docker ps --format '{{.Names}}' | grep -qx "${MINIO_CONTAINER}"; then
  docker exec "${MINIO_CONTAINER}" sh -c "
    MC_BIN=\"\$(command -v mcli || command -v mc)\" &&
    \"\${MC_BIN}\" alias set local http://127.0.0.1:9000 '${S3_USER}' '${S3_PASS}' >/dev/null &&
    mkdir -p /tmp/sgz_bkp/${S3_BUCKET} &&
    \"\${MC_BIN}\" mirror --overwrite local/${S3_BUCKET} /tmp/sgz_bkp/${S3_BUCKET} >/dev/null 2>&1 || true &&
    tar -C /tmp/sgz_bkp -czf - ${S3_BUCKET} &&
    rm -rf /tmp/sgz_bkp
  " > "${TARGET_DIR}/s3_${S3_BUCKET}.tar.gz"
else
  echo "WARN: ${MINIO_CONTAINER} container not running; skipping local object mirror." >&2
fi

echo "[3/4] Writing SHA-256 integrity manifest..."
(
  cd "${TARGET_DIR}"
  sha256sum ./* > SHA256SUMS
)

echo "[4/4] Pruning backups older than ${RETENTION_DAYS} days..."
find "${BACKUP_ROOT}" -mindepth 1 -maxdepth 1 -type d -mtime +"${RETENTION_DAYS}" -exec rm -rf {} +

echo "Backup completed successfully: ${TARGET_DIR}"
