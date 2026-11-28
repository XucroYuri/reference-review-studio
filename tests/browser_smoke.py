"""Run against a disposable demo server using Playwright.

    python examples/make_demo.py .local/demo
    python app.py --project .local/demo --port 8765
    python tests/browser_smoke.py http://127.0.0.1:8765

Covers the one-decision loop, system auto-fill, dimensions, N/A, undo,
persistence, export, search and mobile sizing. No demo notes are written.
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
    expect(page.locator('.frame-slot img.loaded')).to_have_count(2)
    expect(page.locator('.verdict[data-verdict="1"]')).to_have_attribute('aria-pressed', 'false')

    # Settings: stop auto-advance so the first sample can be inspected after a verdict.
    page.locator('#open-filters').click()
    page.locator('#auto-advance').uncheck()
    page.locator('#close-filters').click()

    # Full-size view.
    page.locator('#frame-main').click()
    expect(page.locator('#lightbox')).to_be_visible()
    page.locator('#lightbox-close').click()

    # One decision -> system fills the still-pending AI dimension.
    page.locator('.verdict[data-verdict="1"]').click()
    expect(page.locator('#toast-text')).to_contain_text('已记录 · 像')
    expect(page.locator('#toast-action')).to_have_text('撤销')
    expect(page.locator('#counter-now')).to_have_text('1')
    page.wait_for_timeout(500)
    ratings = page.evaluate("""fetch('/api/project').then(r => r.json()).then(p => p.ratings['demo:01'])""")
    assert ratings['likeness']['score'] == 1
    assert ratings['wardrobe']['reviewer'] == '系统'
    assert ratings['wardrobe']['score'] == 4
    assert 'artifacts' not in ratings

    # Undo from the toast, then keep a negative likeness decision for export.
    page.locator('#toast-action').click()
    expect(page.locator('#counter-now')).to_have_text('1')
    page.wait_for_timeout(500)
    page.locator('.verdict[data-verdict="0"]').click()
    expect(page.locator('.verdict[data-verdict="0"]')).to_have_attribute('aria-pressed', 'true')

    # Dimensions: human override replaces the system row; invisible region is N/A.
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

    # Details sheet and queue are on demand.
    page.keyboard.press('i')
    expect(page.locator('#inspector-info')).to_be_visible()
    expect(page.locator('#info section')).not_to_have_count(0)
    page.keyboard.press('Escape')
    page.keyboard.press('q')
    expect(page.locator('#queue')).to_be_visible()
    expect(page.locator('.queue-item')).to_have_count(2)
    page.keyboard.press('Escape')

    # Persistence on reload.
    page.reload()
    page.wait_for_load_state('networkidle')
    expect(page.locator('.verdict[data-verdict="0"]')).to_have_attribute('aria-pressed', 'true')
    page.keyboard.press('d')
    expect(page.locator('.chip[data-dim="wardrobe"]')).to_contain_text('0★')
    expect(page.locator('.chip[data-dim="expression"]')).to_contain_text('不适用')
    page.keyboard.press('Escape')

    # Export contains the human decision and the system row it replaced.
    page.locator('#open-filters').click()
    with page.expect_download() as event:
        page.get_by_role('link', name='导出复核记录').click()
    data = json.loads(event.value.path().read_text())
    assert data['likeness']['demo:01']['decision'] == 'no'
    assert data['likeness_changes'][0]['automatic']['wardrobe']['score'] == 4
    assert data['human']['demo:01']['wardrobe']['score'] == 0
    assert data['human']['demo:01']['expression']['state'] == 'not_applicable'
    assert data['human']['demo:01']['wardrobe']['reviewer'] != '系统'
    assert data['human']['demo:01']['wardrobe']['note'] == ''
    assert any(row['previous_score'] == 4 and row['previous_note'] == '系统默认 · AI 建议' for row in data['changes'])
    page.locator('#close-filters').click()

    # Search and filters.
    page.locator('#open-filters').click()
    page.locator('#search').fill('红色')
    expect(page.locator('#counter-total')).to_have_text('1')
    page.locator('#search').fill('')
    page.locator('#likeness-filter').select_option(label='不像')
    expect(page.locator('#counter-total')).to_have_text('1')
    page.locator('#likeness-filter').select_option('')
    page.locator('#close-filters').click()
    expect(page.locator('#counter-total')).to_have_text('2')

    # Command palette and help.
    page.keyboard.press('Control+k')
    expect(page.locator('#palette')).to_be_visible()
    expect(page.locator('#palette-list li').first).to_contain_text('跳到下一张未判断')
    page.keyboard.press('Escape')
    page.keyboard.press('?')
    expect(page.locator('#help')).to_be_visible()
    page.keyboard.press('Escape')

    # Mobile: no horizontal overflow, dock fits, touch actions available.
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

    if a.screenshot:
        page.screenshot(path=a.screenshot)
    assert not errors, errors[:3]
    browser.close()

print('Verified one-key decision, system auto-fill, human override, N/A, undo, persistence, export, search, palette and mobile geometry')
