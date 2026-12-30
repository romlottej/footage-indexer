"""Stand-in for the window test: prints what indexer.py prints, does nothing."""
import sys, time, os
q, done = sys.argv[sys.argv.index('--queue') + 1], []
say = lambda s: print(s, flush=True)
say('reading the length of the clips')
while True:
    wait = [f for f in (l.strip().replace('\\', '/') for l in open(q, encoding='utf-8')) if f and f not in done]
    if not wait: break
    f = wait[0]; done.append(f); say('FOLDER ' + f)
    if not os.path.isdir(f): say('MISSING ' + f); continue
    say('LEFT 1 h 25 min, until about 11:30')
    for s in ('measure', 'speech', 'look', 'text'):
        say(f'{s}: 4 to do')
        for i in range(1, 5): time.sleep(.12); say(f'{s} {i}/4 DJI_0{i}.MP4 12s')
    say(f'FINISHED {f} | 1 clips' if len(done) > 3 else f'FINISHED {f} | 75 clips')
say('QUEUE DONE')
