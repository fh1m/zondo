#!/usr/bin/env node
/*
 * dashboard/server.js
 * ====================
 * recamera2k2 web dashboard backend.
 *
 * - Serves the static dashboard UI from ./public
 * - Streams live detections to the browser via Server-Sent Events (/sse),
 *   subscribed directly to the device JSON stream (default 192.168.42.1:5555)
 * - Proxies sensor + detector control calls to the device control API
 *   (default http://192.168.42.1:8080)
 *
 * Zero external deps: built-in http/fs/path only.
 *
 * Usage: node server.js [--device 192.168.42.1] [--sse-port 5555]
 *                        [--control-port 8080] [--http-port 3100]
 * NOTE: default HTTP port is 3100 to avoid colliding with a pre-existing
 * dashboard already bound to 3000 on this host.
 */
const http = require("http");
const fs = require("fs");
const path = require("path");
const net = require("net");
const { URL } = require("url");

const DEVICE = process.env.RECAM_DEVICE || "192.168.42.1";
const SSE_PORT = parseInt(process.env.RECAM_SSE_PORT || "5555", 10);
const CTRL_PORT = parseInt(process.env.RECAM_CTRL_PORT || "8080", 10);
const HTTP_PORT = parseInt(process.env.RECAM_HTTP_PORT || "3100", 10);
const PUB = path.join(__dirname, "public");

// --------------------------------------------------------------------------
// Live detection stream: connect to device, fan out to SSE clients.
// --------------------------------------------------------------------------
let sseClients = new Set();
let deviceSocket = null;
let buf = "";

function connectDevice() {
  deviceSocket = net.createConnection({ host: DEVICE, port: SSE_PORT });
  deviceSocket.setNoDelay(true);
  deviceSocket.on("connect", () => broadcast({ type: "status", state: "connected" }));
  deviceSocket.on("data", (chunk) => {
    buf += chunk.toString("utf8");
    let idx;
    while ((idx = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, idx).trim();
      buf = buf.slice(idx + 1);
      if (line) {
        try {
          const obj = JSON.parse(line);
          broadcast({ type: "detection", data: obj });
        } catch (e) {
          /* skip malformed */
        }
      }
    }
  });
  deviceSocket.on("close", () => {
    deviceSocket = null;
    broadcast({ type: "status", state: "disconnected" });
    setTimeout(connectDevice, 2000);
  });
  deviceSocket.on("error", () => {
    deviceSocket.destroy();
  });
}

function broadcast(msg) {
  const payload = `data: ${JSON.stringify(msg)}\n\n`;
  for (const res of sseClients) {
    try {
      res.write(payload);
    } catch (e) {
      sseClients.delete(res);
    }
  }
}

// --------------------------------------------------------------------------
// Control proxy to device control API.
// --------------------------------------------------------------------------
function proxyControl(method, apiPath, body, cb) {
  const postData = body ? JSON.stringify(body) : null;
  const req = http.request(
    {
      host: DEVICE,
      port: CTRL_PORT,
      path: apiPath,
      method,
      headers: {
        "Content-Type": "application/json",
        ...(postData ? { "Content-Length": Buffer.byteLength(postData) } : {}),
      },
      timeout: 30000,
    },
    (res) => {
      let data = "";
      res.on("data", (c) => (data += c));
      res.on("end", () => {
        let parsed = null;
        try {
          parsed = JSON.parse(data);
        } catch (e) {
          parsed = data;
        }
        cb({ ok: res.statusCode >= 200 && res.statusCode < 300, status: res.statusCode, data: parsed });
      });
    }
  );
  req.on("error", (e) => cb({ ok: false, status: 0, data: { error: String(e.message || e) } }));
  req.on("timeout", () => {
    req.destroy();
    cb({ ok: false, status: 0, data: { error: "control API timeout" } });
  });
  if (postData) req.write(postData);
  req.end();
}

// --------------------------------------------------------------------------
// Static file serving.
// --------------------------------------------------------------------------
const MIME = {
  ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
  ".json": "application/json", ".ico": "image/x-icon", ".woff2": "font/woff2",
};

function serveStatic(req, res, pathname) {
  let file = path.join(PUB, pathname);
  if (pathname === "/") file = path.join(PUB, "index.html");
  try {
    const data = fs.readFileSync(file);
    const ext = path.extname(file).toLowerCase();
    res.writeHead(200, { "Content-Type": MIME[ext] || "application/octet-stream" });
    res.end(data);
  } catch (e) {
    res.writeHead(404, { "Content-Type": "text/plain" });
    res.end("not found");
  }
}

// --------------------------------------------------------------------------
// HTTP server.
// --------------------------------------------------------------------------
// Live MJPEG: device 5556 framing is [4-byte LE len][JPEG]; re-emit as
// multipart/x-mixed-replace so the <img> renders with hardware acceleration.
const VIDEO_PORT = parseInt(process.env.RECAM_VIDEO_PORT || "5556", 10);
let mjpgWatchers = new Set();
let videoSocket = null;
let vbuf = Buffer.alloc(0);

function connectVideo() {
  videoSocket = net.createConnection({ host: DEVICE, port: VIDEO_PORT });
  videoSocket.setNoDelay(true);
  videoSocket.on("connect", () => broadcast({ type: "videostatus", state: "up" }));
  videoSocket.on("data", (chunk) => {
    vbuf = Buffer.concat([vbuf, chunk]);
    for (;;) {
      if (vbuf.length < 4) break;
      const len = vbuf.readUInt32LE(0);
      if (len <= 0 || len > (20 * 1024 * 1024)) {
        vbuf = vbuf.slice(1);
        continue;
      }
      if (vbuf.length < 4 + len) break;
      const jpeg = vbuf.slice(4, 4 + len);
      vbuf = vbuf.slice(4 + len);
      if (wsVideoClients.size > 0) {
        // latest-frame-wins with backpressure: if a client's socket buffer is
        // full (write returned false), skip every frame until 'drain', then
        // flush the newest one. prevents queue pile-up jitter + sudden drops.
        for (const w of wsVideoClients) {
          if (w.__busy) {
            w.__pending = jpeg;
            continue;
          }
          try {
            w.__busy = !w.write(wsFrame(jpeg));
          } catch (e) {
            wsVideoClients.delete(w);
          }
        }
      }
      if (mjpgWatchers.size > 0) {
        const part = Buffer.concat([
          Buffer.from("--mjpgboundary\r\nContent-Type: image/jpeg\r\nContent-Length: "),
          Buffer.from(String(len)),
          Buffer.from("\r\n\r\n"),
          jpeg,
          Buffer.from("\r\n"),
        ]);
        for (const w of mjpgWatchers) {
          try {
            w.write(part);
          } catch (e) {
            mjpgWatchers.delete(w);
          }
        }
      }
    }
  });
  videoSocket.on("close", () => {
    videoSocket = null;
    broadcast({ type: "videostatus", state: "down" });
    setTimeout(connectVideo, 2000);
  });
  videoSocket.on("error", () => videoSocket.destroy());
}

// Binary WebSocket video endpoint (RFC 6455): one JPEG frame per binary msg.
const crypto = require("crypto");
const WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
let wsVideoClients = new Set();

function wsFrame(payload) {
  const n = payload.length;
  const head = [0x82]; // FIN bit + binary opcode
  if (n < 126) {
    head.push(n);
  } else if (n < 65536) {
    head.push(126, (n >> 8) & 0xff, n & 0xff);
  } else {
    const b = Buffer.alloc(8);
    b.writeUInt32BE(Math.floor(n / 4294967296), 0);
    b.writeUInt32BE(n >>> 0, 4);
    head.push(127, ...b);
  }
  return Buffer.concat([Buffer.from(head), payload]);
}

function handleWsUpgrade(req, socket) {
  const key = req.headers["sec-websocket-key"];
  if (!key) { socket.destroy(); return; }
  const accept = crypto
    .createHash("sha1")
    .update(key + WS_GUID)
    .digest("base64");
  socket.write(
    "HTTP/1.1 101 Switching Protocols\r\n" +
    "Upgrade: websocket\r\n" +
    "Connection: Upgrade\r\n" +
    `Sec-WebSocket-Accept: ${accept}\r\n\r\n`
  );
  wsVideoClients.add(socket);
  socket.on("drain", () => {
    if (socket.__pending) {
      const p = socket.__pending;
      socket.__pending = null;
      try { socket.__busy = !socket.write(wsFrame(p)); }
      catch (e) { socket.destroy(); }
    } else {
      socket.__busy = false;
    }
  });
  socket.on("close", () => wsVideoClients.delete(socket));
  socket.on("error", () => wsVideoClients.delete(socket));
}

const server = http.createServer((req, res) => {
  const u = new URL(req.url, `http://${req.headers.host || "localhost"}`);
  const p = u.pathname;

  if (req.headers.upgrade && req.headers.upgrade.toLowerCase() === "websocket") {
    handleWsUpgrade(req, req.socket);
    return;
  }

  if (p === "/mjpeg") {
    res.writeHead(200, {
      "Content-Type": "multipart/x-mixed-replace; boundary=mjpgboundary",
      "Cache-Control": "no-cache",
      Connection: "keep-alive",
      "Access-Control-Allow-Origin": "*",
    });
    res.write("--mjpgboundary\r\n");
    mjpgWatchers.add(res);
    req.on("close", () => mjpgWatchers.delete(res));
    return;
  }

  if (p === "/sse") {
    res.writeHead(200, {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache",
      Connection: "keep-alive",
      "Access-Control-Allow-Origin": "*",
    });
    res.write(`data: ${JSON.stringify({ type: "hello" })}\n\n`);
    // Somebody opening the page late should be told how things stand, and not left at "connecting…".
    res.write(`data: ${JSON.stringify({ type: "status", state: deviceSocket && !deviceSocket.connecting ? "connected" : "disconnected" })}\n\n`);
    sseClients.add(res);
    req.on("close", () => sseClients.delete(res));
    return;
  }

  if (p.startsWith("/api/")) {
    let bodyRaw = "";
    req.on("data", (c) => (bodyRaw += c));
    req.on("end", () => {
      let body = {};
      try {
        body = bodyRaw ? JSON.parse(bodyRaw) : {};
      } catch (e) {
        body = {};
      }
      // state + health are direct-ish; everything else proxies to device
      proxyControl(req.method, p, body, (r) => {
        res.writeHead(r.status, {
          "Content-Type": "application/json",
          "Access-Control-Allow-Origin": "*",
        });
        res.end(JSON.stringify(r.data));
      });
    });
    return;
  }

  serveStatic(req, res, p);
});

server.listen(HTTP_PORT, () => {
  console.log(`[dashboard] http://0.0.0.0:${HTTP_PORT}`);
  console.log(`[dashboard] device ${DEVICE} sse:${SSE_PORT} ctrl:${CTRL_PORT}`);
});

connectDevice();
connectVideo();
