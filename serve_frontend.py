"""Serve only explicitly allowed frontend resources, bound to loopback."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
ALLOWED = {'/', '/index.html', '/app.js', '/config.js', '/quotes.js', '/styles.css', '/assets/scripvigil-logo.svg', '/assets/scripvigil-mark.svg'}

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)
    def send_head(self):
        if urlsplit(self.path).path not in ALLOWED:
            self.send_error(404)
            return None
        if urlsplit(self.path).path == '/':
            self.path = '/index.html'
        return super().send_head()

if __name__ == '__main__':
    print('Private frontend: http://127.0.0.1:5500')
    ThreadingHTTPServer(('127.0.0.1', 5500), Handler).serve_forever()
