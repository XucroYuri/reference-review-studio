"""Disposable project, album, and HTTP fixtures for the browser checks."""
from contextlib import contextmanager
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sys
from threading import Thread
from time import monotonic
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from albums import Albums
from examples.make_demo import make_demo

DEMO_ITEMS = 2
QUEUE_ITEMS = 600
ALBUM_ITEMS = 240
FOLDED_ITEMS = 14
ALBUM_NAME = 'A · 合成原图'
OTHER_ALBUM = 'B · 合成原图'
AUTOMATIC_BOX = [40, 40, 160]


def make_demo_project(root):
    make_demo(root)
    return root


def make_long_project(demo, root):
    root.mkdir()
    for source in demo.iterdir():
        if source.suffix in ('.json', '.png'):
            shutil.copyfile(source, root / source.name)
    project_file = root / 'project.json'
    data = json.loads(project_file.read_text(encoding='utf-8'))
    template = data['items'][0]
    template['references'].append({'image': 'alternate.png', 'label': '第二张合成参考'})
    for number in range(DEMO_ITEMS + 1, QUEUE_ITEMS + 1):
        data['items'].append(dict(template, id=f'perf:{number:03}', title=f'合成样片 {number:03}',
                                  image='result.png' if number % 2 else 'alternate.png'))
    project_file.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return root


def seed_albums(project, gallery):
    for name in (ALBUM_NAME, OTHER_ALBUM):
        (gallery / name).mkdir(parents=True)
    albums = Albums(project, [gallery])
    library = sha256(str(gallery.resolve()).encode()).hexdigest()[:24]
    rows = []
    for album, visible, folded in ((ALBUM_NAME, ALBUM_ITEMS, FOLDED_ITEMS), (OTHER_ALBUM, 3, 0)):
        for number in range(1, visible + folded + 1):
            relative = f'{album}/synthetic-{number:03}.png'
            source = 'result.png' if number % 2 else 'alternate.png'
            path = gallery / relative
            shutil.copyfile(project / source, path)
            stat = path.stat()
            rows.append((library, relative, album, stat.st_mtime_ns, stat.st_size, 'synthetic',
                         json.dumps(AUTOMATIC_BOX), 'blur' if number > visible else ''))
    with albums.connect() as conn:
        conn.execute('INSERT INTO libraries(id,path,name) VALUES(?,?,?)',
                     (library, str(gallery.resolve()), '合成图库'))
        conn.executemany('''INSERT INTO photos(library,relative,album,modified,size,token,indexed,width,height,box,reason,sharpness)
            VALUES(?,?,?,?,?,?,1,240,300,?,?,80)''', rows)
    return albums, library


@contextmanager
def serve_project(project, albums=None, *, recheck_rate=0.0):
    studio = app.Studio(project, recheck_rate=recheck_rate)

    class QuietHandler(app.handler(studio, albums)):
        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), QuietHandler) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': .05}, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join(timeout=2)


def api(page, path):
    response = page.request.get(urljoin(page.url, path), timeout=6000)
    assert response.ok, f'{path}: {response.status} {response.text()}'
    return response.json()


def posted(path):
    return lambda response: (urlsplit(response.url).path == f'/api/{path}'
                             and response.request.method == 'POST')


@contextmanager
def saved_post(page, path):
    with page.expect_response(posted(path)) as event:
        yield
    assert event.value.ok, f'{path}: {event.value.status} {event.value.text()}'
    event.value.finished()


def wait_routings(page, routes):
    # A pending request is kept open by the Playwright route callback.
    # Poll a browser round trip to process callbacks, with a bounded deadline.
    deadline = monotonic() + 5
    while not routes and monotonic() < deadline:
        page.evaluate('new Promise(resolve => requestAnimationFrame(resolve))')
    assert routes, 'Expected browser request did not reach the intercepted route'


def press_retry(page, retry):
    expect(retry).to_be_visible()
    retry.focus()
    # Give the control native keyboard focus even after a pointer action.
    page.keyboard.press('Shift+Tab')
    page.keyboard.press('Tab')
    expect(retry).to_be_focused()
    assert retry.evaluate("node => node.matches(':focus-visible')")
    page.keyboard.press('Enter')
