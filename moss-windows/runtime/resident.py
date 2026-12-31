"""Single and resident worker launch settings, shared by both engines."""
import atexit
import json
import os
import subprocess
import sys


def worker_command(root, backend, action):
    if backend == 'torch':
        return [os.getenv('MOSS_TORCH_PYTHON') or sys.executable, '-I', '-B', '-X', 'utf8',
                str(root / 'runtime/torch_worker.py'), action]
    if backend != 'comfy':
        raise ValueError('Unknown inference backend')
    return [sys.executable, str(root / 'runtime/worker.py'), action]


class _Resident:
    def __init__(self, root):
        self.batch_gpu = False
        self.root = root
        self.process = None
        self.backend = None
        atexit.register(self.stop)

    def status(self):
        process = self.process
        alive = process is not None and process.poll() is None
        cuda = self.action == 'serve-render' or (alive and self.batch_gpu)
        return {'running': alive, 'pid': process.pid if alive else None,
                'backend': self.backend if alive else None, 'device': 'cuda' if cuda else 'cpu'}

    def start(self, batch_gpu=False, backend='comfy'):
        if (not self.status()['running'] or backend != self.backend or self.batch_gpu != batch_gpu):
            self.stop()
            environment = {**os.environ, 'PYTHONUTF8':'1', 'PYTHONIOENCODING':'utf-8'}
            if self.action == 'serve' and not batch_gpu:
                environment.update(MOSS_CPU='1', CUDA_VISIBLE_DEVICES='')
            self.batch_gpu = batch_gpu
            self.process = subprocess.Popen(worker_command(self.root, backend, self.action),
                cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace', bufsize=1, env=environment,
                start_new_session=os.name != 'nt')
            self.backend = backend
        return self.process

    def _submit(self, **paths):
        self.process.stdin.write(json.dumps({k:str(p) for k,p in paths.items()}) + '\n')
        self.process.stdin.flush()

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            for stream in (self.process.stdin, self.process.stdout):
                if stream:
                    stream.close()
            self.process = None
            self.backend = None


class ResidentEncoder(_Resident):
    action = 'serve'

    def submit(self, case, output):
        self._submit(case=case, output=output)


class ResidentRenderer(_Resident):
    action = 'serve-render'

    def adopt(self, worker):
        # Handoff occurs under LOCK, after the expansion worker has cleared its TE.
        if worker is self or not isinstance(worker, ResidentRenderer) or worker.backend != 'torch':
            raise ValueError('Expected an independent Torch renderer')
        self.stop()
        self.process, worker.process = worker.process, None
        self.backend, worker.backend = worker.backend, None

    def encode_once(self, case, output):
        if self.backend != 'torch':
            raise ValueError('Shared encoding requires MOSS Torch')
        self._submit(case=case, output=output, action='encode')

    def submit(self, case, conditioning, output):
        self._submit(case=case, conditioning=conditioning, output=output)
