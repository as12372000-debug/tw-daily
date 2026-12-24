#!/bin/sh
# 開機時自動寫好設定，再開小龍蝦和轉接。
set -e
if [ -z "$OPENCLAW_GATEWAY_TOKEN" ]; then
  echo "缺少 OPENCLAW_GATEWAY_TOKEN：請在主機的變數（Variables）加上" >&2
  exit 1
fi
export OPENCLAW_STATE_DIR="${OPENCLAW_STATE_DIR:-/tmp/openclaw}"
export HOME="${HOME:-/tmp}"
MODEL="${MODEL:-google/gemini-3.5-flash}"
# CLAW_SAFE=1：小龍蝦不能下指令、不能讀寫檔案（放自己電腦時建議開）
TOOLS=""
if [ "$CLAW_SAFE" = "1" ]; then
  TOOLS=',
  "tools": { "profile": "coding", "deny": ["group:runtime", "group:fs"] }'
fi
mkdir -p "$OPENCLAW_STATE_DIR"
cat > "$OPENCLAW_STATE_DIR/openclaw.json" <<JSON
{
  "gateway": {
    "mode": "local",
    "port": 18789,
    "bind": "loopback",
    "auth": { "mode": "token", "token": "\${OPENCLAW_GATEWAY_TOKEN}" },
    "http": { "endpoints": { "chatCompletions": { "enabled": true } } }
  },
  "agents": { "defaults": { "model": { "primary": "$MODEL" } } }$TOOLS
}
JSON
openclaw gateway --port 18789 &
exec node "$(dirname "$0")/proxy.mjs"
