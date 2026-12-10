from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .application import Quay
from .contracts import load_body, payload_bytes, response_headers


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, quay, **kwargs):
        self.quay = quay
        super().__init__(*args, **kwargs)

    def do_GET(self):
        self.answer(*self.quay.dispatch('GET', self.path, {}))

    def do_POST(self):
        try:
            payload = load_body(self.rfile, self.headers.get('Content-Length', 0))
        except ValueError as exc:
            self.answer(400, {'message': str(exc)})
            return
        self.answer(*self.quay.dispatch('POST', self.path, payload))

    def answer(self, code, payload):
        raw = payload_bytes(payload)
        self.send_response(code)
        for header, value in response_headers(code, payload, raw).items():
            self.send_header(header, value)
        self.end_headers()
        self.wfile.write(raw)


def listen(filename, host, port):
    with ThreadingHTTPServer((host, port), partial(Handler, quay=Quay(filename))) as service:
        service.serve_forever()
