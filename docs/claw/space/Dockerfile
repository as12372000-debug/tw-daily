FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g openclaw@2026.9.2 --no-audit --no-fund
WORKDIR /app
COPY proxy.mjs start.sh /app/
RUN chmod +x /app/start.sh
ENV HOME=/tmp OPENCLAW_STATE_DIR=/tmp/openclaw PORT=7860
EXPOSE 7860
CMD ["/app/start.sh"]
