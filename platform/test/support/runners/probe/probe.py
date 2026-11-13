"""A harmless stand-in tool for the runner's tests.

probe.py env          writes the environment it was given to env.json
probe.py sleep FILE   writes its process id to FILE, then sleeps for a minute
"""

import json
import os
import sys
import time

if sys.argv[1] == "env":
    with open("env.json", "w") as out:
        json.dump(dict(os.environ), out)
else:
    with open(sys.argv[2], "w") as out:
        out.write(str(os.getpid()))
    time.sleep(60)
