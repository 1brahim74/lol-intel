# Multi-stage: the builder carries the full dev toolchain and node_modules, the
# runner carries only the traced standalone server. Nothing from the build stage
# that the server does not load ends up in the shipped image.

# ------------------------------------------------------------------ build ----
FROM node:22-alpine AS builder

WORKDIR /app

# Manifests first so the dependency layer is cached until the lockfile changes.
COPY package.json package-lock.json ./
RUN npm ci

# NEXT_PUBLIC_* values are inlined into the browser bundle by `next build`; they
# are NOT read from the environment at runtime. So the API origin must be a
# build ARG/ENV declared before the build, fed from compose's build.args. Moving
# it to the runner stage would look like a runtime setting but change nothing --
# every browser would keep calling whatever origin was baked in here.
ARG NEXT_PUBLIC_API_BASE_URL
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL
ARG NEXT_PUBLIC_ADSENSE_CLIENT=""
ENV NEXT_PUBLIC_ADSENSE_CLIENT=$NEXT_PUBLIC_ADSENSE_CLIENT
ARG NEXT_PUBLIC_ADSENSE_SIDE_SLOT=""
ENV NEXT_PUBLIC_ADSENSE_SIDE_SLOT=$NEXT_PUBLIC_ADSENSE_SIDE_SLOT

COPY . .
RUN npm run build

# ---------------------------------------------------------------- runtime ----
FROM node:22-alpine AS runner

WORKDIR /app

ENV NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=0.0.0.0

# Non-root, same posture as the Python image: the server only needs to read its
# own bundle. Added before the COPYs so --chown can reference it.
RUN addgroup --system --gid 1001 nodejs \
 && adduser --system --uid 1001 nextjs

# Standalone output bundles server.js plus only the traced node_modules. It does
# NOT include .next/static or public/, so both are copied back alongside it or
# server.js would answer with HTML that has no CSS, JS or icons.
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nodejs /app/public ./public

USER nextjs

EXPOSE 3000

CMD ["node", "server.js"]
