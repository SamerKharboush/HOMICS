# Dashboard service image (SPEC v1.2 addendum §2). node 20, multi-stage.
# Build context is the repo root (see docker-compose.yml).

FROM node:20-slim AS deps
WORKDIR /app
COPY apps/dashboard/package.json apps/dashboard/package-lock.json ./
RUN npm ci

FROM node:20-slim AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY apps/dashboard/ ./
RUN npm run build

FROM node:20-slim AS runner
WORKDIR /app
ENV NODE_ENV=production
# output:"standalone" bundles a minimal server + node_modules.
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
# ponytail: no public/ dir today; add `COPY --from=build /app/public ./public` when one exists.
RUN chown -R node:node /app
USER node
ENV PORT=3000 HOSTNAME=0.0.0.0
EXPOSE 3000
CMD ["node", "server.js"]