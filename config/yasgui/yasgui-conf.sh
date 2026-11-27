#!/bin/sh
# Set YASGUI's default endpoint to /${FUSEKI_DATASET_1}/sparql
# So when users open YASGUI, they see e.g. "datocolor_db/sparql" ready to go
sed -i "s~\~DEFAULT_SPARQL_ENDPOINT\~~/${FUSEKI_DATASET_1}/sparql~g" /usr/share/nginx/html/index.html 2>/dev/null || true
