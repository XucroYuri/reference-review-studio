r"""Run the review and album browser checks against disposable local projects.

    axe_dir=$(mktemp -d)
    npm pack --offline --pack-destination "$axe_dir" \
      https://registry.npmjs.org/axe-core/-/axe-core-4.14.1.tgz
    tar -xzf "$axe_dir/axe-core-4.14.1.tgz" -C "$axe_dir" package/axe.min.js
    uv run --offline --no-project --with playwright --with pillow \
      python tests/browser_smoke.py --axe "$axe_dir/package/axe.min.js"

Omit `--offline` for a cache miss. Installed Chrome is the Chromium default.
Add `--engine chromium --engine firefox --engine webkit` for all three engines.
If needed, install patched Firefox/WebKit with `uv run --no-project --with
playwright playwright install firefox webkit`. Existing caches also work via
`PLAYWRIGHT_BROWSERS_PATH`. Pillow is used by the server to serve album previews.

Pass `--suite performance` to run only the Chromium timing check. State times
run from in-page event dispatch to the first rAF observing the expected DOM.
Frame gaps are rAF timestamp differences over windows of at least 350 ms. A
long gap exceeds 1.5 times the idle median frame interval. These headless
synthetic measurements include local request/decoding work where it gates the
observed state. Results are specific to the host and headless browser.

The optional positional URL runs review checks against a fresh two-image demo
with `--browser` and `--screenshot` supported for the existing external flow.
That flow writes verdicts to the provided project.
"""
import argparse
from contextlib import contextmanager
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from playwright.sync_api import Error, expect, sync_playwright

from browser_accessibility import assert_geometry, verify_compact_comparison, verify_matrix
from browser_albums import verify_albums
from browser_fixtures import (
    DEMO_ITEMS, QUEUE_ITEMS, api, app, make_demo_project, make_long_project, posted, press_retry, saved_post, seed_albums, serve_project,
    wait_routings,
)
from browser_performance import verify_performance

FIRST = 'demo:01'
SECOND = 'demo:02'
GROUP = {'preference', 'likeness', 'aesthetic'}


@contextmanager
def checked_page(browser, **options):
    with browser.new_context(accept_downloads=True, **options) as context:
        page = context.new_page()
        page.set_default_timeout(6000)
        page.set_default_navigation_timeout(12000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        yield page
        assert not errors, errors


def verdict(page, level):
    return page.locator(f'.verdict[data-preference="{level}"]')


def stage_ready(page, number):
    expect(page.locator('#counter-now')).to_have_text(str(number))
    expect(verdict(page, 1)).to_be_enabled()
    expect(page.locator('#slot-main img.loaded').last).to_be_visible()


def rows(page, item=FIRST):
    return api(page, '/api/project')['ratings'].get(item, {})



def set_auto_advance(page, on):
    page.locator('#open-filters').focus()
    page.keyboard.press('Enter')
    setting = page.locator('#auto-advance')
    if not setting.is_visible():
        page.locator('#filters summary').click()
    setting.set_checked(on)
    page.keyboard.press('Escape')
    expect(page.locator('#filters')).to_be_hidden()
    expect(page.locator('#open-filters')).to_be_focused()


def open_queue(page, current):
    page.locator('#open-queue').focus()
    page.keyboard.press('Enter')
    queue = page.locator('#queue')
    expect(queue).to_be_visible()
    expect(queue.locator('.queue-item[aria-current=true]')).to_contain_text(current)
    expect(queue.locator('.queue-item[aria-current=true]')).to_be_focused()
    return queue


def verify_review(page, url):
    page.goto(url)
    expect(page.locator('#counter-total')).to_have_text(str(DEMO_ITEMS))
    stage_ready(page, 1)
    expect(page.locator('#shot-title')).to_contain_text('绿色上衣')
    expect(page.locator('.verdict')).to_have_count(5)
    expect(verdict(page, 1)).to_have_attribute('aria-pressed', 'false')

    page.locator('#zoom-output').focus()
    page.keyboard.press('Enter')
    expect(page.locator('#lightbox')).to_be_visible()
    expect(page.locator('#lightbox-close')).to_be_focused()
    page.keyboard.press('Shift+Tab')
    expect(page.locator('#lightbox-close')).to_be_focused()
    page.keyboard.press('Escape')
    expect(page.locator('#lightbox')).to_be_hidden()
    expect(page.locator('#zoom-output')).to_be_focused()

    set_auto_advance(page, False)
    queue = open_queue(page, '绿色上衣')
    expect(queue.locator('.queue-item')).to_have_count(DEMO_ITEMS)
    queue.locator('.queue-item').first.evaluate('node => window.__fixtureQueueRow = node')
    page.keyboard.press('ArrowDown')
    expect(queue.locator('.queue-item').nth(1)).to_be_focused()
    expect(queue.locator('.queue-item').nth(0)).to_have_attribute('aria-current', 'true')
    page.keyboard.press('Tab')
    expect(page.locator('#close-queue')).to_be_focused()
    page.keyboard.press('Shift+Tab')
    expect(queue.locator('.queue-item').nth(1)).to_be_focused()
    page.keyboard.press('Enter')
    expect(queue).to_be_hidden()
    stage_ready(page, 2)
    page.locator('#previous-sample').click()
    stage_ready(page, 1)

    with saved_post(page, 'preference'):
        page.keyboard.press('1')
    expect(verdict(page, 1)).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('#toast-text')).to_contain_text('很像 · 喜欢')
    initial = rows(page)
    assert initial['preference']['score'] == initial['likeness']['score'] == 1
    assert initial['wardrobe']['reviewer'] == '系统'
    assert 'artifacts' not in initial
    queue = open_queue(page, '绿色上衣')
    marked = queue.locator('.queue-item').first
    expect(marked).to_contain_text('很像 · 喜欢')
    assert marked.evaluate('node => node === window.__fixtureQueueRow')
    page.keyboard.press('Escape')
    expect(page.locator('#open-queue')).to_be_focused()

    with saved_post(page, 'preference'):
        verdict(page, 1).click()
    expect(verdict(page, 1)).to_have_attribute('aria-pressed', 'false')
    assert GROUP.isdisjoint(rows(page))
    with saved_post(page, 'undo'):
        page.locator('#undo-last').click()
    expect(verdict(page, 1)).to_have_attribute('aria-pressed', 'true')
    assert rows(page)['preference']['score'] == 1
    with saved_post(page, 'undo'):
        page.keyboard.press('u')
    expect(verdict(page, 1)).to_have_attribute('aria-pressed', 'false')
    assert (GROUP | {'wardrobe'}).isdisjoint(rows(page))
    queue = open_queue(page, '绿色上衣')
    expect(queue.locator('.queue-item').first).to_contain_text('未判断')
    page.keyboard.press('Escape')
    expect(queue).to_be_hidden()

    set_auto_advance(page, True)
    with saved_post(page, 'preference'):
        page.keyboard.press('2')
    expect(page.locator('#aesthetic-bar')).to_be_hidden()
    stage_ready(page, 2)
    expect(page.locator('#toast-reason')).to_be_visible()
    assert rows(page)['preference']['score'] == 2
    assert rows(page)['aesthetic']['note'] == ''
    page.locator('#toast-reason').click()
    expect(page.locator('#aesthetic-bar')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#aesthetic-bar')).to_be_hidden()
    stage_ready(page, 2)
    page.locator('#toast-reason').click()
    expect(page.locator('#aesthetic-bar')).to_be_visible()
    with saved_post(page, 'preference'):
        page.keyboard.press('1')
    exported = api(page, '/api/export')
    assert exported['preference'][FIRST]['level'] == 2
    assert exported['aesthetic'][FIRST]['reason'] == '显老'
    assert exported['likeness'][FIRST]['decision'] == 'yes'
    assert GROUP.isdisjoint(rows(page, SECOND))
    with saved_post(page, 'undo'):
        page.keyboard.press('u')
    assert rows(page)['preference']['score'] == 2
    assert rows(page)['aesthetic']['note'] == ''
    with saved_post(page, 'undo'):
        page.keyboard.press('u')
    assert (GROUP | {'wardrobe'}).isdisjoint(rows(page))

    set_auto_advance(page, False)
    if page.locator('#counter-now').text_content() == '2':
        page.locator('#previous-sample').click()
    stage_ready(page, 1)
    with saved_post(page, 'preference'):
        page.keyboard.press('3')
    assert rows(page)['likeness']['state'] == 'pending'
    with saved_post(page, 'preference'):
        page.keyboard.press('5')
    assert rows(page)['likeness']['score'] == 0
    with saved_post(page, 'preference'):
        verdict(page, 4).click()
    expect(verdict(page, 4)).to_have_attribute('aria-pressed', 'true')
    assert rows(page)['preference']['score'] == 4

    page.locator('#open-inspector').focus()
    page.keyboard.press('d')
    expect(page.locator('#inspector')).to_be_visible()
    wardrobe = page.locator('.chip[data-dim="wardrobe"]')
    wardrobe.click()
    expect(wardrobe).to_be_focused()
    with saved_post(page, 'rating'):
        page.keyboard.press('a')
    expect(wardrobe).to_contain_text('采用 AI 4 星')
    assert rows(page)['wardrobe']['source'] == 'adopted_ai'
    for state in ('rated', 'pending', 'rated'):
        with saved_post(page, 'rating'):
            page.keyboard.press('0')
        assert rows(page)['wardrobe']['state'] == state
    expect(wardrobe).to_contain_text('0 星')
    expression = page.locator('.chip[data-dim="expression"]')
    expression.click()
    for state in ('not_applicable', 'pending'):
        with saved_post(page, 'rating'):
            page.keyboard.press('x')
        assert rows(page)['expression']['state'] == state
    with saved_post(page, 'rating'):
        page.locator('#chip-na').click()
    expect(expression).to_contain_text('不适用')
    page.keyboard.press('Escape')
    expect(page.locator('#open-inspector')).to_be_focused()

    page.locator('#open-info').focus()
    page.keyboard.press('i')
    expect(page.locator('#inspector-info')).to_be_visible()
    expect(page.locator('#info section').first).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#open-info')).to_be_focused()

    page.reload()
    stage_ready(page, 1)
    expect(verdict(page, 4)).to_have_attribute('aria-pressed', 'true')
    page.keyboard.press('d')
    expect(wardrobe).to_contain_text('0 星')
    expect(expression).to_contain_text('不适用')
    page.keyboard.press('Escape')

    page.locator('#open-filters').click()
    search = page.locator('#search')
    expect(search).to_be_focused()
    page.keyboard.press('ArrowRight')
    expect(page.locator('#counter-now')).to_have_text('1')
    with page.expect_download() as event:
        page.get_by_role('link', name='导出复核记录').click()
    exported = json.loads(event.value.path().read_text(encoding='utf-8'))
    assert exported['preference'][FIRST]['level'] == 4
    assert exported['likeness'][FIRST]['decision'] == 'no'
    assert exported['human'][FIRST]['wardrobe']['score'] == 0
    assert exported['human'][FIRST]['expression']['state'] == 'not_applicable'
    search.fill('红色')
    expect(page.locator('#counter-total')).to_have_text('1')
    expect(page.locator('#shot-title')).to_contain_text('红色上衣')
    search.fill('无匹配合成样片')
    expect(page.locator('#counter-total')).to_have_text('0')
    expect(page.locator('#empty')).to_be_visible()
    expect(verdict(page, 4)).to_be_disabled()
    search.fill('')
    page.locator('#preference-filter').select_option('4')
    expect(page.locator('#counter-total')).to_have_text('1')
    expect(page.locator('#shot-title')).to_contain_text('绿色上衣')
    page.locator('#preference-filter').select_option('')
    page.keyboard.press('Escape')
    expect(page.locator('#counter-total')).to_have_text('2')

    page.keyboard.press('Control+k')
    expect(page.locator('#palette')).to_be_visible()
    expect(page.locator('#palette-input')).to_be_focused()
    expect(page.locator('#palette-list li').first).to_contain_text('跳到下一张未判断')
    page.keyboard.press('Escape')
    page.keyboard.press('?')
    expect(page.locator('#help')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#help')).to_be_hidden()


def verify_blind_recheck(page, url):
    page.goto(url)
    stage_ready(page, 1)
    pill = page.locator('#recheck-pill')
    expect(pill).to_be_visible()
    expect(verdict(page, 4)).to_have_attribute('aria-pressed', 'false')
    page.locator('#open-filters').click()
    preference = page.locator('#preference-filter')
    for level in range(1, 6):
        preference.select_option(str(level))
        expect(page.locator('#counter-total')).to_have_text('0')
    preference.select_option('recheck')
    expect(page.locator('#counter-total')).to_have_text('1')
    preference.select_option('')
    page.keyboard.press('Escape')
    stage_ready(page, 1)
    set_auto_advance(page, False)
    with saved_post(page, 'preference'):
        page.keyboard.press('4')
    expect(pill).to_be_hidden()
    expect(verdict(page, 4)).to_have_attribute('aria-pressed', 'true')
    assert rows(page)['preference']['score'] == 4
    with saved_post(page, 'undo'):
        page.keyboard.press('u')
    expect(pill).to_be_visible()
    expect(verdict(page, 4)).to_have_attribute('aria-pressed', 'false')
    assert rows(page)['preference']['score'] == 4


def verify_review_failures(page, url):
    held = []
    mode = 'hold'

    def media(route):
        path = unquote(urlsplit(route.request.url).path)
        if path == '/media/perf:003/0' and mode == 'fail-ref':
            route.fulfill(status=404, body='synthetic missing reference')
        elif path == '/media/perf:004/output' and mode == 'skip':
            route.fulfill(status=404, body='synthetic missing image')
        elif path != '/media/demo:02/output' or mode in ('normal', 'skip'):
            route.continue_()
        elif mode == 'hold':
            held.append(route)
        else:
            route.fulfill(status=404, body='synthetic missing image')

    page.route('**/media/**', media)
    page.goto(url)
    stage_ready(page, 1)
    for key in ('ArrowRight', 'ArrowLeft', 'ArrowRight', 'ArrowLeft'):
        page.keyboard.press(key)
    wait_routings(page, held)
    stage_ready(page, 1)
    for route in held:
        try:
            route.fulfill(status=404, body='synthetic stale image')
        except Error as error:
            if 'already handled' not in str(error) and 'canceled' not in str(error):
                raise
    held.clear()
    page.evaluate('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    expect(page.locator('#stage-error')).to_be_hidden()
    expect(page.locator('#slot-main img.loaded').last).to_have_attribute('src', re.compile('demo%3A01/output'))
    expect(verdict(page, 1)).to_be_enabled()

    mode = 'fail'
    page.locator('#next-sample').click()
    expect(page.locator('#stage-error')).to_be_visible()
    expect(verdict(page, 1)).to_be_disabled()
    expect(page.locator('#counter-now')).to_have_text('2')
    retry_image = page.locator('#stage-retry')
    press_retry(page, retry_image)
    expect(page.locator('#stage')).to_have_attribute('aria-busy', 'false')
    expect(page.locator('#stage-error')).to_be_visible()
    expect(retry_image).to_be_focused()
    expect(page.locator('#shot-title')).to_contain_text('红色上衣')
    expect(page.locator('#open-info')).to_be_enabled()

    mode = 'normal'
    press_retry(page, retry_image)
    stage_ready(page, 2)
    expect(page.locator('#stage-error')).to_be_hidden()
    expect(page.locator('#zoom-output')).to_be_focused()

    mode = 'fail-ref'
    page.keyboard.press('ArrowRight')
    expect(page.locator('#stage-error')).to_be_visible()
    expect(verdict(page, 1)).to_be_disabled()
    expect(page.locator('#zoom-output')).to_be_enabled()
    mode = 'normal'
    press_retry(page, retry_image)
    stage_ready(page, 3)
    expect(page.locator('#zoom-reference')).to_be_focused()

    mode = 'skip'
    page.keyboard.press('ArrowRight')
    expect(page.locator('#stage-error')).to_be_visible()
    page.locator('#stage-skip').click()
    stage_ready(page, 5)
    page.unroute('**/media/**', media)

    queue = open_queue(page, '合成样片 005')
    listbox = queue.locator('#queue-list')
    listbox.evaluate('node => { node.scrollTop = node.scrollHeight; }')
    queue.locator(f'.queue-item[data-index="{QUEUE_ITEMS - 1}"]').click()
    expect(queue).to_be_hidden()
    stage_ready(page, QUEUE_ITEMS)
    expect(page.locator('#shot-title')).to_have_text(f'合成样片 {QUEUE_ITEMS:03}')
    expect(page.locator('#next-sample')).to_be_disabled()
    queue = open_queue(page, f'合成样片 {QUEUE_ITEMS:03}')
    listbox.evaluate('node => { node.scrollTop = 0; }')
    queue.locator('.queue-item[data-index="0"]').click()
    expect(queue).to_be_hidden()
    stage_ready(page, 1)

    def hold_preference(route):
        held.append(route)

    page.route('**/api/preference', hold_preference)
    page.keyboard.press('5')
    wait_routings(page, held)
    expect(page.locator('#undo-last')).to_be_enabled()
    page.keyboard.press('ArrowRight')
    stage_ready(page, 2)
    held.pop().fulfill(status=503, json={'error': 'synthetic save failure'})
    retry = page.locator('#toast-action')
    expect(retry).to_have_text('重试')
    expect(retry).to_be_visible()
    expect(page.locator('#toast-text')).to_contain_text('synthetic save failure')
    assert GROUP.isdisjoint(rows(page))
    downloads = []
    def record_download(download):
        downloads.append(download)

    page.on('download', record_download)
    page.locator('#open-filters').click()
    export = page.locator('#export-feedback')
    export.click(modifiers=['Control'])
    warning = page.locator('#departure-warning')
    expect(warning).to_be_visible()
    expect(page.locator('#proceed-departure')).to_have_text('导出已保存的记录')
    cancel = page.locator('#cancel-departure')
    expect(cancel).to_be_focused()
    page.keyboard.press('1')
    assert GROUP.isdisjoint(rows(page, SECOND))
    expect(warning).to_be_visible()
    verdict(page, 4).click(force=True)
    assert GROUP.isdisjoint(rows(page, SECOND))
    expect(warning).to_be_visible()
    cancel.click()
    expect(warning).to_be_hidden()
    expect(retry).to_be_focused()
    assert not downloads
    page.remove_listener('download', record_download)

    page.unroute('**/api/preference', hold_preference)
    with saved_post(page, 'preference'):
        retry.click()
    assert rows(page)['preference']['score'] == 5
    assert GROUP.isdisjoint(rows(page, SECOND))
    stage_ready(page, 2)
    page.locator('#open-filters').click()
    with page.expect_download() as downloaded:
        export.click()
    expect(warning).to_be_hidden()
    assert json.loads(downloaded.value.path().read_text(encoding='utf-8'))['preference'][FIRST]['level'] == 5
    page.keyboard.press('Escape')
    expect(page.locator('#filters')).to_be_hidden()
    page.keyboard.press('Control+Shift+z')
    assert rows(page)['preference']['score'] == 5
    assert GROUP.isdisjoint(rows(page, SECOND))
    with saved_post(page, 'undo'):
        page.keyboard.press('Control+z')
    assert GROUP.isdisjoint(rows(page))

    stage_ready(page, 1)
    receipts = []

    def drop_save_response(route):
        response = route.fetch(timeout=6000)
        assert response.ok, response.text()
        receipts.append(response.json()['undo_id'])
        route.abort()

    page.route('**/api/preference', drop_save_response, times=1)
    page.keyboard.press('3')
    expect(retry).to_be_visible()
    expect(retry).to_have_text('重试')
    assert rows(page)['preference']['score'] == 3
    with page.expect_response(posted('preference')) as retried:
        retry.click()
    assert retried.value.ok, retried.value.text()
    assert retried.value.json()['undo_id'] == receipts[0]
    with saved_post(page, 'undo'):
        page.keyboard.press('u')
    assert GROUP.isdisjoint(rows(page))

    page.route('**/api/preference', hold_preference)
    page.keyboard.press('1')
    wait_routings(page, held)
    expect(page.locator('#undo-last')).to_be_enabled()
    page.keyboard.press('u')
    with page.expect_response(posted('undo')) as undone:
        held.pop().continue_()
    assert undone.value.ok, undone.value.text()
    undone.value.finished()
    assert (GROUP | {'wardrobe'}).isdisjoint(rows(page))
    assert GROUP.isdisjoint(rows(page, SECOND))
    expect(verdict(page, 1)).to_have_attribute('aria-pressed', 'false')

    page.keyboard.press('1')
    wait_routings(page, held)
    queue = open_queue(page, '绿色上衣')
    first = queue.locator('.queue-item[data-index="0"]')
    second = queue.locator('.queue-item[data-index="1"]')
    first.evaluate('node => window.__fixtureFirstQueueRow = node')
    second.evaluate('node => window.__fixtureSecondQueueRow = node')
    page.keyboard.press('ArrowDown')
    expect(second).to_be_focused()
    with saved_post(page, 'preference'):
        held.pop().continue_()
    expect(first).to_contain_text('很像 · 喜欢')
    assert first.evaluate('node => node === window.__fixtureFirstQueueRow')
    assert second.evaluate('node => node === window.__fixtureSecondQueueRow')
    expect(first).to_have_attribute('aria-current', 'true')
    expect(second).to_be_focused()
    page.keyboard.press('Escape')
    expect(queue).to_be_hidden()
    with saved_post(page, 'undo'):
        page.keyboard.press('u')
    assert GROUP.isdisjoint(rows(page))


def verify_review_state_properties(page, url):
    page.add_init_script("localStorage.setItem('review-auto-advance', 'off')")
    held = []
    def hold_reference(route):
        if unquote(urlsplit(route.request.url).path) == '/media/demo:02/0':
            held.append(route)
        else:
            route.continue_()
    page.route('**/media/**', hold_reference)
    page.goto(url)
    stage_ready(page, 1)
    first = verdict(page, 2)
    first.focus()
    page.keyboard.press('ArrowRight')
    wait_routings(page, held)
    expect(page.locator('#stage')).to_have_attribute('aria-busy', 'true')
    expect(page.locator('#counter-now')).to_have_text('1')
    expect(page.locator('#shot-title')).to_contain_text('绿色上衣')
    expect(first).to_be_disabled()
    expect(first).to_be_focused()
    for request in held:
        request.continue_()
    stage_ready(page, 2)
    expect(first).to_be_focused()
    page.unroute('**/media/**', hold_reference)
    page.keyboard.press('ArrowLeft')
    stage_ready(page, 1)

    page.route('**/api/preference', lambda request: request.fulfill(status=503, json={'error': '合成保存失败'}), times=1)
    page.keyboard.press('2')
    retry = page.locator('#toast-action')
    expect(retry).to_have_text('重试')
    page.keyboard.press('ArrowRight')
    stage_ready(page, 2)
    for level in (1, 4, 3):
        with saved_post(page, 'preference'):
            page.keyboard.press(str(level))
        expect(retry).to_be_visible()
        expect(page.locator('#toast-text')).to_contain_text('绿色上衣')
    with saved_post(page, 'preference'):
        retry.click()
    assert rows(page, FIRST)['preference']['score'] == 2
    assert rows(page, SECOND)['preference']['score'] == 3
    page.keyboard.press('ArrowLeft')
    stage_ready(page, 1)
    for level in (5, 1):
        if level != 5:
            with saved_post(page, 'preference'):
                page.keyboard.press('2')
        page.locator('#toast-reason').click()
        assert page.request.post(url + '/api/preference', data={'item': FIRST, 'level': level, 'project_key': api(page, '/api/project')['project_key']}).ok
        with page.expect_response(posted('preference')) as result:
            page.keyboard.press('1')
        assert result.value.status == 409
        expect(verdict(page, level)).to_have_attribute('aria-pressed', 'true')
        expect(retry).to_be_hidden()
        assert rows(page, FIRST)['preference']['score'] == level


def verify_filtered_queue_focus(page, url):
    page.add_init_script("localStorage.setItem('review-auto-advance', 'off')")
    page.goto(url)
    stage_ready(page, 1)
    page.locator('#open-filters').click()
    page.locator('#preference-filter').select_option('unmarked')
    page.keyboard.press('Escape')
    for steps in (1, 3, 12):
        title = page.locator('#shot-title').text_content()
        held = []
        page.route('**/api/preference', lambda route: held.append(route), times=1)
        page.keyboard.press('5')
        wait_routings(page, held)
        queue = open_queue(page, title)
        for _ in range(steps):
            page.keyboard.press('ArrowDown')
        before = page.evaluate('''() => {
            window.focusedQueueSample = document.activeElement;
            return Number(window.focusedQueueSample.dataset.index);
        }''')
        with saved_post(page, 'preference'):
            held.pop().continue_()
        expect(queue.locator(f'.queue-item[data-index="{before - 1}"]')).to_be_focused()
        assert page.evaluate('document.activeElement === window.focusedQueueSample')
        page.keyboard.press('Escape')
        stage_ready(page, 1)


def compact_preview(page, screenshot):
    page.set_viewport_size({'width': 390, 'height': 844})
    assert_geometry(page, '.verdict')
    verify_compact_comparison(page)
    if screenshot:
        page.screenshot(path=screenshot)


def run_engine(browser, args):
    desktop = {'width': 1440, 'height': 920}
    if args.url:
        with checked_page(browser, viewport=desktop) as page:
            verify_review(page, args.url)
            compact_preview(page, args.screenshot)
        print('  Review workflow passed', flush=True)
        return

    with TemporaryDirectory(prefix='reference-review-browser-') as tmp:
        root = Path(tmp)
        project = make_demo_project(root / 'demo')
        long_project = make_long_project(project, root / 'long')
        albums, library = seed_albums(long_project, root / 'gallery')
        with serve_project(project) as demo_url, serve_project(long_project, albums) as long_url:
            if args.suite in ('all', 'workflows'):
                with checked_page(browser, viewport=desktop) as page:
                    verify_review(page, demo_url)
                    if args.screenshot:
                        compact_preview(page, args.screenshot)
                print('  Review workflow passed', flush=True)
                with serve_project(project, recheck_rate=1) as blind_url, checked_page(browser, viewport=desktop) as page:
                    verify_blind_recheck(page, blind_url)
                print('  Blind recheck and undo passed', flush=True)
                with checked_page(browser, viewport=desktop) as page:
                    verify_review_failures(page, long_url)
                print('  Review navigation and save recovery passed', flush=True)
                properties = make_demo_project(root / 'properties')
                with serve_project(properties) as properties_url, checked_page(browser, viewport=desktop) as page:
                    verify_review_state_properties(page, properties_url)
                with checked_page(browser, viewport=desktop) as page:
                    verify_filtered_queue_focus(page, long_url)
                print('  Media, independent retries, concurrent reasons and filtered queue properties passed', flush=True)
                with checked_page(browser, viewport=desktop) as page:
                    verify_albums(page, long_url, albums, library)
                print('  Album workflow passed', flush=True)
            if browser.browser_type.name == 'chromium' and args.suite in ('all', 'performance'):
                for motion in ('no-preference', 'reduce'):
                    with checked_page(browser, viewport=desktop) as page:
                        verify_performance(page, long_url, args.samples, motion)
            if args.suite in ('all', 'matrix'):
                # Workflows write verdicts. Use an untouched review project for
                # the matrix so every context starts on the same sample.
                matrix_project = root / 'matrix'
                matrix_project.mkdir()
                for source in project.iterdir():
                    if source.suffix in ('.png', '.json'):
                        shutil.copyfile(source, matrix_project / source.name)
                with serve_project(matrix_project) as matrix_url:
                    verify_matrix(browser, matrix_url, long_url, args.axe, checked_page)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('url', nargs='?', help='Run review only against an existing fresh demo server')
    parser.add_argument('--browser', help='Chromium executable path')
    parser.add_argument('--engine', action='append', choices=('chromium', 'firefox', 'webkit'))
    parser.add_argument('--axe', type=Path, default=os.getenv('AXE_PATH'), help='Path to axe-core axe.min.js')
    parser.add_argument('--screenshot', type=Path, help='Save a compact review screenshot after the workflow')
    parser.add_argument('--suite', choices=('all', 'workflows', 'matrix', 'performance'), default='all')
    parser.add_argument('--samples', type=int, default=8, help='Samples per interaction and motion preference (1–16)')
    args = parser.parse_args()
    engines = list(dict.fromkeys(args.engine or ['chromium']))
    if args.axe and not args.axe.is_file():
        parser.error(f'axe script missing: {args.axe}')
    if args.url and len(engines) > 1:
        parser.error('Each engine needs a fresh external demo. Omit the URL for automatically isolated projects.')
    if args.url and args.suite != 'all':
        parser.error('Use the bundled fixtures to select a suite')
    if not 1 <= args.samples <= 16:
        parser.error('--samples must be between 1 and 16')
    if args.suite == 'performance' and 'chromium' not in engines:
        parser.error('The repeatable performance comparison uses Chromium')
    if not args.url and app.Image is None:
        parser.error('Install Pillow in the browser test environment with uv --with pillow')
    if not args.axe and not args.url and args.suite in ('all', 'matrix'):
        print('axe-core skipped. Pass --axe PATH to enable WCAG A/AA audits.', flush=True)

    print(f"Playwright {version('playwright')}", flush=True)
    with sync_playwright() as playwright:
        for engine in engines:
            browser_type = getattr(playwright, engine)
            path = (args.browser or shutil.which('google-chrome')) if engine == 'chromium' else None
            with browser_type.launch(executable_path=path, timeout=15000) as browser:
                print(f'{engine} {browser.version}', flush=True)
                run_engine(browser, args)


if __name__ == '__main__':
    main()
