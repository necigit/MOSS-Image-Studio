"""Exercise the real stdio lifecycle without importing torch or loading weights."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
from resident import ResidentEncoder, ResidentRenderer

WORKER = """
import json, os, sys
for line in sys.stdin:
    print(json.dumps([sys.argv[1], os.getenv('MOSS_CPU'), os.getenv('CUDA_VISIBLE_DEVICES'),
                      json.loads(line)]), flush=True)
"""

with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, CUDA_VISIBLE_DEVICES='2'):
    os.environ.pop('MOSS_CPU', None)
    root = Path(folder)
    (root / 'runtime').mkdir()
    (root / 'runtime/worker.py').write_text(WORKER, encoding='utf8')
    te, dit = ResidentEncoder(root), ResidentRenderer(root)
    try:
        case = Path('测试.json')
        task = dict(case=str(case), output='te.pt')
        process = te.start()
        for _ in range(2):
            assert te.start() is process
            te.submit(case, 'te.pt')
            assert json.loads(process.stdout.readline()) == ['serve', '1', '', task]
        te.stop()
        assert process.poll() is not None and process.stdout.closed and process.stdin.closed
        process = te.start(batch_gpu=True)
        te.submit(case, 'te.pt')
        assert json.loads(process.stdout.readline()) == ['serve', None, '2', task]
        assert te.status()['device'] == 'cuda'
        te.stop()
        assert not te.status()['running'] and te.status()['device'] == 'cpu'
        process = dit.start()
        dit.submit(case, 'te.pt', 'out.png')
        task.update(conditioning='te.pt', output='out.png')
        assert json.loads(process.stdout.readline()) == ['serve-render', None, '2', task]
        assert dit.start() is process
    finally:
        te.stop()
        dit.stop()
    assert not dit.status()['running']
    print('Resident worker checks passed.')
