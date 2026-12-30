"""Picture quality of one clip, measured without AI: sharpness, hand shake, camera movement, light. One value per second."""
import subprocess
import numpy as np

FPS = 10
LONG = 960                  # long side of the frames we measure; smaller hides missed focus


def frames(ffmpeg, path, w, h):
    """Yield small grey frames, FPS per second, in the clip's own orientation. Decoded by the processor on purpose: on the Arc B570
    the automatic choice crashed and the working ones were slower."""
    scale = LONG / max(w, h)
    w, h = round(w * scale / 6) * 6, round(h * scale / 6) * 6
    p = subprocess.Popen([ffmpeg, '-v', 'error', '-nostdin', '-i', path, '-an', '-sn', '-dn', '-vf',
                          f'fps={FPS},scale={w}:{h}:flags=area,format=gray', '-f', 'rawvideo', '-'],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=w * h * 4)
    try:
        while len(b := p.stdout.read(w * h)) == w * h:
            yield np.frombuffer(b, np.uint8).reshape(h, w)
    finally:
        p.kill()
        p.wait()


def sharpness(g):
    """Fine detail against contrast in the sharpest parts of the picture, so a blurred background does not count as a mistake."""
    g = g.astype(np.float32)
    lap = 4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    h, w = lap.shape[0] // 6 * 6, lap.shape[1] // 6 * 6
    tiles = lambda a: a[:h, :w].reshape(6, h // 6, 6, w // 6).var(axis=(1, 3)).ravel()
    detail, contrast = tiles(lap), tiles(g[1:-1, 1:-1])
    ok = contrast > 25                                   # flat tiles (sky, wall) say nothing about focus
    return float(np.percentile(detail[ok] / contrast[ok], 85)) if ok.sum() >= 3 else None


class Shift:
    """How far the whole picture moved since the last frame (phase correlation), in percent of its long side."""

    def __init__(self):
        self.last = None

    def __call__(self, g):
        h, w = g.shape[0] // 3, g.shape[1] // 3
        s = g[:h * 3, :w * 3].reshape(h, 3, w, 3).mean(axis=(1, 3), dtype=np.float32)
        f = np.fft.rfft2((s - s.mean()) * np.outer(np.hanning(h), np.hanning(w)))
        last, self.last = self.last, f
        if last is None:
            return 0., 0., 1.
        c = f * last.conj()
        r = np.fft.irfft2(c / (np.abs(c) + 1e-6), s=(h, w))
        y, x = np.unravel_index(r.argmax(), r.shape)

        def fine(a, b, c):
            d = a - 2 * b + c
            return 0. if abs(d) < 1e-9 else float(np.clip(.5 * (a - c) / d, -.5, .5))
        dy = (y if y < h / 2 else y - h) + fine(r[y - 1, x], r[y, x], r[(y + 1) % h, x])
        dx = (x if x < w / 2 else x - w) + fine(r[y, x - 1], r[y, x], r[y, (x + 1) % w])
        k = 100 / max(h, w)
        return dx * k, dy * k, float(r[y, x])


def measure(ffmpeg, path, w, h):
    sharp, light, dark, white, moves, shift = [], [], [], [], [], Shift()
    for i, g in enumerate(frames(ffmpeg, path, w, h)):
        moves.append(shift(g))
        if i % 5 == 0:
            sharp.append(sharpness(g))
            light.append(g.mean())
            dark.append((g < 12).mean())
            white.append((g > 250).mean())
    if not moves:
        return None
    m = np.array(moves)
    m[m[:, 2] < .03, :2] = 0                             # no clear match (cut, blank picture): not a camera movement
    k = np.ones(7) / 7
    pad = np.pad(m[:, :2], ((3, 3), (0, 0)), 'edge')
    calm = np.stack([np.convolve(pad[:, a], k, 'valid') for a in (0, 1)], 1)     # the wanted movement
    jit = np.hypot(*(m[:, :2] - calm).T)
    out = []
    for s in range((len(m) + FPS // 2) // FPS or 1):
        a, b = s * FPS, (s + 1) * FPS
        q = [v for v in sharp[s * 2:s * 2 + 2] if v is not None]
        mv = calm[a:b].mean(0) * FPS if len(calm[a:b]) else (0, 0)
        out.append(dict(sharp=round(float(np.mean(q)), 4) if q else None,
                        shake=round(float(np.sqrt((jit[a:b] ** 2).mean())), 3) if len(jit[a:b]) else 0.,
                        move=[round(float(v), 1) for v in mv],
                        light=round(float(np.mean(light[s * 2:s * 2 + 2] or light[-1:]))),
                        dark=round(float(np.mean(dark[s * 2:s * 2 + 2] or dark[-1:])), 2),
                        white=round(float(np.mean(white[s * 2:s * 2 + 2] or white[-1:])), 2)))
    return out


# Set with 34 parts that an editor really used: a walking selfie shakes 2 to 3 all the time and is fine, a jolt stands out from its own clip.
LIMIT = dict(shake=1.2, shake_rel=1.8, soft_abs=.012, soft_rel=.25, dark=.75, white=.35)


def faults(sec, best, usual):
    f = []
    if sec['sharp'] is not None and (sec['sharp'] < LIMIT['soft_abs'] or sec['sharp'] < LIMIT['soft_rel'] * best):
        f.append('soft')
    if sec['shake'] > max(LIMIT['shake'], LIMIT['shake_rel'] * usual):
        f.append('shaky')
    if sec['dark'] > LIMIT['dark']:
        f.append('dark')
    if sec['white'] > LIMIT['white']:
        f.append('blown out')
    return f


def ranges(secs, length):
    """-> clean [[from, to]], marked [[from, to, 'why']]. A clean part lasts at least 2 seconds. A mark is a fact, not a verdict."""
    known = [s['sharp'] for s in secs if s['sharp'] is not None]
    best = float(np.percentile(known, 90)) if known else 0
    usual = float(np.median([s['shake'] for s in secs])) if secs else 0
    good, bad = [], []
    for i, s in enumerate(secs):
        a, b = i, min(i + 1, length) if i < len(secs) - 1 else length
        why = ' + '.join(faults(s, best, usual))
        if why:
            if bad and bad[-1][1] == a and bad[-1][2] == why:
                bad[-1][1] = b
            else:
                bad.append([a, b, why])
        elif good and good[-1][1] == a:
            good[-1][1] = b
        else:
            good.append([a, b])
    return [[a, round(b, 1)] for a, b in good if b - a >= 2], [[a, round(b, 1), y] for a, b, y in bad]


def camera(secs):
    """One word for the camera: still, handheld, moving (with its main direction)."""
    if np.median([s['shake'] for s in secs]) > LIMIT['shake']:
        return 'shakes all the time (walking or running)'
    mv = np.array([s['move'] for s in secs])
    speed = np.hypot(*mv.T)
    if (speed > 3).mean() > .4:
        x, y = np.median(mv[speed > 3], axis=0)
        if abs(x) > 1.5 * abs(y):
            return 'moves right' if x < 0 else 'moves left'
        if abs(y) > 1.5 * abs(x):
            return 'moves down' if y < 0 else 'moves up'
        return 'moves'
    return 'still' if np.median([s['shake'] for s in secs]) < .05 and speed.max(initial=0) < 1.5 else 'handheld'


def locked(secs, length):
    """Parts of at least 3 seconds where the camera does not move at all: good for graphics, masks, freeze frames, time jumps."""
    out = []
    for i, s in enumerate(secs):
        if s['shake'] < .05 and np.hypot(*s['move']) < .6:
            if out and out[-1][1] == i:
                out[-1][1] = i + 1
            else:
                out.append([i, i + 1])
    return [[a, round(min(b, length), 1)] for a, b in out if b - a >= 3]
