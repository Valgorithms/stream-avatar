"""Focused tests for hand occlusion decay hold, confidence weighting, and DIP/PIP coupling."""
import numpy as np
import pytest

from streamavatar import quat as Q
from streamavatar.detect import Body, Hand
from streamavatar.motion import curl, relaxed
from streamavatar.solve import FLIP, Solver


def _body():
    b = Body()
    w = np.zeros((33, 3), np.float32)
    # Standing T-pose in solver space (y up, +x left, +z forward), then flipped to camera space.
    w[0] = (0.0, 0.72, 0.08)
    w[2] = (0.03, 0.74, 0.06)
    w[5] = (-0.03, 0.74, 0.06)
    w[7] = (0.08, 0.73, 0.0)
    w[8] = (-0.08, 0.73, 0.0)
    w[11] = (0.18, 0.50, 0.0)
    w[12] = (-0.18, 0.50, 0.0)
    w[13] = (0.45, 0.50, 0.0)
    w[14] = (-0.45, 0.50, 0.0)
    w[15] = (0.70, 0.50, 0.0)
    w[16] = (-0.70, 0.50, 0.0)
    w[17] = (0.76, 0.50, -0.02)
    w[18] = (-0.76, 0.50, -0.02)
    w[19] = (0.76, 0.50, 0.02)
    w[20] = (-0.76, 0.50, 0.02)
    w[23] = (0.10, 0.0, 0.0)
    w[24] = (-0.10, 0.0, 0.0)
    w[25] = (0.10, -0.42, 0.0)
    w[26] = (-0.10, -0.42, 0.0)
    w[27] = (0.10, -0.84, 0.0)
    w[28] = (-0.10, -0.84, 0.0)
    w[29] = (0.10, -0.88, -0.04)
    w[30] = (-0.10, -0.88, -0.04)
    w[31] = (0.10, -0.88, 0.14)
    w[32] = (-0.10, -0.88, 0.14)
    b.world = (w * FLIP).astype(np.float32)
    b.pix = np.zeros((33, 3), np.float32)
    b.pix[:, 0] = 320.0 + b.world[:, 0] * 250.0
    b.pix[:, 1] = 240.0 + b.world[:, 1] * 250.0
    b.vis = np.ones(33, np.float32)
    b.score = 0.99
    return b


def _left_hand(mcp=0.0, pip=0.0, dip=0.0, score=0.95, index_override=None):
    """Build a left hand in camera space with fingers extending along +X and curling toward -Y."""
    p = np.zeros((21, 3), np.float32)
    p[0] = (0.0, 0.0, 0.0)
    # Thumb
    p[1] = (0.025, -0.01, 0.025)
    p[2] = (0.045, -0.018, 0.042)
    p[3] = (0.062, -0.025, 0.055)
    p[4] = (0.078, -0.032, 0.066)
    # Index, Middle, Ring, Little
    bases = [(0.085, 0.0, 0.025), (0.090, 0.0, 0.008), (0.084, 0.0, -0.009), (0.075, 0.0, -0.025)]
    lengths = (0.04, 0.03, 0.022)
    for idx, base in enumerate(bases):
        fm, fp, fd = index_override if (idx == 0 and index_override is not None) else (mcp, pip, dip)
        cur = np.array(base, dtype=np.float32)
        p[5 + 4 * idx] = cur
        ang = 0.0
        for seg_i, (delta, L) in enumerate(zip((fm, fp, fd), lengths)):
            ang += delta
            cur = cur + np.array([L * np.cos(ang), -L * np.sin(ang), 0.0], dtype=np.float32)
            p[6 + 4 * idx + seg_i] = cur
    h = Hand()
    h.world = (p * FLIP).astype(np.float32)
    h.pix = np.zeros((21, 2), np.float32)
    h.score = float(score)
    return h


def _angle_between(q1, q2):
    return Q.angle(Q.mul(Q.conj(q1), q2))


def test_finger_occlusion_holds_and_decays_gently():
    s = Solver(smoothing=0.5)
    b = _body()
    fist = _left_hand(mcp=1.1, pip=1.3, dip=0.9, score=0.95)
    m_last = None
    for i in range(10):
        m_last = s.solve(1.0 + i * 0.033, (640, 480), b, {'left': fist})
    t0 = 1.0 + 9 * 0.033
    assert m_last.live['leftFingers'] == 1.0
    c_before = curl(m_last, 'left', 'Index')
    q_before = m_last.bones['leftIndexProximal'].copy()
    assert c_before > 0.7

    # Brief drop (age = 0.05s <= FINGER_HOLD_FLAT): holds steady without flicker.
    m_flat = s.solve(t0 + 0.05, (640, 480), b, {})
    assert m_flat.live['leftFingers'] >= 0.5
    assert curl(m_flat, 'left', 'Index') == pytest.approx(c_before, abs=0.01)

    # Longer occlusion decays monotonically toward relaxed pose.
    m_mid = s.solve(t0 + 0.25, (640, 480), b, {})
    m_late = s.solve(t0 + 0.40, (640, 480), b, {})
    assert m_mid.live['leftFingers'] >= 0.5 and m_late.live['leftFingers'] >= 0.5
    rel_q = relaxed('leftIndexProximal')
    d0 = _angle_between(q_before, rel_q)
    d1 = _angle_between(m_mid.bones['leftIndexProximal'], rel_q)
    d2 = _angle_between(m_late.bones['leftIndexProximal'], rel_q)
    assert d0 > d1 > d2

    # Beyond FINGER_HOLD (0.45s): releases cleanly and clears cache.
    m_gone = s.solve(t0 + 0.55, (640, 480), b, {})
    assert m_gone.live.get('leftFingers', 0.0) == 0.0
    assert 'left' not in s.last_fingers

    # Gate closed properly during absence: weak score < 0.7 must NOT re-open it.
    m_weak = s.solve(t0 + 0.60, (640, 480), b, {'left': _left_hand(score=0.45)})
    assert m_weak.live.get('leftFingers', 0.0) == 0.0


def test_finger_confidence_weighting_damps_low_score_jitter():
    b = _body()
    open_hand = _left_hand(mcp=0.0, pip=0.0, dip=0.0, score=0.95)
    low_jump = _left_hand(mcp=1.2, pip=1.2, dip=0.8, score=0.50)
    high_jump = _left_hand(mcp=1.2, pip=1.2, dip=0.8, score=0.98)

    s_low, s_high = Solver(smoothing=1.0), Solver(smoothing=1.0)
    for i in range(7):
        t = 1.0 + i * 0.033
        s_low.solve(t, (640, 480), b, {'left': open_hand})
        s_high.solve(t, (640, 480), b, {'left': open_hand})

    t_jump = 1.0 + 7 * 0.033
    m_low = s_low.solve(t_jump, (640, 480), b, {'left': low_jump})
    m_high = s_high.solve(t_jump, (640, 480), b, {'left': high_jump})
    assert m_low.live['leftFingers'] == 1.0 and m_high.live['leftFingers'] == 1.0
    assert curl(m_low, 'left', 'Index') < curl(m_high, 'left', 'Index')


def test_anatomical_dip_pip_coupling():
    b = _body()

    # High-confidence realistic fist keeps measured DIP angle.
    s_hi = Solver(smoothing=0.2)
    real_fist = _left_hand(index_override=(0.8, 1.4, 0.95), score=0.98)
    m_hi = None
    for i in range(15):
        m_hi = s_hi.solve(1.0 + i * 0.033, (640, 480), b, {'left': real_fist})
    assert Q.angle(m_hi.bones['leftIndexDistal']) == pytest.approx(0.95, abs=0.05)

    # Low-confidence inconsistent tip pulls DIP down toward ~0.67 * PIP.
    s_lo = Solver(smoothing=0.2)
    noisy = _left_hand(index_override=(0.1, 0.10, 1.35), score=0.50)
    s_lo.solve(1.0, (640, 480), b, {'left': _left_hand(index_override=(0.1, 0.10, 1.35), score=0.95)})  # open gate
    m_lo = None
    for i in range(1, 15):
        m_lo = s_lo.solve(1.0 + i * 0.033, (640, 480), b, {'left': noisy})
    assert Q.angle(m_lo.bones['leftIndexDistal']) < 0.60
