# Twitch chat

Viewers can trigger moves with chat words, channel points, bits, subs, follows and raids. They can only pick from the list you make. What they type is never run, shown or spoken.

Tested against a stand-in that follows Twitch's documentation, not yet against Twitch.

## Set it up

1. Sign in at [dev.twitch.tv/console/apps](https://dev.twitch.tv/console/apps) and register an application. Any name. OAuth Redirect URL: `http://localhost`. Client Type: **Public**.
2. Copy its Client ID into **Twitch chat** on the control page. There is no secret to copy.
3. Add actions and press **Save actions**.
4. Tick **Let viewers play the actions below**, and press **Sign in to Twitch**. Open the link, check that it shows the same code, and allow it.

The app asks only for what your actions need: reading chat, and channel points, bits, subs or followers when an action uses them. The sign-in is kept in Windows' credential store. Changing the kinds of action may need a new sign-in.

## Actions

| Field | Meaning |
|---|---|
| When | a chat word, a channel point reward, bits, a sub, a follow or a raid |
| Word or reward name | `!wave`, or the reward's name exactly as on Twitch; capitals don't matter |
| What to play | any [move](MOVES.md), except `stop`, `strength`, `param` and `subtitles` |
| Who may | everyone, subs and up, VIPs and mods, or mods |
| Every | seconds before the action can run again; mods skip this |
| At least | bits, or raid viewers. The biggest that fits is played |

The same person can play one action each 15 seconds (`chat.person_seconds`), five may wait (`chat.queue`), and messages from other channels in a shared chat are ignored.

**Pause** stops chat actions and clears the waiting ones. **Stop AI control** and the Stream Deck's long **Stop** shut chat out too.
