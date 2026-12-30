"""Subtitle files (.srt) for clips where somebody clearly talks to the viewer."""
import re

LINE, LINES = 42, 2                                      # characters in a line, lines at once


def talking_head(r):
    """The picture AI saw a person talking to the camera (or an edited video with people), and speech fills a good part of the clip."""
    look, speech, length = r.get('look') or [], r.get('speech') or [], (r.get('info') or {}).get('length', 0)
    if not look or not length or sum(b - a for a, b, _ in speech) < .35 * length:
        return False
    return any(p['kind'] == 'person talking to camera' or (p['kind'] == 'finished edit' and p['people']) for p in look)


def cues(words):
    """Words with times -> [[from, to, text]]. A new subtitle after a sentence, at a pause, or when it is full (then best after a comma)."""
    out, now = [], []
    size = lambda ws: len(' '.join(w[2] for w in ws))
    for i, w in enumerate(words):
        if now and (w[0] - now[-1][1] > .7 or re.search(r'[.?!…]$', now[-1][2]) and size(now) > 12):
            out.append(now)
            now = []
        if now and size(now + [w]) > LINE * LINES - 6:
            cut = max((k + 1 for k, x in enumerate(now) if x[2][-1] in ',;:' and size(now[:k + 1]) > 20), default=len(now))
            out.append(now[:cut])
            now = now[cut:]
        now.append(w)
    if now:
        out.append(now)
    for x, y in zip(out, out[1:]):                       # a lonely word right after a full subtitle: share the words evenly
        if size(y) < 16 and y[0][0] - x[-1][1] < .3 and not re.search(r'[.?!…]$', x[-1][2]):
            both = x + y
            k = min(range(1, len(both)), key=lambda k: abs(size(both[:k]) - size(both[k:])))
            x[:], y[:] = both[:k], both[k:]
    c = [[ws[0][0], ws[-1][1], ' '.join(w[2] for w in ws)] for ws in out]
    for i, x in enumerate(c):                            # the start stays exact; the end may wait a little, but never into the next one
        x[1] = min(max(x[1] + .25, x[0] + 1), c[i + 1][0] if i + 1 < len(c) else 1e9)
    return c


def two_lines(t):
    gaps = [m.start() for m in re.finditer(' ', t)]
    if len(t) <= LINE or not gaps:
        return t
    cut = min(gaps, key=lambda g: abs(g - len(t) / 2))
    return t[:cut] + '\n' + t[cut + 1:]


def clock(s):
    ms = round(s * 1000)
    return f'{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}'


def srt(words):
    return '\n'.join(f'{i}\n{clock(a)} --> {clock(b)}\n{two_lines(t)}\n' for i, (a, b, t) in enumerate(cues(words), 1))
