"""What is in the clip, seen by a local picture-reading AI (llama-server). It gets a few frames with their times and must answer in a fixed form."""
import base64, json, subprocess, time, urllib.request

FORM = {
    'type': 'object',
    'required': ['what', 'place', 'people', 'shot', 'kind', 'timeline', 'words_in_picture', 'problems', 'free_space', 'tags'],
    'properties': {
        'what': {'type': 'string', 'maxLength': 220},
        'place': {'type': 'string', 'maxLength': 80},
        'people': {'type': 'integer', 'minimum': 0, 'maximum': 99},
        'shot': {'enum': ['wide', 'medium', 'close-up', 'detail', 'aerial', 'screen', 'mixed']},
        'kind': {'enum': ['camera footage', 'person talking to camera', 'finished edit', 'graphics or animation', 'screen recording', 'game footage']},
        'timeline': {'type': 'array', 'items': {'type': 'string', 'maxLength': 90}},
        'words_in_picture': {'type': 'array', 'maxItems': 6, 'items': {'type': 'string', 'maxLength': 60}},
        'problems': {'type': 'array', 'maxItems': 4, 'items': {'type': 'string', 'maxLength': 80}},
        'free_space': {'type': 'array', 'maxItems': 5, 'items': {'enum': ['left', 'right', 'top', 'bottom', 'middle']}},
        'tags': {'type': 'array', 'maxItems': 8, 'items': {'type': 'string', 'maxLength': 24}}}}

ASK = """These are {n} frames of ONE video clip, from second {a} to second {b}, in order, each with its time. A video editor will plan from your answer without watching the clip: talking videos, stories, funny mistakes, adverts, montages, graphics.
Answer in English, in the given form:
- what: one plain sentence: who or what is seen, doing what. Name things as exactly as you can see them (colour, material, type). No mood words, no guesses about the story.
- place: where it is, as far as it can be seen.
- people: the largest number of people seen in one frame.
- shot: how close the camera is for most of the clip.
- kind: what sort of video it is.
- timeline: exactly {n} short notes, one for each frame in order, 3 to 12 words: what is happening at that moment. Say what is different from the frame before: movement, hands, face (laughs, talks, surprised, looks into the lens), what is held or shown, a new place or a new shot. Write "same" when nothing changed.
- words_in_picture: signs, labels, titles that can really be read, copied letter by letter. Leave out what you cannot read.
- problems: only what you see: someone looks into the lens by accident, crew or equipment in the picture, something blocks the lens, the camera is being put down, the subject leaves the picture. Usually an empty list.
- free_space: where a title or graphic would fit for most of the time without covering the subject: calm, empty parts of the picture. Can be empty.
- tags: search words, singular, lower case.
Say only what is visible. When you are not sure what a thing is, say what it looks like."""


def start(cfg, port, log):
    p = subprocess.Popen([cfg['llama_server'], '-m', cfg['vision_model'], '--mmproj', cfg['vision_mmproj'], '--host', '127.0.0.1',
                          '--port', str(port), '-np', '1', '-c', '16384', '-b', '2048', '-ub', '2048', '--no-webui'],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    for _ in range(300):
        if p.poll() is not None:
            raise SystemExit('the picture AI did not start, see ai.log')
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=5)
            return p
        except OSError:
            time.sleep(1)
    p.kill()
    raise SystemExit('the picture AI was not ready after 5 minutes')


def look(url, pictures, a, b):
    """pictures = [(seconds, jpg bytes)] -> the filled form"""
    parts = []
    for t, jpg in pictures:
        parts += [{'type': 'text', 'text': f'Frame at {t:.1f} s:'},
                  {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(jpg).decode()}}]
    parts.append({'type': 'text', 'text': ASK.format(n=len(pictures), a=round(a, 1), b=round(b, 1))})
    form = json.loads(json.dumps(FORM))
    form['properties']['timeline'] |= {'minItems': len(pictures), 'maxItems': len(pictures)}
    body = {'messages': [{'role': 'user', 'content': parts}], 'temperature': .1, 'max_tokens': 1200,
            'chat_template_kwargs': {'enable_thinking': False},
            'response_format': {'type': 'json_schema', 'json_schema': {'name': 'clip', 'strict': True, 'schema': form}}}
    r = urllib.request.Request(url + '/v1/chat/completions', json.dumps(body).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=300) as answer:
        got = json.loads(json.load(answer)['choices'][0]['message']['content'])
    edges = [a] + [round((x + y) / 2, 1) for (x, _), (y, _) in zip(pictures, pictures[1:])] + [b]
    got['moments'] = []
    for i, note in enumerate(got.pop('timeline')[:len(pictures)]):
        if got['moments'] and note.strip(' ."').lower() in ('same', got['moments'][-1]['what'].strip(' .').lower()):
            got['moments'][-1]['to'] = edges[i + 1]
        else:
            got['moments'].append({'from': edges[i], 'to': edges[i + 1], 'what': note.strip(' .')})
    return got
