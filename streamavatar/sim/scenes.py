"""The situations that can be played, and what the app has to manage in each.

settings: on top of the ones in use. camera: see webcam.py. devices: {body part: maker}. timeline: [(second, what, who, value)].
expect: {measurement: (least, most)}, for a computer that keeps up; None is no limit.
"""
from ..presets import PLACE

QUEST = {'head': 'meta', 'leftHand': 'meta', 'rightHand': 'meta'}
LEGS = {'hips': 'virtual desktop', 'leftFoot': 'virtual desktop', 'rightFoot': 'virtual desktop'}
VIVE = {'hips': 'vive', 'leftFoot': 'vive', 'rightFoot': 'vive'}
VRCHAT = {'outputs': {'vrchat': {'on': True, 'trackers': True, 'align': 'stream'}}}
# The preset as it is, but for two things: the pretend laptop brings its own link, and both computers share one processor here, so its limit would count the laptop's work too.
VRCHAT_AND_LAPTOP = {**{k: v for k, v in PLACE['vrchat_and_laptop'][1].items() if k not in ('link', 'limits')}, 'limits': {'adjust': True, 'gpu_percent': 85}, **VRCHAT}
VR = {'hybrid': {'on': True}}
# A jump is a turn of 14 degrees or more from one picture to the next that the person didn't make. A few come with any camera.
CALM = {'result.jumps': (None, 12), 'result.biggest_jump_degrees': (None, 45)}
ROUGH = {'result.jumps': (None, 25), 'result.biggest_jump_degrees': (None, 60)}
CAM = {'result.all_degrees_off': (None, 14), **CALM}


def scene(doc, seconds=20, settings=None, camera=None, devices=None, timeline=(), laptop=None, expect=None, sources=('sim:front',), settle=4, draw=False):
    return {'doc': doc, 'seconds': seconds, 'settings': settings or {}, 'camera': camera or {}, 'devices': devices, 'timeline': list(timeline), 'laptop': laptop, 'expect': expect or {}, 'sources': list(sources), 'settle': settle, 'draw': draw}


SCENES = {
    # ---- webcams
    'webcam': scene('One good webcam, whole body in view.', expect=CAM),
    'dark_room': scene('A webcam in a dim room: dark, grainy, smeared and slow.', camera={'light': 0.3, 'noise': 6, 'smear': 0.6, 'fps': 15, 'jpeg': 60}, expect={'result.all_degrees_off': (None, 18), **ROUGH}),
    'blurry': scene('An old webcam: small picture, out of focus, badly compressed.', camera={'width': 320, 'blur': 3, 'focus_hunting': True, 'jpeg': 25}, expect={'result.all_degrees_off': (None, 18), **ROUGH}),
    'stutter': scene('A webcam that loses a third of its pictures and stands still for a second now and then.', camera={'drop': 0.35, 'freeze': 1.0}, expect={'result.all_degrees_off': (None, 18)}),
    'desk': scene('Sitting behind a desk, so the camera sees no legs, and an arm goes out of view for a while.', camera={'hide': ['legs']},
                  timeline=[(9, 'camera', None, {'hide': ['legs', 'rightArm']}), (15, 'camera', None, {'hide': ['legs']})], expect={'result.degrees_off.head': (None, 20), 'result.degrees_off.left arm': (None, 20), **ROUGH}),
    'unplugged': scene('The webcam is pulled out and put back, and the person walks out and in.', seconds=26, timeline=[(7, 'unplug', None, None), (11, 'plug_in', None, None), (18, 'camera', None, {'hide': ['person']}), (21, 'camera', None, {'hide': []})],
                       expect={'end.all_degrees_off': (None, 16), **ROUGH}),
    'two_webcams': scene('Two webcams that see the person from two sides. One is unplugged halfway.', seconds=24, sources=('sim:front', 'sim:side'), timeline=[(16, 'unplug', 'sim:side', None)], expect={'result.all_degrees_off': (None, 15), **ROUGH}),
    # ---- headset, controllers and trackers
    'quest': scene('A Quest 3 through Virtual Desktop, with its guessed legs, beside the webcam. The camera should win the legs.', seconds=24, settings=VR, devices={**QUEST, **LEGS}, settle=8,
                   expect={'result.degrees_off.head': (None, 6), 'result.degrees_off.legs': (None, 16), 'result.degrees_off.left arm': (None, 16), 'result.degrees_off.right arm': (None, 16), **CALM, 'lined_up.after_seconds': (None, 14), 'result.headset_space.off_cm': (None, 15), 'result.headset_space.turned_degrees': (None, 8)}),
    'trackers': scene('A headset, controllers, and real trackers on hips and feet, with VRChat listening. Nothing may reach VRChat twice.', seconds=24, settings={**VR, 'outputs': {'vrchat': {'on': True, 'trackers': True, 'elbows': True, 'align': 'stream'}}}, devices={**QUEST, **VIVE}, settle=8,
                      expect={'result.degrees_off.head': (None, 6), **CALM, 'vrchat.sent_twice': (0, 0), 'vrchat.unreadable': (0, 0)}),
    'come_and_go': scene('Devices leave and come back while it runs: a controller is put down and picked up, the headset comes off, a tracker\'s battery dies, and hands take over from controllers.', seconds=44, settings=VR, devices={**QUEST, 'hips': 'vive'}, settle=8,
                         timeline=[(12, 'put_down', 'leftHand', None), (18, 'pick_up', 'leftHand', None), (22, 'put_down', 'head', None), (22, 'put_down', 'rightHand', None), (28, 'pick_up', 'head', None), (28, 'pick_up', 'rightHand', None), (33, 'leave', 'hips', None), (37, 'hands', 'leftHand', None), (40, 'join', 'hips', None)],
                         expect={**ROUGH, 'end.degrees_off.head': (None, 8)}),
    'bad_tracker': scene('One tracker slides down the leg and another drifts, while everything else is right. They must not pull the rest off.', seconds=36, settings=VR, devices={**QUEST, **VIVE}, settle=8,
                         timeline=[(14, 'slip', 'leftFoot', 0.3), (14, 'drift', 'hips', 1.5)], expect={'end.degrees_off.head': (None, 8), 'end.degrees_off.left arm': (None, 20), 'end.headset_space.turned_degrees': (None, 10)}),
    'steamvr_restarts': scene('SteamVR closes and comes back. The webcam carries on alone in between.', seconds=36, settings=VR, devices=QUEST, settle=8, timeline=[(12, 'steamvr_quits', None, None), (18, 'steamvr_starts', None, None)],
                              expect={**ROUGH, 'end.degrees_off.head': (None, 8)}),
    'no_camera': scene('Only a headset, controllers and three trackers.', settings=VR, devices={**QUEST, **VIVE}, sources=(), settle=8, expect={'result.degrees_off.head': (None, 8), 'result.degrees_off.body': (None, 12), **CALM}),
    # ---- the other end
    'vrchat': scene('VRChat in a headset, with the body from the webcam over OSC.', settings=VRCHAT, expect={**CAM, 'vrchat.unreadable': (0, 0), 'vrchat.sent_twice': (0, 0), 'vrchat.parts': (6, 8), 'vrchat.worst_part_cm': (None, 25), 'vrchat.longest_pause_ms': (None, 1500), 'vrchat.after.still_walking': (0, 0)}),
    'vrchat_desktop': scene('VRChat on desktop: walking and the face only.', settings={'outputs': {'vrchat': {'on': True, 'trackers': False, 'walk': True, 'face': True}}}, expect={'vrchat.unreadable': (0, 0), 'vrchat.face': (1, 1), 'vrchat.parts': (0, 0), 'vrchat.after.still_walking': (0, 0)}),
    'vrchat_fingers': scene('VRChat with finger tracking over OSC avatar parameters.', settings={'outputs': {'vrchat': {'on': True, 'trackers': False, 'fingers': True}}},
                            expect={'vrchat.unreadable': (0, 0), 'vrchat.fingers': (1, 1), 'vrchat.fingers_enabled': (1, 1), 'vrchat.parts': (0, 0), 'vrchat.after.fingers_enabled': (0, 0)}),
    'steamvr_trackers': scene('Trackers made by the app in SteamVR, next to a real headset. They land in the headset\'s own space, and the app never reads them back.', seconds=24, settings={**VR, 'outputs': {'steamvr': {'on': True}}}, devices=QUEST, settle=8,
                              expect={'steamvr.unreadable': (0, 0), 'steamvr.sent_twice': (0, 0), 'steamvr.worst_part_cm': (None, 28), 'steamvr.needs_a_room_matrix': (0, 0), 'devices_read': (3, 3), **CALM}),
    'obs': scene('The avatar drawn and sent to OBS, as a raw stream and, on Windows with a graphics card, Spout2.', seconds=16, draw=True, settings={'outputs': {'raw': {'on': True}, 'spout': {'on': True}}, 'width': 640, 'height': 360}, expect={'obs.frames': (20, None), 'obs.see_through_percent': (20, 99)}),
    # ---- a second computer
    'laptop': scene('A laptop lends its chip over good Wi-Fi. It falls asleep and wakes up again.', seconds=34, laptop='good_wifi', timeline=[(17, 'laptop', None, 'sleep'), (24, 'laptop', None, 'wake')],
                    expect={'result.all_degrees_off': (None, 14), 'laptop.pictures_done_there': (20, None), **ROUGH, 'result.longest_pause_ms': (None, 900)}),
    'laptop_bad_wifi': scene('The Wi-Fi to the laptop turns bad, then the connection breaks and comes back.', seconds=34, laptop='good_wifi', timeline=[(14, 'laptop', None, 'terrible_wifi'), (22, 'laptop', None, 'cut'), (26, 'laptop', None, 'plug_in'), (26, 'laptop', None, 'good_wifi')],
                             expect={'result.all_degrees_off': (None, 14), **ROUGH, 'result.longest_pause_ms': (None, 1200)}),
    'vrchat_and_laptop': scene('The preset of that name: a webcam and VRChat here, and tracking on a laptop. The Wi-Fi gets poor for a while, the laptop falls asleep and wakes up, and the person walks out.', seconds=46, settings=VRCHAT_AND_LAPTOP, laptop='good_wifi',
                               timeline=[(14, 'laptop', None, 'poor_wifi'), (20, 'laptop', None, 'good_wifi'), (24, 'laptop', None, 'sleep'), (31, 'laptop', None, 'wake'), (42, 'camera', None, {'hide': ['person']})],
                               expect={'result.all_degrees_off': (None, 14), **ROUGH, 'laptop.pictures_done_there': (20, None), 'vrchat.unreadable': (0, 0), 'vrchat.sent_twice': (0, 0), 'vrchat.parts': (6, 8), 'vrchat.worst_part_cm': (None, 25), 'vrchat.after.still_walking': (0, 0)}),
    # ---- everything
    'everything': scene('A dim webcam, a Quest 3 with guessed legs, a laptop over Wi-Fi, and both VRChat and SteamVR listening.', seconds=40, settings={**VR, 'outputs': {'vrchat': {'on': True}, 'steamvr': {'on': True}}}, camera={'light': 0.4, 'noise': 4, 'jpeg': 60}, devices={**QUEST, **LEGS}, laptop='good_wifi', settle=10,
                        timeline=[(16, 'put_down', 'leftHand', None), (22, 'pick_up', 'leftHand', None), (24, 'laptop', None, 'sleep'), (30, 'laptop', None, 'wake'), (32, 'camera', None, {'hide': ['rightArm']})],
                        expect={'result.degrees_off.head': (None, 8), **ROUGH, 'vrchat.unreadable': (0, 0), 'vrchat.sent_twice': (0, 0), 'steamvr.unreadable': (0, 0), 'steamvr.sent_twice': (0, 0)}),
}
