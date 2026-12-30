"""Sound of one clip, measured without AI: level, distortion, background noise, sudden loud moments."""
import wave
import numpy as np


def read(wav):
    with wave.open(wav) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768, w.getframerate()


def db(x):
    return 20 * np.log10(np.maximum(x, 1e-5))


def sound(wav, speech):
    """speech = [[from, to, text]] -> level of the speech (or of everything), noise below it, distorted share, loud moments"""
    y, rate = read(wav)
    hop = rate // 20
    n = len(y) // hop
    if n < 10:
        return {}
    f = y[:n * hop].reshape(n, hop)
    level = db(np.sqrt((f ** 2).mean(1)))
    talk = np.zeros(n, bool)                             # speech = parts with words
    for a, b, _ in speech:
        talk[int(a * 20):int(b * 20) + 1] = True
    floor = float(np.percentile(level[~talk] if (~talk).sum() > 20 else level, 20))
    main = float(np.percentile(level[talk] if talk.sum() > 10 else level, 70))
    room = np.array([np.percentile(level[max(0, i - 120):i + 120], 40) for i in range(0, n, 20)]).repeat(20)[:n]
    over = np.maximum(room + 14, -38)
    if talk.sum() > 40:                                  # next to speech only what is clearly louder than the talking itself
        over = np.maximum(over, np.percentile(level[talk], 80) + 6)
    loud, out, i = level > over, [], 0
    while i < n:
        if loud[i]:
            j = i
            while j < n and loud[j:j + 8].any():
                j += 1
            out.append([round(i / 20, 1), round(j / 20, 1), round(float((level - room)[i:j].max()))])
            i = j
        i += 1
    out = sorted(sorted(out, key=lambda m: -m[2])[:6])
    return dict(level=round(main), noise=round(floor), distorted=round(float((np.abs(y) > .985).mean() * 100), 2), loud=out)


def words(s, talking):
    """One short line for the index."""
    if not s:
        return ''
    if s['level'] < -60:
        return 'silent'
    o = [f"{'speech' if talking else 'level'} {s['level']} dB, background {s['noise']} dB"]
    if talking and s['level'] < -36:
        o.append('QUIET SPEECH')
    if talking and s['level'] - s['noise'] < 12:
        o.append('NOISY')
    if s['distorted'] > .05:
        o.append('DISTORTED')
    if s['loud']:
        o.append('sudden loud: ' + ', '.join(f'{a:g}-{b:g} (+{d})' for a, b, d in s['loud']))
    return ' | '.join(o)
