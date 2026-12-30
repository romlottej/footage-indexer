"""python -m unittest discover tests   (needs ffmpeg and numpy; the AI is a stand-in)"""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading, types, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import indexer, look, measure, sound, speech, subtitles, timeleft
import wave
import numpy as np


def make(path, src, extra=(), t=4):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', src, '-t', str(t), *extra, '-pix_fmt', 'yuv420p', path], check=True)


class Fake(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        Fake.seen.append(b)
        a = dict(what='A test card', place='studio', people=0, shot='screen', kind='graphics or animation', words_in_picture=[], problems=[], free_space=['left'],
                 tags=['card'], timeline=['bars', 'Same.', 'colour changes', 'same'])
        out = json.dumps({'choices': [{'message': {'content': json.dumps(a)}}]}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(out)

    def log_message(self, *a): pass


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d)
        self.root = self.d + '/ssd'; os.makedirs(self.root + '/árvíztűrő projekt/day 1'); os.makedirs(self.root + '/skipme')
        self.srv = http.server.HTTPServer(('127.0.0.1', 0), Fake); threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)
        self.cfg = dict(roots=[self.root], out=self.d + '/out', skip=['skipme'], ffmpeg='ffmpeg', ffprobe='ffprobe',
                        vision_url=f'http://127.0.0.1:{self.srv.server_port}', font='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
        os.makedirs(self.cfg['out']); timeleft.FILE = self.d + '/speed.json'; timeleft.Speed.__init__.__defaults__ = (timeleft.FILE,)
        self.day = self.root + '/árvíztűrő projekt/day 1'

    def go(self, **k):
        indexer.run(self.cfg, types.SimpleNamespace(**(dict(minutes=5, only='', no_look=False, no_speech=True, queue=None) | k)))

    def test_whole_run(self):
        make(self.day + '/a.mp4', 'testsrc2=s=640x360:r=25'); make(self.root + '/skipme/b.mp4', 'testsrc2=s=640x360:r=25')
        open(self.day + '/broken.mov', 'wb').write(b'no video'); before = {f: os.stat(f'{self.day}/{f}').st_mtime_ns for f in os.listdir(self.day)}
        self.go()
        text = open(self.day + '/_index/INDEX.md', encoding='utf-8').read()
        self.assertIn('A test card', text); self.assertIn('CANNOT BE READ', text); self.assertIn('timeline: 0-2 bars; 2-4 colour changes', text)
        self.assertEqual(len(os.listdir(self.day + '/_index/sheets')), 1)
        self.assertFalse(os.path.exists(self.root + '/skipme/_index'))
        self.assertEqual(before, {f: os.stat(f'{self.day}/{f}').st_mtime_ns for f in os.listdir(self.day) if f != '_index'})
        self.assertIn('day 1 | 2 clips', open(self.cfg['out'] + '/INDEX.md', encoding='utf-8').read())
        old = self.day; self.day = self.root + '/archive/2026 renamed'; os.makedirs(self.root + '/archive')
        shutil.copytree(old, self.day, copy_function=shutil.copy); shutil.rmtree(old)      # archived: new place, new dates
        n = len(Fake.seen); self.go(); self.assertEqual(n, len(Fake.seen))           # nothing is done twice
        self.assertNotIn(self.d, open(self.day + '/_index/INDEX.md', encoding='utf-8').read() + open(self.day + '/_index/clips/a.mp4.json', encoding='utf-8').read())
        os.remove(self.day + '/a.mp4'); indexer.write(self.cfg)
        self.assertEqual(os.listdir(self.day + '/_index/sheets'), [])

    def test_failure_is_kept_and_tried_again(self):
        make(self.day + '/a.mp4', 'testsrc2=s=640x360:r=25'); real = self.cfg['vision_url']
        self.cfg['vision_url'] = 'http://127.0.0.1:9'; self.go()
        self.assertIn('NOT DONE: look', open(self.day + '/_index/INDEX.md', encoding='utf-8').read())
        self.cfg['vision_url'] = real; self.go()
        self.assertNotIn('NOT DONE: ', open(self.day + '/_index/INDEX.md', encoding='utf-8').read())

    def test_half_done_is_said(self):
        make(self.day + '/a.mp4', 'testsrc2=s=320x180:r=5'); self.go(no_look=True)
        self.assertIn('NOT DONE YET: speech, look', open(self.day + '/_index/INDEX.md', encoding='utf-8').read())

    def test_long_clip_in_parts(self):
        make(self.day + '/long.mp4', 'testsrc2=s=320x180:r=5', t=85); Fake.seen.clear(); self.go()
        self.assertEqual(len(Fake.seen), 2); text = open(self.day + '/_index/INDEX.md', encoding='utf-8').read()
        self.assertIn('0-42.5: A test card', text); self.assertIn('42.5-85: A test card', text)

    def faults(self, extra, src='testsrc2=s=960x540:r=25'):
        p = self.day + "/x.mp4"; make(p, src, extra); s = measure.measure('ffmpeg', p, 960, 540)
        return s, measure.ranges(s, 4.0)

    def test_measure(self):
        still = 'mandelbrot=s=1200x700:r=25:end_scale=0.3:start_scale=0.3'
        s, (good, bad) = self.faults(['-vf', 'crop=960:540:100:80'], still)
        self.assertEqual((good, bad), ([[0, 4.0]], [])); self.assertEqual(measure.camera(s), 'still'); self.assertEqual(measure.locked(s, 4.0), [[0, 4.0]])
        s, (good, bad) = self.faults(['-vf', "crop=960:540:'100+24*sin(n*2.1)':'80+20*cos(n*1.7)'"], still)
        self.assertIn('all the time', measure.camera(s))
        _, (good, bad) = self.faults(['-vf', "crop=960:540:'100+if(gt(t,3),24*sin(n*2.1),0)':'80+if(gt(t,3),20*cos(n*1.7),0)'"], still)
        self.assertEqual(good, [[0, 3]]); self.assertEqual(bad[0][2], 'shaky')
        s, (good, bad) = self.faults(['-vf', "crop=960:540:'100-n':80"], still)      # 25 px a second to the left, smooth
        self.assertEqual(bad, [])
        _, (good, bad) = self.faults(['-vf', "crop=960:540:100:80,gblur=12:enable='gt(t,2)'"], still)
        self.assertEqual(bad[0][2], 'soft'); self.assertEqual(good, [[0, 2]])
        _, (good, bad) = self.faults([], 'color=black:s=960x540:r=25')
        self.assertEqual(bad[0][2], 'dark')

    def test_sound(self):
        rng = np.random.default_rng(1); y = rng.normal(0, .001, 16000 * 12); t = np.arange(16000 * 12) / 16000
        y[32000:64000] += .1 * np.sin(t[32000:64000] * 1400); y[128000:144000] += 1.5 * np.sin(t[128000:144000] * 2000)
        p = self.d + '/a.wav'
        with wave.open(p, 'wb') as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes((np.clip(y, -1, 1) * 32767).astype(np.int16).tobytes())
        s = sound.sound(p, [[2, 4, 'hello']])
        self.assertTrue(-25 < s['level'] < -20 and s['noise'] < -55, s); self.assertGreater(s['distorted'], 1)
        self.assertTrue(any(abs(a - 8) < .2 and abs(b - 9) < .4 for a, b, _ in s['loud']), s); self.assertIn('DISTORTED', sound.words(s, True))

    def test_loud_means_louder_than_the_talking(self):
        t = np.arange(16000 * 20) / 16000; y = np.random.default_rng(1).normal(0, .001, len(t))
        for a in range(1, 15, 2): y[a * 16000:(a + 1) * 16000] += .08 * np.sin(t[a * 16000:(a + 1) * 16000] * 1400)       # talk with pauses
        y[16 * 16000:17 * 16000] += .5 * np.sin(t[16 * 16000:17 * 16000] * 1400)                                          # a shout
        p = self.d + '/b.wav'
        with wave.open(p, 'wb') as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes((y * 32767).astype(np.int16).tobytes())
        s = sound.sound(p, [[a, a + 1, 'x'] for a in range(1, 15, 2)] + [[16, 17, 'x']]); self.assertEqual([round(x[0]) for x in s['loud']], [16], s)

    def test_takes(self):
        rs = [('a.mp4', dict(speech=[[1, 3, 'Üdvözlöm, a múzeum új hajóját mutatom be.'], [9, 11, 'Üdvözlöm, a múzeum új hajóját mutatom be!']])),
              ('b.mp4', dict(speech=[[5, 7, 'Üdvözlöm, a múzeum új hajóját mutatom'], [8, 9, 'egészen más mondat jön itt most']]))]
        s = indexer.takes(rs)
        self.assertEqual(s[('a.mp4', 1)], ['9', 'b.mp4 5']); self.assertNotIn(('b.mp4', 8), s)
        os.makedirs(self.day + '/_index'); indexer.speech_file(self.day, rs)
        self.assertIn('[again: 9; b.mp4 5]', open(self.day + '/_index/SPEECH.md', encoding='utf-8').read())

    LONG = 'Üdvözlöm, a múzeum új hajóját mutatom be, amely tavaly ősszel készült a régi műhelyben, és most látogatható először.'

    def spoken(self, text, t=1.):
        out = []
        for w in text.split():
            out.append([round(t, 2), round(t + .06 * len(w), 2), w]); t += .06 * len(w) + .05
        return out

    def test_subtitles(self):
        words = self.spoken(self.LONG) + self.spoken('Ez hosszú szünet után jön.', 15)
        r = dict(info=dict(length=18), words=words, speech=speech.sentences(words), look=[dict(kind='person talking to camera', people=1)])
        quiet = r | dict(speech=[[1, 2, 'Jó.']]); scenery = r | dict(look=[dict(kind='camera footage', people=2)])
        self.assertEqual([subtitles.talking_head(x) for x in (r, quiet, scenery, {})], [True, False, False, False])
        os.makedirs(self.day + '/_index'); indexer.subtitle_files(self.day, [('a.mp4', r), ('b.mp4', scenery)])
        self.assertEqual(os.listdir(self.day + '/_index/subtitles'), ['a.mp4.srt'])
        text = open(self.day + '/_index/subtitles/a.mp4.srt', encoding='utf-8-sig').read(); blocks = text.strip().split('\n\n')
        self.assertTrue(all(len(l) <= 46 for l in text.split('\n')), text)
        self.assertEqual(' '.join(' '.join(b.split('\n')[2:]) for b in blocks), self.LONG + ' Ez hosszú szünet után jön.')
        starts = {round(w[0], 2) for w in words}
        for b in subtitles.cues(words): self.assertIn(b[0], starts)                   # every subtitle starts exactly on a word
        self.assertIn('00:00:15,000 -->', text)
        lone = subtitles.cues(self.spoken('Ezen a héten minden reggel hatkor végig esett az eső a hegyek között a kirándulóknak'))
        self.assertEqual(len(lone), 2); self.assertGreater(min(len(c[2]) for c in lone), 30, lone)

    def test_words(self):
        line = '  [ {}] id= 1 frame=  2 dur_idx= 3 dur_val= 3 p=0.9 plog=-0.0 t0= {} t1= {} word_start={} "{}"'
        text = '\n'.join(line.format(*x) for x in [(0, 16, 40, 'true', '▁ak'), (1, 40, 72, 'false', 'ár'), (2, 200, 216, 'true', '▁'), (3, 216, 230, 'false', 'ön'), (4, 230, 230, 'false', ',')])
        self.assertEqual(speech.parse('noise\n' + text, 10), [[10.16, 10.72, 'akár'], [12.0, 12.3, 'ön,']])
        old = [[0, 1, 'holnap'], [1, 1.4, 'kirdulunk'], [2, 3, 'velük'], [5, 5.5, 'haza'], [5.5, 6, 'sétálunk']]
        new = speech.lay(old, 'Holnap kirándulunk velük is, hazasétálunk'.split())
        self.assertEqual([w[2] for w in new], ['Holnap', 'kirándulunk', 'velük', 'is,', 'hazasétálunk'])
        self.assertEqual((new[1][0], new[2][0], new[4][0], new[4][1]), (1, 2, 5, 6)); self.assertTrue(3 <= new[3][0] < 5)
        self.assertEqual(len(speech.sentences([[0, 1, 'Jó.'], [1, 2, 'De'], [2, 3, 'nem'], [5, 6, 'most']])), 3)
        y = np.ones(16000 * 100, np.float32); y[16000 * 40:16000 * 41] = 0
        self.assertTrue(40 <= speech.cut_points(y, 16000)[1] / 16000 <= 41)

    def test_queue(self):
        a, b, c = self.root + '/a', self.root + '/b', self.root + '/c'; q = self.d + '/queue.txt'
        for d in (a, b, c): os.makedirs(d); make(d + '/x.mp4', 'testsrc2=s=320x180:r=5')
        open(q, 'w', encoding='utf-8-sig').write(f'{a}\n"{a}/"\n{self.root}/not there\n{b}\n'); said = []
        def say(*x):
            said.append(' '.join(map(str, x)))
            if said[-1].startswith('FOLDER ' + b): open(q, 'a', encoding='utf-8').write(c + '\n')      # added while it works
        old, indexer.say = indexer.say, say; self.addCleanup(setattr, indexer, 'say', old)
        args = lambda: types.SimpleNamespace(minutes=5, only='', no_look=False, no_speech=True, queue=q)
        indexer.queue(self.cfg, args())
        self.assertEqual([x for x in said if x.split()[0] in ('FINISHED', 'MISSING', 'QUEUE')],
                         [f'FINISHED {a} | 1 clips', f'MISSING {self.root}/not there', f'FINISHED {b} | 1 clips', f'FINISHED {c} | 1 clips', 'QUEUE DONE'])
        left = [x for x in said if x.startswith('LEFT')]; self.assertTrue(left and 'until about' in left[0], said)
        for d in (a, b, c): self.assertTrue(os.path.exists(d + '/_index/INDEX.md'))
        n = len(Fake.seen); said.clear(); indexer.queue(self.cfg, args()); self.assertEqual(len(Fake.seen), n); self.assertFalse([x for x in said if x.startswith('LEFT')])

    def test_config_paths(self):
        old, indexer.HERE = indexer.HERE, self.d; self.addCleanup(setattr, indexer, 'HERE', old)
        json.dump(dict(roots=['F:/'], out='index', skip=[], ffmpeg='bin/ffmpeg.exe', ffprobe='ffprobe'), open(self.d + '/config.json', 'w'))
        c = indexer.config(); self.assertEqual((c['out'], c['ffmpeg'], c['ffprobe']), (self.d + '/index', self.d + '/bin/ffmpeg.exe', 'ffprobe'))
        self.assertIsNone(indexer.config([self.root])['out'])

    def test_time_left(self):
        s = timeleft.Speed(self.d + '/s.json'); self.assertEqual(s.rate('look'), 33)
        for _ in range(5): s.learn('look', 2, 20)
        self.assertAlmostEqual(timeleft.Speed(self.d + '/s.json').rate('look'), 10)
        self.assertEqual([timeleft.words(x) for x in (5, 600, 3600, 8040)], ['1 min', '10 min', '1 h', '2 h 15 min'])

    def test_lrf_copy_is_skipped(self):
        for f in ('DJI_1.MP4', 'DJI_1.LRF', 'only.LRF'): open(f'{self.day}/{f}', 'wb').write(b'x')
        self.assertEqual({os.path.basename(c['path']) for c in indexer.crawl(self.cfg)}, {'DJI_1.MP4', 'only.LRF'})
