"""Allowlist forward proxy: the agent container's only way out of its sealed network.

Hosts come from policy.json (a copy of build/network_policy.json). A request is
passed only when its host matches an allow entry, matches no deny entry, uses an
allowed port and resolves to a public address. Every decision is appended to the
access log, which Harbor collects from this sidecar after the agent has finished.
"""
import ipaddress
import json
import os
import select
import socket
import socketserver
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

POLICY_PATH = Path(os.environ.get('TVB_EGRESS_POLICY', '/app/policy.json'))
LOG_LOCK = threading.Lock()
IDLE_SECONDS = 900
HEADER_LIMIT = 65_536


def flatten(groups: dict) -> list[str]:
    return [entry.lower() for group in groups.values() for entry in group]


def host_matches(host: str, entry: str) -> bool:
    """`example.com` matches that host only; `.example.com` matches its subdomains."""
    host = host.lower().rstrip('.')
    if entry.startswith('.'):
        return host.endswith(entry)
    return host == entry


def decide(host: str, port: int, policy: dict) -> tuple[bool, str]:
    """Return (allowed, reason). Deny entries win over allow entries."""
    host = host.lower().rstrip('.')
    if port not in policy['proxy']['ports_allowed']:
        return False, 'port'
    try:
        ipaddress.ip_address(host.strip('[]'))
        return False, 'ip_literal'
    except ValueError:
        pass
    for entry in flatten(policy['deny']):
        if host_matches(host, entry):
            return False, 'deny:' + entry
    for entry in flatten(policy['allow']):
        if host_matches(host, entry):
            return True, 'allow:' + entry
    return False, 'not_listed'


def public_address(host: str, port: int) -> tuple:
    """Resolve to a public address so the proxy cannot be aimed at the VM or its services."""
    for family, kind, proto, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        if ipaddress.ip_address(address[0]).is_global:
            return family, kind, proto, address
    raise OSError('no public address')


def record(log: Path, **entry) -> None:
    line = json.dumps({'time': round(time.time(), 3), **entry}, sort_keys=True) + '\n'
    with LOG_LOCK:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open('a') as stream:
            stream.write(line)


def relay(a: socket.socket, b: socket.socket) -> None:
    sockets = [a, b]
    while True:
        readable, _, failed = select.select(sockets, [], sockets, IDLE_SECONDS)
        if failed or not readable:
            return
        for source in readable:
            data = source.recv(65_536)
            if not data:
                return
            (b if source is a else a).sendall(data)


class Handler(socketserver.BaseRequestHandler):
    policy: dict = {}
    log: Path = Path('/dev/null')

    def refuse(self, status: str, **entry) -> None:
        record(self.log, decision='deny', **entry)
        body = b'refused by the TVB egress policy\n'
        self.request.sendall(f'HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n'
                             f'Connection: close\r\n\r\n'.encode() + body)

    def handle(self) -> None:
        self.request.settimeout(60)
        head = b''
        try:
            while b'\r\n\r\n' not in head:
                chunk = self.request.recv(8192)
                if not chunk or len(head) > HEADER_LIMIT:
                    return
                head += chunk
            header, _, rest = head.partition(b'\r\n\r\n')
            lines = header.decode('latin-1').split('\r\n')
            method, target, version = lines[0].split(' ', 2)
        except (OSError, ValueError):
            return
        try:
            if method.upper() == 'CONNECT':
                host, _, port = target.rpartition(':')
                self.forward(method, host.strip('[]'), int(port), None, rest)
            else:
                url = urlsplit(target)
                if url.scheme != 'http' or not url.hostname:
                    return self.refuse('400 Bad Request', method=method, target=target[:200],
                                       reason='not_a_proxy_request')
                path = (url.path or '/') + ('?' + url.query if url.query else '')
                kept = [line for line in lines[1:]
                        if not line.lower().startswith(('proxy-', 'connection:'))]
                request = '\r\n'.join([f'{method} {path} {version}', *kept,
                                       'Connection: close']).encode('latin-1') + b'\r\n\r\n'
                self.forward(method, url.hostname, url.port or 80, request, rest)
        except (OSError, ValueError) as error:
            record(self.log, decision='error', method=method, target=target[:200],
                   reason=type(error).__name__)

    def forward(self, method, host, port, request, rest) -> None:
        allowed, reason = decide(host, port, self.policy)
        if not allowed:
            return self.refuse('403 Forbidden', method=method, host=host, port=port, reason=reason)
        try:
            family, kind, proto, address = public_address(host, port)
        except OSError:
            return self.refuse('502 Bad Gateway', method=method, host=host, port=port,
                               reason='no_public_address')
        record(self.log, decision='allow', method=method, host=host, port=port, reason=reason)
        with socket.socket(family, kind, proto) as upstream:
            upstream.settimeout(60)
            upstream.connect(address)
            self.request.settimeout(None)
            upstream.settimeout(None)
            if request is None:
                self.request.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            else:
                upstream.sendall(request)
            if rest:
                upstream.sendall(rest)
            relay(self.request, upstream)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve() -> None:
    policy = json.loads(POLICY_PATH.read_text())
    Handler.policy = policy
    Handler.log = Path(policy['proxy']['log'])
    record(Handler.log, decision='start', policy_schema=policy['schema'])
    Server(('0.0.0.0', policy['proxy']['port']), Handler).serve_forever()


if __name__ == '__main__':
    serve()
