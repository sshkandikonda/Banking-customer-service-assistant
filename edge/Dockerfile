FROM node:20.18-alpine AS build
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27.3-alpine
# Apply the distribution's security fixes on top of the pinned base image (see make scan).
RUN apk upgrade --no-cache
# nginx renders templates/*.template with envsubst at start. The filter keeps it from touching $variables.
ENV CHAT_RATE=2r/s LOGIN_RATE=20r/m NGINX_ENVSUBST_FILTER=^(CHAT|LOGIN)_RATE$
COPY edge/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY edge/security-headers.conf /etc/nginx/security-headers.conf
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 80
