"""Explicitly enabled local Bash PTY; never executes task content automatically."""
import errno
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import termios
import threading

class Terminal:
    def __init__(self, cwd):
        self.lock = threading.Lock()
        self.closed = False
        self.buffer = b''
        self.offset = 0
        self.fd, slave = pty.openpty()
        try:
            # util-linux script provides a proper controlling terminal without
            # using Python preexec_fn in the threaded HTTP server.
            self.process = subprocess.Popen(
                ['script', '-qfec', '/bin/bash --noprofile --norc', '/dev/null'],
                stdin=slave, stdout=slave, stderr=slave, cwd=cwd,
                start_new_session=True, close_fds=True,
                env={**os.environ, 'TERM':'xterm', 'PS1':'arc$ ', 'ARCBUS_TERMINAL':'1'})
        except Exception:
            os.close(self.fd)
            raise
        finally:
            os.close(slave)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        while not self.closed:
            try:
                if not select.select([self.fd], [], [], .2)[0]: continue
                chunk = os.read(self.fd, 8192)
                if not chunk: break
                with self.lock:
                    self.buffer += chunk
                    if len(self.buffer) > 1_000_000:
                        drop = len(self.buffer) - 1_000_000
                        self.offset += drop
                        self.buffer = self.buffer[drop:]
            except (OSError, ValueError): break

    def output(self, since=0):
        with self.lock:
            start = max(0, since - self.offset)
            return {'enabled':True, 'output':self.buffer[start:].decode('utf-8', errors='replace'),
                    'cursor':self.offset + len(self.buffer), 'running':self.process.poll() is None,
                    'truncated':since < self.offset}

    def input(self, value):
        if not isinstance(value, str) or len(value) > 32000: raise ValueError('Invalid terminal input')
        if self.process.poll() is not None: raise ValueError('Terminal has exited; restart the workspace')
        os.write(self.fd, value.encode())
        return {'ok':True}

    def resize(self, cols, rows):
        if type(cols) is not int or type(rows) is not int or not (20 <= cols <= 300 and 5 <= rows <= 100):
            raise ValueError('Invalid terminal dimensions')
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))
        return {'ok':True}

    def close(self):
        self.closed = True
        try: os.killpg(self.process.pid, signal.SIGHUP)
        except ProcessLookupError: pass
        try: self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try: os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            self.process.wait(timeout=2)
        os.close(self.fd)
