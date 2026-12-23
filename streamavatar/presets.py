"""Ready-made groups of ordinary settings. Every one of them can be changed afterwards, and a preset can be undone."""

POWER = {
    'low': ('For an old laptop, or to leave the most room for a game.', {
        'width': 960, 'height': 540, 'fps': 30, 'tracking': {'model': 'lite', 'track_fps': 20, 'smoothing': 1.2}}),
    'balanced': ('Good tracking for most computers.', {
        'width': 1280, 'height': 720, 'fps': 60, 'tracking': {'model': 'full', 'track_fps': 30, 'smoothing': 1.0}}),
    'high': ('For a strong desktop: a sharper picture and faster tracking, if the camera gives more than 30 pictures a second.', {
        'width': 1920, 'height': 1080, 'fps': 60, 'tracking': {'model': 'full', 'track_fps': 60, 'smoothing': 1.0}}),
}
PLACE = {
    'desk': ('Sitting at a desk, legs out of view.', {'framing': 'half', 'tracking': {'lower_body': 'sit', 'hands': True, 'face': True, 'deadzone': {'legs': 2.0}}}),
    'standing': ('Standing with room to move, whole body in view.', {'framing': 'full', 'tracking': {'lower_body': 'auto', 'deadzone': {'legs': 1.0}}}),
    'small_room': ('Close to the camera, feet often cut off.', {'framing': 'full', 'tracking': {'lower_body': 'stand', 'deadzone': {'legs': 1.6}}}),
    'low_light': ('A dim room or a noisy camera: steadier, a little slower.', {'tracking': {'brighten': True, 'smoothing': 1.8, 'deadzone': {'head': 1.6, 'arms': 1.6, 'legs': 2.0}}}),
    'several_people': ('Other people walk through the picture: stay with the one being tracked.', {'tracking': {'people': 'hold'}}),
    'wireless': ('Cameras or screens over Wi-Fi.', {'link': {'screen_mbps': 10}}),
    'game_beside': ('A game or VRChat runs on the same computer.', {'fps': 30, 'limits': {'adjust': True, 'cpu_percent': 15, 'gpu_percent': 85}}),
    'headset_and_camera': ('A Quest or other headset through SteamVR leads, and the camera fills in what it can\'t see, such as your legs. See docs/HYBRID.md.', {
        'hybrid': {'on': True, 'prefer': {p: 'auto' for p in ('torso', 'head', 'leftArm', 'rightArm', 'legs', 'leftFingers', 'rightFingers')}}, 'tracking': {'lower_body': 'auto', 'track_fps': 30}}),
    'vrchat_and_laptop': ('Webcam and VRChat on this computer, and tracking on a laptop\'s NPU. The graphics card stays free for VRChat. See docs/VRCHAT_AND_LAPTOP.md.', {
        'link': {'on': True}, 'fps': 30, 'tracking': {'device': 'auto', 'model': 'full', 'track_fps': 30}, 'limits': {'adjust': True, 'cpu_percent': 15, 'gpu_percent': 85}, 'outputs': {'vrchat': {'on': True}}}),
}
BODY = {
    'seated': ('Sitting or using a wheelchair: legs rest, and nothing asks you to walk.', {'tracking': {'lower_body': 'sit', 'deadzone': {'legs': 3.0}}, 'outputs': {'vrchat': {'walk': False}}}),
    'small_movements': ('Turns small movements into bigger ones.', {'tracking': {'smoothing': 1.4, 'strength': {'head': 1.6, 'torso': 1.6, 'leftArm': 1.7, 'rightArm': 1.7}}}),
    'head_and_face_only': ('Arms and legs hold a relaxed pose.', {'tracking': {'hands': False, 'lower_body': 'stand', 'strength': {'leftArm': 0.0, 'rightArm': 0.0, 'legs': 0.0}}}),
    'full_strength': ('Every body part as tracked.', {'tracking': {'strength': {'head': 1.0, 'torso': 1.0, 'leftArm': 1.0, 'rightArm': 1.0, 'legs': 1.0}}}),
}
ALL = {**POWER, **PLACE, **BODY}


def describe():
    return {g: {k: {'about': v[0], 'settings': v[1]} for k, v in d.items()} for g, d in (('power', POWER), ('place', PLACE), ('body', BODY))}


def measure(metrics, device):
    """Which power preset fits this computer, from a two second test. Returns (name, milliseconds for one whole picture)."""
    import os

    from . import models, runtime
    parts = (('pose_full', 'pose_landmarks_detector.tflite', [0, 1, 3, 4], 1), ('hand', 'hand_landmarks_detector.tflite', None, 2), ('face', 'face_landmarks_detector.tflite', None, 1))
    ms = sum(runtime.Model(models.path(k, f), keep, device).time(12)[0] * n for k, f, keep, n in parts) + 6
    cores = os.cpu_count() or 1
    name = 'low' if ms > 45 or cores <= 2 else 'high' if ms < 16 and cores >= 12 else 'balanced'
    metrics.event('info', f'Settings picked for this computer: {name} (one picture takes about {ms:.0f} ms to track).')
    return name, round(ms, 1)
