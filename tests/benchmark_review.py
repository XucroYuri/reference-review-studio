"""Measure warmed preference writes and the batch workspace's project response.

Run with PYTHONPATH pointing at the checkout to measure. All data is temporary.
"""
import argparse
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.request import urlopen
from http.server import ThreadingHTTPServer
from threading import Thread

from app import Studio, handler


def benchmark(root, count, repeats):
    dimensions = ('face', 'upper_body', 'pose', 'wardrobe', 'framing', 'scene')
    evidence = {dim: dict(score=4, method='image contrast', raw={'target': .8, 'alternative': .2}) for dim in dimensions}
    items = [dict(id=f'sample:{i}', title=f'样片 {i}', batch=f'批次 {i % 12}', image='sample.png') for i in range(count)]
    (root / 'project.json').write_text(json.dumps({'items': items}), encoding='utf-8')
    scores = root / 'auto.json'
    scores.write_text(json.dumps({item['id']: evidence for item in items}), encoding='utf-8')
    studio = Studio(root)
    studio.preference({'item': items[0]['id'], 'level': 1})
    times = []
    for i in range(repeats):
        start = perf_counter()
        studio.preference({'item': items[i % count]['id'], 'level': i % 5 + 1})
        times.append(1000 * (perf_counter() - start))
    print(f'{count} samples, {len(dimensions)} evidence rows each, {scores.stat().st_size:,} bytes, '
          f'{repeats} writes: median {median(times):.3f} ms')

    class Quiet(handler(studio)):
        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Quiet) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for query in ('', '?view=batches'):
                times = []
                for _ in range(5):
                    start = perf_counter()
                    with urlopen(f'http://127.0.0.1:{server.server_port}/api/project{query}') as response:
                        payload = response.read()
                    times.append(1000 * (perf_counter() - start))
                print(f'/api/project{query}: {len(payload):,} bytes, median {median(times):.3f} ms')
        finally:
            server.shutdown()
            worker.join()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--items', type=int, default=10000)
    parser.add_argument('--writes', type=int, default=40)
    args = parser.parse_args()
    if min(args.items, args.writes) < 1:
        parser.error('Both counts must be positive')
    with TemporaryDirectory() as tmp:
        benchmark(Path(tmp), args.items, args.writes)
