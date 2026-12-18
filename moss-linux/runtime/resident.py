import atexit
import json
import os
import subprocess
import sys


class ResidentEncoder:
    def __init__(self, root):
        self.batch_gpu = False
        self.root = root
        self.process = None
        atexit.register(self.stop)

    def status(self):
        process = self.process
        alive = process is not None and process.poll() is None
        return {'running': alive, 'pid': process.pid if alive else None, 'device': 'cuda' if alive and self.batch_gpu else 'cpu'}

    def start(self, batch_gpu=False):
        if not self.status()['running']:
            self.stop()
            environment = {**os.environ, 'MOSS_CPU': '1', 'CUDA_VISIBLE_DEVICES': '', 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
            self.batch_gpu = batch_gpu
            if batch_gpu:
                environment = {**os.environ, 'PYTHONUTF8':'1','PYTHONIOENCODING':'utf-8'}
            self.process = subprocess.Popen([sys.executable, str(self.root / 'runtime/worker.py'), 'serve'],
                cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace', bufsize=1, env=environment,
                start_new_session=os.name != 'nt')
        return self.process

    def submit(self, case, output):
        self.process.stdin.write(json.dumps({'case': str(case), 'output': str(output)}) + '\n')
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


class ResidentRenderer:
    """DiT 常驻显存渲染进程（GPU）；协议与 ResidentEncoder 相同，任务多带 conditioning。"""
    def __init__(self, root):
        self.root = root
        self.process = None
        atexit.register(self.stop)

    def status(self):
        process = self.process
        alive = process is not None and process.poll() is None
        return {'running': alive, 'pid': process.pid if alive else None, 'device': 'cuda'}

    def start(self):
        if not self.status()['running']:
            self.stop()
            environment = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
            self.process = subprocess.Popen([sys.executable, str(self.root / 'runtime/worker.py'), 'serve-render'],
                cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace', bufsize=1, env=environment,
                start_new_session=os.name != 'nt')
        return self.process

    def submit(self, case, conditioning, output):
        self.process.stdin.write(json.dumps({'case': str(case), 'conditioning': str(conditioning), 'output': str(output)}) + '\n')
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
