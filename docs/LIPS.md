# Lip sync

Lips can follow the camera, sound, or both.

## Pick the sound

Under **Lip sync** on the control page:

- **Off**: the camera moves the mouth.
- **A microphone**.
- **This computer's own sound**: for a voice changer, a song, or a text to speech program.
- **The video's own sound**.
- Any file or stream address, with the `audio.input` setting.

With sound on, the camera still wins when it sees your face well (`audio.mix` is `auto`). Set it to `audio` for a headset or a mask.

## Match it to your avatar

Press **Match mouth and eyes**. The app looks at every mouth shape in the avatar, connects missing ones, makes weak ones stronger, and lists what it can't fix, such as two shapes that are the same or a mouth that moves the eyes. It saves this beside the app. Your avatar file is not changed.

## Fix the timing

If the mouth runs ahead of or behind the picture, set **Delay**. When the camera sees you talk, the page shows how far apart the two are.

## Teach it your voice

If vowels look wrong, hold each one for two seconds while the app listens:

```
curl -X POST http://127.0.0.1:8765/api/v1/teach_vowel -H "X-Key: <settings key>" -d "{\"vowel\":\"aa\"}"
```

`aa` as in father, `ih` as in see, `ou` as in you, `ee` as in bed, `oh` as in thought. Only a summary of the sound's colour is saved, never the recording.

## How right is it

On eight computer voices it had never heard, about 93% of vowels were right. It has not been measured on real people yet.
