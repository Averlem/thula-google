# Static export of the Next.js PWA, served by nginx on Cloud Run (behind IAP, or Firebase Hosting when public).
# nginx also forwards /api/ to the API sidecar on the same instance.
# Build context is the REPO ROOT:  docker build -f web/Dockerfile .
# NEXT_PUBLIC_* values are inlined at build time, so they are build args (one per key read in web/lib/config.ts).
FROM node:24-alpine AS build
WORKDIR /app
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
# Empty API base = same-origin "/api" (nginx forwards it to the API sidecar).
ARG NEXT_PUBLIC_API_BASE=
ARG NEXT_PUBLIC_FIREBASE_API_KEY=
ARG NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=
ARG NEXT_PUBLIC_FIREBASE_PROJECT_ID=
ARG NEXT_PUBLIC_FIREBASE_APP_ID=
ARG NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET=
ARG NEXT_PUBLIC_APPCHECK_SITE_KEY=
ARG NEXT_PUBLIC_AUTH_PROVIDERS=
ARG NEXT_PUBLIC_MFA=DISABLED
ARG NEXT_PUBLIC_AI_BACKEND=vertex
ARG NEXT_PUBLIC_AI_LOCATION=global
ARG NEXT_PUBLIC_LIVE_MODEL=
ARG NEXT_PUBLIC_MAPS_KEY=
ENV NEXT_PUBLIC_API_BASE=$NEXT_PUBLIC_API_BASE \
    NEXT_PUBLIC_FIREBASE_API_KEY=$NEXT_PUBLIC_FIREBASE_API_KEY \
    NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=$NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN \
    NEXT_PUBLIC_FIREBASE_PROJECT_ID=$NEXT_PUBLIC_FIREBASE_PROJECT_ID \
    NEXT_PUBLIC_FIREBASE_APP_ID=$NEXT_PUBLIC_FIREBASE_APP_ID \
    NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET=$NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET \
    NEXT_PUBLIC_APPCHECK_SITE_KEY=$NEXT_PUBLIC_APPCHECK_SITE_KEY \
    NEXT_PUBLIC_AUTH_PROVIDERS=$NEXT_PUBLIC_AUTH_PROVIDERS \
    NEXT_PUBLIC_MFA=$NEXT_PUBLIC_MFA \
    NEXT_PUBLIC_AI_BACKEND=$NEXT_PUBLIC_AI_BACKEND \
    NEXT_PUBLIC_AI_LOCATION=$NEXT_PUBLIC_AI_LOCATION \
    NEXT_PUBLIC_LIVE_MODEL=$NEXT_PUBLIC_LIVE_MODEL \
    NEXT_PUBLIC_MAPS_KEY=$NEXT_PUBLIC_MAPS_KEY \
    NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM nginx:1.29-alpine
# The official image renders /etc/nginx/templates/*.template with envsubst at start-up (only defined env vars,
# so nginx's own $uri etc. are untouched). Cloud Run injects PORT.
ENV PORT=8080 \
    API_UPSTREAM=127.0.0.1:8081
COPY web/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/out /usr/share/nginx/html
EXPOSE 8080
