#!/usr/bin/env python3
"""Check the portable archive, the local gallery, and optionally a local Penpot import."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile
import subprocess
import sys

from build_design import HERE, ROOT_ID, uid


class Prototype:
    def __init__(self, archive):
        manifest = json.loads(archive.read('manifest.json'))
        assert (manifest['type'], manifest['version']) == ('penpot/export-files', 1)
        file_id = manifest['files'][0]['id']
        base = f'files/{file_id}'
        file = json.loads(archive.read(base + '.json'))
        assert file['id'] == file_id and file['version'] == 67
        names = archive.namelist()
        assert len(names) == len(set(names))
        page_id = uid('prototype')
        pages = [n for n in names if n.startswith(base + '/pages/') and n.count('/') == 3]
        assert len(pages) == 3
        self.objects = {}
        self.frames = {}
        self.links = 0
        media = set()
        for path in names:
            if path.startswith(base + '/media/'):
                item = json.loads(archive.read(path))
                media.add(item['id'])
                obj = 'objects/' + item['mediaId']
                data = archive.read(obj + '.jpg')
                assert data[:2] == b'\xff\xd8' and json.loads(archive.read(obj + '.json'))['size'] == len(data)
        for path in pages:
            page = json.loads(archive.read(path))
            folder = path.removesuffix('.json') + '/'
            objects = {Path(n).stem: json.loads(archive.read(n)) for n in names if n.startswith(folder)}
            frames = objects[ROOT_ID]['shapes']
            for shape_id, shape in objects.items():
                assert shape_id == shape['id'] and shape['pageId'] == page['id']
                assert shape['parentId'] in objects and shape['frameId'] in objects
                if shape_id != ROOT_ID:
                    assert shape_id in objects[shape['parentId']]['shapes']
                for fill in shape.get('fills', []):
                    if 'fillImage' in fill:
                        assert fill['fillImage']['id'] in media
                for action in shape.get('interactions', []):
                    self.links += 1
                    assert action['eventType'] == 'click'
                    assert action['actionType'] in ('navigate', 'open-overlay', 'close-overlay')
                    if action['actionType'] != 'close-overlay':
                        assert action['destination'] in frames
                        assert objects[action['destination']]['type'] == 'frame'
            if page['id'] == page_id:
                self.objects = objects
                self.frames = {identifier: objects[identifier] for identifier in frames}
                start = next(iter(page['flows'].values()))['startingFrame']
                assert start == frames[-1] == self.id('review-0')
        assert self.links > 0 and len(media) == 6
        self.reachable()

    def id(self, key):
        return uid(f'{uid("prototype")}/{key}')

    def reachable(self):
        pending = [self.id('review-0')]
        seen = set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            for child in self.frames[current]['shapes']:
                for action in self.objects[child].get('interactions', []):
                    if action.get('destination'):
                        pending.append(action['destination'])
        assert seen == self.frames.keys(), 'Unreachable Penpot board'

    def hotspot(self, board, label):
        objects = [self.objects[child] for child in self.frames[self.id(board)]['shapes']]
        return next(shape for shape in reversed(objects) if shape['name'] == '点击 · ' + label)


def check_archive():
    with TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, str(HERE / 'build_design.py'), '--output', tmp], check=True)
        for name in ('review-desk.penpot', 'wireframes.svg'):
            assert (HERE / name).read_bytes() == (Path(tmp) / name).read_bytes(), f'Rebuild {name}'
    root = ElementTree.parse(HERE / 'wireframes.svg').getroot()
    assert root.tag == '{http://www.w3.org/2000/svg}svg'
    with ZipFile(HERE / 'review-desk.penpot') as archive:
        assert archive.testzip() is None
        prototype = Prototype(archive)
        print(f'Validated {len(prototype.frames)} reachable native boards and {prototype.links} hotspot interactions.')
        return prototype


def loopback(url):
    if urlsplit(url).scheme != 'http' or urlsplit(url).hostname not in ('127.0.0.1', 'localhost'):
        raise argparse.ArgumentTypeError('Use the URL of a local loopback service.')
    return url


def check_gallery(browser, base):
    from playwright.sync_api import expect

    page = browser.new_page(viewport={'width': 1440, 'height': 1000}, reduced_motion='reduce')
    page.set_default_timeout(13000)
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.goto(base.rstrip('/') + '/design/')
    state = page.locator('#state-status')
    frame = page.frame_locator('#viewer')
    for case, selector in [('review', '#slot-main .loaded'), ('preference', '#toast-reason'), ('reason', '#aesthetic-bar'),
                           ('dimensions', '#inspector.open'), ('details', '#inspector-info.open'), ('queue', '#queue.open'),
                           ('settings', '#filters.open'), ('empty', '#empty'), ('album', '#photos .album-photo'),
                           ('picks', '#export'), ('folded', '#undo-visibility'), ('crop', '#editor[open] #crop-handle')]:
        if case != 'review':
            page.select_option('#example', case)
        expect(state).to_have_text('合成数据 · 可直接操作')
        expect(frame.locator(selector).first).to_be_visible()
        if case in ('preference', 'reason'):
            expect(frame.locator('#counter-now')).to_have_text('2')
        if case == 'picks':
            for box in frame.locator('#photos .album-photo').first.get_by_role('checkbox').all():
                expect(box).to_be_checked()
        if case == 'folded':
            frame.locator('#undo-visibility').click()
            expect(frame.locator('#photos .album-photo')).to_have_count(2)
    page.select_option('#theme', 'dark')
    expect(frame.locator('html')).to_have_attribute('data-color', 'dark')
    outline, handle = frame.locator('#crop-outline'), frame.locator('#crop-handle')
    for element, slider, delta in [(outline, '#crop-x', 12), (handle, '#crop-side', -14)]:
        bounds = element.bounding_box()
        before = frame.locator(slider).input_value()
        x, y = bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + delta, y + delta, steps=4)
        page.mouse.up()
        expect(frame.locator(slider)).not_to_have_value(before)
    frame.locator('#save-box').click()
    expect(frame.locator('#editor')).not_to_be_visible()
    page.select_option('#example', 'review')
    expect(state).to_have_text('合成数据 · 可直接操作')
    page.select_option('#viewport', 'phone')
    expect(frame.locator('#compare')).to_be_visible()
    frame.locator('#compare').click()
    expect(frame.locator('#frame-ref')).to_be_visible()
    with page.expect_download() as event:
        page.get_by_role('link', name='下载 Penpot').click()
    assert Path(event.value.path()).read_bytes() == (HERE / 'review-desk.penpot').read_bytes()
    assert not errors, errors
    page.close()
    print('Gallery passed 12 live states, dark theme, 390px reference switch, drag, resize, save and download.')


def check_native(context, viewer, prototype):
    from playwright.sync_api import expect

    page = context.new_page()
    page.set_default_timeout(12000)
    page.goto(viewer)

    def node(shape_id):
        return page.locator(f'svg[class*="not-fixed"] g[id="shape-{shape_id}"]').last

    def expect_board(key):
        expect(node(prototype.id(key))).to_be_visible(timeout=20000)

    transitions = []

    def activate(board, label, destination=None):
        shape = prototype.hotspot(board, label)
        locator = node(shape['id'])
        locator.click()
        transitions.append(label)
        if destination:
            expect_board(destination)

    expect_board('review-0')
    activate('review-0', '下一张', 'review-1')
    activate('review-1', '上一张', 'review-0')
    activate('review-0', '有些像', 'saved-0')
    activate('saved-0', '补充原因', 'reason-0')
    activate('reason-0', '显老', 'reason-saved-0')
    activate('reason-saved-0', '撤销', 'saved-0')
    activate('saved-0', '撤销', 'review-0')
    for label, board in [('维度', 'dimensions'), ('详情', 'details'), ('队列', 'queue')]:
        activate('review-0', label, board)
        activate(board, '关闭')
        expect(node(prototype.id(board))).not_to_be_visible()
    activate('review-0', '筛选与设置', 'settings')
    activate('settings', '深色', 'dark-review-0')
    activate('dark-review-0', '原图相册', 'dark-album')
    activate('dark-album', '选用方裁', 'dark-album-selected')
    activate('dark-album-selected', '选用原图', 'dark-album-both')
    activate('dark-album-both', '折叠此图', 'dark-album-folded-both')
    activate('dark-album-folded-both', '撤销', 'dark-album-both')
    activate('dark-album-both', '调整方裁', 'dark-crop-both')
    activate('dark-crop-both', '调整裁剪框大小', 'dark-crop-adjusted-both')
    activate('dark-crop-adjusted-both', '保存方裁', 'dark-album-crop-saved-both')
    # Check that both images finished decoding in the actual local Penpot viewer.
    image_urls = node(prototype.id('dark-album-crop-saved-both')).locator('image').evaluate_all(
        "nodes => nodes.map(el => el.href.baseVal)")
    assert len(image_urls) >= 2 and all(image_urls)
    for url in image_urls:
        assert page.evaluate('''async url => {const image = new Image(); image.src = url;
           await image.decode(); return image.naturalWidth > 0;}''', url)
    page.close()
    print(f'Native Penpot presentation passed {len(transitions)} pointer transitions, including overlay close, reason, undo, theme and crop states.')



def check_storybook(browser, base):
    from playwright.sync_api import expect
    from urllib.parse import urlencode

    page = browser.new_page(viewport={'width': 1440, 'height': 1000})
    base = base.rstrip('/')
    entries = page.request.get(base + '/index.json').json()['entries']
    assert len(entries) == 12
    story_id = next(key for key in entries if key.endswith('--reason'))
    page.goto(base + '/iframe.html?' + urlencode(dict(id=story_id, viewMode='story')))
    desk = page.frame_locator('#storybook-root iframe').frame_locator('#viewer')
    reason = desk.locator('#aesthetic-bar [data-reason="显老"]')
    expect(reason).to_be_visible(timeout=12000)
    reason.click()
    expect(desk.locator('#toast-text')).to_contain_text('显老')
    body = desk.locator('body')
    body.evaluate("node => node.dataset.visit = 'original'")
    for theme, viewport in [('dark', 'phone'), ('light', 'desktop')]:
        page.evaluate('''({storyId, updatedArgs}) => window.__STORYBOOK_ADDONS_CHANNEL__.emit(
            'updateStoryArgs', {storyId, updatedArgs})''', {'storyId': story_id, 'updatedArgs': dict(theme=theme, viewport=viewport)})
        expect(desk.locator('html')).to_have_attribute('data-color', theme)
        expect(page.frame_locator('#storybook-root iframe').locator('#viewer')).to_have_attribute('data-width', viewport)
        expect(body).to_have_attribute('data-visit', 'original')
        expect(desk.locator('#toast-text')).to_contain_text('显老')
    page.close()
    print('Storybook served 12 stories and preserved the live reason across theme and viewport changes.')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--roundtrip', type=Path, help='validate a file exported by Penpot after importing the prototype')
    parser.add_argument('--storybook', type=loopback, help='local Storybook dev or static server on port 6006')
    parser.add_argument('--gallery', type=loopback, help='e.g. http://127.0.0.1:8769')
    parser.add_argument('--penpot-viewer', type=loopback, help='local Penpot presentation URL at the start of the flow')
    parser.add_argument('--storage-state', type=Path, help='optional Playwright login state for your disposable Penpot instance')
    parser.add_argument('--browser', help='optional path to Chrome/Chromium')
    args = parser.parse_args()
    prototype = check_archive()
    if args.roundtrip:
        with ZipFile(args.roundtrip) as archive:
            exported = Prototype(archive)
            assert exported.frames.keys() == prototype.frames.keys() and exported.links == prototype.links
        print('Re-exported Penpot file preserved boards, image objects and interaction targets.')
    if args.gallery or args.penpot_viewer or args.storybook:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.browser)
            try:
                if args.gallery:
                    check_gallery(browser, args.gallery)
                if args.storybook:
                    check_storybook(browser, args.storybook)
                if args.penpot_viewer:
                    with browser.new_context(storage_state=args.storage_state, locale='en-US',
                                             viewport={'width': 1500, 'height': 1030}) as context:
                        check_native(context, args.penpot_viewer, prototype)
            finally:
                browser.close()


if __name__ == '__main__':
    main()
