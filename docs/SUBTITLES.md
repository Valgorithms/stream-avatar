# Subtitles

What you say, as text for viewers. Speech is read on your own computer, a second or two after you finish a sentence. English only for now.

1. Pick a sound under **Lip sync**, or another one under **Subtitles**.
2. Tick **Show what I say as text**. The speech model (28 MB) is downloaded the first time.
3. Press **Show the link for OBS** and add it in OBS as a **Browser** source, 1920 x 1080. The background is transparent.

The link shows only what viewers see. Keep it off stream anyway.

## Make it right

- **Words it gets wrong**: `mick a = Mika`. Good for names and game terms.
- **Never show a line with these words**: for your address, full name and the like. The whole line is dropped.
- **Wait before showing**: gives you time to press **Hide now**, or a key with `subtitles hide`.

These are applied before anything leaves the app, to the screen, to captions or to chat. A speech model can still mishear a word on your list, so don't rely on it for secrets.

Look: `size`, `lines`, `position`, `font`, `color` and `back` under `subtitles` in [SETTINGS.md](SETTINGS.md).

The words of a `say` command show only on this screen, never in captions or chat, because a script or an AI may have written them.

## Closed captions

Viewers switch these on in their player. OBS puts them into the stream.

1. In OBS: **Tools**, **WebSocket Server Settings**, enable it.
2. Put its password in `subtitles.obs.password`, and tick **Also as closed captions**.

They work only while OBS is streaming.

## In Twitch chat

Set up [chat](CHAT.md) first, then tick **Also in my Twitch chat** and sign in again, since posting needs one more permission.

- Finished sentences are joined into one message every 4 seconds at most. Lines older than 25 seconds are dropped.
- Each starts with `[CC]`. The app ignores its own messages, so they can't set off chat actions.
- **From another account** keeps them apart from what you type yourself.
- **For two minutes after someone types !cc** posts only when a viewer wants it. Constant captions can bury a conversation.
- A posted message can't be changed, so set a wait if that worries you.

## A more exact model

Any Whisper model in OpenVINO format works, on an NPU, a graphics chip or the processor. Install `openvino-genai`, then set `subtitles.whisper_folder` to the model's folder and `whisper_device` to `NPU`, `GPU` or `CPU`. Not tested yet.

## Privacy

Nothing is saved unless you set `subtitles.save`, which writes plain text to `data/transcripts`. What you said is left out of the API, the logs and the reports.
