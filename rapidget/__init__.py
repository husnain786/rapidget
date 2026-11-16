"""RapidGet - a multi-connection download manager."""

import os

APP_ID = "io.github.rapidget.RapidGet"
APP_NAME = "RapidGet"
VERSION = "1.1.0"
BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = int(os.environ.get("RAPIDGET_PORT") or 47865)
