"""Finds the tracking models, downloading Google's official files once if they are missing."""
import os
import urllib.request
import zipfile

BASE = 'https://storage.googleapis.com/mediapipe-models/'
FILES = {
    'pose_lite': 'pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task',
    'pose_full': 'pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task',
    'pose_heavy': 'pose_landmarker/pose_landmarker_heavy/float16/latest/pose_landmarker_heavy.task',
    'hand': 'hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task',
    'face': 'face_landmarker/face_landmarker/float16/latest/face_landmarker.task',
}
WANT = {'pose_landmarks_detector.tflite', 'pose_detector.tflite', 'hand_landmarks_detector.tflite', 'face_landmarks_detector.tflite', 'face_blendshapes.tflite'}


def root():
    """Where everything is kept. Tracking models are shared; the rest belongs to a persona."""
    d = os.environ.get('STREAMAVATAR_HOME') or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
    os.makedirs(d, exist_ok=True)
    return d


def home():
    p = os.environ.get('STREAMAVATAR_PERSONA')
    if not p:
        return root()
    d = os.path.join(root(), 'personas', p)
    os.makedirs(d, exist_ok=True)
    return d


def path(kind, name):
    folder = os.path.join(os.environ.get('STREAMAVATAR_MODELS') or os.path.join(root(), 'models'), kind)
    f = os.path.join(folder, name)
    if not os.path.exists(f):
        fetch(kind, folder)
    return f


def fetch(kind, folder):
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, 'download.part')
    req = urllib.request.Request(BASE + FILES[kind], headers={'User-Agent': 'stream-avatar'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, 'wb') as o:
            while b := r.read(1 << 20):
                o.write(b)
    except OSError as e:
        raise RuntimeError(f'Could not download the {kind} tracking model from Google ({e}). Check the internet connection and start again.') from e
    with zipfile.ZipFile(tmp) as z:
        for n in z.namelist():
            if n in WANT:
                with open(os.path.join(folder, n), 'wb') as o:
                    o.write(z.read(n))
    os.remove(tmp)
