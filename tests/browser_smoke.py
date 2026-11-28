"""Run against a disposable demo server using Playwright.

    python examples/make_demo.py .local/demo
    python app.py --project .local/demo --port 8765
    python tests/browser_smoke.py http://127.0.0.1:8765

Covers the five-level preference loop, system auto-fill, the level-2 reason
strip, dimensions, N/A, grouped undo, persistence, export, search, palette and
mobile geometry. No demo notes are written.
"""
import argparse
import json

from playwright.sync_api import expect, sync_playwright

p = argparse.ArgumentParser()
p.add_argument('url')
p.add_argument('--browser')
p.add_argument('--screenshot')
a = p.parse_args()

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=a.browser, headless=True)
    page = browser.new_page(viewport={'width': 1440, 'height': 920}, accept_downloads=True)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda message: errors.append(message.text) if message.type == 'error' else None)
    page.goto(a.url)
    page.wait_for_load_state('networkidle')

    expect(page.locator('#counter-total')).to_have_text('2')
    expect(page.locator('#counter-now')).to_have_text('1')
    expect(page.locator('#shot-title')).to_contain_text('绿色上衣')
    expect(page.locator('.verdict[data-preference]')).to_have_count(5)
    expect(page.locator('.frame-slot img.loaded')).to_have_count(2)
    expect(page.locator('.verdict[data-preference="1"]')).to_have_attribute('aria-pressed', 'false')

    # Settings: stop auto-advance so the same sample can be inspected after a preference.
    page.locator('#open-filters').click()
    page.locator('#auto-advance').uncheck()
    page.locator('#close-filters').click()

    # Full-size view.
    page.locator('#frame-main').click()
    expect(page.locator('#lightbox')).to_be_visible()
    page.locator('#lightbox-close').click()

    # Level 1 -> identity yes + system auto-fill.
    page.locator('.verdict[data-preference="1"]').click()
    expect(page.locator('#toast-text')).to_contain_text('很像 · 喜欢')
    expect(page.locator('#toast-action')).to_have_text('撤销')
    page.wait_for_timeout(500)
    ratings = page.evaluate("fetch('/api/project').then(r => r.json()).then(p => p.ratings['demo:01'])")
    assert ratings['preference']['score'] == 1
    assert ratings['likeness']['score'] == 1
    assert ratings['wardrobe']['reviewer'] == '系统'
    assert 'artifacts' not in ratings

    # Undo the composite action and verify the derived rows are gone.
    page.locator('#toast-action').click()
    page.wait_for_timeout(600)
    rows = page.evaluate("fetch('/api/project').then(r => r.json()).then(p => p.ratings['demo:01'] || {})")
    assert 'preference' not in rows and 'likeness' not in rows and 'aesthetic' not in rows

    # Level 2 -> reason strip; choose 显老; preference/likeness/aesthetic are written together.
    page.keyboard.press('2')
    expect(page.locator('#aesthetic-bar')).to_be_visible()
    expect(page.locator('.aesthetic-title')).to_contain_text('有些像')
    page.keyboard.press('1')  # 显老
    page.wait_for_timeout(700)
    expect(page.locator('#toast-text')).to_contain_text('有些像 · 不喜欢 · 显老')
    export = page.evaluate("fetch('/api/export').then(r => r.json())")
    assert export['preference']['demo:01']['level'] == 2
    assert export['aesthetic']['demo:01']['reason'] == '显老'
    assert export['likeness']['demo:01']['decision'] == 'yes'
    page.locator('#open-filters').click()
    page.locator('#preference-filter').select_option('2')
    expect(page.locator('#counter-total')).to_have_text('1')
    page.locator('#preference-filter').select_option('')
    page.locator('#close-filters').click()
    page.keyboard.press('u')
    page.wait_for_timeout(700)
    rows = page.evaluate("fetch('/api/project').then(r => r.json()).then(p => p.ratings['demo:01'] || {})")
    assert 'preference' not in rows and 'likeness' not in rows and 'aesthetic' not in rows

    # Level 4 -> identity no; leave a persistent label for reload/export checks.
    page.locator('.verdict[data-preference="4"]').click()
    page.wait_for_timeout(500)
    expect(page.locator('.verdict[data-preference="4"]')).to_have_attribute('aria-pressed', 'true')
    ratings = page.evaluate("fetch('/api/project').then(r => r.json()).then(p => p.ratings['demo:01'])")
    assert ratings['preference']['score'] == 4
    assert ratings['likeness']['score'] == 0

    # Dimensions: human override and N/A.
    page.keyboard.press('d')
    expect(page.locator('#inspector')).to_be_visible()
    page.locator('.chip[data-dim="wardrobe"]').click()
    page.keyboard.press('0')
    page.wait_for_timeout(400)
    expect(page.locator('.chip[data-dim="wardrobe"]')).to_contain_text('0★')
    page.locator('.chip[data-dim="expression"]').click()
    page.locator('#chip-na').click()
    page.wait_for_timeout(400)
    expect(page.locator('.chip[data-dim="expression"]')).to_contain_text('不适用')
    page.keyboard.press('Escape')

    # Details and queue are on demand.
    page.keyboard.press('i')
    expect(page.locator('#inspector-info')).to_be_visible()
    expect(page.locator('#info section')).not_to_have_count(0)
    page.keyboard.press('Escape')
    page.keyboard.press('q')
    expect(page.locator('#queue')).to_be_visible()
    expect(page.locator('.queue-item')).to_have_count(2)
    page.keyboard.press('Escape')

    # Persistence.
    page.reload()
    page.wait_for_load_state('networkidle')
    expect(page.locator('.verdict[data-preference="4"]')).to_have_attribute('aria-pressed', 'true')
    page.keyboard.press('d')
    expect(page.locator('.chip[data-dim="wardrobe"]')).to_contain_text('0★')
    expect(page.locator('.chip[data-dim="expression"]')).to_contain_text('不适用')
    page.keyboard.press('Escape')

    # Export contains the five-level label and the derived identity label.
    page.locator('#open-filters').click()
    with page.expect_download() as event:
        page.get_by_role('link', name='导出复核记录').click()
    data = json.loads(event.value.path().read_text())
    assert data['preference']['demo:01']['level'] == 4
    assert data['likeness']['demo:01']['decision'] == 'no'
    assert data['human']['demo:01']['wardrobe']['score'] == 0
    assert data['human']['demo:01']['expression']['state'] == 'not_applicable'
    page.locator('#close-filters').click()

    # Search and preference filters.
    page.locator('#open-filters').click()
    page.locator('#search').fill('红色')
    expect(page.locator('#counter-total')).to_have_text('1')
    page.locator('#search').fill('')
    page.locator('#preference-filter').select_option('4')
    expect(page.locator('#counter-total')).to_have_text('1')
    page.locator('#preference-filter').select_option('')
    page.locator('#close-filters').click()
    expect(page.locator('#counter-total')).to_have_text('2')

    # Palette and help.
    page.keyboard.press('Control+k')
    expect(page.locator('#palette')).to_be_visible()
    expect(page.locator('#palette-list li').first).to_contain_text('跳到下一张未判断')
    page.keyboard.press('Escape')
    page.keyboard.press('?')
    expect(page.locator('#help')).to_be_visible()
    page.keyboard.press('Escape')

    # Mobile: no horizontal overflow, five-level dock fits, compare and inspector available.
    page.keyboard.press('Escape')
    page.wait_for_timeout(250)
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
    dock = page.evaluate("""(() => { const b = document.querySelector('.verdicts').getBoundingClientRect(); return [b.x, b.right]; })()""")
    assert dock[0] >= 0 and dock[1] <= 390
    expect(page.locator('#compare')).to_be_visible()
    page.locator('#compare').click()
    page.wait_for_timeout(250)
    assert page.evaluate("document.getElementById('stage').dataset.view === 'ref'")
    page.locator('#compare').click()
    expect(page.locator('#open-inspector')).to_be_visible()
    page.locator('#open-inspector').click()
    expect(page.locator('#inspector')).to_be_visible()
    page.keyboard.press('Escape')

    if a.screenshot:
        page.screenshot(path=a.screenshot)
    assert not errors, errors[:3]
    browser.close()

print('Verified five-level preference, level-2 reason, system auto-fill, grouped undo, dimensions, N/A, persistence, export, search, palette and mobile geometry')
