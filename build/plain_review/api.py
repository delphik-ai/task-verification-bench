"""The model loop of the plain model review for models that are asked over an API.   api.py WORKDIR MODEL EFFORT
WORKDIR holds mcp.json and prompt.txt. The session is printed as JSON lines; the last one is the result."""
import asyncio
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

WORK, MODEL, EFFORT = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
TURNS, LIMIT = {'1': 60, '2': 60, '3': 250, '4': 120}, {'1': 43 * 60, '2': 43 * 60, '3': 175 * 60, '4': 43 * 60}
CHECK = 'python3 -c "import json;print(sorted(json.load(open(\'/work/answers.json\'))))"'
AGAIN = '/work/answers.json is not there yet or cannot be read. Write it now.'


def say(**x):
    print(json.dumps(x, ensure_ascii=False), flush=True)


def post(url, headers, body):
    """A busy server or a lost connection is asked again; a refused request ends the session."""
    for i in range(40):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json', **headers}), timeout=900) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            text = e.read().decode('utf-8', 'replace')[:600]
            if e.code in (400, 401, 403, 404):
                raise SystemExit(f'{e.code} {text}')
            say(type='refused', code=e.code)
        except (OSError, ValueError) as e:
            say(type='refused', code=type(e).__name__)
        time.sleep(min(60, 4 * 2 ** i) * random.uniform(.6, 1.4))
    raise SystemExit('the server did not answer')


class OpenAI:
    def __init__(self, tools, prompt):
        self.talk = [{'role': 'user', 'content': prompt}]
        self.tools = [{'type': 'function', 'name': t.name, 'description': t.description, 'parameters': t.inputSchema, 'strict': False} for t in tools]

    def ask(self):
        r = post('https://api.openai.com/v1/responses', {'Authorization': 'Bearer ' + os.environ['OPENAI_API_KEY']},
                 {'model': MODEL, 'input': self.talk, 'tools': self.tools, 'reasoning': {'effort': EFFORT}, 'store': False,
                  'include': ['reasoning.encrypted_content'], 'max_output_tokens': 64000, 'prompt_cache_key': WORK.name})
        self.talk += r['output']
        u = r['usage']
        text = ''.join(p.get('text', '') for o in r['output'] if o['type'] == 'message' for p in o['content'])
        calls = [(o['call_id'], o['name'], json.loads(o['arguments'] or '{}')) for o in r['output'] if o['type'] == 'function_call']
        return text, calls, (u['input_tokens'], u['input_tokens_details'].get('cached_tokens', 0), u['output_tokens'])

    def give(self, results):
        for call, _, text, pictures in results:
            images = [{'type': 'input_image', 'image_url': f'data:{m};base64,{d}'} for m, d in pictures]
            self.talk.append({'type': 'function_call_output', 'call_id': call, 'output': ([{'type': 'input_text', 'text': text}] if text else []) + images if images else text})

    def tell(self, text):
        self.talk.append({'role': 'user', 'content': text})


class Gemini:
    def __init__(self, tools, prompt):
        self.talk = [{'role': 'user', 'parts': [{'text': prompt}]}]
        self.tools = [{'functionDeclarations': [{'name': t.name, 'description': t.description, 'parameters': self.schema(t.inputSchema)} for t in tools]}]

    @classmethod
    def schema(cls, s):
        r = {'type': s.get('type', 'string').upper()}
        if s.get('properties'):
            r['properties'] = {k: cls.schema(v) for k, v in s['properties'].items()}
        if s.get('required'):
            r['required'] = s['required']
        return r

    def ask(self):
        r = post(f'https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent', {'x-goog-api-key': os.environ['GEMINI_API_KEY']},
                 {'contents': self.talk, 'tools': self.tools, 'generationConfig': {'thinkingConfig': {'thinkingLevel': 'HIGH'}, 'maxOutputTokens': 65536}})
        parts, u = r['candidates'][0]['content']['parts'], r['usageMetadata']
        self.talk.append({'role': 'model', 'parts': parts})
        text = ''.join(p.get('text', '') for p in parts if not p.get('thought'))
        calls = [(p['functionCall'].get('id'), p['functionCall']['name'], p['functionCall'].get('args') or {}) for p in parts if 'functionCall' in p]
        return text, calls, (u.get('promptTokenCount', 0), u.get('cachedContentTokenCount', 0), u.get('candidatesTokenCount', 0) + u.get('thoughtsTokenCount', 0))

    def give(self, results):
        self.talk.append({'role': 'user', 'parts': [{'functionResponse': {'name': name, **({'id': call} if call else {}), 'response': {'result': text}}} for call, name, text, _ in results]
                          + [{'inlineData': {'mimeType': m, 'data': d}} for *_, pictures in results for m, d in pictures]})

    def tell(self, text):
        self.talk.append({'role': 'user', 'parts': [{'text': text}]})


async def main():
    c = json.loads((WORK / 'mcp.json').read_text())['mcpServers']['bench']
    level = c['args'][-1]
    async with stdio_client(StdioServerParameters(command=c['command'], args=c['args'])) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        prompt = (WORK / 'prompt.txt').read_text()
        model = (Gemini if MODEL.startswith('gemini') else OpenAI)((await s.list_tools()).tools, prompt)
        say(type='prompt', model=MODEL, text=prompt)
        total, told, text, start, turns = [0, 0, 0], False, '', time.time(), 0
        while turns < TURNS[level] and time.time() - start < LIMIT[level]:
            turns += 1
            text, calls, used = await asyncio.to_thread(model.ask)
            total = [a + b for a, b in zip(total, used)]
            say(type='turn', turn=turns, text=text, calls=[{'name': n, 'args': a} for _, n, a in calls])
            if not calls:
                if level != '2':
                    break
                there = await s.call_tool('shell', {'command': CHECK})
                if told or '"exit_code": 0' in there.content[0].text:
                    break
                told = True
                model.tell(AGAIN)
                continue
            results = []
            for call, name, args in calls:
                try:
                    x = await s.call_tool(name, args)
                    out = '\n'.join(b.text for b in x.content if hasattr(b, 'text'))
                    pictures = [(b.mimeType, b.data) for b in x.content if getattr(b, 'type', '') == 'image']
                except Exception as e:
                    out, pictures = f'{type(e).__name__}: {e}', []
                say(type='tool', name=name, result=out or '(a picture)')
                results.append((call, name, out or ('the picture follows' if pictures else ''), pictures))
            model.give(results)
        say(type='result', result=text, turns=turns, usage={'input_tokens': total[0] - total[1], 'cache_read_input_tokens': total[1], 'output_tokens': total[2]})


asyncio.run(main())
