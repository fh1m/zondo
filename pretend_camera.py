#!/usr/bin/env python3
"""Pretends to be the camera, so you can try the dashboard and the bridge without one.

It speaks the same three ports as the real thing, on this computer only: 5555 (what it sees, one JSON object a line),
5556 (pictures: a four-byte length, then a JPEG; needs Pillow) and 8080 (lights, sound and settings).
Two people walk about. They aren't real, they have excellent posture, and it's always completely sure about them.

  python3 pretend_camera.py
  RECAM_DEVICE=127.0.0.1 node dashboard/server.js      then open http://localhost:3100
"""
import json, math, socket, struct, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
W = H = 640; STATE = {"leds": {"blue": 40, "red": 0, "white": 0}, "gpios": {"358": {"value": 0}}, "bt": {"up": False}, "audio": {"mic": True, "speaker": True}, "detector": {"model": "pretend", "status": "running", "confidence": 0.5}}
T0 = time.time()

def person(t, x0, speed, size, phase):
    """A box and 17 joints (COCO order) for somebody walking."""
    span = W - size; x = x0 + speed * t; x = abs((x % (2 * span)) - span); y = H - 1.55 * size - 60 + 4 * math.sin(6 * t + phase); s = math.sin(5 * t + phase); c = x + size / 2; u = size / 2
    p = {0: (c, y + .18 * u), 1: (c - .07 * u, y + .13 * u), 2: (c + .07 * u, y + .13 * u), 3: (c - .15 * u, y + .16 * u), 4: (c + .15 * u, y + .16 * u), 5: (c - .32 * u, y + .55 * u), 6: (c + .32 * u, y + .55 * u),
         7: (c - .44 * u - .1 * u * s, y + 1.0 * u), 8: (c + .44 * u - .1 * u * s, y + 1.0 * u), 9: (c - .4 * u - .34 * u * s, y + 1.4 * u), 10: (c + .4 * u - .34 * u * s, y + 1.4 * u),
         11: (c - .2 * u, y + 1.5 * u), 12: (c + .2 * u, y + 1.5 * u), 13: (c - .2 * u + .3 * u * s, y + 2.2 * u), 14: (c + .2 * u - .3 * u * s, y + 2.2 * u), 15: (c - .2 * u + .5 * u * s, y + 2.9 * u), 16: (c + .2 * u - .5 * u * s, y + 2.9 * u)}
    xs, ys = [q[0] for q in p.values()], [q[1] for q in p.values()]
    return {"x": min(xs) - 14, "y": min(ys) - 26, "w": max(xs) - min(xs) + 28, "h": max(ys) - min(ys) + 40, "s": round(.9 + .06 * math.sin(t + phase), 2)}, {"p": [[round(a, 1), round(b, 1), .9] for a, b in p.values()]}

def seen(t):
    pairs = [person(t, 60, 46, 190, 0), person(t, 330, -30, 150, 2)]
    return {"w": W, "h": H, "dets": [a for a, _ in pairs], "kps": [b for _, b in pairs], "pretend": True}

def serve(port, make, hz):
    s = socket.create_server(("127.0.0.1", port)); clients = []
    threading.Thread(target=lambda: [clients.append(s.accept()[0]) for _ in iter(int, 1)], daemon=True).start()
    while True:
        data = make(time.time() - T0)
        for c in clients[:]:
            try: c.sendall(data)
            except OSError: clients.remove(c)
        time.sleep(1 / hz)

def picture(t):
    import io
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (W, H), "#151b24"); d = ImageDraw.Draw(im)
    for i in range(0, W, 64): d.line([(i, 420), ((i - W / 2) * 2.4 + W / 2, H)], fill="#222c39")
    d.line([(0, 420), (W, 420)], fill="#2c3848", width=2)
    for _, k in [person(t, 60, 46, 190, 0), person(t, 330, -30, 150, 2)]:
        q = k["p"]; r = (q[6][0] - q[5][0]) * .42; d.ellipse([q[0][0] - r, q[0][1] - r, q[0][0] + r, q[0][1] + r], fill="#5b6b80")
        for a, b, w in [(5, 6, 26), (5, 11, 30), (6, 12, 30), (11, 12, 26), (5, 7, 16), (7, 9, 14), (6, 8, 16), (8, 10, 14), (11, 13, 20), (13, 15, 17), (12, 14, 20), (14, 16, 17)]: d.line([tuple(q[a][:2]), tuple(q[b][:2])], fill="#46566b", width=w)
    b = io.BytesIO(); im.save(b, "JPEG", quality=80); return struct.pack("<I", b.tell()) + b.getvalue()

class Control(BaseHTTPRequestHandler):
    def reply(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.reply({**STATE, "uptime": time.time() - T0})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/leds" and body.get("led") in STATE["leds"]: STATE["leds"][body["led"]] = int(body.get("value", 0))
        if self.path == "/api/detector/confidence": STATE["detector"]["confidence"] = float(body.get("value", .5))
        self.reply({"ok": True, "pretend": True})
    def log_message(self, *_): pass

if __name__ == "__main__":
    threading.Thread(target=serve, args=(5555, lambda t: (json.dumps(seen(t)) + "\n").encode(), 20), daemon=True).start()
    try: picture(0); threading.Thread(target=serve, args=(5556, picture, 15), daemon=True).start()
    except ImportError: print("no Pillow, so no pictures: you'll see the boxes on black")
    print("Two people who don't exist are walking about on ports 5555, 5556 and 8080. Ctrl+C to let them go."); ThreadingHTTPServer(("127.0.0.1", 8080), Control).serve_forever()
