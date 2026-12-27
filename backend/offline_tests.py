"""Import first in every test file: the tests never reach the live database, an AI service or the internet.

Until 27 Dec 2026 they read the live MONGO_URI from .env, so an unmocked call waited 30 seconds (or got through)."""
import os
import socket

os.environ["MONGO_URI"] = "mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=20&connectTimeoutMS=20"   # .env never overrides it

_connect = socket.socket.connect


def _local_only(self, address):
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"The tests are offline: {address[0]}")
    return _connect(self, address)


socket.socket.connect = _local_only
