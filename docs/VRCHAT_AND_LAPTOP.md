# VRChat on one computer, tracking on a laptop's NPU

The desktop has the webcam and runs VRChat, or a world of your own. The laptop only lends its NPU. The desktop's graphics card stays free.

```
 desktop: webcam -> small cut-outs ---->  laptop: NPU
          VRChat <- pose <- points <----
```

Tried on two real computers without VRChat: [the numbers](PERFORMANCE.md#two-computers). Not yet tried with VRChat running. [What to measure](#what-to-measure-first) is below.

## Set it up once

1. Install Stream Avatar on both: unpack it and run `setup.bat`. Allow Python on **private networks** when Windows asks.
2. **Desktop:** run `start.bat 0`. On the control page, pick **VRChat here, laptop tracks** under **My room**. It lets the laptop join, sends the pose to VRChat, and keeps both the processor and the graphics card free.
3. **Laptop:** double-click `help-main-computer.bat` and type the pairing code from the control page, under **Other computers**.
4. In VRChat, turn on OSC and calibrate, as in [VRCHAT.md](VRCHAT.md).

From then on, start both in any order. The laptop remembers the pairing and finds the desktop again, also after a restart or with a new address. To pair with another computer, run `help-main-computer.bat --code` with the new code.

To start it with the laptop, press Windows + R there, enter `shell:startup`, and put a shortcut to `help-main-computer.bat` in that folder.

With a headset on, also tick **Use my headset, controllers and trackers from SteamVR**. Real devices then lead, and the webcam fills in your legs: [HYBRID.md](HYBRID.md).

## What you see

**Tracking runs on** on the desktop's control page shows the laptop's NPU, how long a picture takes there and back, and which chip stands by.

- **The laptop is tried out first**, on made-up pictures. It gets the work once a whole picture there and back fits between two camera pictures and isn't much slower than the desktop itself.
- **It sleeps, leaves or hangs:** the desktop takes over in the middle of the same picture. In tests the avatar waited about 0.1 seconds once, with no bigger movement than usual. The laptop is tried again after 1 second, then less often.
- **The Wi-Fi stands still for a moment:** the desktop does those pictures itself, and the laptop goes on with the next ones. It loses the work when that lasts longer than a second or happens six times in 10 seconds.
- **It stays awake** while it works, unless you close the lid. Plug it in.

## Cable or Wi-Fi

Use a cable for both if you can. If the connection is slow, the control page says so, how slow, and which of the two is on Wi-Fi. Over Wi-Fi, use 6 GHz if your router has it. 5 GHz was too slow in our test, and laptops tend to slip back to it: [how to check](START_HERE.md#extra-let-a-laptop-help). A download on the same Wi-Fi is the usual cause of short stops.

Both computers mark this connection as live video, so a router with WMM can pass it on before other traffic. That is done for this connection only, needs no administrator, and ends with the program. It helps only while something else uses the same Wi-Fi. Turn it off with `link.priority`.

## What to measure first

Close Stream Avatar on the desktop, leave `help-main-computer.bat` running on the laptop, and run this on the desktop, once with VRChat closed and once with it open:

```
.venv\Scripts\python -m streamavatar bench --helper
```

It tracks a test video with the laptop's chip, once more with `link.priority` off, and then without the laptop. It shows the time from picture to pose, the load on the desktop, the network, and what to improve. Add `--json file.json` to keep the numbers.

To measure before you pair them for good, make up a code of at least 12 letters and digits, and use it on both. It counts for this one test, and nothing is saved:

```
laptop:   .venv\Scripts\python -m streamavatar help --once --code YOUR-TEST-CODE
desktop:  .venv\Scripts\python -m streamavatar bench --helper --wait 600 --code YOUR-TEST-CODE
```
