"""The two tools of the plain model review, served over MCP.   tools.py SOCKET LEVEL"""
import asyncio
import base64
import json
import shlex
import sys

from mcp.server.fastmcp import FastMCP, Image

SOCKET, LEVEL = sys.argv[1], sys.argv[2]
server = FastMCP('bench')
WHAT = {'1': 'Run a bash command in the container that holds the task folder (/work/task). git, ripgrep and python3 are there; no internet. '
             'One call shows at most 30000 characters of output, the beginning and the end; read longer text in pieces.',
        '3': 'Run a bash command in the container that holds the old task (/task/v1, read-only) and /proofs. python3, node, curl and ripgrep are there. '
             'One call shows at most 30000 characters of output, the beginning and the end; read longer text in pieces.',
        '2': 'Run a bash command in the container that holds the files (/work: task/, claims.json, where/). python3 with numpy, scipy, pandas, matplotlib, Pillow and tifffile, '
             'git and ripgrep are there; no internet. One call shows at most 30000 characters of output, the beginning and the end; read longer texts in parts of that size, '
             'so that nothing is left out. Write /work/answers.json with it.',
        '4': 'Run a bash command in the container that holds the task folder (/work/task). python3 (standard library), git and ripgrep are there; no Docker, '
             'so the task itself cannot be run. One call shows at most 30000 characters of output, the beginning and the end; read longer texts in parts of that size, '
             'so that nothing is left out. Edit the files with it.'}[LEVEL]


def cut(text, n):
    if len(text) <= n:
        return text
    a, z = n * 3 // 5, n * 2 // 5
    return f'{text[:a]}\n[... {len(text) - a - z} of {len(text)} characters left out here; print the text in smaller parts to read them ...]\n{text[-z:]}'


async def run(command, timeout):
    reader, writer = await asyncio.open_unix_connection(SOCKET, limit=1 << 26)
    writer.write((json.dumps({'command': command, 'timeout': timeout}) + '\n').encode())
    await writer.drain()
    out = json.loads(await reader.readline())
    writer.close()
    return out


@server.tool(description=WHAT)
async def shell(command: str, timeout_sec: int = 300) -> dict:
    out = await run(command, max(1, min(int(timeout_sec), 3600 if LEVEL == '3' else 1200)))
    return {k: cut(v, 30000 if k == 'stdout' else 5000) if isinstance(v, str) else v for k, v in out.items()}


@server.tool()
async def view_image(path: str):
    """Look at a picture (PNG or JPEG, up to 5 MB) in the container that holds the files. Data in another form: draw them into a PNG first."""
    p = shlex.quote(path)
    out = await run(f'[ -f {p} ] || {{ echo "no such file" >&2; exit 3; }}; [ $(stat -c %s {p}) -le 5000000 ] || {{ echo "larger than 5 MB" >&2; exit 4; }}; base64 -w0 {p}', 60)
    if out.get('exit_code') != 0 or not out.get('stdout'):
        return {'error': 'the picture could not be read', 'reason': (out.get('stderr') or out.get('error') or str(out))[-300:]}
    data = base64.b64decode(out['stdout'])
    return Image(data=data, format='jpeg' if data[:2] == b'\xff\xd8' else 'png')


server.run()
