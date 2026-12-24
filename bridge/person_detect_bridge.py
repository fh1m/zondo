#!/usr/bin/env python3
"""
bridge/person_detect_bridge.py
==============================
Host-side bridge for the recamera2k2 on-device person detector.

Consumes the newline-delimited JSON stream emitted by the device
(192.168.42.1:5555, streamed by /userdata/pd_tcp.py) and republishes it two ways:

  * ROS2 mode  : publishes `vision_msgs/Detection2DArray` on `/person_detections`
                 (enabled automatically when `rclpy` + `vision_msgs` are importable).
  * No-ROS mode: writes one JSON object per detection event to stdout, and
                 mirrors the same lines to a local IPC socket (default publish port
                 5566) so the web dashboard can subscribe without ROS.

This is deliberately portable: it runs standalone (no ROS installed on the host)
and drops into ROS2 publishing as soon as the interfaces are available.

Usage:
  python3 person_detect_bridge.py [--device 192.168.42.1] [--port 5555]
                                   [--topic /person_detections]
                                   [--rate 0]   # optional downsampling (Hz)
  python3 person_detect_bridge.py                   # defaults
"""
import argparse
import json
import socket
import sys
import threading
import time


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--device", default="192.168.42.1", help="device IP (USB-eth)")
    p.add_argument("--port", type=int, default=5555, help="device TCP stream port")
    p.add_argument("--topic", default="/person_detections", help="ROS2 topic name")
    p.add_argument("--frame", default="camera", help="camera frame id (ROS2)")
    p.add_argument("--publish-port", type=int, default=5566,
                   help="no-ROS local IPC publish port for the dashboard")
    p.add_argument("--rate", type=float, default=0.0,
                   help="downsample to <=N events/sec (0 = as-is)")
    return p.parse_args()


# --------------------------------------------------------------------------- #
# ROS2 publisher (optional)
# --------------------------------------------------------------------------- #
class Ros2Publisher:
    """Thin wrapper; only used if rclpy + vision_msgs are importable."""

    def __init__(self, topic, frame_id):
        import rclpy
        from vision_msgs.msg import Detection2DArray, Detection2D, ObjectHypothesisWithPose
        from vision_msgs.msg import BoundingBox2D
        from std_msgs.msg import Header
        self.rclpy = rclpy
        self.Detection2DArray = Detection2DArray
        self.Detection2D = Detection2D
        self.ObjectHypothesisWithPose = ObjectHypothesisWithPose
        self.BoundingBox2D = BoundingBox2D
        self.Header = Header
        self.topic = topic
        self.frame_id = frame_id
        try:
            rclpy.init()
        except Exception:
            pass
        import rclpy.node
        self.node = rclpy.node.Node("person_detect_bridge")
        self.pub = self.node.create_publisher(Detection2DArray, topic, 10)
        self.spin_thread = threading.Thread(target=self._spin, daemon=True)
        self.spin_thread.start()

    def _spin(self):
        for _ in range(10_000_000):
            try:
                self.rclpy.spin_once(self.node, timeout_sec=0.05)
            except Exception:
                break

    def publish(self, det):
        msg = self.Detection2DArray()
        msg.header = self.Header()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.header.frame_id = self.frame_id
        for d in det.get("dets", []):
            det2 = self.Detection2D()
            det2.bbox = self.BoundingBox2D()
            det2.bbox.center.x = float(d.get("x", 0) + d.get("w", 0) / 2)
            det2.bbox.center.y = float(d.get("y", 0) + d.get("h", 0) / 2)
            det2.bbox.size_x = float(d.get("w", 0))
            det2.bbox.size_y = float(d.get("h", 0))
            hyp = self.ObjectHypothesisWithPose()
            hyp.hypothesis.class_id = "person"
            hyp.hypothesis.score = float(d.get("s", 0))
            det2.results.append(hyp)
            msg.detections.append(det2)
        self.pub.publish(msg)

    def shutdown(self):
        try:
            self.node.destroy_node()
            self.rclpy.shutdown()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# No-ROS local publish (for the dashboard)
# --------------------------------------------------------------------------- #
class LocalPublisher:
    """Publishes parsed detection JSON to a local TCP port for the dashboard.
    Handles a single subscriber with re-connection; safe when none are present."""

    def __init__(self, port):
        self.port = port
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", port))
        self.server.listen(1)
        self.server.settimeout(0.5)
        self.conn = None
        self._stop = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self._stop:
            try:
                c, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            # drop the old subscriber, keep only latest
            if self.conn is not None:
                try:
                    self.conn.close()
                except OSError:
                    pass
            self.conn = c

    def publish(self, obj):
        try:
            line = (json.dumps(obj) + "\n").encode()
            if self.conn is not None:
                try:
                    self.conn.sendall(line)
                except OSError:
                    try:
                        self.conn.close()
                    except OSError:
                        pass
                    self.conn = None
        except Exception:
            pass

    def shutdown(self):
        self._stop = True
        try:
            self.server.close()
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# Device stream client
# --------------------------------------------------------------------------- #
class DeviceStream:
    """Reconnecting newline-delimited TCP reader for the device JSON stream."""

    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.sock = None
        self.buf = b""

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=8)
        self.sock.settimeout(5)
        self.buf = b""

    def lines(self):
        while True:
            if self.sock is None:
                time.sleep(1)
                continue
            try:
                data = self.sock.recv(8192)
            except socket.timeout:
                continue
            except OSError:
                self.sock = None
                time.sleep(1)
                continue
            if not data:
                self.sock = None
                time.sleep(1)
                continue
            self.buf += data
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                if line.strip():
                    yield line.decode(errors="replace")


def main():
    args = parse_args()

    # Optional ROS2.
    ros = None
    try:
        ros = Ros2Publisher(args.topic, args.frame)
        print(f"[bridge] ROS2 mode enabled -> /{args.topic.lstrip('/')}", flush=True)
    except Exception as e:
        print(f"[bridge] ROS2 unavailable, using no-ROS fallback ({e})", flush=True)
        ros = None

    local = LocalPublisher(args.publish_port) if ros is None else None
    if local:
        print(f"[bridge] no-ROS stream on 127.0.0.1:{args.publish_port}", flush=True)

    last_send = 0.0
    min_interval = 1.0 / args.rate if args.rate > 0 else 0.0

    while True:
        print(f"[bridge] connecting to {args.device}:{args.port} ...", flush=True)
        ds = DeviceStream(args.device, args.port)
        try:
            ds.connect()
            print(f"[bridge] connected to {args.device}:{args.port}", flush=True)
            for raw in ds.lines():
                try:
                    obj = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if obj.get("ready") and not isinstance(obj.get("dets"), list):
                    print(f"[bridge] device ready: {raw.strip()}", flush=True)
                    continue
                # rate-limit
                now = time.time()
                if min_interval and (now - last_send) < min_interval:
                    continue
                last_send = now
                if ros is not None:
                    ros.publish(obj)
                else:
                    local.publish(obj)
                    # also mirror to stdout for CLI/pipe consumers
                    print(raw.strip(), flush=True)
        except Exception as e:
            print(f"[bridge] stream error: {e}; retrying ...", flush=True)
            time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
