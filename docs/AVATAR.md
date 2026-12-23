# Your own avatar

Stream Avatar loads **VRM** files (0.x and 1.0). A VRChat avatar becomes one by exporting it from the Unity project you made it in.

## Check your project first

This reads the project and lists what will and won't come along: materials, PhysBones and their colliders, toggles, texture swaps, particles and add-ons. It changes nothing, and Unity can be closed.

```
.venv\Scripts\python -m streamavatar check-project "D:\VRChat\My avatar"
```

It can't see parts that are saved in Unity's binary form, and it can't judge looks. Compare the exported avatar with the original by eye.

## Export from your VRChat Creator Companion project

Work on a copy of the project, so the one you upload from stays as it is.

1. In the Creator Companion, back up or copy the project.
2. Add a VRM exporter to it. **SoulFlame VRM Exporter** is free, installs through the Creator Companion, and converts lilToon and Poiyomi materials, PhysBones and Modular Avatar parts. Its package list is `https://cucumberworks.github.io/vpm/index.json`.
3. Open the scene and set clothes and toggles the way you want to stream. Parts that are off may be left out of the file.
4. Export to VRM.
5. On the control page, put the file's path under **Avatar** and press **Load**.
6. Press **Match mouth and eyes**. It finds `vrc.v_aa` and similar shapes that the export did not connect.

What changes on the way:

| Part | In the VRM |
|---|---|
| Shape, bones, textures | the same |
| lilToon or Poiyomi | becomes VRM's own toon material: close, but not every effect |
| PhysBones | become VRM spring bones: they swing, but tune differently |
| Animator toggles, menus | not carried over; use `show` and `hide` for parts that are in the file ([MOVES.md](MOVES.md)) |
| Particles, audio, lights, custom shaders | not carried over |

### Clothes, hair and tails

- **Clothes with their own bones** follow the body once they are merged into it. Modular Avatar does that when the exporter runs it. Otherwise merge them first.
- **Skirts and long hair** need their colliders. Check them moving: sit, raise a leg, turn quickly.
- **Toggles**: export with every part you want to switch turned on. Then use `hide Kimono` and `show Kimono`. The control page and the Stream Deck list the names.
- **Many triangles** are fine. The 70,000 limit is VRChat's, not ours. See [PERFORMANCE.md](PERFORMANCE.md#big-avatars).

### Texture swaps

VRM has no way to swap a skin texture, so the app does it. Make a folder `data/skins/night`, put pictures in it, and name each after the material it goes on, such as `Body.png`. Then `skin night` puts them on and `skin off` takes them away.

If the exact look matters more than one program doing everything, use Warudo, VSeeFace or VNyan for the picture and let this app do the tracking: turn on the `vmc` output ([OBS.md](OBS.md#another-avatar-program)).

## An avatar you only have on VRChat

There is no permitted way to get it back from VRChat. Their terms bar other programs from taking data out, and tell creators to keep their own copies. This app does not try. If the avatar is yours, use the Unity project or a backup. If you bought it, use the files the seller gave you.

## More than one persona

`start.bat --persona mika` keeps a separate set of everything: settings, avatar, moves, voice samples, keys and Twitch sign-in. Nothing passes between personas. Each starts empty, except for the shared tracking models. To run two at once, give them different ports.

## Whose avatar

Only use avatars you may use this way. Bought avatars come with terms that say whether you may convert them or stream with them outside VRChat.

## The sample

The avatar shown at first is pixiv's `VRM1_Constraint_Twist_Sample`, which may be shared and changed.
