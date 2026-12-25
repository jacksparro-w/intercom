#!/usr/bin/env bash
# ==============================================================================
# Sagittariuz Connect — Verified Disaster Recovery Restore Script
# Usage: ./scripts/restore.sh <backup_timestamp_directory>
# ==============================================================================
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <backup_timestamp_directory>" >&2
  exit 1
fi

SOURCE_DIR="$1"
if [[ ! -d "${SOURCE_DIR}" ]]; then
  echo "ERROR: Backup directory '${SOURCE_DIR}' does not exist." >&2
  exit 1
fi

PG_CONTAINER="${PG_CONTAINER:-sgz-postgres}"
PG_USER="${POSTGRES_USER:-sagittariuz}"
PG_DB="${POSTGRES_DB:-sagittariuz_connect}"

MINIO_CONTAINER="${MINIO_CONTAINER:-sgz-minio}"
S3_BUCKET="${S3_BUCKET_NAME:-sagittariuz-private}"
S3_USER="${S3_ACCESS_KEY:-sagittariuz_minio}"
S3_PASS="${S3_SECRET_KEY:-sagittariuz_minio_secret}"

echo "[1/3] Verifying SHA-256 integrity manifest..."
(
  cd "${SOURCE_DIR}"
  sha256sum -c SHA256SUMS
)

DUMP_FILE="${SOURCE_DIR}/postgres_${PG_DB}.dump"
echo "[2/3] Restoring PostgreSQL database (${PG_DB}) from ${DUMP_FILE}..."
if docker ps --format '{{.Names}}' | grep -qx "${PG_CONTAINER}"; then
  docker exec -i "${PG_CONTAINER}" pg_restore -U "${PG_USER}" -d "${PG_DB}" --clean --if-exists --no-owner < "${DUMP_FILE}"
else
  PGPASSWORD="${POSTGRES_PASSWORD:-sagittariuz_dev_pw}" pg_restore \
    -h "${POSTGRES_HOST:-localhost}" \
    -p "${POSTGRES_PORT:-5432}" \
    -U "${PG_USER}" -d "${PG_DB}" --clean --if-exists --no-owner "${DUMP_FILE}"
fi

S3_ARCHIVE="${SOURCE_DIR}/s3_${S3_BUCKET}.tar.gz"
if [[ -f "${S3_ARCHIVE}" ]] && docker ps --format '{{.Names}}' | grep -qx "${MINIO_CONTAINER}"; then
  echo "[3/3] Restoring S3/MinIO bucket (${S3_BUCKET})..."
  docker exec -i "${MINIO_CONTAINER}" sh -c "
    MC_BIN=\"\$(command -v mcli || command -v mc)\" &&
    mkdir -p /tmp/sgz_restore &&
    tar -C /tmp/sgz_restore -xzf - &&
    \"\${MC_BIN}\" alias set local http://127.0.0.1:9000 '${S3_USER}' '${S3_PASS}' >/dev/null &&
    \"\${MC_BIN}\" mb --ignore-existing local/${S3_BUCKET} >/dev/null &&
    \"\${MC_BIN}\" mirror --overwrite /tmp/sgz_restore/${S3_BUCKET} local/${S3_BUCKET} >/dev/null &&
    rm -rf /tmp/sgz_restore
  " < "${S3_ARCHIVE}"
fi

echo "Disaster recovery restore completed successfully from ${SOURCE_DIR}."
