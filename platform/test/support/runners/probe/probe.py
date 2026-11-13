"""A harmless stand-in tool for the runner's tests.

probe.py env          writes the environment it was given to env.json
probe.py sleep FILE   writes its process id to FILE, then sleeps for a minute
probe.py net PORT     tries this machine's PORT and an outside address that is
                      never routed (192.0.2.1, kept for documentation), and writes
                      to net.json whether each was reached or blocked
"""

import errno
import json
import os
import socket
import sys
import time


def reach(host, port):
    try:
        socket.create_connection((host, port), timeout=2).close()
        return "reached"
    except OSError as error:
        return "blocked" if error.errno == errno.EPERM else "unreachable"


if sys.argv[1] == "env":
    with open("env.json", "w") as out:
        json.dump(dict(os.environ), out)
elif sys.argv[1] == "net":
    port = int(sys.argv[2])
    with open("net.json", "w") as out:
        json.dump({"local": reach("127.0.0.1", port), "outside": reach("192.0.2.1", 9)}, out)
else:
    with open(sys.argv[2], "w") as out:
        out.write(str(os.getpid()))
    time.sleep(60)
