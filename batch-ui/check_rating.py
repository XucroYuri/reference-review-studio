import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright, expect
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from browser_fixtures import make_demo_project, serve_project
import app
with TemporaryDirectory() as tmp:
    project=make_demo_project(Path(tmp)/'demo')
    studio=app.Studio(project)
    studio.preference({'item':'demo:01','level':2})
    studio.feedback({'item':'demo:01','dimension':'likeness','score':0})
    with serve_project(project) as url, sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=__import__('shutil').which('google-chrome'),headless=True)
        page=browser.new_page()
        page.goto(url+'/batches')
        page.get_by_role('tab',name='数据表').click()
        table=page.get_by_role('table')
        expect(table.get_by_role('row').filter(has_text='像').first).to_contain_text('1')
        expect(table.get_by_role('row').filter(has_text='不像')).to_contain_text('0')
        page.goto(url+'/?item=demo%3A01')
        expect(page.locator('.verdict[data-preference="2"]')).to_have_attribute('aria-pressed','true')
        browser.close()
print('Conflicting preference/likeness matches review desk and data table.')
