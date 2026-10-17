FROM nginx:1.27-alpine
# nginx:alpine runs envsubst on /etc/nginx/templates/*.template at start-up
COPY src/frontend-app/default.conf.template /etc/nginx/templates/default.conf.template
COPY src/frontend-app/public /usr/share/nginx/html
ENV API_URL=http://api:8000 PORT=8080
EXPOSE 8080
