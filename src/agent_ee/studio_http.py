"""Loopback transport for Studio. Serve the UI and requested exports only."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
from urllib.parse import urlsplit

from .catalog import strict_json
from .studio import Busy
from .studio_job import FILE_NAME

ASSETS = Path(__file__).with_name('studio_assets')
VENDOR = Path(__file__).with_name('viewer_assets') / 'vendor'
MIME = {
    '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
    '.svg': 'image/svg+xml', '.png': 'image/png', '.glb': 'model/gltf-binary', '.pdf': 'application/pdf',
    '.json': 'application/json', '.csv': 'text/csv; charset=utf-8',
    '.txt': 'text/plain; charset=utf-8', '.zip': 'application/zip',
}
# The sole inline script is the import map for the bundled three.js modules.
CSP = ("default-src 'self'; script-src 'self' 'sha256-y0joblgLTLFGhbj/xXhGS1SyGmxly/oZpyENyx9LBXI='; "
       "img-src 'self' data: blob:; connect-src 'self' blob:; base-uri 'none'; "
       "object-src 'none'; frame-ancestors 'none'; form-action 'self'")
LIMIT = 256 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = 'agent-ee'
    sys_version = ''

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, *args):
        # Never print the private session path, filenames or design briefs.
        pass

    def _headers(self, status, size, mime, name=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(size))
        self.send_header('Content-Security-Policy', CSP)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cache-Control', 'no-store')
        if name:
            kind = 'inline' if mime in ('image/png', 'model/gltf-binary') else 'attachment'
            self.send_header('Content-Disposition', f'{kind}; filename="{name}"')
        self.end_headers()

    def _reply(self, status, body, mime='application/json'):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode()
        self._headers(status, len(body), mime)
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _body(self):
        if self.headers.get_content_type() != 'application/json' or 'Transfer-Encoding' in self.headers:
            raise ValueError('Send a JSON request with a known length.')
        lengths = self.headers.get_all('Content-Length') or []
        if len(lengths) != 1 or not re.fullmatch('[0-9]{1,7}', lengths[0]):
            raise ValueError('Invalid request length.')
        length = int(lengths[0])
        if not 0 < length <= LIMIT:
            raise ValueError(f'Request size must be between 1 and {LIMIT} bytes.')
        data = self.rfile.read(length)
        if len(data) != length:
            raise ValueError('Incomplete request.')
        return strict_json(data.decode('utf-8'))

    def _project(self, job, status=200):
        for item in job.get('output', {}).get('files', []):
            if not FILE_NAME.fullmatch(item['file']):
                raise ValueError('Unrecognized download name.')
            item['url'] = f"{self.server.prefix}api/jobs/{job['id']}/files/{item['file']}"
        self._reply(status, job)

    def _download(self, job, name):
        if not FILE_NAME.fullmatch(name) or job['state'] not in ('complete', 'failed'):
            raise FileNotFoundError
        item = next((f for f in job.get('output', {}).get('files', []) if f['file'] == name), None)
        if not item or (item['group'] == 'fabrication' and job['state'] != 'complete'):
            raise FileNotFoundError
        folder = self.server.workspace.project_dir(job['id'])
        # Open each component relative to the previous one, never through a link.
        fd = os.open(folder.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for component in (folder.name, 'downloads'):
                child = os.open(component, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
            source = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
        finally:
            os.close(fd)
        with os.fdopen(source, 'rb') as stream:
            info = os.fstat(source)
            if not stat.S_ISREG(info.st_mode):
                raise FileNotFoundError
            if info.st_size != item['bytes'] or hashlib.file_digest(stream, 'sha256').hexdigest() != item['sha256']:
                self._reply(409, {'error': 'This file changed after the build. Rebuild to export it again.'})
                return
            stream.seek(0)
            mime = MIME.get(Path(name).suffix, 'application/octet-stream')
            self._headers(200, info.st_size, mime, name)
            if self.command != 'HEAD':
                shutil.copyfileobj(stream, self.wfile)

    def _route(self):
        target = urlsplit(self.path)
        path = target.path
        post = self.command == 'POST'
        if (self.headers.get_all('Host') != [self.server.authority] or target.scheme or target.netloc
                or self.headers.get('Sec-Fetch-Site') not in (None, 'none', 'same-origin')
                or self.headers.get('Origin', self.server.origin) != self.server.origin
                or post and self.headers.get('X-Agent-EE') != 'studio'):
            return self._reply(403, {'error': 'Open the private Studio link in this browser.'})
        if not post and path in self.server.static:
            asset = self.server.static[path]
            return self._reply(200, asset.read_bytes(), MIME[asset.suffix])
        if not path.startswith(self.server.prefix):
            raise FileNotFoundError
        route = path.removeprefix(self.server.prefix)
        space = self.server.workspace
        if not post:
            if not route:
                return self._reply(200, (ASSETS / 'index.html').read_bytes(), 'text/html; charset=utf-8')
            if route == 'api/config':
                return self._reply(200, space.config())
            if route == 'api/workspace':
                return self._reply(200, space.config(probe=False))
            if route == 'api/examples':
                from .studio_intent import offline_examples
                return self._reply(200, offline_examples())
        elif route == 'api/starter':
            from .studio_intent import starter_design
            body = self._body()
            if not isinstance(body, dict) or set(body) != {'values'}:
                raise ValueError('Send only the starter values.')
            return self._reply(200, starter_design(body['values']))
        elif route == 'api/jobs':
            return self._project(space.submit(self._body()), 202)
        match = re.fullmatch(r'api/jobs/([a-f0-9]{32})(?:/(cancel|files/[^/]+))?', route)
        if match:
            job_id, action = match.groups()
            if not post and action is None:
                return self._project(space.get(job_id))
            if not post and action and action.startswith('files/'):
                return self._download(space.get(job_id), action.removeprefix('files/'))
            if post and action == 'cancel' and self._body() == {}:
                return self._project(space.cancel(job_id))
        raise FileNotFoundError

    def do_GET(self):
        try:
            self._route()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except Busy as exc:
            self._reply(409, {'error': str(exc)})
        except (FileNotFoundError, NotADirectoryError):
            self._reply(404, {'error': 'No such project or file in this Studio session.'})
        except (ValueError, TypeError, KeyError) as exc:
            self._reply(400, {'error': str(exc)})
        except OSError:
            self._reply(500, {'error': 'Could not read or write the requested workspace file.'})

    do_HEAD = do_GET
    do_POST = do_GET


def serve(workspace, port=0):
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.workspace = workspace
    server.authority = f'127.0.0.1:{server.server_port}'
    server.origin = f'http://{server.authority}'
    server.prefix = '/' + secrets.token_urlsafe(32) + '/'
    server.url = server.origin + server.prefix
    server.static = {
        prefix + asset.name: asset
        for folder, prefix in ((ASSETS, '/'), (VENDOR, '/vendor/'))
        for asset in folder.iterdir()
        if asset.suffix in ('.js', '.css', '.png', '.svg') and asset.is_file() and not asset.is_symlink()
    }
    return server
