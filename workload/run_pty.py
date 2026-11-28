"""Launch pty_driver.py with the Hermes environment's Python and environment."""
import subprocess
import sys

from hermes_env import WS, hermes_env

env = hermes_env()
sys.exit(subprocess.call([env["PYTHON"], str(WS / "pty_driver.py"), *sys.argv[1:]], cwd=WS, env=env))
