"""One job on this PC, with a beginning and an end:  job.py MINUTES [--ai MODEL] COMMAND...
Everything it starts is tied to this process by a Windows job object: when it ends, crashes, runs out of time or loses the
connection (stdin closes), Windows closes all of it. Nothing stays open."""
import ctypes, os, subprocess, sys, threading, time, urllib.request
from ctypes import wintypes as w
V = os.path.dirname(os.path.abspath(__file__)); k = ctypes.WinDLL('kernel32', use_last_error=True)
class Basic(ctypes.Structure):
    _fields_ = [('a', ctypes.c_int64), ('b', ctypes.c_int64), ('LimitFlags', w.DWORD), ('c', ctypes.c_size_t), ('d', ctypes.c_size_t),
                ('e', w.DWORD), ('f', ctypes.c_size_t), ('g', w.DWORD), ('h', w.DWORD)]
class Ext(ctypes.Structure):
    _fields_ = [('Basic', Basic), ('io', ctypes.c_uint64 * 6), ('m', ctypes.c_size_t * 4)]
k.CreateJobObjectW.restype = w.HANDLE; k.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
k.GetCurrentProcess.restype = w.HANDLE; k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
job = k.CreateJobObjectW(None, None); x = Ext(); x.Basic.LimitFlags = 0x2000      # KILL_ON_JOB_CLOSE
if not (k.SetInformationJobObject(job, 9, ctypes.byref(x), ctypes.sizeof(x)) and k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
    sys.exit(f'could not tie the programs to this job (error {ctypes.get_last_error()}), nothing started')
def end(why, rc):
    if ai:                                        # a 20 GB program needs a moment to go: wait until it is really closed
        try: ai.kill(); ai.wait(60)
        except Exception: pass
    try: print('JOB END:', why, flush=True)
    except OSError: pass
    os._exit(rc)                                  # the job handle closes with us, and with it every program
def connection():
    while sys.stdin.buffer.read(1): pass
    end('connection closed', 98)
ai = None
minutes = float(sys.argv[1]); cmd = sys.argv[2:]; model = None
if cmd[0] == '--ai': model, cmd = cmd[1], cmd[2:]
threading.Thread(target=connection, daemon=True).start()
t = threading.Timer(minutes * 60, end, (f'time limit of {minutes:g} minutes', 99)); t.daemon = True; t.start()
try:
    if model:
        s = time.time(); log = open(V + r'\ai.log', 'w')
        ai = subprocess.Popen(['llama-server', '-m', rf'{V}\models\{model}', '--host', '127.0.0.1', '--port', '9931', '-np', '1', '-c', '49152'],
                              stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        while True:
            if ai.poll() is not None: end('the AI did not start, see ai.log', 97)
            try: urllib.request.urlopen('http://127.0.0.1:9931/health', timeout=5); break
            except OSError: time.sleep(1)
        print(f'AI ready after {time.time() - s:.0f} s', flush=True)
    rc = subprocess.run(cmd, stdin=subprocess.DEVNULL).returncode
except Exception as e: end(repr(e), 96)
end(f'finished, code {rc}', rc)
