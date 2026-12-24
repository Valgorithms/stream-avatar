# Start here: your avatar in OBS

This guide goes from nothing installed to your avatar moving in OBS. Do one step at a time. After most steps it says what you should see.

**How it works:** your webcam sees you. Stream Avatar works out how you move and draws your avatar doing the same. OBS picks up that picture and puts it in your stream.

You don't need VRChat for any of this.

- [Part 1: Install it, once](#part-1-install-it-once)
- [Part 2: Start it](#part-2-start-it)
- [Part 3: Make it move with you](#part-3-make-it-move-with-you)
- [Part 4: Put it in OBS](#part-4-put-it-in-obs)
- [Part 5: Use your own avatar](#part-5-use-your-own-avatar)
- [Every day: start, check, go live, stop](#every-day-start-check-go-live-stop)
- [Something looks wrong](#something-looks-wrong)
- [Extra: let a laptop help](#extra-let-a-laptop-help)
- [Extra: with VRChat open too](#extra-with-vrchat-open-too)
- [What nobody has tried yet](#what-nobody-has-tried-yet)

## Part 1: Install it, once

You need Windows 10 or 11, a webcam, Edge or Chrome, and [OBS Studio](https://obsproject.com).

1. Go to [python.org/downloads](https://www.python.org/downloads/) and install **Python 3.13** for Windows. Keep the choices it suggests.
2. Go to [the Stream Avatar page](https://github.com/Valgorithms/stream-avatar). Press the green **Code** button, then **Download ZIP**.
3. Right-click the ZIP file and choose **Extract All**. Pick a folder you will find again, such as `C:\stream-avatar`.
4. Open that folder until you see `setup.bat`. Double-click it.
   If Windows says it protected your PC, press **More info**, then **Run anyway**.
5. Wait. It downloads about 300 MB and then measures your computer.

**You should see** a black window that ends with `Ready. Double-click start.bat.` Press any key to close it.

If it says that Python was not found, do step 1 again and then double-click `setup.bat` again.

## Part 2: Start it

1. Double-click `start.bat`, in the same folder.

**You should see three windows:**

| Window | What it is |
|---|---|
| A black one with text | The app itself. **Leave it open.** Closing it stops everything |
| One with an avatar in it | The picture that OBS gets. Leave it open. It may sit behind other windows |
| A page in your web browser | The control page, with all the buttons. You can close it. Its address is in the black window |

A sample avatar stands there and moves a little by itself. That is right: it has no camera yet.

## Part 3: Make it move with you

Do this on the control page.

1. Close every other program that uses your webcam. Most webcams work for one program at a time.
2. Under **Video sources**, type `0` and press **Add**. `0` means your first webcam. If you see the wrong camera or none, press **Remove** and try `1`.
3. Sit so that the camera sees at least your head and shoulders. Put a light in front of you.
4. Under **Speed**, open the list **My room**. Pick **At a desk** if you sit, or **Standing, whole body** if you stand back.
5. Look straight ahead and press **Recenter me**.

**You should see** the word **Tracking** at the top of the page. Raise your hand: the avatar raises its hand.

If it says **Looking for a person**, move back a little or add light. The list **Problems** on the page says what is wrong and what to do.

The app remembers your camera and your choices. You do this part once.

### Move the mouth with your microphone

The camera already moves the mouth. A microphone helps when your face is small, dark or covered.

1. Under **Lip sync**, open the list **Sound** and pick your microphone.
2. Say something. The mouth moves.

## Part 4: Put it in OBS

There are two ways. Way A is lighter for your computer. Way B needs nothing extra. You only need one of them.

### Way A: Spout2

1. Update OBS to the newest version. Then close it.
2. Go to [the Spout2 plugin's download page](https://github.com/Off-World-Live/obs-spout2-plugin/releases). Download the newest file whose name starts with `OBS_Spout2_Plugin_Install` and run it.
3. Check that Stream Avatar is running (Part 2). Open OBS.
4. In OBS, in the box **Sources**, press **+** and choose **Spout2 Capture**. Press **OK**.
5. In the list of senders, pick **Stream Avatar**.
6. Set **Composite mode** to **Default**. If the edges look dark, try **Premultiplied Alpha**. **Opaque** gives a black box.
7. Press **OK**.

### Way B: no plugin

1. Check that Stream Avatar is running (Part 2). Open OBS.
2. In OBS, in the box **Sources**, press **+** and choose **Media Source**. Press **OK**.
3. Take the tick out of **Local File**.
4. In **Input**, type `tcp://127.0.0.1:9550`
5. In **Input Format**, type `nut`
6. Tick **Restart playback when source becomes active**.
7. Set **Reconnect Delay** to 2 seconds.
8. Press **OK**.

### Then, for both ways

1. **You should see** your avatar in OBS, with nothing behind it.
2. Drag it to where you want it. Drag a corner to change its size.
3. In the **Sources** list, the thing at the top is in front. Drag the avatar above your background or game.
4. On the control page, under **Picture**, choose **Whole body**, **Upper body** or **Face**.
5. Press **Start Recording** in OBS, talk and wave for ten seconds, stop, and watch it.

**The voice is ahead of the avatar?** The avatar is a little late, because the app has to look at each picture first. On the control page, under **Speed**, read **Camera to finished picture**, say `90 ms`. In OBS's menu **Edit**, open **Advanced Audio Properties**, and put that number in **Sync Offset** for your microphone.

Add your microphone and game sound to OBS as you always do. Stream Avatar only sends a picture.

Don't add the same webcam to OBS as a source. The two programs would fight over it.

## Part 5: Use your own avatar

Until you have your own file, the sample avatar works for everything in this guide, and you may stream with it.

Your own avatar has to be a **VRM** file, a file whose name ends in `.vrm`. If you made your avatar for VRChat, you make that file from your Unity project. An avatar that you only uploaded to VRChat can't be fetched back.

**First, read the terms of the avatar and its clothes.** Some may not be converted, or not be used outside VRChat.

1. Close Unity. In the VRChat Creator Companion, make a copy of your avatar's project. Work in the copy.
2. Open [the page of SoulFlame VRM Exporter](https://cucumberworks.github.io/vpm/) and press **Add to VCC**. It is free. If the button does nothing, open the Creator Companion's **Settings**, then **Packages**, press **Add Repository**, paste `https://cucumberworks.github.io/vpm/index.json` and press **Add**.
3. Keep Unity closed, or this can fail. In the Creator Companion, open the copy with **Manage Project**, add **SoulFlame VRM Exporter**, and open the project.
4. In Unity, open the scene with your avatar. Choose the menu **VRM**, then **SoulFlame VRM Exporter**.
5. On its **Capture** tab, press the button that captures how the avatar looks now. On the **Menu** tab, pick the clothes.
6. On its **Export** tab, export the file. Save it in a folder that you will keep.
7. In File Explorer, hold Shift, right-click the new `.vrm` file and choose **Copy as path**.
8. On Stream Avatar's control page, under **Avatar**, paste it into **Path to your .vrm file** and press **Load**.
9. Press **Match mouth and eyes**.

**You should see** your avatar in place of the sample one, also in OBS. You change nothing in OBS.

Keep that file private if it isn't yours to share. More about clothes, hair and what gets lost: [AVATAR.md](AVATAR.md).

## Every day: start, check, go live, stop

**Start**

1. Double-click `start.bat`.
2. Open OBS.

**Check, before you go live**

1. The control page says **Tracking** at the top.
2. **Problems** says **No problems found**, or nothing that bothers you.
3. Wave. The avatar waves in OBS.
4. Talk. The mouth moves.
5. If the avatar leans or looks to the side, look straight ahead and press **Recenter me**.

**Go live**

1. In OBS, press **Start Streaming**.

**Stop**

1. In OBS, press **Stop Streaming**.
2. Close the black window. The avatar window closes by itself.

If you walk away, the avatar goes to a relaxed pose and waits for you.

**Get a newer version:** if you downloaded the ZIP, download it again and extract it over the old folder. If you use Git, run `git pull` in the folder. Then double-click `setup.bat` once. Your settings stay, because they are in the folder `data`.

## Something looks wrong

Look at **Problems** on the control page first. It says what to do.

| What you see | What to do |
|---|---|
| `start.bat` says **Run setup.bat first** | Do [Part 1](#part-1-install-it-once), step 4 |
| It says that port 8765 is in use | The app is already running. Look for the other black window |
| The control page says **The app is not answering** | The black window was closed. Double-click `start.bat` |
| The page says to open it with `start.bat` | Copy the whole address from the black window, with everything after the `#` |
| The avatar moves by itself but not with you | No camera is added yet. Do [Part 3](#part-3-make-it-move-with-you) |
| The camera does not open | Close other programs that use it, OBS too if the webcam is a source there. In Windows, open **Settings**, **Privacy & security**, **Camera**, and let desktop apps use it. Then try `1` instead of `0` |
| **Looking for a person** | Move back, face the camera, add light |
| The avatar shakes | Add light. In the list **My room**, pick **Low light** |
| Your left is the avatar's right | Change the tick at **Mirror** |
| OBS shows nothing (Way A) | Check that **Stream Avatar** is picked in the source. On a laptop, OBS and the avatar must use the same graphics chip. Otherwise use Way B |
| OBS shows nothing (Way B) | Check for typing mistakes in **Input** and **Input Format**. Start Stream Avatar first, then click the source and press **Restart** |
| OBS shows a black box around the avatar | Way A: set **Composite mode** to **Default** |
| The avatar in OBS froze | The avatar window was closed. The app opens it again after a second or two. If it doesn't, close the black window and double-click `start.bat` |
| The mouth stays shut | Press **Match mouth and eyes**, or pick your microphone under **Lip sync** |
| Everything is slow | In the list **Quality**, pick **Low** |

More of these: [TROUBLESHOOTING.md](TROUBLESHOOTING.md). To start fresh, close the app and rename the folder `data`. The app makes a new one.

## Extra: let a laptop help

You can skip this. One computer is enough, and if its graphics card isn't busy, it is faster alone. It helps when a game or VRChat needs that graphics card. A laptop with an **NPU**, a chip made for this kind of work, suits it best.

Call the computer with OBS and the webcam the **main computer**.

**Once**

1. On the laptop, do [Part 1](#part-1-install-it-once).
2. On the main computer's control page, under **Other computers**, tick **Let my other computers join**. If Windows asks, allow it on **private networks**.
3. The page now shows a pairing code. Leave it open.
4. On the laptop, double-click `help-main-computer.bat`. Type the code and press Enter.

**You should see** `Lending: NPU` and `Connected.` on the laptop. On the main computer, under **Other computers**, the laptop is **in use** after a few seconds.

**Every day after that**

1. Plug the laptop in and leave its lid open.
2. Double-click `help-main-computer.bat` there. It needs no code any more.
3. To stop, close its black window.

**Or let it start by itself**

1. On the laptop, close the black window of `help-main-computer.bat` if it is open.
2. Double-click `help-at-sign-in.bat`. If it asks for a pairing code, take it from the main computer's control page.

**You should see** `Starts at sign-in:  yes` and `Main computer:      connected`. From then on, the laptop helps as soon as you sign in to Windows, with no window. It has to be on, awake and signed in; the screen may be locked. Double-click the same file to look, or type `off` there to turn it off.

If the laptop falls asleep or its Wi-Fi drops, the main computer does the work itself, and the avatar keeps moving.

**The page says that the laptop is not used?** Its Wi-Fi is most likely too slow at the moment. Laptops often move from the fast 6 GHz band to the slower 5 GHz one after they reconnect. In one test, a picture took 20 ms on 6 GHz and 33 ms on 5 GHz, and only the first was quick enough.

1. On the laptop, open Windows **Settings**, **Network & internet**, **Wi-Fi**, and open the properties of your network.
2. Look at **Network band**. If it says 5 GHz and your router has 6 GHz, go on.
3. Go back to **Network & internet** and open **Advanced network settings**. Next to **Wi-Fi**, press **Disable**, wait five seconds, and press **Enable**.
4. Look at **Network band** again.

A network cable is better than any Wi-Fi.

## Extra: with VRChat open too

The avatar in OBS doesn't need VRChat. You can still play VRChat at the same time, and let the same webcam move you there.

1. Do Parts 1 to 4 first, so that OBS works.
2. On the control page, in the list **My room**, pick **VRChat here, laptop tracks**. It also works without a laptop.
3. In VRChat, turn on OSC: open the Action Menu, then **Options**, **OSC**, **Enabled**.
4. Go on with [VRCHAT.md](VRCHAT.md). What VRChat can use depends on whether you wear a headset.

In OBS you then have two different pictures: the avatar from this app, and the VRChat game window if you add it.

To go back, press **Undo** under **Speed** right after, or start again from [Part 3](#part-3-make-it-move-with-you), step 4.

## What nobody has tried yet

This is an early version. These steps are checked against the app and its tests, but not by a person on a real Windows desktop:

- **Way A in OBS.** Spout2 has sent and received the right picture on a test computer, without OBS and without a real graphics card.
- **Way B in OBS on Windows.** It works in a real OBS on Linux.
- **Part 5 from start to finish**, with an avatar from a VRChat project.
- **A real webcam and microphone.** Tests use recorded and drawn video, and computer voices.
- **VRChat running at the same time.**

What has run on real computers: the tracking itself on an NPU, on Intel and on NVIDIA graphics, and a laptop's NPU helping a desktop over Wi-Fi, with a test video.
