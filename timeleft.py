"""How long the rest will take. Learns the real speed of this PC from every finished clip (speed.json)."""
import json, os

START = dict(measure=2., speech=.07, look=33., text=.6)  # seconds per unit on the first PC (Arc B570, i5-12400F)
KEEP = 40                                                # about this many clips decide the learned speed
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'speed.json')


def units(step, r, parts):
    i = r.get('info')
    if not i:
        return 0
    if step == 'measure':
        return i['length'] * i['w'] * i['h'] * (i['fps'] or 25) / 1e9
    return parts(i['length']) if step == 'look' else i['length'] if i['sound'] else 0


class Speed:
    def __init__(self, file=FILE):
        self.file = file
        try:
            with open(file, encoding='utf-8') as f:
                self.s = json.load(f)
        except (OSError, ValueError):
            self.s = {}

    def rate(self, step):
        u, sec = self.s.get(step, (0, 0))
        return sec / u if u > 0 else START[step]

    def learn(self, step, units, seconds):
        if units <= 0:
            return
        u, sec = self.s.get(step, (0, 0))
        self.s[step] = [u * (1 - 1 / KEEP) + units, sec * (1 - 1 / KEEP) + seconds]
        with open(self.file, 'w', encoding='utf-8') as f:
            json.dump(self.s, f)


def words(sec):
    m = max(1, round(sec / 60))
    if m < 60:
        return f'{m} min'
    m = round(m / 5) * 5                                 # hours ahead, single minutes would only pretend to be exact
    return f'{m // 60} h' + (f' {m % 60} min' if m % 60 else '')
