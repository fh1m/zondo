> The plan as it stood in September 2026. Most of it is still a plan.

# ZONDO — Personal Edge AI Assistant (Jarvis for the reCamera 2002)

ZONDO is a Jarvis-like AI assistant that lives on the reCamera 2002 (Sophgo SG2002,
1 TOPS @ INT8 NPU, RISC-V C906 dual core, 16-bit audio codec, ISP + H.264/H.265
VENC, native RTSP). It perceives with onboard NPU vision + audio, thinks with a
brain (host/cloud LLM), and speaks back through the speaker. The web dashboard is
ZONDO's face: live video + vision overlay + voice chat + all sensor controls.

## Architecture

```
 reCamera 2002 (edge body)
   ├─ ISP/VI → VPSS → VENC (H.264 RTSP, separate process: rtsp://device/stream0)
   ├─ NPU models (loaded/run by detector daemon "vision engine"):
   │    • yolo11n_detection      — person boxes
   │    • yolo11n_pose           — 17-keypoint skeletons
   │    • scrfd_500m_kps         — face boxes + 5 keypoints
   │    • mobilefacenet_128d     — 128-D face embedding (recognition)
   │    • (optional custom)      — gesture/anomaly ONNX via TPU-MLIR
   ├─ Audio: DMIC capture (hw:0,0), speaker playback (hw:1,0)
   │    • hold-to-speak, wake-word, ZONDO voice (WAV + TTS)
   │
USB-eth (192.168.42.x) / WiFi   ← JSON detections (5555), H.264 (RTSP),
   │                               control API (8080), video (5556)
   ▼
 HOST (brain + face)
   ├─ LLM brain (personality, conversation)  — perceives via vision/audio events
   ├─ TTS for dynamic ZONDO lines → push WAV → device aplay
   ├─ dashboard server (node, port 3100): /sse (events), /mjpeg (MJPEG fallback),
   │    RTSP→browser (smooth H.264), control proxy, /zondo chat
   └─ dashboard UI (index.html): ZONDO face — video+overlay, chat/voice,
       sensor controls, hold-to-speak, wake status
```

## Persona & voice
- Name: **ZONDO**. Speaks through the speaker (WAV + host/cloud TTS).
- Canned Jarvis-style lines (greetings, confirmations, snark) shipped as WAVs.
- Dynamic lines: brain → TTS → device speaker.

## Perception (on-device NPU), delivered in phases
- P0 (live now): person detection + boxes.
- P1 (Living Eye): pose skeletons + activity label (stand/sit/wave) per person.
- P2 (Face Vault): register by name → live identify → greet by name, entry/exit log.
- P3 (Gesture Gate): custom ONNX gesture model (or pose-heuristic gestures).
- P4 (AI Whisperer): wake-word on mic; ZONDO talks back.

## Video (fix "bad video")
- Native H.264/H.265 RTSP server as a SEPARATE always-on process
  (`rtsp_server h264.json` → `rtsp://<device>/stream0`), fully decoupled from the
  NPU detector loop so a video stall never blocks detections and vice-versa.
- Dashboard plays H.264 (low latency) with the vision overlay composited on top.
- MJPEG (/mjpeg) kept as a fallback.

## Brain (host/cloud LLM)
- reCamera can't run a general LLM on 1 TOPS; ZONDO's brain lives on the host or
  a cloud API. Perception events (who's present, activity, audio/wake, gestures)
  are fed to the brain as context so ZONDO can converse with awareness.

## File map
- Device (rootfs): detector daemon (vision engine), pd_tcp.py (5555), control_server.py
  (8080), pd_video_tcp.py (5556), rtsp setup, audio helpers, wake-word, voice WAVs,
  init scripts S9x-zondo.
- Host: dashboard/server.js, dashboard/public/index.html, brain/ (LLM+TTS), bridge/.
