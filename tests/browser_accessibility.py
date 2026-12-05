"""Responsive, appearance, and axe-core checks in fresh browser contexts."""
from collections import Counter
from itertools import product

from playwright.sync_api import expect

VIEWPORTS = ((1440, 920), (900, 1024), (390, 844))
THEMES = ('light', 'dark')
MOTIONS = ('no-preference', 'reduce')
WCAG_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22a', 'wcag22aa']
REVIEW_DIALOGS = (
    ('#open-queue', '#queue', '.queue-item[aria-current=true]'),
    ('#open-filters', '#filters', '#search'),
    ('#open-inspector', '#inspector', '.chip'),
    ('#open-info', '#inspector-info', '#close-info'),
    ('#zoom-output', '#lightbox', '#lightbox-close'),
)


def assert_geometry(page, selector):
    dims = page.evaluate('''selector => {
        const controls = Array.from(document.querySelectorAll(selector));
        return {
            viewport: innerWidth,
            width: document.documentElement.scrollWidth,
            boxes: controls.map(node => {
                const {left, right, width, height} = node.getBoundingClientRect();
                return [left, right, width, height];
            }),
        };
    }''', selector)
    assert dims['width'] <= dims['viewport'] + 1, dims
    assert dims['boxes'], selector
    assert all(left >= -1 and right <= dims['viewport'] + 1 and width > 0 and height > 0
               for left, right, width, height in dims['boxes']), (selector, dims)


def assert_reduced_motion(page, selector):
    durations = page.locator(selector).evaluate('''node => {
        const style = getComputedStyle(node);
        return [style.transitionDuration, style.animationDuration].flatMap(list =>
            list.split(',').map(value => parseFloat(value) * (value.trim().endsWith('ms') ? 1 : 1000)));
    }''')
    assert all(value < 2 for value in durations), (selector, durations)


def settled(page):
    page.evaluate('''async () => {
        await new Promise(resolve => requestAnimationFrame(resolve));
        const animations = document.getAnimations().filter(item =>
            Number.isFinite(item.effect?.getComputedTiming().endTime));
        await Promise.race([
            Promise.allSettled(animations.map(item => item.finished)),
            new Promise(resolve => setTimeout(resolve, 600)),
        ]);
    }''')


class Audits:
    def __init__(self, script):
        self.script = script
        self.scans = 0
        self.manual = Counter()
        self.examples = {}
        self.violations = []

    def attach(self, page):
        if self.script:
            page.add_init_script(path=self.script)

    def run(self, page, label):
        if not self.script:
            return
        settled(page)
        result = page.evaluate('''async tags => {
            const result = await axe.run({runOnly: tags});
            return {
                violations: result.violations.map(rule => ({
                    rule: rule.id,
                    targets: rule.nodes.slice(0, 4).map(node => node.target.join(' ')),
                    count: rule.nodes.length,
                })),
                manual: result.incomplete.map(rule => ({
                    rule: rule.id,
                    count: rule.nodes.length,
                    targets: rule.nodes.slice(0, 4).map(node => node.target.join(' ')),
                })),
            };
        }''', WCAG_TAGS)
        self.scans += 1
        for rule in result['manual']:
            self.manual[rule['rule']] += rule['count']
            examples = self.examples.setdefault(rule['rule'], [])
            examples.extend(target for target in rule['targets'] if target not in examples and len(examples) < 5)
        for rule in result['violations']:
            self.violations.append(f"{label} | {rule['rule']} ({rule['count']}) | {', '.join(rule['targets'])}")

    def summarize(self):
        if self.script:
            print(f'  axe-core | {self.scans} snapshots, {len(self.violations)} rule findings, '
                  f'{sum(self.manual.values())} flagged node checks need manual review', flush=True)
            for rule, count in sorted(self.manual.items()):
                print(f"    {rule} | {count} incomplete node checks | {', '.join(self.examples[rule])}", flush=True)
            assert not self.violations, '\n' + '\n'.join(self.violations)


def review_overlays(page, audit, label):
    for trigger_id, dialog, initial in REVIEW_DIALOGS:
        trigger = page.locator(trigger_id)
        trigger.focus()
        page.keyboard.press('Enter')
        expect(page.locator(dialog)).to_be_visible()
        expect(page.locator(dialog).locator(initial).first).to_be_visible()
        for key in ('Tab', 'Shift+Tab'):
            page.keyboard.press(key)
            assert page.locator(dialog).evaluate('node => node.contains(document.activeElement)'), dialog
        audit.run(page, f'{label} {dialog}')
        page.keyboard.press('Escape')
        expect(page.locator(dialog)).to_be_hidden()
        expect(trigger).to_be_focused()

    for shortcut, dialog in (('Control+k', '#palette'), ('?', '#help')):
        page.keyboard.press(shortcut)
        expect(page.locator(dialog)).to_be_visible()
        audit.run(page, f'{label} {dialog}')
        page.keyboard.press('Escape')
        expect(page.locator(dialog)).to_be_hidden()


def verify_compact_comparison(page, *, touch=False):
    compare = page.locator('#compare')
    expect(compare).to_be_visible()
    activate = compare.tap if touch else compare.click
    activate()
    expect(page.locator('#stage')).to_have_attribute('data-view', 'ref')
    expect(page.locator('#zoom-reference')).to_be_visible()
    activate()
    expect(page.locator('#stage')).to_have_attribute('data-view', 'gen')


def verify_live_preferences(browser, demo_url, album_url, checked_page):
    with checked_page(browser, color_scheme='light') as review:
        review.goto(album_url)
        review.locator('#open-filters').click()
        album = review.context.new_page()
        album.goto(f'{album_url}/albums')
        setting = review.locator('#review-theme')
        for choice in ('dark', 'light', 'auto'):
            album.locator('#theme').select_option(choice)
            expect(setting).to_have_value(choice)
            expect(review.locator('html')).to_have_attribute('data-color', 'light' if choice == 'auto' else choice)
        album.close()
        review.bring_to_front()
        review.keyboard.press('Escape')
        for kind in ('value', 'region', 'media'):
            review.emulate_media(reduced_motion='no-preference')
            review.evaluate('''async kind => {
                const node = document.querySelector('#counter-now');
                const deadline = performance.now() + 2000;
                let change;
                while (!(change = StudioUI.animateChange(node, kind))) {
                    if (performance.now() > deadline) throw Error('Motion preference did not update');
                    await new Promise(requestAnimationFrame);
                }
                change.pause();
                window.testMotionFinished = change.finished.then(() => true);
                if (StudioUI.animateChange(node, kind) !== change) throw Error('Interrupted change restarted');
            }''', kind)
            review.emulate_media(reduced_motion='reduce')
            assert review.evaluate('''() => Promise.race([window.testMotionFinished,
                new Promise(resolve => setTimeout(() => resolve(false), 2000))])''')
            expect(review.locator('#counter-now')).to_have_css('opacity', '1')

    with checked_page(browser) as page:
        page.add_init_script('''for (const key of ['localStorage', 'sessionStorage']) {
            Object.defineProperty(window, key, {get() { throw new DOMException('Storage unavailable', 'SecurityError'); }});
        }''')
        page.goto(demo_url)
        expect(page.locator('#zoom-output')).to_be_enabled()
        page.locator('#open-palette').click()
        expect(page.locator('#palette-input')).to_be_focused()
        page.keyboard.press('Escape')
        expect(page.locator('#open-palette')).to_be_focused()
        page.keyboard.press('ArrowRight')
        expect(page.locator('#counter-now')).to_have_text('2')
    with checked_page(browser, reduced_motion='reduce') as page:
        page.goto(demo_url)
        for width, height in ((667, 320), (320, 400), (375, 700), (720, 460)):
            page.set_viewport_size({'width': width, 'height': height})
            page.locator('#open-inspector').click()
            for key in (None, 'ArrowLeft', 'ArrowRight'):
                if key:
                    page.keyboard.press(key)
                focused = page.locator('.chip:focus')
                expect(focused).to_be_in_viewport()
                assert focused.evaluate('''node => {
                    const rect = node.getBoundingClientRect();
                    return node.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2));
                }''')
            page.keyboard.press('Escape')
            expect(page.locator('#open-inspector')).to_be_focused()
    print('  Live preferences, interrupted feedback, restricted storage and short-viewport focus passed', flush=True)


def verify_matrix(browser, demo_url, album_url, axe_path, checked_page):
    audits = Audits(axe_path)
    verify_live_preferences(browser, demo_url, album_url, checked_page)
    for (width, height), theme, motion in product(VIEWPORTS, THEMES, MOTIONS):
        label = f'{width}×{height} {theme} {motion}'
        deep = (width, theme, motion) in ((1440, 'light', 'no-preference'), (390, 'dark', 'reduce'))
        with checked_page(browser, viewport={'width': width, 'height': height}, color_scheme=theme,
                          reduced_motion=motion, has_touch=width < 600) as page:
            audits.attach(page)
            page.goto(demo_url)
            expect(page.locator('#shot-title')).to_contain_text('绿色上衣')
            expect(page.locator('.verdict').first).to_be_enabled()
            expect(page.locator('html')).to_have_attribute('data-color', theme)
            assert_geometry(page, '.verdict')
            if motion == 'reduce':
                assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
                assert_reduced_motion(page, '.verdict:first-child')
            audits.run(page, f'{label} review')
            if width < 600:
                verify_compact_comparison(page, touch=True)
            if deep:
                review_overlays(page, audits, f'{label} review')

            page.goto(f'{album_url}/albums')
            expect(page.locator('html')).to_have_attribute('data-color', theme)
            expect(page.locator('#photos .album-photo')).to_have_count(12)
            expect(page.locator('#photos .album-photo').first).to_contain_text('synthetic-001.png')
            assert_geometry(page, '.album-top-actions, #photos .album-photo')
            if motion == 'reduce':
                assert_reduced_motion(page, '#export')
            audits.run(page, f'{label} albums')
            if deep:
                card = page.locator('#photos .album-photo').first
                card.locator('.photo-note > summary').click()
                expect(card.locator('textarea')).to_be_visible()
                audits.run(page, f'{label} albums note')
                # Audit the dialog in a fresh document. Firefox headless can
                # crash opening it after axe queries an expanded note.
                if axe_path:
                    page.reload()
                card.locator('[data-edit-crop]').click()
                expect(page.locator('#editor-img')).to_be_visible()
                expect(page.locator('#crop-outline')).to_be_visible()
                audits.run(page, f'{label} albums crop')
                page.keyboard.press('Escape')
                expect(page.locator('#editor')).to_be_hidden()
                expect(card.locator('[data-edit-crop]')).to_be_focused()
                new_theme = 'dark' if theme == 'light' else 'light'
                page.locator('#theme').select_option(new_theme)
                expect(page.locator('html')).to_have_attribute('data-color', new_theme)
                page.get_by_role('link', name='样片评审').click()
                expect(page.locator('.verdict').first).to_be_enabled()
                expect(page.locator('html')).to_have_attribute('data-color', new_theme)
                page.locator('#open-filters').click()
                theme_setting = page.locator('#review-theme')
                expect(theme_setting).to_have_value(new_theme)
                theme_setting.select_option('auto')
                expect(page.locator('html')).to_have_attribute('data-color', theme)
                page.keyboard.press('Escape')
                expect(page.locator('#filters')).to_be_hidden()
                page.locator('#album-link').click()
                expect(page.locator('#theme')).to_have_value('auto')
                expect(page.locator('html')).to_have_attribute('data-color', theme)

    print(f'  Responsive matrix passed | {len(VIEWPORTS)} viewports × {len(THEMES)} themes × {len(MOTIONS)} motion settings',
          flush=True)
    audits.summarize()
