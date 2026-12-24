![Zondo: a camera that finds people by itself, and only tells you the answer](docs/img/banner.png)

# Zondo

Most cameras send you a picture and leave you to work out what's in it. That's a lot of pixels to carry down a cable just to learn that somebody's standing there.

The [reCamera 2002](https://wiki.seeedstudio.com/recamera/) has a small chip for running neural networks, inside the camera. So in September 2026 I had it do the looking, and send me one line:

```json
{"w": 640, "h": 640, "dets": [{"x": 368, "y": 271, "w": 74, "h": 200, "s": 0.90}]}
```

*There's one person. They're there. I'm 90 % sure.* That's about 80 bytes. The picture would've been a million.

## Try it without a camera

You haven't got one. That's all right, I've made you a pretend one.

```bash
python3 pretend_camera.py                              # two people who don't exist go for a walk
RECAM_DEVICE=127.0.0.1 node dashboard/server.js        # in another terminal
```

Then open <http://localhost:3100>. No installing, unless you want to see the people as well as the boxes, which needs `pip install pillow`.

![The dashboard: two walking figures in green boxes with their joints marked, and sliders for the camera's lights, microphone and speaker](docs/img/dashboard.png)

*Those two are the pretend ones. I'd rather not put my living room on the internet.*

## How it fits together

```
 the camera                                   your computer
┌────────────────────────────┐  USB cable   ┌──────────────────────────────┐
│ finds people on its own    │──── 5555 ───▶│ bridge/     into ROS 2        │
│ chip, one line per picture │              │             (or plain text)   │
│ pictures, if you want them │──── 5556 ───▶│ dashboard/  in your browser   │
│ lights, sound, settings    │◀─── 8080 ────│                               │
└────────────────────────────┘              └──────────────────────────────┘
```

- **`bridge/`** turns each line into a ROS 2 message, so a robot can use it. No ROS? It prints them, and carries on.
- **`dashboard/`** is one web page and one Node file, with nothing to install.
- **`pretend_camera.py`** speaks the same three ports as the real thing.

## The quietest bug

Two programs on the camera talk through a pipe. One finds people and writes. The other reads and sends.

If the writer starts first, it opens the pipe and waits politely for a reader. If nobody comes, it'll wait for ever. No error, no message. It's just a camera, looking at a room, not mentioning it.

So the reader has to start first, every time, including after you change a setting. Once you know, it's one line. Before you know, it's a broken camera.

> When two things wait for each other, nothing's wrong with either of them.

## Being honest

- **Who did what.** The bridge, the dashboard and the setup on the camera are mine, from September 2026. `pretend_camera.py`, and two small repairs to the dashboard, were a coding agent (Claude), in December.
- **The camera's own programs aren't here.** The C++ that runs the detector lives on the camera, and I haven't copied it off yet. What's here is everything on the computer's side, and it works against the pretend camera.
- **I haven't re-run the ROS 2 half lately.** The plain-text half I ran on 24 December 2026.
- **It's called Zondo because of [the plan](ZONDO_PLAN.md)**, which was to give it a voice and a personality. It has a microphone, a speaker and an opinion slider. It hasn't got the personality yet.
- **If you set one up, change its password first.** They come with an easy one, and it's a camera.

## Licence

[MIT](LICENSE). By [Fahim Faisal](https://fh1m.me), Dhaka. The camera, its detector and its models are Seeed Studio's, Sophgo's and Ultralytics'.
