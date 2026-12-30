# footage-indexer

Made for AI video editors. Get more for your tokens: a local AI on your own PC watches the raw clips once and writes down what is in them, so Claude, Codex or another AI agent chooses clips by reading a short text instead of looking through everything.

- **Watching costs no tokens.** It runs offline on a Windows PC. Your agent only spends tokens on reading the index and on the few moments it wants to check.
- **Works as is.** The index is plain text, pictures and subtitle files next to the footage. Any agent that can read files can use it, there is no plugin to install.
- **The footage is never changed**, and the indexer uploads nothing.

Tell your agent something like this:

> Before you edit, read `_index/INDEX.md` in the footage folder, and `_index/SPEECH.md` if people talk. Choose the clips from there, and look at the real moment before the final cut.

In every folder that holds videos it makes one subfolder, `_index`:

| file | what for |
|---|---|
| `INDEX.md` | the text to read: what is in each clip, a timeline, clean and marked parts with times, sound, free space for graphics |
| `SPEECH.md` | everything said, with times, and where the same line was said again (takes) |
| `subtitles/CLIP.srt` | only for clips where somebody clearly talks to the viewer |
| `sheets/CLIP.jpg` | one small picture per clip: up to 12 frames with their times |
| `clips/CLIP.json` | everything that was measured, so a clip is never done twice |

There are no paths or dates in it that tie it to one place. Copy or archive the project folder and the index goes with it.

## What comes from where

| | how | trust |
|---|---|---|
| soft / shaky / dark / blown out, camera movement, locked shots | measured, once per second | facts, not verdicts; limits in `measure.py` |
| speech level, background noise, distortion, sudden loud moments | measured, 20 times per second | `sound.py` |
| speech and word times | Parakeet on every clip; for talking videos Whisper writes better text on the same times | words can be wrong, times are within about 0.2 s |
| what, place, timeline, problems | local picture AI, about one frame every 3 seconds, fewer in clips over 13 minutes | look at the moment before the final cut |

## Use

    python indexer.py run                      all folders from config.json, only what is new
    python indexer.py run --folder "E:/Old project"
    python indexer.py run --minutes 60         stops in time, goes on next time
    python indexer.py run --queue list.txt     many folders, one per line; it also shows the time left
    python indexer.py status

On Windows there is also a small window for it, `pc/Footage.cs`: drop folders into the queue, press Start, see the time left. Build it with `pc/build.cmd` (the compiler is part of Windows) and put `Footage.exe` and `pc/job.py` beside `indexer.py`. `job.py` ties every program to the window, so closing it closes everything.

Stop it whenever you like: each clip is saved when it is done.

## Set up (Windows)

1. Python 3.12 or newer, then `pip install numpy`.
2. Copy `config.example.json` to `config.json` and set `roots` (the disks or folders to index) and `skip`. Paths that are not complete start at this folder. For a program that Windows finds by itself, the bare name is enough, for example `"ffmpeg": "ffmpeg"`.
3. Programs, into `bin/`:
   - [ffmpeg and ffprobe](https://ffmpeg.org/download.html)
   - [whisper.cpp](https://github.com/ggml-org/whisper.cpp/releases) (`whisper-bin-x64.zip`, it holds `whisper-cli` and `parakeet-cli`) into `bin/whisper/`
   - [llama.cpp](https://github.com/ggml-org/llama.cpp/releases) into `bin/llama/`: the Vulkan build for Intel and AMD cards, the CUDA build for Nvidia
4. Models, into `models/`, about 23 GB in all:
   - [Qwen3.6-35B-A3B](https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF): `Qwen3.6-35B-A3B-UD-Q4_K_S.gguf`, and `mmproj-F16.gguf` saved as `Qwen3.6-35B-A3B-mmproj-F16.gguf`
   - [Parakeet v3](https://huggingface.co/ggml-org/parakeet-GGUF): `ggml-parakeet-tdt-0.6b-v3-q8_0.bin`
   - [Whisper](https://huggingface.co/ggerganov/whisper.cpp): `ggml-large-v3-turbo-q5_0.bin`
   - [Voice detection](https://huggingface.co/ggml-org/whisper-vad): `ggml-silero-v6.2.0.bin`
5. For the window: Python has to be at `bin/python/python.exe` (the embeddable package with numpy works).

Another picture-reading model works too, as long as llama.cpp can run it: change `vision_model` and `vision_mmproj`. A smaller one is faster and describes less exactly.

## What to expect

- Speed on an Intel Arc B570 (10 GB) with an i5-12400F and 32 GB memory: about 35 seconds for every 40 seconds of video, more for 4K at 60 frames. A shooting day is a job for the night.
- Compared with three finished edits, the index had something to go by (words, a note or a loud moment) at each of the 45 used parts that could be checked. That does not prove an AI would choose the same parts.
- Films that are already cut fast get rough notes: one frame every 3 seconds misses short shots.
- Speech was tried in Hungarian. Clear voices came out well, a noisy phone recording did not.
- The window is new. Its buttons are tested, long queues are not yet.

## Tests

    python -m unittest discover tests          needs ffmpeg; the AI is a stand-in
