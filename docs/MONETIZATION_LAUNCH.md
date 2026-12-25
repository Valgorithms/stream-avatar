# Monetization and v1.0 launch kit

## Verification status before charging for v1.0

Be explicit with buyers about what has been verified offline/in simulation versus what still needs physical Windows hardware sign-off.

| Area | Status today | Required before charging for v1.0 |
|---|---|---|
| Tracking math, solvers, `truth.py` | Verified on bundled test videos (`tests/data/front.mp4`, `tests/data/side.mp4`) | Confirm stability with 2+ real webcams and varied room lighting |
| Full app simulation (`streamavatar simulate`) | Verified on pretend hardware across CI scenes | Do not advertise simulation passes as real-device proof |
| Rigmesh offload, audio input, RM01 control | Verified offline over loopback RM01 tests | Test across two physical PCs on Wi-Fi with VRChat running |
| License audit and Windows staging script | Automated via `packaging/audit_licenses.py` and `packaging/build-windows.ps1` | Resolve PyAV/FFmpeg `libx264`/`libx265` DLL remediation before shipping a binary bundle (see [PACKAGING.md](PACKAGING.md)) |
| OBS Spout2 capture | Code path present; not signed off on target release hardware | Live capture check in OBS Studio on Windows |
| VRChat OSC / SteamVR VMT calibration and fingers | Offline tests and simulation only | Live calibration, tracker alignment, and finger curl check in SteamVR + VRChat |
| Stream Deck plugin | Unit-tested protocol and archive present | Install `.streamDeckPlugin` on physical Stream Deck and test buttons + halt |
| Twitch chat actions and captions | Unit-tested with mocked transport | End-to-end test on a live Twitch test channel |

## Real-hardware validation checklist

Run this checklist on a clean Windows machine before marking v1.0 ready for paid distribution:

1. **Fresh install and startup:** run `setup.bat` then `start.bat`; confirm the control page opens on loopback only (`127.0.0.1:8765`) and no errors appear in **Problems**.
2. **OBS Spout2:** add **Spout2 Capture** (`Stream Avatar`) in OBS, confirm alpha transparency, 60 fps pacing, and clean recovery after closing/reopening OBS.
3. **VRChat and SteamVR:** enable SteamVR output (`scalar` and `bones` modes) and VRChat OSC (`trackers`, `face`, `fingers`); calibrate standing height, test seated/standing transitions, and verify finger curls match your hand.
4. **2-PC Wi-Fi with VRChat running:** pair desktop and laptop helper over Wi-Fi (and 6 GHz / Ethernet for baseline); run `bench --helper` and verify GPU usage drop and clean fallback when unplugging or sleeping the laptop.
5. **Stream Deck:** double-click `com.valgorithms.stream-avatar.streamDeckPlugin`, configure deck key, test gesture/pose/emotion toggle and verify the stop button halts outside control immediately.
6. **Twitch channel:** sign in on a dedicated test channel, trigger a queued viewer action, verify cooldowns, verify `!cc` / always captions, and confirm blocked words drop the whole line.
7. **Privacy and stop check:** save a diagnostic report (`save_report`) and confirm no raw pictures, audio, tokens, IP addresses, or passwords appear inside it. Confirm the person's stop shuts out AI and Rigmesh control immediately.

## 60-second GPU-savings proof video storyboard and script

Goal: show real measured frame-time and GPU-usage numbers side by side on two PCs, with no inflated claims.

| Time | Visual | Spoken script |
|---|---|---|
| 0:00-0:08 | Split screen: desktop running VRChat + webcam + Task Manager GPU graph | "Streaming as a 3D avatar beside VRChat usually fights your GPU for every millisecond." |
| 0:08-0:18 | Start Stream Avatar tracking on desktop alone; call out measured GPU % and ms | "Here is the exact same scene tracking on this desktop alone. Watch the measured GPU load and tracking delay." |
| 0:18-0:32 | Connect laptop helper (`help-main-computer.bat` or Rigmesh worker); show NPU activity on laptop | "Now I hand landmark tracking to a laptop sitting beside me using its NPU over my own network." |
| 0:32-0:44 | Show desktop GPU % drop and smooth avatar motion in OBS Spout2 | "Same avatar, same camera, desktop GPU freed up for VRChat. If the laptop disconnects, tracking falls back locally on the next frame." |
| 0:44-0:54 | Quick flash of `streamavatar bench --helper` output, Stream Deck button press, and stop button | "Measured numbers, local privacy—no images or audio leave your network—and your stop button beats every app." |
| 0:54-1:00 | End card with URL, MIT source notice, and optional Windows bundle / setup info | "Open-source core on GitHub. Ready-to-run packs and guided setup linked below." |

## Pricing tiers and storefront structure

Keep the MIT source repository free and honest; charge for convenience, packaged presets, support, and hands-on setup.

| Tier | Suggested price | Included |
|---|---|---|
| Open-source core (GitHub) | Free (MIT) | Full source code, `setup.bat`, docs, sample VRM, Stream Deck plugin |
| Creator Pack (one-time) | USD 19 to 29 | Pre-checked release bundle (once FFmpeg LGPL remediation is complete), quick-start PDF, Stream Deck icon pack, OBS scene template, priority bug-report lane |
| Pro Multi-PC Pack (one-time) | USD 39 to 49 | Everything in Creator Pack plus Rigmesh 2-PC config templates, `byond-pixel-crisp` / `smooth-default` preset cards, and VRChat/SteamVR calibration checklist |
| Done-for-You Setup Service | USD 99 to 199 / session | Live 60-minute Windows setup, OBS Spout2 tuning, VRChat/SteamVR calibration, 2-PC Wi-Fi/Rigmesh offload verification, and custom diagnostic baseline |

### Storefront listing checklist

- **itch.io:** Creator Pack + Pro Multi-PC Pack, clear system requirements (Windows 10/11, Python 3.13 for source, Edge/Chrome for rendering), link to MIT GitHub repo and `THIRD_PARTY.md`.
- **BOOTH:** Creator Pack targeting VRoid/VRM creators; clarify that no paid avatars are bundled (only the free pixiv VRM1 sample).
- **Gumroad / Ko-fi:** Offer Creator Pack, Pro Pack, and optional tip/supporter tier with release notes and SHA-256 checksums.
- **Steam (post-v1.0 only):** Wait until real-hardware validation and LGPL-only PyAV/FFmpeg binary build are complete before submitting a commercial binary.
- **Done-for-You booking page:** Link from README/storefronts with clear scope (no avatar ripping, no TOS-violating VRChat automation, customer brings their own licensed VRM).

### Storefront copy boundaries

- State clearly what is measured on real hardware vs simulated.
- State that pictures and audio stay local and out of logs/status/reports.
- Link to `LICENSE` and `THIRD_PARTY.md` on every paid download page.
