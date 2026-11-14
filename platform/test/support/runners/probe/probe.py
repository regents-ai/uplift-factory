"""A harmless stand-in tool for the runner's tests.

probe.py env          writes the environment it was given to env.json
probe.py sleep FILE   writes its process id to FILE, then sleeps for a minute
probe.py net PORT DOCKER SOCKET
                      tries this machine's PORT, an outside address that is never
                      routed (192.0.2.1, kept for documentation), Docker's socket
                      DOCKER and another local socket SOCKET, and writes to
                      net.json whether each was reached or blocked
probe.py files PATH...
                      tries to read each PATH (a folder's listing, a file's
                      contents) and to write a new file in it (a folder) or
                      beside it (a file), and writes to files.json, for each,
                      whether it was read and whether written, or blocked
"""

import errno
import json
import os
import socket
import sys
import time


def outcome(connect):
    try:
        connect()
        return "reached"
    except OSError as error:
        return "blocked" if error.errno == errno.EPERM else "unreachable"


def read(path):
    if os.path.isdir(path):
        return outcome(lambda: os.listdir(path)).replace("reached", "read")
    return outcome(lambda: open(path).read()).replace("reached", "read")


def write(path):
    folder = path if os.path.isdir(path) else os.path.dirname(path)

    def create():
        with open(os.path.join(folder, "probe-wrote.txt"), "w") as out:
            out.write("probe")

    return outcome(create).replace("reached", "written")


def reach(host, port):
    return outcome(lambda: socket.create_connection((host, port), timeout=2).close())


def reach_socket(path):
    def connect():
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as unix:
            unix.connect(path)

    return outcome(connect)


if sys.argv[1] == "env":
    with open("env.json", "w") as out:
        json.dump(dict(os.environ), out)
elif sys.argv[1] == "net":
    port, docker, other = int(sys.argv[2]), sys.argv[3], sys.argv[4]
    with open("net.json", "w") as out:
        json.dump(
            {
                "local": reach("127.0.0.1", port),
                "outside": reach("192.0.2.1", 9),
                "docker": reach_socket(docker),
                "socket": reach_socket(other),
            },
            out,
        )
elif sys.argv[1] == "files":
    with open("files.json", "w") as out:
        json.dump({path: {"read": read(path), "write": write(path)} for path in sys.argv[2:]}, out)
else:
    with open(sys.argv[2], "w") as out:
        out.write(str(os.getpid()))
    time.sleep(60)
