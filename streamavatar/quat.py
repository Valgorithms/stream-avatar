"""Small quaternion and rotation helpers. Quaternions are x, y, z, w. Space is right-handed, +Y up."""
import math

import numpy as np

ID = np.array([0.0, 0.0, 0.0, 1.0])


def norm(v):
    """Length of one short vector. Much quicker than numpy's own for these sizes."""
    n = 0.0
    for x in v.tolist() if isinstance(v, np.ndarray) else v:
        n += x * x
    return math.sqrt(n)


def cross(a, b):
    ax, ay, az = a.tolist() if isinstance(a, np.ndarray) else a
    bx, by, bz = b.tolist() if isinstance(b, np.ndarray) else b
    return np.array((ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx))


def unit(v, fallback=None):
    n = norm(v)
    if n < 1e-9:
        return np.array(fallback if fallback is not None else (0.0, 1.0, 0.0), float)
    return np.asarray(v, float) / n


def mul(a, b):
    ax, ay, az, aw = a.tolist() if isinstance(a, np.ndarray) else a
    bx, by, bz, bw = b.tolist() if isinstance(b, np.ndarray) else b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def conj(q):
    return np.array([-q[0], -q[1], -q[2], q[3]])


def rot(q, v):
    v = np.asarray(v, float)
    if v.ndim == 1:
        x, y, z, w = q.tolist()
        a, b, c = v.tolist()
        tx, ty, tz = 2 * (y * c - z * b), 2 * (z * a - x * c), 2 * (x * b - y * a)
        return np.array((a + w * tx + y * tz - z * ty, b + w * ty + z * tx - x * tz, c + w * tz + x * ty - y * tx))
    u = q[:3]
    t = 2 * np.cross(u, v)
    return v + q[3] * t + np.cross(u, t)


def axis(ax, angle):
    s = math.sin(angle / 2)
    a = unit(ax)
    return np.array((a[0] * s, a[1] * s, a[2] * s, math.cos(angle / 2)))


def between(a, b):
    """Shortest rotation taking direction a to direction b."""
    a, b = unit(a), unit(b)
    d = float(a @ b)
    if d < -0.999999:
        p = cross(a, (1, 0, 0))
        if norm(p) < 1e-4:
            p = cross(a, (0, 1, 0))
        return axis(p, np.pi)
    c = cross(a, b)
    return unit(np.array([c[0], c[1], c[2], 1 + d]))


def from_matrix(m):
    t = float(m[0, 0] + m[1, 1] + m[2, 2])
    if t > 0:
        s = math.sqrt(t + 1) * 2
        q = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, s / 4]
    else:
        i = int(np.argmax(np.diag(m)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = np.sqrt(max(1e-12, 1 + m[i, i] - m[j, j] - m[k, k])) * 2
        q = [0, 0, 0, (m[k, j] - m[j, k]) / s]
        q[i], q[j], q[k] = s / 4, (m[j, i] + m[i, j]) / s, (m[k, i] + m[i, k]) / s
    return unit(np.array(q, float))


def to_matrix(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def align(rest_a, rest_b, a, b):
    """Rotation that takes rest_a exactly onto a, and rest_b as close to b as that allows."""
    def frame(p, s):
        p = unit(p)
        s = np.asarray(s, float) - p * float(np.dot(s, p))
        if norm(s) < 1e-6:
            s = cross(p, (0.123, 0.456, 0.789))
        s = unit(s)
        return np.array((p, s, cross(p, s))).T
    return from_matrix(frame(a, b) @ frame(rest_a, rest_b).T)


def slerp(a, b, t):
    d = float(np.dot(a, b))
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        return unit(a + (b - a) * t)
    th = math.acos(min(1.0, d))
    return (math.sin((1 - t) * th) * a + math.sin(t * th) * b) / math.sin(th)


def angle(q):
    return 2 * math.atan2(norm(q[:3]), abs(q[3]))


def scale(q, k, limit=None):
    """Take a fraction k of a rotation, optionally capped at limit radians."""
    if q[3] < 0:
        q = -q
    a = angle(q)
    if a < 1e-6:
        return ID.copy()
    n = a * k
    if limit is not None:
        n = min(n, limit)
    return axis(q[:3], n)


def twist(q, ax):
    """Split q = swing * twist, with the twist about ax. Returns (swing, twist)."""
    ax = unit(ax)
    p = ax * float(np.dot(q[:3], ax))
    t = np.array([p[0], p[1], p[2], q[3]])
    t = unit(t, ID) if norm(t) > 1e-6 else ID.copy()
    if t[3] < 0:
        t = -t
    return mul(q, conj(t)), t


def unity(q):
    """This space (right-handed, avatar faces +Z, its left is +X) to Unity (left-handed, its left is -X)."""
    return np.array([q[0], -q[1], -q[2], q[3]])


def unity_euler(q):
    """Unity Euler degrees (applied Z, then X, then Y) from a quaternion already in Unity space."""
    m = to_matrix(q)
    x = np.arcsin(np.clip(-m[1, 2], -1, 1))
    if abs(m[1, 2]) < 0.99999:
        y, z = np.arctan2(m[0, 2], m[2, 2]), np.arctan2(m[1, 0], m[1, 1])
    else:
        y, z = np.arctan2(-m[2, 0], m[0, 0]), 0.0
    return np.degrees([x, y, z])
