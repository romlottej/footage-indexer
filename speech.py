"""What is said, with the time of every word. A light speech AI (Parakeet) hears every clip and gives exact word times.
For talking videos a heavier one (Whisper) writes better text, which is then laid on those times."""
import difflib, json, os, re, subprocess, tempfile, wave

import numpy as np

PART = 45                                                # seconds given to the light AI at once
TOKEN = re.compile(r'^\s*\[\s*\d+\] .*? t0=\s*(\d+) t1=\s*(\d+) word_start=(true|false) "(.*)"\s*$')


def cut_points(y, rate):
    """Cut long sound in its quietest places, so no word is split."""
    hop, points, at = rate // 20, [0], 0
    level = np.abs(y[:len(y) // hop * hop].reshape(-1, hop)).mean(1)
    level = np.convolve(level, np.ones(5), 'same')
    while len(y) - at > PART * 1.3 * rate:
        a, b = int((at / rate + PART * .7) * 20), int((at / rate + PART * 1.2) * 20)
        at = (a + int(level[a:b].argmin())) * hop
        points.append(at)
    return points + [len(y)]


def parse(text, start=0.):
    words = []
    for line in text.splitlines():
        m = TOKEN.match(line)
        if not m:
            continue
        a, b, t = start + int(m[1]) / 100, start + int(m[2]) / 100, m[4]
        if m[3] == 'true' or not words:
            words.append([a, b, t.lstrip('▁ ')])
        else:
            words[-1][2] += t
            words[-1][1] = max(b, words[-1][1])
    return [[round(a, 2), round(b, 2), w] for a, b, w in words if w]


def hear(cfg, wav):
    """-> [[from, to, word]]"""
    with wave.open(wav) as w:
        rate, y = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16)
    words, points = [], cut_points(y.astype(np.float32), rate)
    with tempfile.TemporaryDirectory() as t:
        for a, b in zip(points, points[1:]):
            if b - a < rate // 2:
                continue
            p = os.path.join(t, 'part.wav')
            with wave.open(p, 'wb') as w:
                w.setparams((1, 2, rate, 0, 'NONE', ''))
                w.writeframes(y[a:b].tobytes())
            r = subprocess.run([cfg['parakeet'], '-t', '6', '-m', cfg['parakeet_model'], '-ps', '-f', p],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
            text = r.stdout.decode('utf-8', 'replace')
            if r.returncode:
                raise RuntimeError('speech: ' + text[-300:])
            words += parse(text, a / rate)
    return words


def better_text(cfg, wav, words):
    """The heavier AI's text on the light AI's times."""
    with tempfile.TemporaryDirectory() as t:
        r = subprocess.run([cfg['whisper'], '-m', cfg['whisper_model'], '--vad', '-vm', cfg['vad_model'], '-l', cfg.get('languages', 'auto'),
                            '-t', '6', '-oj', '-of', os.path.join(t, 'a'), '-np', wav], stdin=subprocess.DEVNULL, capture_output=True, timeout=7200)
        if r.returncode:
            raise RuntimeError('text: ' + r.stderr.decode('utf-8', 'replace')[-300:])
        with open(os.path.join(t, 'a.json'), encoding='utf-8', errors='replace') as f:
            text = ' '.join(s['text'].strip() for s in json.load(f).get('transcription', []))
    return lay(words, [w for w in text.split() if re.search(r'\w', w)])


def letters(old, new):
    """Times for the words of `new` from the letters they share with `old`; None where nothing is shared."""
    chars = [(c, a + (b - a) * i / len(w), a + (b - a) * (i + 1) / len(w)) for a, b, w in old for i, c in enumerate(w.lower())]
    text, owner = '', []
    for n, w in enumerate(new):
        text += w.lower()
        owner += [n] * len(w)
    got = [None] * len(new)
    for m in difflib.SequenceMatcher(None, [c[0] for c in chars], text, False).get_matching_blocks():
        for i in range(m.size):
            n, (_, s, e) = owner[m.b + i], chars[m.a + i]
            got[n] = [got[n][0] if got[n] else s, e]
    return got


def lay(words, new):
    """Give each word of the new text the time of the same word in the old one."""
    plain = lambda w: re.sub(r'\W', '', w).lower()
    out = []
    for op, a, b, c, d in difflib.SequenceMatcher(None, [plain(w[2]) for w in words], [plain(w) for w in new], False).get_opcodes():
        times = [words[a + i][:2] for i in range(d - c)] if op == 'equal' else letters(words[a:b], new[c:d])
        out += [[t, w] for t, w in zip(times, new[c:d])]
    if not any(t for t, _ in out):
        return words
    i = 0
    while i < len(out):                                  # words only the heavier AI heard: into the pause beside their neighbours
        if out[i][0]:
            i += 1
            continue
        j = i
        while j < len(out) and not out[j][0]:
            j += 1
        s = out[i - 1][0][1] if i else max(0, out[j][0][0] - .45 * (j - i))
        e = out[j][0][0] if j < len(out) else s + .45 * (j - i)
        step = max(0, min(e - s, .45 * (j - i))) / (j - i)
        for k in range(i, j):
            out[k][0] = [s + step * (k - i), s + step * (k - i + 1)]
        i = j
    return [[round(t[0], 2), round(max(t), 2), w] for t, w in out]


def sentences(words):
    """-> [[from, to, text]]: a new line after a full stop or a pause"""
    out = []
    for i, (a, b, w) in enumerate(words):
        if out and a - words[i - 1][1] < 1 and not re.search(r'[.?!…]$', words[i - 1][2]):
            out[-1][1] = b
            out[-1][2] += ' ' + w
        else:
            out.append([a, b, w])
    return [[round(a, 1), round(b, 1), t] for a, b, t in out]
