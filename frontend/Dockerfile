FROM node:20-alpine AS build

WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

FROM caddy:2.8-alpine

COPY frontend/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv

EXPOSE 80 443
HEALTHCHECK --interval=30s --timeout=5s --retries=5 CMD wget --spider -q http://127.0.0.1/healthz || exit 1
