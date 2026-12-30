#!/usr/bin/env python3
"""Index raw footage so an AI editor can pick clips by reading instead of watching.

  python indexer.py run [--minutes N] [--only TEXT] [--no-look] [--no-speech]
  python indexer.py run --folder A --folder B     these folders instead of the ones in config.json
  python indexer.py run --queue LIST.txt          folders from a text file, one per line; lines added while it runs are done too
  python indexer.py write        rewrite the text files from the saved results
  python indexer.py status

Only reads the footage. Next to it, in every folder with videos, it writes the subfolder _index: INDEX.md (the text to read),
sheets/*.jpg (frames with times), clips/*.json (one per clip, so a stop loses nothing). OUT/INDEX.md lists all folders."""
import argparse, hashlib, json, os, re, socket, subprocess, sys, tempfile, time

import look as eyes
import measure
import sound
import speech
import subtitles
import timeleft

HERE = os.path.dirname(os.path.abspath(__file__))
VIDEO = ('.mp4', '.mov', '.mxf', '.mkv', '.avi', '.mts', '.m4v', '.lrf')
SUB = '_index'                                           # our subfolder next to the footage; nothing else there is ever written
VERSION = dict(measure=1, speech=3, look=3, text=1)              # raise one number and only that step runs again
PORT = 9941
PART, PARTS = 40, 20                                     # seconds the picture AI sees at once; most looks at one clip


def config(folders=None):
    """config.json; paths in it that are not complete start at this folder, so the whole tool can be moved to another disk."""
    with open(os.path.join(HERE, 'config.json'), encoding='utf-8') as f:
        c = json.load(f)
    for k in ('out', 'ffmpeg', 'ffprobe', 'parakeet', 'parakeet_model', 'whisper', 'whisper_model', 'vad_model', 'llama_server', 'vision_model', 'vision_mmproj'):
        if '/' in c.get(k, '') or k == 'out':            # a bare program name like ffmpeg is looked up by the system
            c[k] = norm(os.path.join(HERE, c[k]))
    c['skip'] = c['skip'] + [norm(HERE)]
    if folders:
        c['roots'], c['out'] = folders, None             # another place: only the _index folders, not our own list
    return c


def norm(p):
    return os.path.normpath(p).replace('\\', '/').rstrip('/')


def crawl(cfg):
    """All video files below the roots, newest first. Links are not followed."""
    skip = {s.lower() for s in cfg['skip'] if '/' not in s}
    paths = {norm(s).lower() for s in cfg['skip'] if '/' in s} | ({norm(cfg['out']).lower()} if cfg['out'] else set())
    found, seen = [], set()
    for root in cfg['roots']:
        for d, ds, fs in os.walk(root):
            ds[:] = [x for x in ds if not x.startswith('.') and x != SUB and x.lower() not in skip and norm(os.path.join(d, x)).lower() not in paths]
            videos = [f for f in fs if f.lower().endswith(VIDEO) and not f.startswith('.')]
            full = {os.path.splitext(f)[0].lower() for f in videos if not f.lower().endswith('.lrf')}
            for f in videos:
                if f.lower().endswith('.lrf') and os.path.splitext(f)[0].lower() in full:
                    continue                             # small copy that the camera makes of the same clip
                p = os.path.join(d, f)
                if norm(p).lower() in seen:              # a folder and its subfolder are both in the list
                    continue
                seen.add(norm(p).lower())
                try:
                    s = os.stat(p)
                except OSError:
                    continue
                if s.st_size:
                    found.append(dict(path=norm(p), size=s.st_size, time=int(s.st_mtime)))
    return sorted(found, key=lambda c: -c['time'])


def home(c):
    return f"{os.path.dirname(c['path'])}/{SUB}"


def key(c):
    n = os.path.basename(c['path'])                      # Windows stops at 260 characters for a whole path
    return n if len(n) <= 100 else n[:85] + '~' + hashlib.sha1(n.encode()).hexdigest()[:8]


def probe(cfg, path):
    j = json.loads(subprocess.run([cfg['ffprobe'], '-v', 'error', '-show_format', '-show_streams', '-of', 'json', path],
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=120).stdout or b'{}')
    v = next((s for s in j.get('streams', []) if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic')), None)
    length = float(j.get('format', {}).get('duration') or 0)
    if not v or length <= 0:
        return None
    turn = next((abs(int(s['rotation'])) for s in v.get('side_data_list', []) if 'rotation' in s), 0)
    w, h = (v['height'], v['width']) if turn in (90, 270) else (v['width'], v['height'])
    n, m = map(int, v.get('avg_frame_rate', '0/1').split('/'))
    log = v.get('color_transfer', '')
    return dict(length=round(length, 2), w=w, h=h, fps=round(n / m, 2) if m else 0, codec=v.get('codec_name'),
                bits=10 if '10' in v.get('pix_fmt', '') else 8, colour={'arib-std-b67': 'HLG', 'smpte2084': 'HDR10'}.get(log, ''),
                sound=any(s['codec_type'] == 'audio' for s in j['streams']),
                made=j['format'].get('tags', {}).get('creation_time', '')[:10])


def wav(cfg, path, to):
    subprocess.run([cfg['ffmpeg'], '-v', 'error', '-nostdin', '-i', path, '-vn', '-ac', '1', '-ar', '16000', to], check=True, timeout=1800)
    return os.path.getsize(to) > 16000


def pictures(cfg, path, length, start=0.):
    """4 to 12 frames: about one every 3 seconds."""
    n = max(4, min(12, round(length / 3)))
    out = []
    for i in range(n):
        t = start + length * (i + .5) / n
        jpg = subprocess.run([cfg['ffmpeg'], '-v', 'error', '-ss', f'{t:.2f}', '-i', path, '-frames:v', '1', '-vf',
                              "scale='if(gt(iw,ih),768,-2)':'if(gt(iw,ih),-2,768)'", '-q:v', '4', '-f', 'mjpeg', '-'],
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=300).stdout
        if jpg:
            out.append((t, jpg))
    return out


def sheet(cfg, pics, to):
    """One small picture with all frames and their times, for a quick look before a clip is chosen."""
    cols = 4 if len(pics) in (4, 7, 8, 11, 12) else 3 if len(pics) in (5, 6, 9) else 5
    font = cfg['font'].replace(':', '\\:')
    with tempfile.TemporaryDirectory() as t:
        args, chain = [], ''
        for i, (s, jpg) in enumerate(pics):
            p = os.path.join(t, f'{i}.jpg')
            with open(p, 'wb') as f:
                f.write(jpg)
            args += ['-i', p]
            chain += f"[{i}]scale=-2:216,setsar=1,drawtext=fontfile='{font}':text='{s:.1f}s':x=5:y=5:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6[v{i}];"
        chain += ''.join(f'[v{i}]' for i in range(len(pics))) + f'concat=n={len(pics)}:v=1,tile={cols}x{-(-len(pics) // cols)}'
        os.makedirs(os.path.dirname(to), exist_ok=True)
        subprocess.run([cfg['ffmpeg'], '-v', 'error', '-y', *args, '-filter_complex', chain, '-frames:v', '1', '-update', '1', '-q:v', '5', to],
                       stdin=subprocess.DEVNULL, check=True, timeout=120)


def save(r):
    """No paths inside: the project folder can be renamed, moved or archived together with its index."""
    p = f'{home(r)}/clips/{key(r)}.json'
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + '.new', 'w', encoding='utf-8') as f:
        json.dump({k: v for k, v in r.items() if k != 'path'}, f, ensure_ascii=False)
    os.replace(p + '.new', p)


def load(c):
    try:
        with open(f'{home(c)}/clips/{key(c)}.json', encoding='utf-8') as f:
            r = json.load(f)
    except (OSError, ValueError):
        return {}
    return r if r.get('size') == c['size'] else {}       # another clip with the same name


def due(r, step):
    if step == 'text' and not subtitles.talking_head(r):
        return False
    return r.get('done', {}).get(step) != VERSION[step]


def parts(length):
    return min(PARTS, max(1, round(length / PART)))      # a long clip is looked at in parts


def steps(a):
    return ['measure'] + ['speech'] * (not a.no_speech) + ['look'] * (not a.no_look) + ['text'] * (not a.no_speech and not a.no_look)


class Plan:
    """Time left for all folders of this run, also for those that wait or were added meanwhile."""

    def __init__(self, cfg, a, folders):
        self.cfg, self.a, self.folders, self.speed, self.left = cfg, a, folders, timeleft.Speed(), {}

    def cost(self, step, r):
        n = timeleft.units(step, r, parts) * self.speed.rate(step)
        return n * .4 if step == 'text' and not r.get('look') else n      # not known yet who talks to the camera

    def scan(self):
        for f in self.folders():
            if f in self.left:
                continue
            self.left[f] = {}
            for c in crawl(self.cfg | {'roots': [f]}):
                if self.a.only.lower() not in c['path'].lower():
                    continue
                r = load(c) | c
                todo = [s for s in steps(self.a) if due(r, s) or s == 'text' and due(r, 'look')]
                if todo and 'info' not in r:
                    try:
                        r['info'] = probe(self.cfg, c['path'])
                        save(r)
                    except Exception:                    # reported when its turn comes
                        continue
                for s in todo:
                    self.left[f][c['path'], s] = r

    def tell(self, path=None, step=None, r=None, seconds=0):
        if path:
            self.speed.learn(step, timeleft.units(step, r, parts), seconds)
            for w in self.left.values():
                w.pop((path, step), None)
                if step == 'look' and not subtitles.talking_head(r):
                    w.pop((path, 'text'), None)
        self.scan()
        want = set(self.folders())
        jobs = {k: r for f, w in self.left.items() if f in want for k, r in w.items()}
        sec = sum(self.cost(s, r) for (_, s), r in jobs.items())
        if jobs:
            say(f"LEFT {timeleft.words(sec)}, until about {time.strftime('%H:%M', time.localtime(time.time() + sec))}")


def read_queue(p):
    try:
        with open(p, encoding='utf-8-sig') as f:
            return list(dict.fromkeys(norm(l.strip().strip('"')) + ('/' if re.fullmatch(r'"?\w:[\\/]*"?', l.strip()) else '') for l in f if l.strip()))
    except OSError:
        return []


def queue(cfg, a):
    done, end = set(), time.time() + a.minutes * 60
    plan = Plan(cfg, a, lambda: [f for f in read_queue(a.queue) if f not in done])
    say('reading the length of the clips')
    plan.tell()
    while time.time() < end and (wait := plan.folders()):
        f = wait[0]
        say('FOLDER ' + f)
        if os.path.isdir(f):
            a.minutes = (end - time.time()) / 60
            n, bad = run(cfg | {'roots': [f], 'out': None}, a, plan)
            say(f"{'FINISHED' if time.time() < end else 'PAUSED'} {f} | {n} clips{f', {bad} with a problem' if bad else ''}")
        else:
            say(f'MISSING {f}')
        done.add(f)
    say('QUEUE DONE' if not plan.folders() else 'TIME IS UP')


def run(cfg, a, plan=None):
    end = time.time() + a.minutes * 60
    clips = [c for c in crawl(cfg) if a.only.lower() in c['path'].lower()]
    say(f'{len(clips)} clips found')
    plan = plan or Plan(cfg, a, lambda: cfg['roots'])
    plan.tell()
    ai = None
    try:
        for step in steps(a):
            todo = [c for c in clips if due(load(c), step)]
            say(f'{step}: {len(todo)} to do')
            url = cfg.get('vision_url')
            if step == 'look' and todo and not url:
                ai = eyes.start(cfg, PORT, open(os.path.join(HERE, 'ai.log'), 'w'))
                url = f'http://127.0.0.1:{PORT}'
            if step == 'text' and ai:                    # the picture AI is done: free the memory
                ai.kill()
                ai.wait()
                ai = None
            for n, c in enumerate(todo, 1):
                if time.time() > end:
                    say('time is up, the rest comes next time')
                    write(cfg)
                    return len(clips), problems(clips)
                t = time.time()
                r = load(c) | c
                try:
                    if 'info' not in r:
                        r['info'] = probe(cfg, c['path'])
                    if r['info']:
                        do(cfg, step, r, url)
                    r.get('errors', {}).pop(step, None)
                    r.setdefault('done', {})[step] = VERSION[step]
                except Exception as e:                   # one broken clip must not stop the rest; it is tried again next time
                    r.setdefault('errors', {})[step] = str(e)[:300]
                save(r)
                say(f"{step} {n}/{len(todo)} {os.path.basename(c['path'])} {time.time() - t:.0f}s{' ERROR ' + r['errors'][step][:120] if step in r.get('errors', {}) else ''}")
                plan.tell(c['path'], step, r, time.time() - t)
    finally:
        if ai:
            ai.kill()
            ai.wait()
    write(cfg)
    return len(clips), problems(clips)


def problems(clips):
    return sum(bool((r := load(c)).get('errors')) or 'info' in r and not r['info'] for c in clips)


def do(cfg, step, r, url):
    i, path = r['info'], r['path']
    if step == 'measure':
        r['seconds'] = measure.measure(cfg['ffmpeg'], path, i['w'], i['h']) or []
        if not r['seconds']:
            raise RuntimeError('no picture could be read')
        sheet(cfg, pictures(cfg, path, i['length']), f"{home(r)}/sheets/{key(r)}.jpg")
    elif step == 'speech':
        r['words'], r['speech'], r['sound'] = [], [], {}
        r.get('done', {}).pop('text', None)              # new times: the better text must be laid on them again
        with tempfile.TemporaryDirectory() as t:
            if i['sound'] and wav(cfg, path, t + '/a.wav'):
                r['words'] = speech.hear(cfg, t + '/a.wav')
                r['speech'] = speech.sentences(r['words'])
                r['sound'] = sound.sound(t + '/a.wav', r['speech'])
    elif step == 'text':
        with tempfile.TemporaryDirectory() as t:
            wav(cfg, path, t + '/a.wav')
            r['words'] = speech.better_text(cfg, t + '/a.wav', r['words'])
            r['speech'] = speech.sentences(r['words'])
    else:
        n = parts(i['length'])
        size, r['look'] = i['length'] / n, []
        for p in range(n):
            a = p * size
            r['look'].append(eyes.look(url, pictures(cfg, path, size, a), a, a + size) | {'from': round(a, 1), 'to': round(a + size, 1)})


def say(*a):
    print(*a, flush=True)


def span(a, b):
    return f'{a:g}-{b:g}'


def tags(look):
    return list(dict.fromkeys(t for p in look for t in p['tags']))[:16]


def entry(r):
    """The text for one clip: short, most useful first."""
    i, l, name = r['info'], r.get('look') or [], os.path.basename(r['path'])
    if not i:
        return f'### {name}\nCANNOT BE READ (broken or not a video)\n'
    form = f"{'vertical ' if i['h'] > i['w'] else ''}{i['w']}x{i['h']} {i['fps']:g}p{' 10bit' if i['bits'] == 10 else ''}{' ' + i['colour'] if i['colour'] else ''}"
    o = [f"### {name} | {i['length']:.0f}s | {form}"]
    for p in l:
        part = f"{span(p['from'], p['to'])}: " if len(l) > 1 else ''
        o.append(f"{part}{p['what']} [{p['shot']}, {p['kind']}{', people ' + str(p['people']) if p['people'] else ''}] place: {p['place']}")
        if len(p['moments']) > 1:
            o.append('timeline: ' + '; '.join(f"{span(round(m['from'], 1), round(m['to'], 1))} {m['what']}" for m in p['moments']))
        if p['words_in_picture']:
            o.append('text seen: ' + ' / '.join(p['words_in_picture']))
        if p['problems']:
            o.append('seen problems: ' + '; '.join(p['problems']))
        if p['free_space']:
            o.append('free space: ' + ', '.join(dict.fromkeys(p['free_space'])))
    if l:
        o.append('tags: ' + ', '.join(tags(l)))
    if r.get('seconds'):
        good, bad = measure.ranges(r['seconds'], i['length'])
        still = measure.locked(r['seconds'], i['length'])
        o.append(f"camera: {measure.camera(r['seconds'])} | clean: {', '.join(span(*g) for g in good) or 'none'}"
                 + (' | marked: ' + ', '.join(f'{span(a, b)} {w}' for a, b, w in bad[:8]) + (' ...' if len(bad) > 8 else '') if bad else '')
                 + (' | locked shot: ' + ', '.join(span(*g) for g in still[:6]) if still else ''))
    if r.get('sound'):
        o.append('sound: ' + sound.words(r['sound'], bool(r['speech'])))
    if r.get('speech'):
        words = ' '.join(f'({a:g}) {t}' for a, _, t in r['speech'])
        o.append('speech: ' + (words if len(words) < 350 else words[:350] + ' ... [all of it: SPEECH.md]'))
    if r.get('errors'):
        o.append('NOT DONE: ' + ', '.join(r['errors']))
    if wait := [x for x in VERSION if due(r, x) and x not in r.get('errors', {})]:
        o.append('NOT DONE YET: ' + ', '.join(wait))
    return '\n'.join(o) + '\n'


GUIDE = """How to use this (for the AI editor):
1. Pick by the text below. Search across all folders: grep -i -A6 WORD on every _index/INDEX.md
2. Open sheets/<clip name>.jpg (small, frames with times) only for clips you want to use.
3. Talking videos: SPEECH.md has every word with times. "again:" shows the other places where the same line was said (takes): compare them.
4. "clean" and "marked" are measured. A mark (soft, shaky, dark, blown out) is a fact, not a verdict: a shaky laugh can be the best moment, and blur can be wanted.
   "sudden loud" = laughter, a shout, something falls. "locked shot" = the camera does not move at all.
5. "what" and "timeline" come from a local AI that saw about one frame every 3 seconds (fewer in clips over 13 minutes): check the moment itself before the final cut.
"""


def takes(rs):
    """Lines said more than once in this folder -> {(clip, start): [other places]}"""
    lines = []
    for k, r in rs:
        for a, _, t in r.get('speech') or []:
            w = frozenset(re.findall(r'\w+', t.lower()))
            if len(w) >= 4:
                lines.append((k, a, w))
    where, same = {}, {}
    for i, (_, _, w) in enumerate(lines):
        for x in w:
            where.setdefault(x, []).append(i)
    for i, (k, a, w) in enumerate(lines):
        rare = sorted(w, key=lambda x: len(where[x]))[:3]   # a repeated line shares at least one of its rare words
        for j in sorted({j for x in rare for j in where[x]} - {i}):
            k2, a2, w2 = lines[j]
            if len(w & w2) / len(w | w2) >= .6:
                same.setdefault((k, a), []).append(f'{a2:g}' if k2 == k else f'{k2} {a2:g}')
    return same


def speech_file(d, rs):
    p, talk = f'{d}/{SUB}/SPEECH.md', [(k, r) for k, r in rs if r.get('speech')]
    if not talk:
        return os.path.exists(p) and os.remove(p)
    same = takes(rs)
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Everything said, by clip. (from-to in seconds) Written by a speech AI: names can be wrong.\n')
        for k, r in talk:
            f.write(f'\n## {k}\n')
            for a, b, t in r['speech']:
                again = same.get((k, a))
                f.write(f"({a:g}-{b:g}) {t}{'   [again: ' + '; '.join(again[:6]) + ']' if again else ''}\n")


def subtitle_files(d, rs):
    folder = f'{d}/{SUB}/subtitles'
    want = {k + '.srt': subtitles.srt(r['words']) for k, r in rs if subtitles.talking_head(r)}
    for f in os.listdir(folder) if os.path.isdir(folder) else []:
        if f not in want:
            os.remove(f'{folder}/{f}')
    for f, text in want.items():
        os.makedirs(folder, exist_ok=True)
        with open(f'{folder}/{f}', 'w', encoding='utf-8-sig', newline='\r\n') as o:
            o.write(text)


def write(cfg):
    """INDEX.md in every _index folder, and the list of all folders in OUT."""
    by, rows = {}, []
    for c in crawl(cfg):
        by.setdefault(os.path.dirname(c['path']), []).append(c)
    for d, cs in by.items():                             # newest first, as crawled
        rs = [(key(c), load(c) | c) for c in sorted(cs, key=lambda c: os.path.basename(c['path']).lower())]
        rs = [(k, r) for k, r in rs if 'info' in r]
        if not rs:
            rows.append(f'- {d} | {len(cs)} clips | NOT INDEXED YET')
            continue
        for part in ('clips', 'sheets'):                 # results of clips that are gone
            for f in os.listdir(f'{d}/{SUB}/{part}') if os.path.isdir(f'{d}/{SUB}/{part}') else []:
                if os.path.splitext(f)[0] not in {k for k, _ in rs}:
                    os.remove(f'{d}/{SUB}/{part}/{f}')
        mins = sum((r['info'] or {}).get('length', 0) for _, r in rs) / 60
        left = f', {len(cs) - len(rs)} not indexed yet' if len(cs) > len(rs) else ''
        with open(f'{d}/{SUB}/INDEX.md', 'w', encoding='utf-8', newline='\n') as f:
            f.write(f'# {os.path.basename(d) or d}\n{len(rs)} clips, {mins:.0f} min{left}\n\n{GUIDE}\n' + '\n'.join(entry(r) for _, r in rs))
        speech_file(d, rs)
        subtitle_files(d, rs)
        count = {}
        for _, r in rs:
            for t in tags(r.get('look') or []):
                count[t] = count.get(t, 0) + 1
        top = ', '.join(t for t, _ in sorted(count.items(), key=lambda x: -x[1])[:7])
        rows.append(f"- {d} | {len(rs)} clips, {mins:.0f} min{left} | newest {time.strftime('%Y-%m-%d', time.localtime(cs[0]['time']))} | {top}")
    if not cfg['out']:
        return say(f'written: {len(rows)} folders')
    with open(f"{cfg['out']}/INDEX.md", 'w', encoding='utf-8', newline='\n') as f:
        f.write(f"# All footage folders, written {time.strftime('%Y-%m-%d %H:%M')}\nRead FOLDER/{SUB}/INDEX.md for the clips.\n\n" + '\n'.join(rows) + '\n')
    say(f"written: {cfg['out']}/INDEX.md, {len(rows)} folders")


def status(cfg):
    clips = crawl(cfg)
    for step in VERSION:
        say(step, sum(not due(load(c), step) for c in clips), 'of', len(clips))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('do', choices=['run', 'write', 'status'])
    p.add_argument('--minutes', type=float, default=600)
    p.add_argument('--only', default='', help='only paths that contain this text')
    p.add_argument('--queue', help='text file with one folder per line')
    p.add_argument('--folder', action='append', help='index this folder instead of the ones in config.json')
    p.add_argument('--no-look', action='store_true')
    p.add_argument('--no-speech', action='store_true')
    a = p.parse_args()
    cfg = config(a.folder)
    if cfg['out']:
        os.makedirs(cfg['out'], exist_ok=True)
    if a.do == 'run':
        lock = socket.socket()                           # two runs at once would fight for the memory
        try:
            lock.bind(('127.0.0.1', PORT + 1))
        except OSError:
            say('BUSY another index run is going on this PC')
            sys.exit(3)
        queue(cfg, a) if a.queue else run(cfg, a)
    else:
        write(cfg) if a.do == 'write' else status(cfg)


if __name__ == '__main__':
    main()
