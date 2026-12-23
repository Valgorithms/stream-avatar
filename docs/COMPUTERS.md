# Using a second computer

Three ways to share the work, all over your own network. Install Stream Avatar on both.

On the main computer, tick **Let my other computers join** and note the pairing code. Everything between the computers is encrypted with it.

| On the other computer | What it does |
|---|---|
| `python -m streamavatar help --code XXXX-XXXX-XXXX` | lends its NPU, graphics chip or processor. Small cut-outs of the picture go over, points come back |
| `python -m streamavatar track 0 --code ...` | tracks its own camera and sends only the movement |
| `python -m streamavatar screen --code ...` | receives the finished avatar and offers it there as Spout2 and a raw stream |

`python` here is `.venv\Scripts\python`. For the first one you can double-click `help-main-computer.bat`.

The code is needed the first time only. The helper finds the main computer by itself, and again after a restart. If it doesn't, add `--host 192.168.1.10`. Allow Python in the main computer's firewall for private networks.

## Which one to pick

- A laptop with an NPU beside a gaming desktop: `help`. If the network slows down or the laptop leaves, the desktop finishes the picture itself. With VRChat on the desktop, follow [VRCHAT_AND_LAPTOP.md](VRCHAT_AND_LAPTOP.md).
- Cameras plugged into both: `track` on the laptop.
- OBS on another computer than the avatar: `screen`. It needs about 18 Mbit a second; change `link.screen_mbps` for weak Wi-Fi.

Extras for `help`: `--device NPU` (by itself it takes the NPU when there is one, see [PERFORMANCE.md](PERFORMANCE.md#which-chip-does-the-tracking)), `--limit 40` to use at most 40% of the time.

A wired network is best. On Wi-Fi, sending pictures over and back can cost more time than it saves; the app measures this and uses a lent chip only while a whole picture there and back fits. `python -m streamavatar bench --helper` on the main computer compares both ways.
