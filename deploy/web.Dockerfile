# Dashboard + edge image: build the React bundle with Node, serve it with Caddy.
# Built by deploy/compose.yaml with the frontend/ directory as context; the Caddyfile is mounted
# at run time (deploy/Caddyfile), so edge settings change without a rebuild.
FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /web/dist /srv
