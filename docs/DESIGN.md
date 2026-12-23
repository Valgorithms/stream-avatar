# Where this is going

What comes first, and why. Ideas here are plans, not promises.

## Core: done in 0.1

A VRM avatar in OBS from any one video, with body, hands, face and lips. One drawing for every output, no window needed, off switches, own choice of settings, limits.

**Still open in the core**, because only [simulation](SIMULATION.md#only-simulated-so-far) has checked it so far: Spout2 into OBS on a real desk, tracking on graphics cards after the latest fix, a real headset and trackers, a real webcam and voice, and a VRChat avatar brought over from its Unity project.

## Next

1. **The first try on Windows**, and what it shows.
2. **Closer looks for lilToon and Poiyomi avatars.** Two ways: teach our renderer more of what these shaders do (matcaps, rim shade, emission, decals), or draw in a small Unity player that keeps the exact shaders and PhysBones-like physics. The first is lighter and shippable under MIT. The second looks exact, but each person must build it from their own project, since VRChat's and the shaders' files can't be shipped here. Start with the first.
3. **Spout2 without the detour.** Pixels now go from the graphics card to memory and back, about 220 MB a second at 720p60. A native window that shares its texture directly would save that.
4. **SRT input, OSCQuery** (VRChat finds the app by itself), and hardware video decoding.

## Then

- **Triggers from OBS scenes, MIDI decks.**
- **A learned body model** for hidden legs and turned-away arms, in place of today's rules. It must beat 20° in a squat to be worth its weight.
- **Hints from the room**: floor line, chair, desk edge, from one depth picture every few seconds.
- **Missing limbs**: let one arm follow the other, or play a chosen motion. Today a limb can only rest.
- **Linux and WSL.** The tests already run on Linux. WSL has no webcams of its own and no Spout2, so there it can only help another computer.
- **A Twitch panel Extension.** It needs a hosted page and Twitch's review. Chat and channel points cover most of it.

## Later: sound from mouth movement

| Way | What you get | Limits |
|---|---|---|
| Wordless voice | mouth shapes drive a babble or sung vowels, live | no words; needs only what is here already |
| Reading lips into words, then speaking them | words | the best published lip-reading-only models get about 1 word in 5 wrong on clean, close, front-lit video, and need whole sentences. Worse on a webcam |
| Microphone and lips together | cleans up a noisy or very quiet microphone | needs a microphone |

Start with the wordless voice, as a plugin. Published work that learns one person's mouth used about 20 hours of video of each. Whispering into a microphone gives more than any camera.

Generated sound must never feed the lip sync, or the two would chase each other. Only read the lips of the person using the app.

## Later: your own voice

1. **Copy from a short sample.** Models with free licences for code and weights: Chatterbox (MIT, marks its output with an inaudible watermark) and Qwen3-TTS (Apache 2.0, 3 seconds of sample, 0.6 and 1.7 billion parameters, tuning supported). Both fit beside tracking on 12 GB by size; to be measured with a game running.
2. **Improve it from good clips, on a schedule.** Collect clean speech, tune a small add-on while the computer is idle, test it on clips it never saw, and keep it only if it is better. Older versions stay for going back. Learning all the time, live, tends to forget and to pick up noise, so not that.
3. **Microphone and camera together** give paired training data for the lip reading above, for the one mouth that matters.

Rules: collecting is off until turned on, with a visible sign, pause and delete. To enrol, you read a random phrase aloud, so nobody can use a recording of somebody else. Clips and voices stay on your computers, encrypted, and out of the API, logs and shared files.

## Later: replies to chat in your style

The transcript behind subtitles is the start of this.

- **Suggest** comes first: three short replies beside the chat, to pick, change or ignore.
- **Answering by itself** is switched on for one stream at a time, with allowed topics, a rate, a visible sign and one stop button. Such replies carry a label or come from another account, because viewers think they are talking to you.
- **Style** is a page you can read and correct, with example replies found in your own words. Tuning a model comes only if it measures better. Never learn from viewers or friends, and note nothing about health, beliefs or private life.
- It must not invent facts, promises or opinions of yours. When unsure, it only suggests.
- Chat is written by strangers. Its text goes in as data, the model gets no tools, files or settings, and attacks on this are part of the tests.
- Runs on your own computer unless you pick a service, which then shows what is sent. On 12 GB, the second computer is the place for it.

## Long term: a character of its own

An AI that streams as itself, with its own avatar, voice, memory and manner. The pieces are the ones above: this avatar, commands, voice, transcript, chat and scripts. What is missing is the part that decides what to say, and the filter before it speaks. That filter, and somebody watching, come before any stream without a person. Neuro-sama was banned from Twitch for two weeks in January 2023 over things it said.

- One person can have several personas: themselves live, an AI version, and a separate character. Each has its own avatar, voice, style and memory, and nothing passes between them. The separate folders exist today (`--persona`).
- Games offer their actions as text over a WebSocket, and the character picks one. An open protocol lets anybody's game join.

## Long term: a world to stream from

A VR place of its own for live streams, where scripts and AI can build things, games included.

What carries over as it is: tracking, moves and scripts, the control and observability API with its MCP tools, chat, subtitles and personas. All of them run with the avatar off, and movement leaves as VMC, OSC or the plain `Motion` format, so a world only has to read one of those.

What does not: the renderer. It draws one avatar on one page for OBS. A world needs its own engine for a headset at 90 pictures a second, with several people, physics and networking. That is a separate project beside this one, not a bigger version of it.

Rules to settle before the first line of it: scripts from others run in a sandbox with a budget, every script says what it may touch, and AI gets the same levels as here: look, move, change, with the person's stop above all.

First step: a room that shows one tracked avatar in a headset, through the VMC output that exists today.

## Left out on purpose

- Taking avatars from VRChat's servers or cache.
- Playing VRChat by itself.
- Copying a voice or a face without that person taking part.
