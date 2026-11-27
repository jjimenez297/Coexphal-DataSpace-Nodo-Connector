-- ============================================
-- init_template.sql - Inicialización de PostgreSQL
-- ============================================
-- IMPORTANTE: Este archivo es un template. Las variables como ${NIFI_DB_USER}
-- son sustituidas automáticamente al arrancar el contenedor gracias a envsubst.

-- ============================================
-- 1. Bases de Datos para CONNECTOR
-- ============================================
CREATE USER ${CONNECTOR_DB_USER} WITH PASSWORD '${CONNECTOR_DB_PASSWORD}';
CREATE DATABASE ${CONNECTOR_DB_NAME} OWNER ${CONNECTOR_DB_USER};

-- ============================================
-- 2. Bases de Datos para NIFI
-- ============================================
CREATE USER ${NIFI_DB_USER} WITH PASSWORD '${NIFI_DB_PASSWORD}';
CREATE DATABASE ${NIFI_DB_NAME} OWNER ${NIFI_DB_USER};

-- ============================================
-- 3. Usuario Global de Solo Lectura (Global Read-Only)
-- ============================================
CREATE USER ${READONLY_DB_USER} WITH PASSWORD '${READONLY_DB_PASSWORD}';
-- Otorgar permiso para leer TODO (actual y futuro)
GRANT pg_read_all_data TO ${READONLY_DB_USER};
-- Permitir también conectar a las bases de datos
GRANT CONNECT ON DATABASE ${CONNECTOR_DB_NAME} TO ${READONLY_DB_USER};
GRANT CONNECT ON DATABASE ${NIFI_DB_NAME} TO ${READONLY_DB_USER};

-- ============================================
-- 4. Usuario de Monitorización (Prometheus Exporter)
-- ============================================
CREATE USER ${POSTGRES_EXPORTER_USER} WITH PASSWORD '${POSTGRES_EXPORTER_PASSWORD}';
-- El rol pg_monitor da permisos de solo lectura a las tablas de métricas y estadísticas de Postgres
GRANT pg_monitor TO ${POSTGRES_EXPORTER_USER};
