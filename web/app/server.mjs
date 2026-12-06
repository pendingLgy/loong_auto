import {createReadStream} from "node:fs";
import {stat} from "node:fs/promises";
import http from "node:http";
import https from "node:https";
import {extname, join, normalize, resolve, sep} from "node:path";
import {fileURLToPath} from "node:url";

/**
 * Loong Web 生产静态服务器。
 *
 * - 同源托管 dist/ 下的 Vite 构建产物；
 * - 将 /api/* 转发到本地网关；
 * - 支持 SSE 流式响应；
 * - 非静态资源回退到 index.html，支持前端路由。
 */
const host = process.env.HOST ?? "0.0.0.0";
const port = Number(process.env.PORT ?? 4173);
const apiTarget = new URL(process.env.API_TARGET ?? "http://127.0.0.1:9528");
const distDir = resolve(fileURLToPath(new URL("./dist", import.meta.url)));

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
  ".map": "application/json; charset=utf-8",
};

function isApiPath(pathname) {
  return pathname === "/api" || pathname.startsWith("/api/");
}

function proxyApi(req, res) {
  const targetPath = req.url ?? "/";
  const transport = apiTarget.protocol === "https:" ? https : http;

  const proxyReq = transport.request(
    {
      protocol: apiTarget.protocol,
      hostname: apiTarget.hostname,
      port: apiTarget.port || (apiTarget.protocol === "https:" ? 443 : 80),
      method: req.method,
      path: targetPath,
      headers: (() => {
        const headers = {
          ...req.headers,
          host: apiTarget.host,
          "x-forwarded-host": req.headers.host ?? "",
          "x-forwarded-proto": "http",
        };
        // 浏览器 -> 静态服务器是同源请求；静态服务器 -> 网关是服务端请求。
        // 去掉浏览器 Origin/Referer，避免网关把生产端口当成跨域来源拒绝。
        delete headers.origin;
        delete headers.referer;
        return headers;
      })(),
    },
    (proxyRes) => {
      // SSE 必须逐块写回，不能缓冲完整响应。
      res.writeHead(proxyRes.statusCode ?? 502, proxyRes.headers);
      proxyRes.pipe(res);
    },
  );

  proxyReq.on("error", (error) => {
    if (!res.headersSent) {
      res.writeHead(502, {"Content-Type": "text/plain; charset=utf-8"});
    }
    res.end(`API proxy failed: ${error.message}`);
  });

  req.pipe(proxyReq);
}

async function resolveStaticPath(pathname) {
  let decoded;
  try {
    decoded = decodeURIComponent(pathname);
  } catch {
    return null;
  }

  const relative = normalize(decoded).replace(/^([/\\])+/, "");
  const candidate = resolve(join(distDir, relative));
  if (candidate !== distDir && !candidate.startsWith(distDir + sep)) {
    return null;
  }

  try {
    const info = await stat(candidate);
    if (info.isFile()) return candidate;
    if (info.isDirectory()) {
      const index = join(candidate, "index.html");
      if ((await stat(index)).isFile()) return index;
    }
  } catch {
    // 继续尝试 SPA fallback。
  }
  return null;
}

const server = http.createServer(async (req, res) => {
  const requestUrl = new URL(req.url ?? "/", `http://${req.headers.host ?? "localhost"}`);

  if (isApiPath(requestUrl.pathname)) {
    proxyApi(req, res);
    return;
  }

  const file = await resolveStaticPath(requestUrl.pathname);
  if (file) {
    const type = MIME_TYPES[extname(file).toLowerCase()] ?? "application/octet-stream";
    res.writeHead(200, {
      "Content-Type": type,
      "Cache-Control": file.endsWith("index.html") ? "no-cache" : "public, max-age=31536000, immutable",
    });
    createReadStream(file).pipe(res);
    return;
  }

  // 前端路由（/chat、/settings 等）回退到 index.html。
  const index = join(distDir, "index.html");
  try {
    await stat(index);
  } catch {
    res.writeHead(404, {"Content-Type": "text/plain; charset=utf-8"});
    res.end("Not found");
    return;
  }
  res.writeHead(200, {"Content-Type": MIME_TYPES[".html"], "Cache-Control": "no-cache"});
  createReadStream(index).pipe(res);
});

server.listen(port, host, () => {
  console.log(`Loong Web listening on http://${host}:${port}`);
  console.log(`Serving static files from ${distDir}`);
  console.log(`Proxying /api to ${apiTarget.toString()}`);
});
