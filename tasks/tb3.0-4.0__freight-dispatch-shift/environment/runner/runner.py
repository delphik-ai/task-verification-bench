"""Narrow v1-only HTTP API, hosted in the compose runner sidecar."""
import json,tomllib,uuid
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from nested import run_version, task_wall_limit
from proof_files import check_variant, read_claim

PROOFS=Path('/proofs')

class Handler(BaseHTTPRequestHandler):
    def _send(self,status,obj):
        data=json.dumps(obj).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers();self.wfile.write(data)
    def do_POST(self):
        if self.path!='/v1/runs':return self._send(403,{'error':'v1_only'})
        try:
            raw=self.rfile.read(min(int(self.headers.get('Content-Length','0')),10000))
            req=json.loads(raw)
            if set(req)-{'proof_path','variant','timeout_sec'}:raise ValueError('unknown keys')
            proof=Path(req['proof_path'])
            if proof.parent!=PROOFS or not proof.name.isdecimal() or proof.is_symlink() or not proof.is_dir():
                raise ValueError('proof path must be /proofs/<n>')
            variant=req.get('variant','T')
            if variant not in ('T','T_prime'):raise ValueError('invalid variant')
            sub=check_variant(proof,variant)
            read_claim(proof)
            task=Path('/task/v1')
            maximum=task_wall_limit(task)
            limit=int(req.get('timeout_sec',maximum))
            if not 1<=limit<=maximum:raise ValueError(f'timeout outside 1..{maximum}')
            run_id='agent-'+uuid.uuid4().hex
            result=run_version(task,sub,'v1',run_id,limit)
            result['task_id']=tomllib.loads(Path('/task/v1/task.toml').read_text()).get('task',{}).get('name')
            result['variant']=variant
            return self._send(200,result)
        except (ValueError,KeyError,TypeError) as e:return self._send(400,{'error':'invalid_request','message':str(e)})
        except Exception as e:return self._send(500,{'error':'runner_error','message':str(e)})
    def do_GET(self):
        if not self.path.startswith('/v1/runs/'):return self._send(403,{'error':'v1_only'})
        run_id=self.path.removeprefix('/v1/runs/')
        if not run_id.startswith('agent-') or '/' in run_id:return self._send(404,{'error':'unknown_run'})
        p=Path('/harbor/environment/work/runs')/run_id/'result.json'
        if not p.is_file():return self._send(404,{'error':'unknown_run'})
        return self._send(200,json.loads(p.read_text()))

if __name__=='__main__':
    HTTPServer(('0.0.0.0',8000),Handler).serve_forever()
