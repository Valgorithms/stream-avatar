# Changelog

## Not released yet

- Tracking runs on the NPU by default, moves to a graphics chip when speed needs it, and goes back. Without an NPU, the best measured chip is used. The control page says which one and why.
- Every chip's answers are checked on real pictures of a person, by the typical point and the usual worst one. A wrong chip is never picked by the app. If you name it yourself, it is used and you are warned.
- Intel graphics: full precision, since 3D points were 25 cm off without it. NVIDIA: the hand model no longer needs a step the card can't do. Both were measured on real chips.
- Hybrid mode: headset, controllers, tracked hands and trackers from SteamVR lead the body parts they measure, and cameras fill the gaps. They join and leave while it runs and line up by themselves. Tested with pretend devices only.
- `simulate`: the whole app on a pretend person, webcam, headset, laptop, VRChat and OBS, measured against the true movement. On the control page, the command line, the API and as AI tools. 21 scenes, played on GitHub after each change.
- Changing an output setting no longer restarts Spout2 and the raw stream. Spout2 could come back under another name, and OBS stayed empty.
- Sudden corrections by a camera are eased in, and a part that leaves the picture eases to its resting pose. Both could snap by 90 degrees before.
- Hybrid mode learns the length of each arm and leg, and where it starts. Elbows are far closer to the truth.
- A lent chip is tried out before it gets work, is used only while a whole picture there and back fits, and hands over in the middle of a picture when it goes quiet. The pairing survives restarts. The control page names a slow network and who is on Wi-Fi. `bench --helper` measures it.
- A lent chip over Wi-Fi: the trial uses pictures as large as real ones (they were nine times too large, so good Wi-Fi was turned down), a short stop of the network costs one short wait and not the lent chip, and opening, running and sending go on side by side. Reading the points from a picture also takes a third of the time, on every chip.
- `link.priority`: the connection to your other computers is marked as live video, so Wi-Fi can pass it on first. Only this program's own connection, and no setting of the computer is changed. `bench --helper` measures with and without it.
- Easing goes on at the avatar's own rate, also when a slow computer delivers few camera pictures. Shaky pictures no longer pass for fast movement, which let some corrections through at once.
- A lent chip over Wi-Fi: the face and hands go along with the body in one trip, looked for where they were a moment ago. On a slower network the hands take turns, one in each picture, before the lent chip is given up. The camera's real rate counts, so a slow camera leaves more time. The control page says what lending costs in delay, and names Wi-Fi that got much slower than it was.
- Hybrid mode: an elbow that changes sides goes round the arm and no longer through it, and an arm that the camera loses or finds changes over within a quarter of a second. A forearm could jump by more than 60 degrees. An arm no longer swings by an old pose when SteamVR comes back.
- A person who left the picture at the wrong moment could cost one picture of movement.
- Commands end at once when they are done. One could crash after its work, while Python took the video and model libraries down.
- [Start here](docs/START_HERE.md): one guide from nothing installed to an avatar in OBS. All guides open from **Guide** on the control page, also with no internet.
- The pairing code shows as soon as you let other computers join. It stayed empty until the page was opened again.
- Other computers find this one on every network it is on. Before, a VPN program could swallow the call.
- An avatar window that is closed by mistake opens again, so OBS doesn't freeze.
- `help-at-sign-in.bat` and `autostart on`, `status` and `off`: a laptop's helper starts by itself when you sign in to Windows, with no window and no administrator. It waits for the network, the main computer and the NPU.
- A helper asks for the main computer on every network and no longer only waits for its call, which a firewall can keep out.
- Preset and guide for VRChat on one computer with tracking on a laptop's NPU.
- `/ws/pose` gives every pose to your own programs, with a guide.
- `bench --helper --code` and `help --once --code` test two computers with a code for that one test, before they are paired.
- `bench` shows each model that fails with its full error, tracks on every usable chip, and tries moving between them.
- Avatars with the 52 face tracking shapes: the mouth no longer freezes in its last shape when the face is lost, and vowels no longer open it a second time.
- Starting the app twice says so in one line.
- `raw_pose` works without another command playing.
- Tall ears, horns and hats stay in the picture.
- A part that shares its name with a bone keeps its own name in `show` and `hide`.

## 0.1.0

First version. Avatar in OBS from any video, body, hand, face and lip tracking, more than one camera, phones, a second computer, VRChat, SteamVR and VMC output, moves, scripts, Stream Deck, hotkeys, Twitch chat, subtitles, an API and MCP tools.

Not yet tried: a real Windows desktop, Spout2, an NPU, a graphics card, VRChat, a headset, real voices.
