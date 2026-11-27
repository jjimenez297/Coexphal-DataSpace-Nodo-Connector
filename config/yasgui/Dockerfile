FROM redpencil/yasgui:latest AS yasgui-source
FROM nginx:alpine3.23

# Copy YASGUI static files from the original image (Apache-based)
COPY --from=yasgui-source /usr/local/apache2/htdocs /usr/share/nginx/html

# Copy nginx template (will be processed by envsubst automatically)
# Must land as *.conf.template for nginx to produce a .conf file
COPY nginx.template /etc/nginx/templates/default.conf.template

# Copy entrypoint script to configure YASGUI's default endpoint
COPY yasgui-conf.sh /docker-entrypoint.d/25-yasgui-conf.sh
RUN chmod +x /docker-entrypoint.d/25-yasgui-conf.sh
