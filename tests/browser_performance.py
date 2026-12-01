"""Measure local interaction latency and rAF gaps using a warmed synthetic project."""
from dataclasses import dataclass
import math
import statistics

from playwright.sync_api import expect

from browser_fixtures import ALBUM_ITEMS, QUEUE_ITEMS


@dataclass(frozen=True)
class Interaction:
    label: str
    setup: str
    activate: str
    changed: str


QUEUE_OPEN = Interaction(
    f'Open {QUEUE_ITEMS}-row review queue', '',
    "document.getElementById('open-queue').click()",
    "document.getElementById('queue').classList.contains('open') && document.activeElement.matches('.queue-item[aria-current=true]')",
)
QUEUE_SELECT = Interaction(
    'Move review queue keyboard selection', 'const before = document.activeElement;',
    "before.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', bubbles: true}))",
    "document.activeElement !== before && document.activeElement.matches('.queue-item')",
)
SAMPLE_CHANGE = Interaction(
    'Change review sample and enable verdicts',
    "const before = document.getElementById('counter-now').textContent;",
    "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true}))",
    "document.getElementById('counter-now').textContent !== before && !document.querySelector('.verdict').disabled",
)
VERDICT_CHANGE = Interaction(
    'Change review verdict',
    """const first = document.querySelector('.verdict[data-preference="1"]');
       const fourth = document.querySelector('.verdict[data-preference="4"]');
       const target = first.getAttribute('aria-pressed') === 'true' ? fourth : first;""",
    'target.click()',
    "target.getAttribute('aria-pressed') === 'true'",
)
ALBUM_PAGE = Interaction(
    f'Change page of {ALBUM_ITEMS}-photo album',
    "const before = document.querySelector('#photos .album-photo header').textContent;",
    "document.querySelector('#visible-nav button:last-of-type').click()",
    "document.querySelector('#photos .album-photo header')?.textContent !== before && document.querySelector('#photos .album-photo')",
)

CROP_MOVE = Interaction(
    'Move album crop outline with range control',
    """const input = document.getElementById('crop-x');
       const outline = document.getElementById('crop-outline');
       const before = outline.style.left;""",
    "input.stepUp(); input.dispatchEvent(new Event('input', {bubbles: true}))",
    'outline.style.left !== before',
)


def percentile(values, fraction):
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


IDLE_FRAMES = '''async () => {
    const stamps = [];
    for (let i = 0; i < 18; i++)
        stamps.push(await new Promise(resolve => requestAnimationFrame(resolve)));
    return stamps.slice(1).map((stamp, index) => stamp - stamps[index]);
}'''


def measure(page, interaction):
    # State is observed at the next rAF callback once the DOM predicate passes.
    # Gaps use rAF timestamps and cover at least 350 ms, including transitions.
    return page.evaluate(f'''async () => {{
        let timer;
        let expired = false;
        const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
        const sample = async () => {{
            {interaction.setup}
            let previous = await frame();
            if (expired) return;
            const start = performance.now();
            {interaction.activate};
            let state = null;
            const gaps = [];
            do {{
                const current = await frame();
                if (expired) return;
                gaps.push(current - previous);
                previous = current;
                const elapsed = performance.now() - start;
                if (state === null && ({interaction.changed})) state = elapsed;
                if (state !== null && elapsed >= 350) return {{state, gaps}};
            }} while (true);
        }};
        try {{
            return await Promise.race([sample(), new Promise((resolve, reject) => {{
                timer = setTimeout(() => {{
                    expired = true;
                    reject(Error('Expected frame state did not settle within 2 seconds'));
                }}, 2000);
            }})]);
        }} finally {{
            clearTimeout(timer);
        }}
    }}''')


def report(interaction, samples, idle):
    states = [sample['state'] for sample in samples]
    gaps = [gap for sample in samples for gap in sample['gaps']]
    late = sum(gap > idle * 1.5 for gap in gaps)
    print(f'  {interaction.label} | state p50 {statistics.median(states):.1f} ms, '
          f'p95 {percentile(states, .95):.1f} ms | rAF p95 {percentile(gaps, .95):.1f} ms, '
          f'max {max(gaps):.1f} ms | long gaps {late}/{len(gaps)}', flush=True)


def verify_performance(page, url, repeats, motion):
    page.emulate_media(reduced_motion=motion)
    page.add_init_script("localStorage.setItem('review-auto-advance', 'off')")
    page.goto(url)
    expect(page.locator('#counter-total')).to_have_text(str(QUEUE_ITEMS))
    expect(page.locator('.verdict').first).to_be_enabled()
    idle = statistics.median(page.evaluate(IDLE_FRAMES))
    print(f'Performance | {motion} | {repeats} samples per interaction | idle frame {idle:.1f} ms', flush=True)

    page.locator('#open-queue').click()
    queue = page.locator('#queue')
    expect(queue.locator('.queue-item[aria-current=true]')).to_be_focused()
    page.keyboard.press('Escape')
    expect(queue).to_be_hidden()
    samples = []
    for _ in range(repeats):
        samples.append(measure(page, QUEUE_OPEN))
        page.keyboard.press('Escape')
        expect(queue).to_be_hidden()
    report(QUEUE_OPEN, samples, idle)

    page.locator('#open-queue').click()
    expect(queue.locator('.queue-item[aria-current=true]')).to_be_focused()
    report(QUEUE_SELECT, [measure(page, QUEUE_SELECT) for _ in range(repeats)], idle)
    page.keyboard.press('Escape')
    expect(queue).to_be_hidden()

    page.keyboard.press('ArrowRight')
    expect(page.locator('.verdict').first).to_be_enabled()
    report(SAMPLE_CHANGE, [measure(page, SAMPLE_CHANGE) for _ in range(repeats)], idle)
    measure(page, VERDICT_CHANGE)
    report(VERDICT_CHANGE, [measure(page, VERDICT_CHANGE) for _ in range(repeats)], idle)

    page.goto(f'{url}/albums')
    expect(page.locator('#photos .album-photo')).to_have_count(12)
    page.locator('#visible-nav').get_by_role('button', name='下一页', exact=False).click()
    expect(page.locator('#photos .album-photo').first).to_contain_text('synthetic-013.png')
    report(ALBUM_PAGE, [measure(page, ALBUM_PAGE) for _ in range(repeats)], idle)
    page.locator('#photos .album-photo').first.get_by_role('button', name='调整方裁', exact=False).click()
    expect(page.locator('#editor-img')).to_be_visible()
    expect(page.locator('#crop-outline')).to_be_visible()
    measure(page, CROP_MOVE)
    report(CROP_MOVE, [measure(page, CROP_MOVE) for _ in range(repeats)], idle)
