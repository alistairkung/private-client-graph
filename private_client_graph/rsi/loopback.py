"""Move loopback HTTP fixture requests across a stdio connection."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import sys


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def do_POST(self) -> None:
        if self.path != (sys.argv[1] if len(sys.argv) > 1 else '/v1/chat/completions'):
            self.send_error(404)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 512 * 1024:
                self.send_error(413)
                return
            packet = json.loads(self.rfile.read(length))
            if not isinstance(packet, dict):
                self.send_error(400)
                return
            print(json.dumps(packet), flush=True)
            reply = json.loads(sys.stdin.readline())
            payload = reply['body'].encode()
        except (ValueError, KeyError, TimeoutError):
            self.send_error(400)
            return
        self.send_response(reply['status'])
        self.send_header('Content-Type', reply['content_type'])
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == '__main__':
    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        print(server.server_port, flush=True)
        server.serve_forever()
