"""Pretend hardware, for trying the whole app with no camera, headset, second computer or VRChat.

A pretend person moves in a known way. A pretend webcam films them, a pretend SteamVR tracks them, a pretend laptop lends its
chip over a made-up network, and pretend copies of VRChat and OBS receive what the app sends. Everything the app does in
between is the real thing, so its result can be measured against the true movement.

What works here has still only been simulated. docs/SIMULATION.md lists what that can't tell you.
"""
NOTE = 'Measured on a pretend person with pretend devices. This says nothing about real hardware yet.'
WORLD = None  # the simulation that is running in this program: sources named "sim:front" and "sim:side" show its person
