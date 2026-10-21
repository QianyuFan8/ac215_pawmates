FROM nginx:1.27-alpine
# nginx:alpine runs envsubst on /etc/nginx/templates/*.template at start-up
COPY src/frontend-app/default.conf.template /etc/nginx/templates/default.conf.template
COPY src/frontend-app/public /usr/share/nginx/html
# DNS_RESOLVER: Docker's embedded DNS. Cloud Run has no Docker network - the deploy step
# overrides it with the GCP metadata resolver.
ENV API_URL=http://api:8000 PORT=8080 DNS_RESOLVER=127.0.0.11
EXPOSE 8080
