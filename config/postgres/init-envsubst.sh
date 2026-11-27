#!/bin/bash
set -e

echo "Replacing vars..."

sed \
  -e "s|\${CONNECTOR_DB_USER}|${CONNECTOR_DB_USER}|g" \
  -e "s|\${CONNECTOR_DB_PASSWORD}|${CONNECTOR_DB_PASSWORD}|g" \
  -e "s|\${CONNECTOR_DB_NAME}|${CONNECTOR_DB_NAME}|g" \
  -e "s|\${NIFI_DB_USER}|${NIFI_DB_USER}|g" \
  -e "s|\${NIFI_DB_PASSWORD}|${NIFI_DB_PASSWORD}|g" \
  -e "s|\${NIFI_DB_NAME}|${NIFI_DB_NAME}|g" \
  -e "s|\${READONLY_DB_USER}|${READONLY_DB_USER}|g" \
  -e "s|\${READONLY_DB_PASSWORD}|${READONLY_DB_PASSWORD}|g" \
  -e "s|\${POSTGRES_EXPORTER_USER}|${POSTGRES_EXPORTER_USER}|g" \
  -e "s|\${POSTGRES_EXPORTER_PASSWORD}|${POSTGRES_EXPORTER_PASSWORD}|g" \
  /docker-entrypoint-initdb.d/templates/init_template.sql > /tmp/01-init.sql

echo "Script generated successfully. Executing..."

psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /tmp/01-init.sql

echo "Init SQL executed successfully."
