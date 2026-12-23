# Cameras, phones and streams

Type any of these under **Video sources**, or after `start.bat`.

| What | Type |
|---|---|
| First webcam, second webcam | `0`, `1` |
| A phone or tablet through its browser | `phone`, `phone:2` |
| A network camera | `rtsp://name:password@192.168.1.20/stream` |
| A phone's IP camera app | `http://192.168.1.30:8080/video` |
| OBS or a phone app sending to this computer | `listen:rtmp`, then stream to `rtmp://<this computer>:1935/live/avatar` |
| A raw UDP stream | `listen:udp:5600` |
| HLS and other web streams | `https://example.com/live.m3u8` |
| A recording | `D:\Videos\dance.mp4` |
| Your screen, or part of it | `screen`, `screen:0,0,1280,720` |
| A video page | its address, read with yt-dlp; private and paid videos stay closed |

Only the newest picture is ever used, so a slow computer drops pictures and never falls behind. A stream that drops comes back by itself. SRT is not supported yet.

The `listen:` inputs have no code: while one is added, anybody on your network can send it a picture.

## Phones

1. Open **Phones as cameras** on the control page and tick the box. Windows may ask to allow the app on private networks.
2. Press **Show its code** and scan it with the phone.
3. The phone warns that it doesn't know this computer's certificate. That is expected: the app made the certificate itself. Go on, and allow the camera.
4. Keep the page open and the phone upright. If the picture lies on its side, press **Turn**.

The link holds a code that changes each time the app starts. All a phone can do with it is send pictures.

## Good pictures

- Light helps most. In the dark, body tracking holds, but the face is lost.
- For lips and eyes, your face should be about 50 pixels wide or more. Sit closer, or use a microphone for the lips.
- Hands need about 17 pixels.
- Plain, close clothes track better than a long coat.

## More cameras

Add another source. The app works out where it stands from watching you for a few seconds; there is no board to print. Put it 45 to 90 degrees to the side. The camera that sees you best leads, and another takes over when it loses you.

## Legs out of view

`tracking.lower_body` decides. `auto` stands, bends and steps with your upper body. `sit` rests them. `stand` keeps them straight.
