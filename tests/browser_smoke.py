"""Run against a disposable demo server using Playwright."""
import argparse
import json
import re

from playwright.sync_api import expect, sync_playwright

p = argparse.ArgumentParser()
p.add_argument('url')
p.add_argument('--browser')
p.add_argument('--screenshot')
a = p.parse_args()
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=a.browser, headless=True)
    page = browser.new_page(viewport={'width': 1440, 'height': 920}, accept_downloads=True)
    page.goto(a.url)
    page.wait_for_load_state('networkidle')
    expect(page.locator('#count')).to_have_text('2 张')
    expect(page.locator('#items .item img').first).to_have_attribute('src', re.compile(r'/thumb/'))
    expect(page.locator('#progress')).to_have_text('已判断 0/2')
    page.locator('#auto-advance').uncheck()
    page.get_by_role('button', name='放大生成结果').click()
    expect(page.locator('#zoom')).to_be_visible()
    page.get_by_role('button', name='关闭大图').click()
    page.get_by_role('textbox', name='整体判断备注').fill('整体气质偏离角色')
    page.get_by_role('button', name='不像', exact=True).click()
    expect(page.locator('#save-status')).to_have_text('已保存')
    page.locator('#likeness-filter').select_option(label='不像')
    expect(page.locator('#count')).to_have_text('1 张')
    page.locator('#likeness-filter').select_option('')
    page.get_by_role('textbox', name='服装与配饰备注').fill('实际颜色符合，但衣领略有偏差')
    page.locator('#dim-wardrobe').get_by_role('button', name='采用 AI 分').click()
    expect(page.locator('#save-status')).to_have_text('已保存')
    page.get_by_role('button', name='服装与配饰 0 星').click()
    expect(page.locator('#dim-wardrobe .selected')).to_contain_text('0★')
    page.locator('#dim-legs').get_by_role('button', name='不适用').click()
    expect(page.locator('#dim-legs .selected')).to_have_text('人工 · 不适用')
    page.reload()
    page.wait_for_load_state('networkidle')
    expect(page.get_by_role('button', name='不像', exact=True)).to_have_attribute('aria-pressed','true')
    expect(page.get_by_role('button', name='服装与配饰 0 星')).to_have_attribute('aria-pressed','true')
    expect(page.get_by_role('textbox', name='服装与配饰备注')).to_have_value('实际颜色符合，但衣领略有偏差')
    with page.expect_download() as event:
        page.get_by_role('link', name='导出复核记录 ↓').click()
    data = json.loads(event.value.path().read_text())
    assert data['likeness']['demo:01']['decision'] == 'no'
    assert data['likeness']['demo:01']['note'] == '整体气质偏离角色'
    assert data['likeness_changes'][0]['automatic']['wardrobe']['score'] == 4
    assert 'likeness' not in data['human']['demo:01']
    assert data['human']['demo:01']['wardrobe']['score'] == 0
    assert data['human']['demo:01']['legs']['state'] == 'not_applicable'
    assert data['changes'][1]['previous_score'] == 4 and data['changes'][1]['automatic']['score'] == 4
    page.get_by_role('button', name='下一张').click()
    expect(page.locator('#shot')).to_contain_text('红色上衣')
    page.locator('#search').fill('绿色')
    expect(page.locator('#count')).to_have_text('1 张')
    if a.screenshot: page.screenshot(path=a.screenshot)
    page.set_viewport_size({'width':390,'height':780})
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
    browser.close()
print('Verified filtering, image zoom, ratings, note, N/A, persistence, export and mobile sizing')
