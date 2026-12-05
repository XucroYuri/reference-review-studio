"""Album workflows against real previews, SQLite updates, and training export."""
import json
import os
import re
from urllib.parse import urlencode, urljoin

from playwright.sync_api import expect

from browser_fixtures import ALBUM_NAME, AUTOMATIC_BOX, OTHER_ALBUM, api, posted, press_retry, saved_post, wait_routings


def box_values(page):
    return [int(page.locator(f'#crop-{axis}').input_value()) for axis in ('x', 'y', 'side')]


def saved_album_row(page, library, row_id, hidden=False):
    query = urlencode(dict(library=library, album=ALBUM_NAME, page=0, hidden=int(hidden)))
    rows = api(page, f'/api/albums/page?{query}')['items']
    return next(row for row in rows if row['id'] == row_id)


def drag(page, selector, x_pixels, y_pixels):
    handle = page.locator(selector).bounding_box()
    image = page.locator('#editor-img').bounding_box()
    assert handle and image
    x = handle['x'] + handle['width'] / 2
    y = handle['y'] + handle['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + x_pixels * image['width'] / 240, y + y_pixels * image['height'] / 300, steps=5)
    page.mouse.up()


def verify_crop(page, card, library, row_id):
    editor = page.locator('#editor')
    preview = card.locator('[data-preview="crop"]')
    preview.click()
    expect(editor).to_be_visible()
    expect(page.locator('#editor-img')).to_be_visible()
    expect(page.locator('#editor-controls')).to_be_hidden()
    expect(page.locator('#close-editor')).to_be_focused()
    page.keyboard.press('Escape')
    expect(editor).to_be_hidden()
    expect(preview).to_be_focused()

    trigger = card.locator('[data-edit-crop]')
    trigger.click()
    expect(page.locator('#editor-img')).to_be_visible()
    outline = page.locator('#crop-outline')
    expect(outline).to_be_visible()
    assert box_values(page) == AUTOMATIC_BOX
    drag(page, '#crop-outline', 20, 12)
    x, y, side = box_values(page)
    assert x > AUTOMATIC_BOX[0] and y > AUTOMATIC_BOX[1] and side == AUTOMATIC_BOX[2]
    outline.focus()
    page.keyboard.press('ArrowLeft')
    page.keyboard.press('Shift+ArrowDown')
    assert box_values(page) == [x - 1, y + 10, side]
    drag(page, '#crop-handle', -18, -18)
    resized = box_values(page)
    assert resized[:2] == [x - 1, y + 10] and resized[2] < side
    page.locator('#crop-handle').focus()
    page.keyboard.press('ArrowRight')
    assert box_values(page) == [*resized[:2], resized[2] + 1]
    manual = box_values(page)
    assert saved_album_row(page, library, row_id)['box'] == AUTOMATIC_BOX

    page.keyboard.press('Escape')
    expect(editor).to_be_hidden()
    expect(trigger).to_be_focused()
    trigger.click()
    expect(outline).to_be_visible()
    assert box_values(page) == manual
    with saved_post(page, 'albums/choose'):
        page.locator('#save-box').click()
    expect(editor).to_be_hidden()
    expect(trigger).to_be_focused()
    assert saved_album_row(page, library, row_id)['box'] == manual
    trigger.click()
    expect(outline).to_be_visible()
    page.locator('#reset-box').click()
    assert box_values(page) == AUTOMATIC_BOX
    assert saved_album_row(page, library, row_id)['box'] == manual
    with saved_post(page, 'albums/choose'):
        page.locator('#save-box').click()
    expect(editor).to_be_hidden()
    assert saved_album_row(page, library, row_id)['box'] == AUTOMATIC_BOX

    # Keep an independent draft while undo restores the automatic crop's predecessor.
    trigger.click()
    expect(outline).to_be_visible()
    outline.focus()
    page.keyboard.press('ArrowRight')
    independent = box_values(page)
    assert independent == [AUTOMATIC_BOX[0] + 1, *AUTOMATIC_BOX[1:]]
    page.keyboard.press('Escape')
    expect(editor).to_be_hidden()
    undo = card.locator('[data-undo-crop]')
    expect(undo).to_be_visible()
    with saved_post(page, 'albums/choose'):
        undo.click()
    expect(undo).to_be_hidden()
    restored = saved_album_row(page, library, row_id)
    assert restored['box'] == manual and restored['manual_crop']
    trigger.click()
    expect(outline).to_be_visible()
    assert box_values(page) == independent
    with saved_post(page, 'albums/choose'):
        page.locator('#save-box').click()
    expect(editor).to_be_hidden()
    assert saved_album_row(page, library, row_id)['box'] == independent

    # Make a competing crop edit without refreshing the card, like another tab.
    choose = urljoin(page.url, '/api/albums/choose')
    other_box = [55, 30, 125]
    current = saved_album_row(page, library, row_id)
    changes = {'id': row_id, 'box': other_box, 'media_version': current['media_version'],
               'expected_crop': {'manual': True, 'box': independent}}
    for patch in ({'media_version': 'previous-source-version'}, {}):
        response = page.request.post(choose, headers={'X-Review-Project': api(page, '/api/albums/status')['project_key']}, data={**changes, **patch}, timeout=6000)
        if patch:
            assert response.status == 400, response.text()
            assert saved_album_row(page, library, row_id)['box'] == independent
        else:
            assert response.ok, response.text()
    expect(undo).to_be_enabled()
    with page.expect_response(posted('albums/choose')) as rejected:
        undo.click()
    assert rejected.value.status == 400, rejected.value.text()
    expect(undo).to_be_hidden()
    assert saved_album_row(page, library, row_id)['box'] == other_box

    trigger.click()
    expect(outline).to_be_visible()
    assert box_values(page) == other_box
    page.locator('#reset-box').click()
    with saved_post(page, 'albums/choose'):
        page.locator('#save-box').click()
    expect(editor).to_be_hidden()
    automatic = saved_album_row(page, library, row_id)
    assert automatic['box'] == AUTOMATIC_BOX and not automatic['manual_crop']


def verify_crop_drag_continuity(page, card):
    desktop = page.viewport_size
    page.set_viewport_size({'width': 375, 'height': 430})
    card.locator('[data-edit-crop]').click()
    editor = page.locator('#editor')
    outline = page.locator('#crop-outline')
    handle = page.locator('#crop-handle')
    frame = page.locator('#editor-frame')
    expect(outline).to_be_visible()
    page.locator('#editor-source').evaluate("node => node.textContent = '长文件名'.repeat(60) + ' · 240 × 300'")
    outline.scroll_into_view_if_needed()
    initial = box_values(page)
    outline.evaluate('''node => node.addEventListener('pointerdown', event => {
        node.dataset.testPointer = event.pointerId;
    })''')

    def mouse_down(control):
        bounds = control.bounding_box()
        point = bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2
        page.mouse.move(*point)
        page.mouse.down()
        return point

    def cancel_drag():
        pointer = int(outline.get_attribute('data-test-pointer'))
        outline.dispatch_event('pointercancel', {'pointerId': pointer, 'pointerType': 'mouse'})
        page.mouse.up()
        assert box_values(page) == initial

    for sign in (-1, 1):
        handle.scroll_into_view_if_needed()
        width = frame.bounding_box()['width']
        height = frame.bounding_box()['height']
        x, y = mouse_down(handle)
        sizes = []
        for distance in (24, 26):
            page.mouse.move(x + sign * 25 * width / 240, y - sign * distance * height / 300)
            page.evaluate('new Promise(requestAnimationFrame)')
            sizes.append(box_values(page))
        assert all(box[:2] == initial[:2] and abs(box[2] - initial[2]) <= 2 for box in sizes)
        assert abs(sizes[1][2] - sizes[0][2]) <= 2
        cancel_drag()

    outline.scroll_into_view_if_needed()
    before = frame.bounding_box()
    mouse_down(outline)
    editor.evaluate('node => node.scrollTop += 20')
    page.evaluate('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    after = frame.bounding_box()
    distance = (before['y'] - after['y']) * 300 / before['height']
    assert distance > 4
    x, y, side = box_values(page)
    assert x == initial[0] and side == initial[2] and abs(y - initial[1] - distance) < 2
    cancel_drag()
    page.keyboard.press('Escape')
    expect(editor).to_be_hidden()
    expect(card.locator('[data-edit-crop]')).to_have_text('调整方裁')
    page.set_viewport_size(desktop)


def verify_crop_recovery(page, card, library, row_id):
    pick = card.locator('input[data-pick="crop"]')
    edit = card.locator('[data-edit-crop]')
    save = page.locator('#save-box')
    undo = card.locator('[data-undo-crop]')
    original_requests = []

    def commit_and_drop(route):
        response = route.fetch(timeout=6000)
        assert response.ok, response.text()
        assert response.json() == {'saved': True, 'replayed': False}
        original_requests.append(route.request.post_data_json)
        route.abort()

    def retry(control):
        with page.expect_response(posted('albums/choose')) as event:
            control.click()
        response = event.value
        assert response.ok, response.text()
        assert response.request.post_data_json == original_requests[-1]
        assert response.json() == {'saved': True, 'replayed': True}

    with saved_post(page, 'albums/choose'):
        pick.check()
    edit.click()
    expect(page.locator('#crop-outline')).to_be_visible()
    page.locator('#reset-box').click()
    page.route('**/api/albums/choose', commit_and_drop, times=1)
    press_retry(page, save)
    expect(page.locator('#editor-error')).to_contain_text('无法确认')
    expect(save).to_be_focused()
    cleared = saved_album_row(page, library, row_id)
    assert cleared['box'] is None and not cleared['crop_pick']

    page.reload()
    expect(undo).to_be_hidden()
    edit.click()
    expect(save).to_have_text('重试保存方裁')
    retry(save)
    expect(page.locator('#editor')).to_be_hidden()
    expect(undo).to_be_enabled()

    page.route('**/api/albums/choose', commit_and_drop, times=1)
    undo.click()
    expect(card.locator('.crop-undo-feedback')).to_contain_text('无法确认撤销结果')
    restored = saved_album_row(page, library, row_id)
    assert restored['box'] == AUTOMATIC_BOX and restored['manual_crop'] and restored['crop_pick']
    assert original_requests[0]['request_id'] != original_requests[1]['request_id']
    page.reload()
    expect(undo).to_have_text('重试撤销方裁')
    retry(undo)
    expect(undo).to_be_hidden()
    expect(pick).to_be_checked()
    with saved_post(page, 'albums/choose'):
        pick.uncheck()


def verify_conflicted_crop_recovery(page, card, albums, library, row_id):
    edit = card.locator('[data-edit-crop]')
    undo = card.locator('[data-undo-crop]')
    save = page.locator('#save-box')
    error = page.locator('#editor-error')
    initial = saved_album_row(page, library, row_id)
    choose = urljoin(page.url, '/api/albums/choose')
    original = {}

    def external_crop(box, crop_pick=False):
        response = page.request.post(choose, headers={'X-Review-Project': api(page, '/api/albums/status')['project_key']}, data={'id': row_id, 'box': box, 'crop_pick': crop_pick}, timeout=6000)
        assert response.ok, response.text()

    def stored_draft():
        status = api(page, '/api/albums/status')
        key = f'album-workspace:{status["project_key"]}'
        return page.evaluate('''([key, id]) => Object.values(JSON.parse(sessionStorage.getItem(key)).crops)
            .find(draft => draft.request?.request_id === id)''', [key, original['request_id']])

    def reopen_draft():
        page.reload()
        expect(edit).to_have_text('继续方裁草稿')
        expect(undo).to_be_hidden()
        edit.click()
        expect(save).to_have_text('重试保存方裁')
        assert box_values(page) == draft

    def retry_save():
        with page.expect_response(posted('albums/choose')) as event:
            save.click()
        response = event.value
        assert response.request.post_data_json == original
        return response

    edit.click()
    outline = page.locator('#crop-outline')
    expect(outline).to_be_visible()
    outline.press('ArrowRight')
    draft = box_values(page)

    def lose_rejected_response(route):
        original.update(route.request.post_data_json)
        # The same intended crop belongs to another tab, so our request must fail.
        external_crop(draft)
        response = route.fetch(timeout=6000)
        assert response.status == 400, response.text()
        route.abort()

    page.route('**/api/albums/choose', lose_rejected_response, times=1)
    save.click()
    expect(error).to_contain_text('无法确认')
    rejected = retry_save()
    assert rejected.status == 400, rejected.text()
    expect(save).to_be_disabled()
    expect(error).to_contain_text('其他页面更新')
    assert saved_album_row(page, library, row_id)['box'] == draft

    reopen_draft()
    expect(save).to_be_disabled()
    assert stored_draft()['conflict']

    external_crop(None, crop_pick=True)
    reopen_draft()
    expect(save).to_be_disabled()
    assert stored_draft()['conflict']

    # Restore the expected automatic crop and selection against a new source revision.
    external_crop(None)
    path = albums.roots[0] / initial['relative']
    stat = path.stat()

    def set_source_mtime(mtime_ns):
        os.utime(path, ns=(stat.st_atime_ns, mtime_ns))
        with albums.connect() as conn:
            conn.execute('UPDATE photos SET modified=? WHERE id=?', (path.stat().st_mtime_ns, row_id))

    set_source_mtime(stat.st_mtime_ns + 2_000_000_000)
    assert saved_album_row(page, library, row_id)['media_version'] != initial['media_version']
    reopen_draft()
    expect(error).to_contain_text('原图已更新')
    expect(save).to_be_disabled()
    assert stored_draft()['conflict']

    set_source_mtime(stat.st_mtime_ns)
    reopen_draft()
    expect(save).to_be_enabled()
    record = stored_draft()
    assert record['request'] == original and 'conflict' not in record

    competing_box = [50, 40, 160]

    def compete_during_retry(route):
        # The retry has read the restored row. Race its conditional write with an external edit.
        external_crop(competing_box)
        route.continue_()

    page.route('**/api/albums/choose', compete_during_retry, times=1)
    rejected = retry_save()
    assert rejected.status == 400, rejected.text()
    expect(save).to_have_text('重试保存方裁')
    expect(save).to_be_disabled()
    assert stored_draft()['conflict']
    assert saved_album_row(page, library, row_id)['box'] == competing_box

    external_crop(None)
    reopen_draft()
    expect(save).to_be_enabled()
    response = retry_save()
    assert response.ok, response.text()
    assert response.json() == {'saved': True, 'replayed': False}
    expect(page.locator('#editor')).to_be_hidden()
    saved = saved_album_row(page, library, row_id)
    assert saved['box'] == draft and saved['manual_crop']
    with saved_post(page, 'albums/choose'):
        undo.click()
    expect(undo).to_be_hidden()
    restored = saved_album_row(page, library, row_id)
    for field in ('box', 'manual_crop', 'crop_pick', 'media_version'):
        assert restored[field] == initial[field]


def verify_selection(page, card, second, library, row_id):
    page.locator('#photos .album-photo').evaluate_all('(rows) => window.__fixtureAlbumRows = rows')
    crop = card.locator('input[data-pick="crop"]')
    full = card.locator('input[data-pick="full"]')
    with saved_post(page, 'albums/choose'):
        crop.check()
    assert saved_album_row(page, library, row_id)['crop_pick']
    expect(crop).to_be_checked()

    def fail_selection(route):
        route.fulfill(status=503, json={'error': 'synthetic album save failure'})

    page.route('**/api/albums/choose', fail_selection, times=1)
    with page.expect_response(posted('albums/choose')) as failed:
        full.check()
    assert failed.value.status == 503
    retry = card.locator('[data-retry-pick]')
    expect(retry).to_be_visible()
    expect(full).to_be_checked()
    expect(page.locator('#export')).to_be_disabled()
    expect(card.locator('.photo-pick-status')).to_contain_text('synthetic album save failure')
    assert not saved_album_row(page, library, row_id)['full_pick']
    with saved_post(page, 'albums/choose'):
        retry.click()
    expect(full).to_be_checked()
    expect(retry).to_be_hidden()
    assert saved_album_row(page, library, row_id)['full_pick']
    expect(page.locator('#export')).to_be_enabled()

    card.locator('.photo-note > summary').click()
    note = card.locator('textarea')
    note_text = '合成样片复核 / 浏览器检查'
    note.fill(note_text)
    other_pick = second.locator('input[data-pick="crop"]')
    with page.expect_request('**/api/albums/choose'):
        other_pick.check()
    note.evaluate('node => { node.focus(); node.setSelectionRange(2, 5); }')
    expect(other_pick).to_be_enabled()
    expect(note).to_have_value(note_text)
    expect(note).to_be_focused()
    assert note.evaluate('node => [node.selectionStart, node.selectionEnd]') == [2, 5]
    with saved_post(page, 'albums/choose'):
        other_pick.uncheck()
    with saved_post(page, 'albums/choose'):
        card.locator('[data-save-note]').click()
    assert saved_album_row(page, library, row_id)['note'] == note_text
    assert page.locator('#photos .album-photo').evaluate_all('''rows => rows.every(
        (row, index) => row === window.__fixtureAlbumRows[index])''')
    return note_text


def verify_note_recovery(page, card, library, row_id):
    note = card.locator('textarea')
    save = card.locator('[data-save-note]')
    summary = card.locator('.photo-note > summary')
    summary.click()
    original = saved_album_row(page, library, row_id)['note']
    for change, commit in (('换行\n合成内容', False), ('长' * 3999 + '。', True)):
        note.fill(change)
        held = []
        page.route('**/api/albums/choose', lambda route: held.append(route), times=1)
        press_retry(page, save)
        wait_routings(page, held)
        expect(save).to_be_focused()
        expect(save).to_be_disabled()
        note.fill(original)
        note.evaluate('node => node.setSelectionRange(0, 0)')
        route = held.pop()
        if commit:
            assert route.fetch().ok
        route.abort()
        expect(save).to_have_text('重试保存标注')
        expect(note).to_have_value(original)
        expect(note).to_be_focused()
        assert note.evaluate('node => node.selectionStart') == 0
        assert saved_album_row(page, library, row_id)['note'] == (change if commit else original)
        if commit:
            page.reload()
            expect(save).to_have_text('重试保存标注')
            expect(note).to_have_value(original)
        with saved_post(page, 'albums/choose'):
            press_retry(page, save)
        expect(save).to_be_disabled()
        expect(note).to_be_focused()
        assert saved_album_row(page, library, row_id)['note'] == original
    summary.click()


def verify_legacy_draft_download(page, card, library, row_id):
    download_link = page.get_by_role('link', name='下载旧版草稿')

    def open_with_legacy(raw):
        page.evaluate('''raw => {
            if (raw === null) sessionStorage.removeItem('album-workspace');
            else sessionStorage.setItem('album-workspace', raw);
        }''', raw)
        page.reload()

    for raw in (None, '{broken', json.dumps({'library': library, 'notes': {}, 'crops': {}, 'cropUndos': {}}),
                json.dumps({'notes': {'invalid': None}, 'crops': {'invalid': {'box': 'bad'}}})):
        open_with_legacy(raw)
        expect(download_link).to_be_hidden()

    row = saved_album_row(page, library, row_id)
    key = json.dumps([library, str(row_id), row['relative']], ensure_ascii=False, separators=(',', ':'))
    crop = {'manual': False, 'box': row['box']}
    request = {'id': row_id, 'request_id': 'synthetic-receipt', 'media_version': row['media_version'],
               'expected_crop': crop, 'box': None}
    records = (
        {'notes': {key: {'library': library, 'value': ''}}},
        {'crops': {key: {'library': library, 'version': row['media_version'], 'manual': True, 'box': [20, 30, 120]}}},
        {'cropUndos': {key: {'request': request}}},
        {'notes': {key: {'library': library, 'value': '旧版合成标注\n下一行'}}},
    )
    for value in records:
        raw = json.dumps({'library': library, 'albums': {library: ALBUM_NAME}, **value}, ensure_ascii=False, indent=2) + '\n'
        open_with_legacy(raw)
        expect(download_link).to_be_visible()
        expect(card.locator('textarea')).to_be_hidden()
        expect(card.locator('[data-edit-crop]')).to_have_text('调整方裁')
        expect(card.locator('[data-undo-crop]')).to_be_hidden()
        with page.expect_download() as event:
            download_link.press('Enter')
        assert event.value.suggested_filename == 'album-drafts-legacy.json'
        assert event.value.path().read_bytes() == raw.encode('utf-8')
        assert page.evaluate("sessionStorage.getItem('album-workspace')") == raw

    page.route('**/api/albums/status', fail_album_request, times=1)
    page.reload()
    expect(page.locator('#retry-status')).to_be_visible()
    expect(download_link).to_be_visible()
    page.reload()
    assert page.evaluate("sessionStorage.getItem('album-workspace')") == raw


def verify_project_draft(page, card, library, row_id):
    # Change the project identity while preserving the origin, library, and photo ID.
    legacy = page.evaluate("sessionStorage.getItem('album-workspace')")
    note = card.locator('textarea')
    card.locator('.photo-note > summary').click()
    draft = '工作区 A 的合成草稿'
    note.fill(draft)

    def switch_project(route):
        response = route.fetch()
        status = response.json()
        status['project_key'] = 'synthetic-second-project'
        route.fulfill(response=response, json=status)

    page.route('**/api/albums/status', switch_project, times=1)
    page.reload()
    expect(page.get_by_role('link', name='下载旧版草稿')).to_be_visible()
    expect(note).to_be_hidden()
    card.locator('.photo-note > summary').click()
    saved = saved_album_row(page, library, row_id)['note']
    expect(note).to_have_value(saved)
    note.fill('工作区 B 的合成草稿')
    with page.expect_response(posted('albums/choose')) as rejected:
        card.locator('[data-save-note]').click()
    assert rejected.value.status == 409
    assert rejected.value.json()['code'] == 'project_changed'
    assert rejected.value.request.post_data_json['project_key'] == 'synthetic-second-project'
    assert saved_album_row(page, library, row_id)['note'] == saved
    page.reload()
    expect(note).to_have_value(draft)
    assert page.evaluate("sessionStorage.getItem('album-workspace')") == legacy
    card.locator('[data-discard-note]').click()
    expect(note).to_have_value(saved_album_row(page, library, row_id)['note'])


def verify_stale_selection(page, card, albums, library, row_id):
    def with_synthetic_model(route):
        response = route.fetch()
        route.fulfill(response=response, json={**response.json(), 'model_ready': True})

    page.route('**/api/albums/status', with_synthetic_model, times=1)
    page.reload()
    page.locator('#picker summary').click()
    scan = page.locator('#scan')
    refresh = page.locator('#refresh')
    expect(scan).to_be_enabled()
    expect(refresh).to_be_enabled()
    pick = card.locator('input[data-pick="full"]')
    page.route('**/api/albums/choose', fail_album_request, times=1)
    pick.check()
    retry = card.locator('[data-retry-pick]')
    expect(retry).to_be_visible()
    expect(scan).to_be_disabled()
    expect(refresh).to_be_disabled()
    initial = saved_album_row(page, library, row_id)
    path = albums.roots[0] / initial['relative']
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    with albums.connect() as conn:
        conn.execute('UPDATE photos SET modified=? WHERE id=?', (path.stat().st_mtime_ns, row_id))
    with page.expect_response(posted('albums/choose')) as response:
        press_retry(page, retry)
    assert response.value.request.post_data_json['media_version'] == initial['media_version']
    assert response.value.status == 400
    expect(card.locator('.photo-pick-status')).to_contain_text('原图已更新')
    expect(retry).to_be_hidden()
    expect(pick).not_to_be_checked()
    expect(scan).to_be_enabled()
    expect(refresh).to_be_enabled()
    assert not saved_album_row(page, library, row_id)['full_pick']


def verify_visibility(page, card, second, library, row_id):
    with saved_post(page, 'albums/choose'):
        card.locator('[data-photo-visibility]').click()
    expect(card).to_have_count(0)
    assert saved_album_row(page, library, row_id, hidden=True)['visibility'] == 'hide'
    expect(second).to_be_visible()
    assert second.evaluate('node => node === window.__fixtureAlbumRows[1]')
    undo = page.locator('#undo-visibility')
    expect(undo).to_be_visible()
    held = []
    page.route('**/api/albums/choose', lambda route: held.append(route), times=1)
    press_retry(page, undo)
    wait_routings(page, held)
    expect(undo).to_be_focused()
    expect(undo).to_be_disabled()
    route = held.pop()
    request = route.request.post_data_json
    assert route.fetch().ok
    route.abort()
    expect(undo).to_have_text('重试撤销')
    expect(undo).to_be_focused()
    with page.expect_response(posted('albums/choose')) as retried:
        press_retry(page, undo)
    assert retried.value.request.post_data_json == request
    assert retried.value.json()['replayed']
    expect(card).to_be_visible()
    expect(page.locator('#available-label')).to_be_focused()
    assert saved_album_row(page, library, row_id)['visibility'] == 'auto'
    assert second.evaluate('node => node === window.__fixtureAlbumRows[1]')

    with saved_post(page, 'albums/choose'):
        card.locator('[data-photo-visibility]').click()
    choose = urljoin(page.url, '/api/albums/choose')
    assert page.request.post(choose, headers={'X-Review-Project': api(page, '/api/albums/status')['project_key']}, data={'id': row_id, 'visibility': 'show'}).ok
    with page.expect_response(posted('albums/choose')) as rejected:
        press_retry(page, undo)
    assert rejected.value.status == 400
    expect(undo).to_be_hidden()
    expect(page.locator('#message')).to_contain_text('其他页面更新')
    expect(card).to_be_visible()
    assert saved_album_row(page, library, row_id)['visibility'] == 'show'
    assert page.request.post(choose, headers={'X-Review-Project': api(page, '/api/albums/status')['project_key']}, data={'id': row_id, 'visibility': 'auto'}).ok

    page.locator('#excluded-label').click()
    folded = page.locator('#hidden-photos .album-photo')
    expect(folded).to_have_count(12)
    expect(folded.first).to_contain_text('synthetic-241.png')
    page.locator('#hidden-next').click()
    expect(folded).to_have_count(2)
    expect(folded.first).to_contain_text('synthetic-253.png')
    page.locator('#hidden-prev').click()
    expect(folded).to_have_count(12)
    page.locator('#excluded-label').click()
    expect(folded.first).to_be_hidden()


def verify_export(page, albums, note):
    with page.expect_response(posted('albums/export')) as event:
        page.locator('#export').click()
    assert event.value.ok, event.value.text()
    job = event.value.json()['job']
    expect(page.locator('#jobs')).to_contain_text('导出 · 完成', timeout=10000)
    expect(page.get_by_role('button', name='复制导出路径')).to_be_visible()
    destination = albums.export_root / f'dataset-{job}'
    summary = json.loads((destination / 'summary.json').read_text(encoding='utf-8'))
    assert summary['selected'] == summary['crops'] == summary['originals'] == 1
    record, = (json.loads(line) for line in (destination / 'manifest.jsonl').read_text(encoding='utf-8').splitlines())
    assert record['source'] == f'{ALBUM_NAME}/synthetic-001.png'
    assert record['crop'] == AUTOMATIC_BOX and record['note'] == note and not record['override']
    for field in ('output_crop', 'output_original'):
        assert (destination / record[field]).is_file()



def fail_album_request(route):
    route.fulfill(status=503, json={'error': 'synthetic album load failure'})


def verify_retry_focus(page, url, row_id, next_id):
    cards = page.locator('#photos .album-photo')
    for endpoint, retry, recovered in (
        ('status', '#retry-status', '#album-title'),
        ('list?*', '#retry-library', '#available-label'),
        ('page?*', '#visible-retry', '#available-label'),
    ):
        page.route(f'**/api/albums/{endpoint}', fail_album_request, times=1)
        page.goto(f'{url}/albums')
        press_retry(page, page.locator(retry))
        expect(cards).to_have_count(12)
        expect(page.locator(recovered)).to_be_focused()

    page.route('**/api/albums/page?*', fail_album_request, times=1)
    page.goto(f'{url}/albums')
    expect(page.locator('#visible-retry')).to_be_visible()
    held = []

    def hold_page(route):
        held.append(route)

    page.route('**/api/albums/page?*', hold_page, times=1)
    press_retry(page, page.locator('#visible-retry'))
    wait_routings(page, held)
    theme = page.locator('#theme')
    theme.focus()
    held.pop().continue_()
    expect(cards).to_have_count(12)
    expect(theme).to_be_focused()

    folded_request = re.compile(r'/api/albums/page\?[^#]*\bhidden=1(?:&|$)')
    page.route(folded_request, fail_album_request, times=1)
    page.locator('#excluded-label').press('Enter')
    press_retry(page, page.locator('#hidden-retry'))
    expect(page.locator('#hidden-photos .album-photo')).to_have_count(12)
    expect(page.locator('#excluded-label')).to_be_focused()
    page.keyboard.press('Enter')
    expect(page.locator('#hidden-photos .album-photo').first).to_be_hidden()

    page.route('**/api/albums/browse?*', fail_album_request, times=1)
    page.locator('#picker summary').press('Enter')
    press_retry(page, page.locator('#retry-folder'))
    expect(page.locator('#location')).to_contain_text('/gallery')
    expect(page.locator('#location')).to_be_focused()

    def fail_detail(route):
        route.fulfill(status=404, body='synthetic missing editor image')

    for photo_id, control, recovered in (
        (row_id, '[data-preview="full"]', '#close-editor'),
        (next_id, '[data-edit-crop]', '#crop-outline'),
    ):
        page.route(f'**/album-media/{photo_id}/detail*', fail_detail, times=1)
        opener = page.locator(f'#photos .album-photo[data-photo-id="{photo_id}"] {control}')
        opener.press('Enter')
        press_retry(page, page.locator('#retry-editor-image'))
        expect(page.locator('#editor-img')).to_be_visible()
        expect(page.locator(recovered)).to_be_focused()
        page.keyboard.press('Escape')
        expect(page.locator('#editor')).to_be_hidden()
        expect(opener).to_be_focused()


def verify_albums(page, url, albums, library):
    first, following, no_auto, *_ = albums.page(library, ALBUM_NAME, 0, False)['items']
    with albums.connect() as conn:
        conn.execute("UPDATE photos SET box='null', override_box=? WHERE id=?", (json.dumps(AUTOMATIC_BOX), no_auto['id']))
    row_id = first['id']
    next_id = following['id']
    verify_retry_focus(page, url, row_id, next_id)

    def fail_preview(route):
        route.fulfill(status=404, body='synthetic missing preview')

    page.route(f'**/album-media/{row_id}/crop*', fail_preview, times=1)
    page.goto(f'{url}/albums')
    expect(page.locator('#album')).to_have_value(ALBUM_NAME)
    cards = page.locator('#photos .album-photo')
    expect(cards).to_have_count(12)
    card = page.locator(f'#photos .album-photo[data-photo-id="{row_id}"]')
    second = page.locator(f'#photos .album-photo[data-photo-id="{next_id}"]')
    retry = card.locator('[data-preview-retry="crop"]')
    expect(retry).to_be_visible()
    held = []
    page.route(f'**/album-media/{row_id}/crop*', lambda route: held.append(route), times=1)
    press_retry(page, retry)
    wait_routings(page, held)
    expect(retry).to_be_focused()
    expect(retry).to_be_disabled()
    held.pop().abort()
    expect(retry).to_be_enabled()
    expect(retry).to_be_focused()
    press_retry(page, retry)
    image = card.locator('[data-preview="crop"] img')
    expect(image).to_be_visible()
    page.wait_for_function('''id => {
        const image = document.querySelector(`[data-photo-id="${id}"] [data-preview="crop"] img`);
        return image?.complete && image.naturalWidth;
    }''', arg=row_id)
    expect(retry).to_be_hidden()
    expect(card.locator('[data-preview="crop"]')).to_be_focused()
    expect(page.locator('#export')).to_be_disabled()
    far_preview = cards.last.locator('[data-preview="full"]')
    expect(far_preview.locator('img')).to_have_count(0)
    far_preview.scroll_into_view_if_needed()
    expect(far_preview.locator('img:not([data-pending])')).to_be_visible()

    def fail_page(route):
        route.fulfill(status=503, json={'error': 'synthetic album page failure'})

    page.route('**/api/albums/page?*', fail_page, times=1)
    page.locator('#visible-next').click()
    expect(page.locator('#visible-retry')).to_be_visible()
    expect(cards.first).to_contain_text('synthetic-001.png')
    press_retry(page, page.locator('#visible-retry'))
    expect(cards.first).to_contain_text('synthetic-013.png')
    expect(page.locator('#available-label')).to_be_focused()
    page.locator('#visible-prev').click()
    expect(cards.first).to_contain_text('synthetic-001.png')
    expect(page.locator('#available-label')).to_be_focused()
    page.locator('#album').select_option(OTHER_ALBUM)
    expect(cards).to_have_count(3)
    page.locator('#album').select_option(ALBUM_NAME)
    expect(cards).to_have_count(12)

    note = verify_selection(page, card, second, library, row_id)
    verify_visibility(page, card, second, library, row_id)
    verify_crop(page, card, library, row_id)

    no_auto_card = page.locator(f'#photos .album-photo[data-photo-id="{no_auto["id"]}"]')
    verify_crop_recovery(page, no_auto_card, library, no_auto['id'])
    verify_conflicted_crop_recovery(page, second, albums, library, next_id)
    verify_crop_drag_continuity(page, second)
    verify_note_recovery(page, second, library, next_id)
    verify_legacy_draft_download(page, second, library, next_id)
    verify_project_draft(page, second, library, next_id)
    verify_stale_selection(page, second, albums, library, next_id)

    page.reload()
    expect(card.locator('input[data-pick="crop"]')).to_be_checked()
    expect(card.locator('input[data-pick="full"]')).to_be_checked()
    card.locator('.photo-note > summary').click()
    expect(card.locator('textarea')).to_have_value(note)
    verify_export(page, albums, note)
