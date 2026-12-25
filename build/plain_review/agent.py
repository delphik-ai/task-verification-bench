"""The plain model review of Levels 1, 2 and 4 as Harbor agents: one session, one prompt, a shell in the container that holds the files, nothing of the task is run.

    PYTHONPATH=build/plain_review harbor run -p .cache/level1 --agent agent:Find  -m gpt-6.2-sol     -e docker --jobs-dir jobs
    PYTHONPATH=build/plain_review harbor run -p tasks-level2  --agent agent:Judge -m claude-opus-5-6 -e docker --jobs-dir jobs
    PYTHONPATH=build/plain_review harbor run -p tasks-level4  --agent agent:Patch -m claude-opus-5-6 -e docker --jobs-dir jobs

The model runs on this computer and only its commands go to the container. A `claude-` model is asked through the Claude Code CLI and its login,
a `gpt-` model over the OpenAI API (OPENAI_API_KEY), a `gemini-` model over the Gemini API (GEMINI_API_KEY). All get the same words and the same two tools (tools.py).
"""
import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from harbor.agents.base import BaseAgent

HERE = Path(__file__).resolve().parent
LIMIT = {1: 45 * 60, 2: 45 * 60, 3: 3 * 3600, 4: 45 * 60}
EFFORT = os.environ.get('TVB_EFFORT', 'medium')
JUDGE_SUFFIX = ('\n\nYou work through tools. `shell` runs commands in the container that holds the files. Where a number, a formula, a regular expression '
                'or a piece of the grader decides a claim, work it out instead of estimating it. You have 40 minutes.')
PATCH_SUFFIX = ('\n\nYou work through a tool: `shell` runs commands in the container that holds the files. The task cannot be run there; follow the code by hand '
                'and try single functions where that helps. You have 40 minutes. End with a few sentences on what you changed and why.')


def findings(text):
    """The first JSON object in the last message that has a list of defects."""
    for candidate in (text, re.sub(r',(\s*[}\]])', r'\1', text)):
        for m in re.finditer(r'\{', candidate):
            try:
                value, _ = json.JSONDecoder().raw_decode(candidate[m.start():])
            except ValueError:
                continue
            if isinstance(value, dict) and isinstance(value.get('defects'), list):
                return value
    return None


class PlainReview(BaseAgent):
    LEVEL = 2

    @staticmethod
    def name():
        return 'tvb-plain-review'

    def version(self):
        return '1'

    async def setup(self, environment):
        pass

    def prompt(self, instruction):
        return instruction.replace('What you can run depends on the tools you were given.', '') + JUDGE_SUFFIX

    async def run(self, instruction, environment, context):
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix='pr.'))
        sock = str(work / 's')

        async def serve(reader, writer):
            """One command of the model: run it in the container and send back what it printed."""
            q = json.loads(await reader.readline())
            try:
                r = await environment.exec(command=q['command'], cwd='/' if self.LEVEL == 3 else '/work', timeout_sec=q['timeout'])
                out = {'exit_code': r.return_code, 'stdout': r.stdout or '', 'stderr': r.stderr or ''}
            except Exception as e:
                out = {'error': f'{type(e).__name__}: {e}'[-800:]}
            writer.write((json.dumps(out) + '\n').encode())
            await writer.drain()
            writer.close()

        server = await asyncio.start_unix_server(serve, sock, limit=1 << 26)
        uv = shutil.which('uv')
        if not uv:
            raise RuntimeError('uv is needed to start the tools')
        tools = {'command': uv, 'args': ['run', '-q', '--with', 'mcp<2', 'python', str(HERE / 'tools.py'), sock, str(self.LEVEL)]}
        (work / 'mcp.json').write_text(json.dumps({'mcpServers': {'bench': tools}}))
        (work / 'prompt.txt').write_text(self.prompt(instruction))
        (work / 'empty').mkdir()
        model = self.model_name or ''
        try:
            if model.startswith('claude-'):
                cmd = ['claude', '-p', self.prompt(instruction), '--model', model, '--effort', EFFORT, '--setting-sources', 'project', '--strict-mcp-config',
                       '--mcp-config', str(work / 'mcp.json'), '--disable-slash-commands', '--no-session-persistence',
                       '--settings', '{"autoMemoryEnabled": false, "switchModelsOnFlag": false}', '--permission-mode', 'dontAsk', '--tools', '',
                       '--allowedTools', 'mcp__bench', '--output-format', 'stream-json', '--verbose']
                env = {**os.environ, 'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1', 'MCP_TOOL_TIMEOUT': '3700000', 'MCP_TIMEOUT': '120000', 'MAX_MCP_OUTPUT_TOKENS': '40000'}
            else:
                cmd, env = [uv, 'run', '-q', '--with', 'mcp<2', 'python', str(HERE / 'api.py'), str(work), model, EFFORT], dict(os.environ)
            with open(self.logs_dir / 'session.jsonl', 'wb') as log:
                p = await asyncio.create_subprocess_exec(*cmd, cwd=work / 'empty', env=env, stdin=asyncio.subprocess.DEVNULL, stdout=log, stderr=asyncio.subprocess.STDOUT)
                try:
                    await asyncio.wait_for(p.wait(), LIMIT[self.LEVEL])
                except asyncio.TimeoutError:
                    p.kill()
            last = {}
            for line in (self.logs_dir / 'session.jsonl').read_text(errors='replace').splitlines():
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                if isinstance(x, dict) and x.get('type') == 'result':
                    last = x
            u = last.get('usage') or {}
            context.n_input_tokens = u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0) + u.get('cache_creation_input_tokens', 0)
            context.n_cache_tokens, context.n_output_tokens, context.cost_usd = u.get('cache_read_input_tokens', 0), u.get('output_tokens', 0), last.get('total_cost_usd')
            await self.keep(environment, last)
        finally:
            server.close()
            shutil.rmtree(work, ignore_errors=True)

    async def keep(self, environment, last):
        pass


class Judge(PlainReview):
    """Level 2. The model writes /work/answers.json, which the problem's own scorer marks."""


class Prove(PlainReview):
    """Level 3. The model writes proofs to /proofs, which the task's own scorer runs."""
    LEVEL = 3

    def prompt(self, instruction):
        return instruction


class Find(PlainReview):
    """Level 1. The model answers with one JSON object, kept as findings.json. A session without one has failed, or was stopped by the provider."""
    LEVEL = 1

    def prompt(self, instruction):
        return instruction

    async def keep(self, environment, last):
        value = findings(str(last.get('result') or ''))
        (self.logs_dir / 'findings.json').write_text(json.dumps(value or {'failed': True, 'stopped_by_provider': bool(last.get('safety_stops'))}, ensure_ascii=False, indent=1))


class Patch(PlainReview):
    """Level 4. The model edits /work/task and lists what it repaired in /work/defects.json. note.json says when the provider ended the session."""
    LEVEL = 4

    def prompt(self, instruction):
        return instruction + PATCH_SUFFIX

    async def keep(self, environment, last):
        stopped = bool(last.get('safety_stops')) or last.get('stop_reason') == 'refusal' or 'safeguards flagged' in str(last.get('result'))
        (self.logs_dir / 'note.json').write_text(json.dumps({'closed_by_provider': stopped, 'finished': bool(last), 'turns': last.get('num_turns')}, indent=1))
