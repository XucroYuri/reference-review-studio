"""Exercise the checked-in batch bundles against a disposable Python HTTP project."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
import json
import random
import re
import shutil
import statistics
import sys

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from browser_fixtures import make_demo_project, serve_project
import app

GROUPS = ['城市窗边 · 早晨', '户外人像 · 阴天', '', '棚拍 · 低照度', '运动 · 全身', '室内 · 沙发', '服装 · 白色上衣', '广角 · 多人参照', '另一批次']
SIZES = [500, 15, 7, 14, 20, 12, 23, 11, 11]
CONFLICT_BATCH = '冲突判断'


def create_project(root):
    path = root / 'project.json'
    data = json.loads(path.read_text())
    first, second = data['items']
    data['title'] = '角色生成评审 · 合成项目'
    rows = []
    for n in range(max(SIZES)):
        for i, group in enumerate(GROUPS):
            if n >= SIZES[i]:
                continue
            source = second if n % 2 else first
            row = dict(source, id=f'sample:{i}:{n}', batch=group,
                       role='角色 A' if n % 2 else '角色 B',
                       title=f'{source["title"]} · {n+1}' if n != 2 else '很长的样片标题用于确认预览插槽没有横向溢出，且键盘用户能查看完整标题')
            if group == '' and n % 2:
                del row['batch']
            rows.append(row)
    data['items'] = rows
    path.write_text(json.dumps(data, ensure_ascii=False))
    studio = app.Studio(root)
    for n in range(8):
        for i in range(len(SIZES)):
            if n < SIZES[i]:
                studio.preference({'item': f'sample:{i}:{n}', 'level': 1 if n < 4 else (3 if n < 6 else 5)})
    return len(rows)


def create_preference_project(root):
    make_demo_project(root)
    path = root / 'project.json'
    data = json.loads(path.read_text())
    template = data['items'][0]
    data['title'] = '总体判断优先级 · 合成项目'
    data['items'] = [
        dict(template, id=f'conflict:{number:02}', batch=CONFLICT_BATCH, title=f'冲突判断样片 {number}')
        for number in range(1, 8)
    ]
    path.write_text(json.dumps(data, ensure_ascii=False))
    studio = app.Studio(root)
    studio.preference({'item': 'conflict:01', 'level': 1})
    studio.feedback({'item': 'conflict:01', 'dimension': 'likeness', 'score': 0})
    studio.preference({'item': 'conflict:02', 'level': 5})
    studio.feedback({'item': 'conflict:02', 'dimension': 'likeness', 'score': 1})
    studio.preference({'item': 'conflict:03', 'level': 3})
    studio.feedback({'item': 'conflict:03', 'dimension': 'likeness', 'score': 1})
    studio.feedback({'item': 'conflict:04', 'dimension': 'likeness', 'score': None, 'state': 'pending'})
    studio.feedback({'item': 'conflict:05', 'dimension': 'likeness', 'score': 1})
    studio.feedback({'item': 'conflict:05', 'dimension': 'aesthetic', 'score': 0})
    studio.feedback({'item': 'conflict:06', 'dimension': 'likeness', 'score': 0})
    studio.feedback({'item': 'conflict:06', 'dimension': 'aesthetic', 'score': 0})
    return root


def write_order_project(root, sequence):
    path = root / 'project.json'
    data = json.loads(path.read_text())
    template = data['items'][0]
    data['title'] = '批次顺序 · 合成项目'
    data['items'] = [
        dict(template, id=f'order:{number:02}', batch=name, title=f'顺序样片 {number:02}')
        for number, name in enumerate(sequence)
    ]
    path.write_text(json.dumps(data, ensure_ascii=False))


def settle_sort(page):
    page.wait_for_function("""async () => {
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const animations = Array.from(document.querySelectorAll('.batch-row'))
        .flatMap(row => row.getAnimations());
      if (!animations.every(animation => ['finished', 'idle'].includes(animation.playState))) return false;
      await new Promise(resolve => requestAnimationFrame(resolve));
      return true;
    }""", timeout=2000)


def observe(page):
    console_errors, page_errors, external, posts = [], [], [], []
    page.on('console', lambda message: console_errors.append(message.text) if message.type in ('error', 'warning') else None)
    page.on('pageerror', lambda error: page_errors.append(str(error)))
    page.on('request', lambda request: external.append(request.url) if urlsplit(request.url).hostname not in ('127.0.0.1', None) else None)
    page.on('request', lambda request: posts.append(request.url) if request.method != 'GET' else None)
    return console_errors, page_errors, external, posts


def clean(errors):
    console, page, external, posts = errors
    assert not page, page
    assert not console, console
    assert not external, external
    assert not posts, posts


def view_batch(page, name):
    return page.get_by_role('button', name=re.compile(r'查看批次：\s*' + re.escape(name)))


def dom_order(page):
    return page.locator('.batch-row').evaluate_all("rows => rows.map(row => row.dataset.batch)")


def axe(page, phase, path):
    if not path:
        return []
    page.evaluate(path.read_text())
    violations = page.evaluate("""async () => (await axe.run({ runOnly: { type: 'tag', values: ['wcag2a','wcag2aa','wcag21aa','wcag22aa'] } })).violations.map(({id,nodes}) => [id, nodes.map(({target, failureSummary}) => [target, failureSummary])])""")
    print(f'{phase} axe: {violations}', flush=True)
    return violations


def check(browser, url, count, args):
    context = browser.new_context(viewport={'width': 1320, 'height': 900}, reduced_motion='no-preference')
    page = context.new_page()
    errors = observe(page)
    page.goto(f'{url}/?item=sample%3A1%3A13')
    expect(page.locator('#shot-title')).to_contain_text('14')
    page.get_by_role('button', name='筛选与设置').click()
    page.locator('#batch').select_option(GROUPS[1])
    page.keyboard.press('Escape')
    page.get_by_role('button', name='样片队列', exact=True).click()
    page.get_by_role('link', name='整理队列与批次').click()
    expect(page.get_by_role('heading', name='整理队列与批次')).to_be_visible()
    expect(page.locator('#detail-title')).to_have_text(GROUPS[1])
    assert page.get_by_role('link', name='返回评审台').get_attribute('href') == '/?item=sample%3A1%3A13&from=batches'
    expect(page.locator('.gallery-count')).to_have_text('13–15 / 15 张')
    expect(page.locator('.preview a[aria-current=true]')).to_have_count(1)
    assert dom_order(page) == GROUPS
    key = page.request.get(f'{url}/api/project').json()['project_key']
    storage_key = f'review-batch-order:{key}'
    assert page.evaluate('(key) => localStorage.getItem(key)', storage_key) is None
    assert page.request.get(f'{url}/batches/THIRD-PARTY.txt').ok
    assert page.locator('.preview').count() == 3
    chart = page.get_by_role('application', name='批次判断分布')
    expect(chart).to_be_visible()
    chart.focus()
    expect(page.get_by_role('status').filter(has_text='像 4 张 · 26.7%')).to_be_visible()
    page.keyboard.press('ArrowRight')
    expect(page.get_by_role('status').filter(has_text='不像 2 张 · 13.3%')).to_be_visible()
    page.get_by_role('tab', name='数据表').click()
    expect(page.get_by_role('row', name='已标待定 2 13.3%')).to_be_visible()
    expect(page.get_by_role('row', name='未判断 7 46.7%')).to_be_visible()
    page.get_by_role('tab', name='数据表').press('ArrowLeft')
    expect(page.get_by_role('tab', name='图表')).to_have_attribute('data-state', 'active')
    page.get_by_role('button', name='查找批次').click()
    expect(page.locator('[cmdk-input]')).to_be_focused()
    page.locator('[cmdk-input]').fill('沙发')
    expect(page.locator('[cmdk-item]')).to_have_count(1)
    violations = axe(page, 'Finder', args.axe)
    page.locator('[cmdk-input]').fill('batch-')
    expect(page.locator('[cmdk-item]')).to_have_count(0)
    page.locator('[cmdk-input]').fill('沙发')
    page.keyboard.press('Enter')
    expect(page.locator('#detail-title')).to_have_text(GROUPS[5])
    expect(page.locator('#detail-title')).to_be_focused()
    handle = page.get_by_role('button', name='拖动排序：未分批')
    handle.focus()
    page.keyboard.press('Space')
    expect(page.locator('.batch-row[data-dragging=true]')).to_have_count(1)
    beam = page.locator('.border-beam[data-can-drop=true]')
    expect(beam).to_have_count(1)
    assert beam.evaluate("node => getComputedStyle(node, '::after').animationName === 'pickup-beam' && getComputedStyle(node, '::after').animationIterationCount === '1'")
    expect(page.get_by_role('status').filter(has_text='目标位置，第 3 个')).to_have_count(1)
    page.keyboard.press('ArrowUp')
    expect(page.get_by_role('status').filter(has_text='目标位置，第 2 个')).to_have_count(1)
    page.keyboard.press('Space')
    settle_sort(page)
    expect(page.get_by_role('button', name='撤销排序')).to_be_enabled()
    changed = GROUPS[:1] + ['', GROUPS[1]] + GROUPS[3:]
    expect(handle).to_be_focused()
    assert dom_order(page) == changed
    assert page.evaluate('(key) => JSON.parse(localStorage.getItem(key))', storage_key) == changed
    page.get_by_role('button', name='撤销排序').click()
    settle_sort(page)
    assert dom_order(page) == GROUPS
    assert page.evaluate('(key) => localStorage.getItem(key)', storage_key) is None
    page.get_by_role('button', name=f'下移：{GROUPS[0]}').click()
    settle_sort(page)
    changed = [GROUPS[1], GROUPS[0], *GROUPS[2:]]
    assert dom_order(page) == changed
    page.reload()
    expect(page.locator('#detail-title')).to_be_visible()
    assert dom_order(page) == changed
    expect(page.get_by_role('button', name='撤销排序')).to_be_visible()
    page.get_by_role('button', name='恢复导入顺序').click()
    settle_sort(page)
    assert dom_order(page) == GROUPS
    page.get_by_role('button', name='撤销排序').click()
    settle_sort(page)
    assert dom_order(page) == changed
    page.get_by_role('button', name='恢复导入顺序').click()
    settle_sort(page)
    assert dom_order(page) == GROUPS
    source = page.get_by_role('button', name=f'拖动排序：{GROUPS[0]}').bounding_box()
    target = page.get_by_role('button', name=f'拖动排序：{GROUPS[1]}').bounding_box()
    x = source['x'] + 15
    page.mouse.move(x, source['y'] + 20)
    page.mouse.down()
    page.mouse.move(x, target['y'] + 20, steps=12)
    page.mouse.up()
    settle_sort(page)
    expect(page.get_by_role('button', name='撤销排序')).to_be_enabled()
    assert dom_order(page) == changed
    view_batch(page, GROUPS[0]).click()
    expect(page.locator('.preview')).to_have_count(12)
    expect(page.locator('.gallery-count')).to_have_text('1–12 / 500 张')
    page.get_by_role('button', name='下一页', exact=True).click()
    expect(page.locator('.gallery-count')).to_have_text('13–24 / 500 张')
    expect(page.get_by_role('button', name='向左浏览样片')).to_have_attribute('aria-disabled', 'true')
    page.get_by_role('button', name='向右浏览样片').click()
    expect(page.get_by_role('button', name='向左浏览样片')).to_have_attribute('aria-disabled', 'false')
    photo = page.locator('.preview').nth(1).get_by_role('link')
    expect(photo).to_be_visible()
    expect(photo).to_have_attribute('href', '/?item=sample%3A0%3A13')
    view_batch(page, GROUPS[1]).click()
    view_batch(page, GROUPS[0]).click()
    expect(page.locator('.gallery-count')).to_have_text('13–24 / 500 张')
    page.get_by_role('button', name='上一页', exact=True).click()
    expect(page.locator('.gallery-count')).to_have_text('1–12 / 500 张')
    page.locator('#detail-title').click()
    page.mouse.move(1150, 90)
    if args.screenshots:
        page.screenshot(path=args.screenshots / 'batch-workspace.png', full_page=True)
    violations += axe(page, 'Desktop', args.axe)
    assert not violations
    latencies = page.evaluate(f"""async () => {{
      const names = {json.dumps([GROUPS[0], GROUPS[1]])};
      const rows = Array.from(document.querySelectorAll('.batch-row'));
      const buttons = names.map(name => rows.find(row => row.dataset.batch === name).querySelector('.choose-batch'));
      const latencies = [];
      for (let i = 0; i < 12; i++) {{
        const start = performance.now();
        const n = (i + 1) % 2;
        buttons[n].click();
        let frames = 0;
        do {{ await new Promise(requestAnimationFrame); }} while (document.querySelector('#detail-title').textContent !== names[n] && ++frames < 10);
        latencies.push(performance.now() - start);
      }}
      return latencies;
    }}""")
    print(f'{count} samples / {len(GROUPS)} groups, selection latency p50={statistics.median(latencies):.1f}ms p95={sorted(latencies)[-1]:.1f}ms, previews <= 12', flush=True)
    page.get_by_role('link', name='返回评审台').click()
    expect(page.locator('#shot-title')).to_contain_text('14')
    expect(page.locator('#batch')).to_have_value(GROUPS[1])
    clean(errors)
    context.close()


def preference_priority(browser, url):
    context = browser.new_context(viewport={'width': 1100, 'height': 800}, reduced_motion='reduce')
    page = context.new_page()
    errors = observe(page)
    page.goto(f'{url}/batches')
    expect(page.locator('#detail-title')).to_have_text(CONFLICT_BATCH)

    raw = page.request.get(f'{url}/api/project').json()['ratings']
    assert raw['conflict:01']['preference']['score'] == 1
    assert raw['conflict:01']['likeness']['score'] == 0
    assert raw['conflict:02']['preference']['score'] == 5
    assert raw['conflict:02']['likeness']['score'] == 1
    assert raw['conflict:03']['preference']['score'] == 3
    assert raw['conflict:03']['likeness']['score'] == 1
    assert raw['conflict:04']['likeness']['state'] == 'pending'
    assert 'preference' not in raw['conflict:04']
    assert raw['conflict:05']['aesthetic']['score'] == 0
    assert 'preference' not in raw['conflict:05']
    assert raw['conflict:06']['aesthetic']['score'] == 0
    assert 'preference' not in raw['conflict:06']

    page.get_by_role('tab', name='数据表').click()
    for label, count, percent in (
        ('像', 2, '28.6%'),
        ('不像', 2, '28.6%'),
        ('已标待定', 2, '28.6%'),
        ('未判断', 1, '14.3%'),
    ):
        expect(page.get_by_role('row', name=f'{label} {count} {percent}', exact=True)).to_be_visible()
    clean(errors)
    context.close()


def order_across_imports(browser, root):
    initial_sequence = ['北', '南', '北', '东', '西', '东', '南']
    initial_order = ['北', '南', '东', '西']
    moved_order = ['南', '北', '东', '西']
    make_demo_project(root)
    write_order_project(root, initial_sequence)

    with serve_project(root) as url:
        context = browser.new_context(viewport={'width': 1100, 'height': 800}, reduced_motion='no-preference')
        page = context.new_page()
        errors = observe(page)
        page.goto(f'{url}/batches')
        expect(page.locator('#detail-title')).to_have_text(initial_order[0])
        assert dom_order(page) == initial_order
        page.get_by_role('button', name=f'下移：{initial_order[0]}').click()
        settle_sort(page)
        assert dom_order(page) == moved_order
        key = page.request.get(f'{url}/api/project').json()['project_key']
        storage_key = f'review-batch-order:{key}'
        saved = page.evaluate('(key) => localStorage.getItem(key)', storage_key)
        assert json.loads(saved) == moved_order
        page.reload()
        expect(page.locator('#detail-title')).to_be_visible()
        assert dom_order(page) == moved_order
        clean(errors)
        context.close()

    new_sequence = ['新首', '北', '新中', '南', '北', '东', '西', '新中', '新首']
    first_appearance = ['新首', '北', '新中', '南', '东', '西']
    with_reimported = moved_order + ['新首', '新中']
    stale_order = json.dumps(json.loads(saved) + ['已移除'], ensure_ascii=False)
    write_order_project(root, new_sequence)
    with serve_project(root) as url:
        context = browser.new_context(viewport={'width': 1100, 'height': 800}, reduced_motion='reduce')
        context.add_init_script(
            f"localStorage.setItem({json.dumps(storage_key)}, {json.dumps(stale_order)});")
        page = context.new_page()
        errors = observe(page)
        page.goto(f'{url}/batches')
        expect(page.locator('#detail-title')).to_have_text(with_reimported[0])
        assert page.request.get(f'{url}/api/project').json()['project_key'] == key
        items = page.request.get(f'{url}/api/project').json()['items']
        assert list(dict.fromkeys(item.get('batch', '') for item in items)) == first_appearance
        assert dom_order(page) == with_reimported
        page.reload()
        expect(page.locator('#detail-title')).to_be_visible()
        assert dom_order(page) == with_reimported
        clean(errors)
        context.close()


def blind_recheck(browser, root):
    make_demo_project(root)
    write_order_project(root, ['已完成', '待复核批次', '待复核批次'])
    studio = app.Studio(root, recheck_rate=1)
    studio.preference({'item': 'order:00', 'level': 1})
    studio.preference({'item': 'order:00', 'level': 1, 'recheck': True})
    studio.preference({'item': 'order:01', 'level': 1})
    with serve_project(root, recheck_rate=1) as url:
        context = browser.new_context(reduced_motion='reduce')
        page = context.new_page()
        errors = observe(page)
        previous_score = 1

        def legacy_snapshot(route):
            response = route.fetch()
            data = response.json()
            if any(item['id'] == 'order:01' and item['recheck'] for item in data['items']):
                assert 'order:01' not in data['ratings']
                data['ratings']['order:01'] = {'preference': {'score': previous_score, 'state': 'rated'}}
            route.fulfill(response=response, json=data)

        page.route(re.compile(r'/api/project\?view=batches$'), legacy_snapshot)

        def report(restore=False):
            if restore:
                with page.expect_response(lambda response: response.url.endswith('/api/project?view=batches')) as loaded:
                    page.evaluate("dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
                loaded.value.finished()
                page.get_by_role('tab', name='图表').click()
            else:
                page.goto(f'{url}/batches')
            expect(page.locator('#detail-title')).to_have_text('待复核批次')
            chart = page.get_by_role('application', name='批次判断分布')
            expect(chart).to_be_visible()
            expect(chart.locator('.recharts-label-list text')).to_have_count(5 if page.locator('.preview-meta small').filter(has_text='待复核').count() else 4)
            chart_text = chart.text_content()
            page.get_by_role('tab', name='数据表').click()
            table = page.get_by_role('table')
            counts = dict(table.locator('tbody tr').evaluate_all('rows => rows.map(row => [row.cells[0].textContent, Number(row.cells[1].textContent)])'))
            assert sum(counts.values()) == 2
            return chart_text, counts

        hidden = {'像': 0, '不像': 0, '已标待定': 0, '未判断': 1, '待复核': 1}
        first = report()
        assert first[1] == hidden
        previous_score = 5
        studio.preference({'item': 'order:01', 'level': previous_score})
        assert report() == first
        accepted = studio.preference({'item': 'order:01', 'level': 2, 'recheck': True})
        assert report(restore=True)[1] == {'像': 1, '不像': 0, '已标待定': 0, '未判断': 1}
        studio.undo({'item': 'order:01', 'undo_id': accepted['undo_id']})
        assert report(restore=True) == first
        clean(errors)
        context.close()


def order_properties(browser, url):
    context = browser.new_context(viewport={'width': 1320, 'height': 900}, reduced_motion='reduce')
    page = context.new_page()
    errors = observe(page)
    page.goto(f'{url}/batches')
    expect(page.locator('.batch-row')).to_have_count(len(GROUPS))
    key = page.request.get(f'{url}/api/project?view=batches').json()['project_key']
    storage_key = f'review-batch-order:{key}'
    stored = lambda: page.evaluate('(key) => JSON.parse(localStorage.getItem(key))', storage_key)
    undo = page.get_by_role('button', name='撤销排序')
    reset = page.get_by_role('button', name='恢复导入顺序')

    # A gesture that ends outside the list cannot mutate order or create undo.
    handle = page.get_by_role('button', name=f'拖动排序：{GROUPS[0]}')
    source = handle.bounding_box()
    detail = page.locator('#detail-title').bounding_box()
    page.mouse.move(source['x'] + 15, source['y'] + 20)
    page.mouse.down()
    page.mouse.move(detail['x'] + 80, detail['y'] + 220, steps=12)
    page.mouse.up()
    expect(page.locator('.order-status')).to_have_text('批次顺序未更改。')
    assert stored() is None and dom_order(page) == GROUPS
    for cancel in ('Escape', 'Tab'):
        handle.focus()
        page.keyboard.press('Space')
        expect(page.locator('.batch-row[data-dragging=true]')).to_have_count(1)
        assert page.locator('.border-beam').evaluate("node => getComputedStyle(node, '::after').content === 'none'")
        page.keyboard.press('ArrowDown')
        page.keyboard.press(cancel)
        expect(page.locator('.batch-row[data-dragging=true]')).to_have_count(0)
        expect(handle).to_be_focused()
        expect(undo).to_be_disabled()
        assert stored() is None and dom_order(page) == GROUPS

    # Exercise a one-step undo model over random moves, boundary no-ops and resets.
    rng = random.Random(207)
    saved = change = None
    for step in range(24):
        current = saved or GROUPS
        action = rng.choice(('move', 'move', 'move', 'reset', 'undo'))
        if action == 'move':
            source = rng.randrange(len(current))
            delta = rng.choice((-1, 1))
            name = current[source] or '未分批'
            page.get_by_role('button', name=f'{"上移" if delta < 0 else "下移"}：{name}').press('Enter')
            target = source + delta
            if 0 <= target < len(current):
                next_order = current.copy()
                next_order.insert(target, next_order.pop(source))
                change, saved = (saved, next_order), next_order
        elif action == 'reset':
            reset.press('Enter')
            if saved is not None:
                change, saved = (saved, None), None
        else:
            undo.press('Enter')
            if change:
                saved, change = change[0], None
        expected = saved or GROUPS
        page.wait_for_function('names => JSON.stringify(Array.from(document.querySelectorAll(".batch-row"), row => row.dataset.batch)) === JSON.stringify(names)', arg=expected)
        assert stored() == saved, (step, action, saved, stored())
        assert len(expected) == len(set(expected)) == len(GROUPS)
        assert set(expected) == set(GROUPS)
        assert page.locator('#detail-title').text_content() == GROUPS[0]
        assert undo.is_enabled() == (change is not None)

    if reset.is_enabled():
        reset.click()
    page.get_by_role('button', name=f'下移：{GROUPS[0]}').click()
    moved = [GROUPS[1], GROUPS[0], *GROUPS[2:]]
    assert stored() == moved
    page.get_by_role('button', name=f'下移：{GROUPS[0]}').press('Control+z')
    expect(undo).to_be_disabled()
    assert stored() is None and dom_order(page) == GROUPS

    # Failed writes leave the last successful state and undo intact.
    page.get_by_role('button', name=f'下移：{GROUPS[0]}').click()
    page.evaluate('''key => {
      const write = Storage.prototype.setItem;
      window.restoreBatchStorage = () => { Storage.prototype.setItem = write; };
      Storage.prototype.setItem = function(name, value) {
        if (name === key && this === localStorage) throw new DOMException('Fixture quota', 'QuotaExceededError');
        return write.call(this, name, value);
      };
    }''', storage_key)
    page.get_by_role('button', name=f'下移：{GROUPS[0]}').click()
    expect(page.locator('.order-status')).to_contain_text('未能保存批次顺序')
    expect(undo).to_be_enabled()
    assert stored() == moved and dom_order(page) == moved
    page.evaluate('window.restoreBatchStorage()')

    # A different tab invalidates both the in-progress drag and this tab's undo.
    handle.focus()
    page.keyboard.press('Space')
    expect(page.locator('.batch-row[data-dragging=true]')).to_have_count(1)
    page.keyboard.press('ArrowDown')
    peer = context.new_page()
    peer_errors = observe(peer)
    peer.goto(f'{url}/batches')
    peer.get_by_role('button', name='恢复导入顺序').click()
    expect(page.locator('.order-status')).to_contain_text('已同步')
    page.keyboard.press('Space')
    expect(page.locator('.batch-row[data-dragging=true]')).to_have_count(0)
    assert stored() is None and dom_order(page) == GROUPS
    expect(undo).to_be_disabled()
    page.reload()
    expect(undo).to_be_disabled()
    clean(errors)
    clean(peer_errors)
    context.close()


def retry_and_lazy_chart(browser, url):
    context = browser.new_context(reduced_motion='reduce')
    page = context.new_page()
    errors = observe(page)
    project_requests = []
    thumbnail = re.compile(r'/thumb/sample%3A0%3A0/output(?:\?retry=\d+)?$')

    def load(route):
        project_requests.append(route)
        if len(project_requests) == 1:
            route.fulfill(status=503, body='fixture')

    page.route(re.compile(r'/api/project\?view=batches$'), load)
    page.route(thumbnail, lambda route: route.continue_() if '?retry=' in route.request.url else route.fulfill(status=503, body='fixture'))
    page.route('**/batches/assets/workspace-chart.js', lambda route: route.fulfill(status=503, body='fixture'))
    page.goto(f'{url}/batches?item=sample%3A0%3A0')
    retry = page.get_by_role('button', name='重试', exact=True)
    expect(retry).to_be_enabled()
    expect(page.get_by_role('link', name='返回评审台')).to_have_attribute('href', '/?item=sample%3A0%3A0&from=batches')
    retry.press('Enter')
    expect(retry).to_be_focused()
    expect(retry).to_be_disabled()
    assert len(project_requests) == 2
    project_requests[1].continue_()
    expect(page.get_by_role('heading', name='整理队列与批次')).to_be_focused()
    expect(page.get_by_role('status').filter(has_text='图表未能载入')).to_be_visible()
    page.get_by_role('tab', name='数据表').click()
    expect(page.get_by_role('row', name='未判断 492 98.4%')).to_be_visible()
    broken = page.get_by_role('button', name=re.compile('重试缩略图：'))
    expect(broken).to_have_count(1)
    broken.press('Enter')
    expect(broken).to_have_count(0)
    expect(page.locator('.preview a[aria-current=true]')).to_be_focused()
    assert page.locator('.preview').first.locator('img').evaluate('img => img.complete && img.naturalWidth > 0')
    console = errors[0]
    failures = [message for message in console if message.startswith('Failed to load resource:') and '503' in message]
    assert len(failures) == 3, console
    console[:] = [message for message in console if message not in failures]
    clean(errors)
    context.close()


def contextual_feedback(browser, url, args):
    context = browser.new_context(viewport={'width': 1100, 'height': 410}, has_touch=True, reduced_motion='reduce')
    page = context.new_page()
    errors = observe(page)
    assets = []
    page.on('request', lambda request: assets.append(urlsplit(request.url).path))
    page.goto(f'{url}/batches')
    grid = page.locator('.workspace-grid')
    expect(grid).to_be_visible()
    assert len(grid.evaluate('node => getComputedStyle(node).gridTemplateColumns.split(" ")')) == 2
    notice_asset = '/batches/assets/workspace-notice.js'
    help_asset = '/batches/assets/workspace-help.js'
    assert not {notice_asset, help_asset}.intersection(assets)

    # Visible move button, off-screen result. Announce only the persistent status.
    page.get_by_role('button', name=f'下移：{GROUPS[0]}').click()
    status = page.locator('.order-status')
    assert status.evaluate('node => node.getBoundingClientRect().top >= innerHeight')
    toast = page.locator('[data-sonner-toast]')
    expect(toast).to_have_text(status.text_content())
    expect(toast).to_be_in_viewport()
    assert toast.evaluate('node => Boolean(node.closest("[inert][aria-hidden=true]"))')
    assert assets.count(notice_asset) == 1
    status.scroll_into_view_if_needed()
    expect(toast).to_have_count(0)
    page.get_by_role('button', name='撤销排序').click()
    expect(status).to_have_text('已撤销上一次排序。')
    expect(toast).to_have_count(0)
    assert dom_order(page) == GROUPS

    page.set_viewport_size({'width': 320, 'height': 540})
    assert len(grid.evaluate('node => getComputedStyle(node).gridTemplateColumns.split(" ")')) == 1
    help_button = page.locator('.report-help summary')
    panel = page.locator('.report-explanation')
    help_button.press('Enter')
    expect(panel).to_have_attribute('data-placement', re.compile('^(top|bottom)'))
    expect(panel).to_be_in_viewport(ratio=1)
    help_button.press('Escape')
    expect(panel).to_be_hidden()
    expect(help_button).to_be_focused()
    help_button.tap()
    expect(panel).to_have_attribute('data-placement', re.compile('^(top|bottom)'))
    assert assets.count(help_asset) == 1
    assert not axe(page, '320px category explanation', args.axe)
    page.get_by_role('tab', name='数据表').tap()
    expect(panel).to_be_hidden()
    clean(errors)
    context.close()


def foreground_refresh(browser, url, root):
    context = browser.new_context(reduced_motion='reduce')
    page = context.new_page()
    errors = observe(page)
    fail = False
    requests = []

    def load(route):
        requests.append(route.request.url)
        if fail:
            route.fulfill(status=503, body='fixture')
        else:
            route.continue_()

    page.route(re.compile(r'/api/project\?view=batches$'), load)
    page.goto(f'{url}/batches?item=sample%3A0%3A0')
    page.get_by_role('tab', name='数据表').click()
    expect(page.get_by_role('row', name='像 4 0.8%', exact=True)).to_be_visible()
    page.get_by_role('button', name='下一页', exact=True).click()
    expect(page.locator('.gallery-count')).to_have_text('13–24 / 500 张')
    preview = page.locator('.preview').first.get_by_role('link')
    preview.focus()
    page.evaluate("window.galleryBeforeRefresh = document.querySelector('.gallery-track')")

    studio = app.Studio(root)
    studio.preference({'item': 'sample:0:13', 'level': 1})
    fail = True
    page.evaluate("dispatchEvent(new Event('blur')); dispatchEvent(new Event('focus')); dispatchEvent(new Event('focus'))")
    expect(page.get_by_role('status').filter(has_text='未能更新批次')).to_be_visible()
    expect(preview).to_be_focused()
    expect(page.get_by_role('row', name='像 4 0.8%', exact=True)).to_be_visible()
    assert len(requests) == 2

    fail = False
    page.get_by_role('button', name='重试', exact=True).press('Enter')
    expect(page.get_by_role('row', name='像 5 1%', exact=True)).to_be_visible()
    expect(page.locator('.gallery-count')).to_have_text('13–24 / 500 张')
    expect(page.locator('#workspace-title')).to_be_focused()
    assert page.evaluate("window.galleryBeforeRefresh === document.querySelector('.gallery-track')")
    assert len(requests) == 3

    studio.preference({'item': 'sample:0:13', 'level': 5})
    preview.focus()
    page.evaluate("dispatchEvent(new Event('blur')); document.dispatchEvent(new Event('visibilitychange')); dispatchEvent(new Event('focus'))")
    expect(page.get_by_role('row', name='不像 3 0.6%', exact=True)).to_be_visible()
    expect(preview).to_be_focused()
    assert len(requests) == 4
    console = errors[0]
    failures = [message for message in console if message.startswith('Failed to load resource:') and '503' in message]
    assert len(failures) == 1, console
    console[:] = [message for message in console if message not in failures]
    clean(errors)
    context.close()


def mobile(browser, url, args):
    context = browser.new_context(viewport={'width': 375, 'height': 800}, has_touch=True,
                                  is_mobile=True, device_scale_factor=1, reduced_motion='reduce', color_scheme='dark')
    page = context.new_page()
    errors = observe(page)
    page.goto(f'{url}/batches?item=sample%3A0%3A0')
    expect(page.locator('#detail-title')).to_have_text(GROUPS[0])
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
    expect(page.locator('html')).to_have_attribute('data-color', 'dark')
    chart = page.locator('.recharts-bar-rectangle').first
    chart.tap()
    expect(page.get_by_role('status').filter(has_text='像 4 张 · 0.8%')).to_be_visible()
    plus = page.get_by_role('button', name='向右浏览样片')
    expect(plus).to_have_attribute('aria-disabled', 'false')
    plus.tap()
    expect(page.get_by_role('button', name='向左浏览样片')).to_have_attribute('aria-disabled', 'false')
    page.get_by_role('button', name='向左浏览样片').tap()
    expect(page.get_by_role('button', name='向左浏览样片')).to_have_attribute('aria-disabled', 'true')
    viewport = page.locator('.gallery-viewport')
    viewport.scroll_into_view_if_needed()
    box = viewport.bounding_box()
    client = context.new_cdp_session(page)
    x, y = box['x'] + box['width'] * .8, box['y'] + 55
    client.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': x, 'y': y}]})
    for dx in (10, 35, 80, 140, 195):
        client.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [{'x': x-dx, 'y': y}]})
    client.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
    expect(page.get_by_role('button', name='向左浏览样片')).to_have_attribute('aria-disabled', 'false')
    assert page.locator('.gallery-track').evaluate("node => node.getAnimations().length") == 0
    page.get_by_role('button', name='向左浏览样片').tap()
    page.get_by_role('tab', name='数据表').tap()
    expect(page.get_by_role('row', name='未判断 492 98.4%')).to_be_visible()
    page.get_by_role('tab', name='图表').tap()

    def paginate_and_probe(name):
        return page.get_by_role('button', name=name, exact=True).evaluate('''async button => {
          button.click();
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          return document.querySelector('.gallery-track').getAnimations().some(animation => animation.playState === 'running');
        }''')

    page.emulate_media(reduced_motion='no-preference')
    assert paginate_and_probe('下一页')
    page.emulate_media(reduced_motion='reduce')
    page.wait_for_function("() => document.querySelector('.gallery-track').getAnimations().length === 0")
    assert not paginate_and_probe('上一页')
    expect(page.locator('.gallery-count')).to_have_text('1–12 / 500 张')
    view_batch(page, GROUPS[0]).tap()
    expect(page.locator('#detail-title')).to_be_focused()
    page.get_by_role('link', name='返回批次顺序').tap()
    expect(page.locator('#order-title')).to_be_focused()
    view_batch(page, GROUPS[1]).tap()
    expect(page.locator('#detail-title')).to_be_focused()
    view_batch(page, GROUPS[0]).tap()
    expect(page.locator('#detail-title')).to_be_focused()
    page.set_viewport_size({'width': 320, 'height': 750})
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
    assert not axe(page, 'Mobile dark reduced', args.axe)
    page.evaluate('window.scrollTo(0, 0)')
    if args.screenshots:
        page.screenshot(path=args.screenshots / 'batch-workspace-mobile.png', full_page=True)
    page.locator('.preview').first.get_by_role('link').tap()
    expect(page.locator('#shot-title')).to_contain_text('1')
    clean(errors)
    context.close()


def one(browser, url):
    page = browser.new_page()
    errors = observe(page)
    page.goto(f'{url}/batches/')
    expect(view_batch(page, '合成示例')).to_have_count(1)
    expect(view_batch(page, '合成示例')).to_have_attribute('aria-pressed', 'true')
    expect(page.get_by_role('button', name='拖动排序：合成示例')).to_have_count(0)
    expect(page.get_by_role('heading', name='判断分布')).to_be_visible()
    expect(page.get_by_role('tab', name='数据表')).to_have_attribute('aria-selected', 'true')
    assert page.evaluate("!performance.getEntriesByType('resource').some(entry => entry.name.endsWith('/workspace-chart.js'))")
    expect(page.locator('.preview')).to_have_count(2)
    expect(page.get_by_role('group', name='滑动预览')).to_have_count(0)
    expect(page.locator('.gallery-count')).to_have_text('2 张')
    assert page.evaluate("Object.keys(localStorage).filter(k => k.startsWith('review-batch-order:')).length") == 0
    clean(errors)
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', default=shutil.which('google-chrome') or shutil.which('chromium'))
    parser.add_argument('--axe', type=Path)
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.browser)
        demo = make_demo_project(Path(tmp) / 'demo')
        with serve_project(demo) as url:
            one(browser, url)
        count = create_project(demo)
        with serve_project(demo) as url:
            check(browser, url, count, args)
            mobile(browser, url, args)
            order_properties(browser, url)
            contextual_feedback(browser, url, args)
            retry_and_lazy_chart(browser, url)
            foreground_refresh(browser, url, demo)
        preference = create_preference_project(Path(tmp) / 'preference')
        with serve_project(preference) as url:
            preference_priority(browser, url)
        order_across_imports(browser, Path(tmp) / 'ordering')
        blind_recheck(browser, Path(tmp) / 'blind')
        browser.close()
    print('Batch checks passed.', flush=True)


if __name__ == '__main__':
    main()
