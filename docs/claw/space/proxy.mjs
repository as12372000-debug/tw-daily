// 小龍蝦轉接：讓你的網頁（GitHub Pages）可以連到這台主機裡的 OpenClaw。
// 只開放 /v1/chat/completions 和 /v1/models，其他一律擋掉。
import http from "node:http";

const PORT = Number(process.env.PORT || 7860);
const HOST = process.env.HOST || "0.0.0.0"; // 放自己電腦時設 127.0.0.1，只讓 Tailscale 進來
const GATEWAY = "http://127.0.0.1:18789";
const ALLOW = (process.env.ALLOW_ORIGIN || "https://as12372000-debug.github.io")
  .split(",").map((s) => s.trim()).filter(Boolean);

function cors(req) {
  const origin = req.headers.origin || "";
  const h = {
    "Access-Control-Allow-Headers": "Authorization, Content-Type, x-openclaw-agent-id, x-openclaw-session-key",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
  if (ALLOW.includes(origin)) h["Access-Control-Allow-Origin"] = origin;
  return h;
}

const allowedPath = (p) => p === "/v1/chat/completions" || p === "/v1/models" || p.startsWith("/v1/models/");

http.createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  const h = cors(req);
  if (req.method === "OPTIONS") { res.writeHead(204, h); return res.end(); }
  if (url.pathname === "/" || url.pathname === "/healthz") {
    res.writeHead(200, { ...h, "Content-Type": "text/plain; charset=utf-8" });
    return res.end("小龍蝦在線上\n");
  }
  if (!allowedPath(url.pathname)) { res.writeHead(404, h); return res.end("not found\n"); }
  const fwd = {};
  for (const k of ["authorization", "content-type", "x-openclaw-agent-id", "x-openclaw-session-key"]) {
    if (req.headers[k]) fwd[k] = req.headers[k];
  }
  const up = http.request(GATEWAY + url.pathname + url.search, { method: req.method, headers: fwd }, (r) => {
    const out = { ...h };
    for (const k of ["content-type", "cache-control"]) if (r.headers[k]) out[k] = r.headers[k];
    out["X-Accel-Buffering"] = "no";
    res.writeHead(r.statusCode || 502, out);
    r.pipe(res);
  });
  up.on("error", () => {
    if (!res.headersSent) res.writeHead(503, { ...h, "Content-Type": "text/plain; charset=utf-8" });
    res.end("小龍蝦還在開機，等一兩分鐘再試\n");
  });
  req.on("aborted", () => up.destroy());
  res.on("close", () => { if (!res.writableFinished) up.destroy(); });
  req.pipe(up);
}).listen(PORT, HOST, () => console.log("[proxy] listening on " + HOST + ":" + PORT));
