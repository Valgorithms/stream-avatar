"""What Windows starts at sign-in after `autostart on`. See autostart.py."""
import os
import sys

sys.path[0] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the folder of the app, wherever Windows starts this
os.chdir(sys.path[0])

if __name__ == '__main__':
    from streamavatar.autostart import background
    background()
    os._exit(0)
