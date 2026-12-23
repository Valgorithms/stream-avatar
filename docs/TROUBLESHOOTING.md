# When something doesn't work

The control page lists problems it finds, with what to do. `start.bat 0 --check` tests a camera and prints the same.

| What you see | Try |
|---|---|
| Camera 0 did not open | Close other programs that use the camera. Try `1` or `2`. In Windows: Settings, Privacy, Camera, allow desktop apps |
| No answer from that address | Check that the phone or camera is on the same network, and open the address in VLC |
| Something answered, but it is not video | The address is the camera's web page. Look for its stream address |
| Nobody is found | Show head and shoulders, face the camera, add light |
| The avatar shakes | Add light, use the `low_light` preset, or raise `tracking.smoothing` |
| The avatar slides or leans | Stand in the middle and press **Recenter me** |
| The mouth doesn't move | Press **Match mouth and eyes**. For a face under 50 pixels wide, use a microphone |
| OBS shows nothing with Spout2 | Same graphics card for both programs ([OBS.md](OBS.md)). Try the raw stream |
| OBS shows a black box around the avatar | Change the Spout2 source's composite mode, and leave `background` empty |
| Tracking doesn't run on the chip you want | **Tracking runs on** under **Speed** says why. Update that chip's driver, then run `python -m streamavatar bench` to see each model on it |
| The picture stutters | Look at **Speed** on the control page. Pick the `low` preset, or set a limit |
| No Edge or Chrome found | Install one, or set the `STREAMAVATAR_BROWSER` variable to its path |
| Port 8765 is in use | The app is already running, or set another `port` |
| Setup fails at pip | Check the internet connection. Company networks may block it |
| The phone can't open its page | Allow Python on private networks in Windows Firewall. Both devices must be on the same Wi-Fi, and guest networks often keep devices apart |
| Other computers can't find this one | Give the address with `--host`, and check the firewall |
| VRChat ignores the trackers | OSC must be on, and trackers work in VR only ([VRCHAT.md](VRCHAT.md)) |

Start fresh: close the app and rename the `data` folder. It is made again.

To ask for help, use the `save_report` call or an AI with the `settings` level. The file it writes holds no pictures, sound, addresses or codes.
