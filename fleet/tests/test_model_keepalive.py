"""deploy/fred_keepalive.c turns keepalive on for the model's connections without changing the program.

Compiles the library and checks both ends of a real local connection. Skipped where there is no C compiler.
The dead-Pi case itself needs two machines; it was tried on the Pis (see the learning log).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "deploy" / "fred_keepalive.c"

PROBE = """
import socket
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen()
c = socket.create_connection(s.getsockname())
a, _ = s.accept()
for end in (c, a):
    print(end.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE),
          end.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE),
          end.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL),
          end.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT))
u = socket.socket(socket.AF_UNIX); print("unix-ok", u.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE))
"""


@unittest.skipUnless(sys.platform == "linux" and shutil.which("gcc"), "needs Linux and gcc")
class ModelKeepaliveTest(unittest.TestCase):
    def test_both_ends_get_keepalive(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(tmp, "fred-keepalive.so")
            subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", "-o", lib,
                            str(SOURCE), "-ldl"], check=True)
            out = subprocess.run([sys.executable, "-c", PROBE], env={**os.environ, "LD_PRELOAD": lib},
                                 check=True, capture_output=True, text=True).stdout.split("\n")
        self.assertEqual(out[:3], ["1 30 10 6", "1 30 10 6", "unix-ok 0"])


if __name__ == "__main__":
    unittest.main()
