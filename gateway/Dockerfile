# Woden Messaging Gateway Dockerfile
# Node.js service for WhatsApp, Discord, Telegram integration

# =============================================================================
# Stage 1: Builder
# =============================================================================
FROM node:22-slim as builder

WORKDIR /build

# Git needed for Baileys v7 RC transitive dependencies
RUN apt-get update -qq && apt-get install -y -qq git > /dev/null 2>&1 && rm -rf /var/lib/apt/lists/*

# Copy package files
COPY package*.json ./
COPY tsconfig.json ./

# Install dependencies
RUN npm ci

# Copy source
COPY src/ ./src/

# Build TypeScript
RUN npm run build

# =============================================================================
# Stage 2: Production
# =============================================================================
FROM node:22-slim

WORKDIR /app

# Create non-root user
RUN useradd --create-home --shell /bin/bash gateway

# Copy package files and install production dependencies only
COPY package*.json ./
RUN npm ci --omit=dev && npm cache clean --force

# Copy built JavaScript from builder
COPY --from=builder /build/dist ./dist

# Create auth directory for WhatsApp sessions
RUN mkdir -p /app/auth && chown -R gateway:gateway /app

# Switch to non-root user
USER gateway

# Environment
ENV NODE_ENV=production \
    GATEWAY_PORT=18789

# Expose port
EXPOSE 18789

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD node -e "require('http').get('http://localhost:18789/health', (r) => process.exit(r.statusCode === 200 ? 0 : 1))"

# Run the gateway
CMD ["node", "dist/index.js"]
