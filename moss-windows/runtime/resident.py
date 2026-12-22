import atexit
import json
import os
import subprocess
import sys


class _ResidentWorker:
    """One long-lived worker speaking newline-delimited JSON over stdio."""

    _cpu_when_idle = False

    def __init__(self, root):
        self.root = root
        self.process = None
        self._cpu = False
        atexit.register(self.stop)

    def status(self):
        process = self.process
        alive = process is not None and process.poll() is None
        cpu = self._cpu if alive else self._cpu_when_idle
        return {'running': alive, 'pid': process.pid if alive else None, 'device': 'cpu' if cpu else 'cuda'}

    def _start(self, action, *, cpu=False):
        if self.status()['running']:
            return self.process
        self.stop()
        self._cpu = cpu
        env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
        if cpu:
            env.update(MOSS_CPU='1', CUDA_VISIBLE_DEVICES='')
        self.process = subprocess.Popen(
            [sys.executable, str(self.root / 'runtime/worker.py'), action],
            cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding='utf-8', errors='replace', bufsize=1, env=env,
            start_new_session=os.name != 'nt')
        return self.process

    def _send(self, **paths):
        self.process.stdin.write(json.dumps({key: str(path) for key, path in paths.items()}) + '\n')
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


class ResidentEncoder(_ResidentWorker):
    _cpu_when_idle = True

    def start(self, batch_gpu=False):
        return self._start('serve', cpu=not batch_gpu)

    def submit(self, case, output):
        self._send(case=case, output=output)


class ResidentRenderer(_ResidentWorker):
    def start(self):
        return self._start('serve-render')

    def submit(self, case, conditioning, output):
        self._send(case=case, conditioning=conditioning, output=output)
