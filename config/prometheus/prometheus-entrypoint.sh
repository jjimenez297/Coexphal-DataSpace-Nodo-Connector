#!/bin/sh
set -e

# ==============================================================================
# prometheus-entrypoint.sh
# ==============================================================================
# Prometheus no soporta variables de entorno nativas para contraseñas por diseño.
# El patrón oro de la comunidad es inyectarlas en archivos efímeros al arrancar.

echo -n "${FUSEKI_ADMIN_PASSWORD}" > /tmp/fuseki_password

# Arrancar Prometheus pasándole todos los argumentos definidos en el CMD de Docker
exec /bin/prometheus "$@"
