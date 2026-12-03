#!/usr/bin/env python3
"""Save a storage-mode Lovelace dashboard through Home Assistant's WebSocket API.

Runs inside the Home Assistant SSH add-on, which provides SUPERVISOR_TOKEN and reaches Core through
the Supervisor proxy at ws://supervisor/core/websocket. Standard library only (the add-on has no
websockets/aiohttp). Usage:

    python3 lovelace_save.py <url_path> <config.json>      # save
    python3 lovelace_save.py <url_path>                    # print the current config

The dashboard changes immediately for open browsers; nothing needs restarting. Editing
/config/.storage/lovelace.* by hand instead only takes effect after a Core restart.
"""
import base64
import json
import os
import socket
import struct
import sys

HOST, PORT, PATH = "supervisor", 80, "/core/websocket"


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("socket closed")
        buf += chunk
    return buf


def _send(sock, obj):
    data = json.dumps(obj).encode()
    header = bytearray([0x81])  # FIN + text frame
    n = len(data)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        header += bytes([0x80 | 127]) + struct.pack(">Q", n)
    mask = os.urandom(4)
    sock.sendall(bytes(header) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


def _recv(sock):
    message = b""
    while True:
        b1, b2 = _recv_exact(sock, 2)
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", _recv_exact(sock, 2))[0]
        elif n == 127:
            n = struct.unpack(">Q", _recv_exact(sock, 8))[0]
        payload = _recv_exact(sock, n)
        opcode = b1 & 0x0F
        if opcode == 0x8:
            raise ConnectionError("server closed the connection")
        if opcode in (0x9, 0xA):  # ping/pong: ignore
            continue
        message += payload
        if b1 & 0x80:
            return json.loads(message)


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    url_path = sys.argv[1]
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        sys.exit("SUPERVISOR_TOKEN is not set: run this inside the Home Assistant SSH add-on")

    sock = socket.create_connection((HOST, PORT), timeout=30)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall(
        (f"GET {PATH} HTTP/1.1\r\nHost: {HOST}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
         f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode()
    )
    response = b""
    while b"\r\n\r\n" not in response:
        response += sock.recv(1024)
    if b" 101 " not in response.split(b"\r\n", 1)[0]:
        sys.exit("WebSocket upgrade failed: " + response.split(b"\r\n", 1)[0].decode())

    _recv(sock)  # auth_required
    _send(sock, {"type": "auth", "access_token": token})
    if _recv(sock).get("type") != "auth_ok":
        sys.exit("authentication failed")

    if len(sys.argv) == 3:
        with open(sys.argv[2], encoding="utf-8") as f:
            config = json.load(f)
        _send(sock, {"id": 1, "type": "lovelace/config/save", "url_path": url_path, "config": config})
    else:
        _send(sock, {"id": 1, "type": "lovelace/config", "url_path": url_path, "force": True})
    result = _recv(sock)
    if not result.get("success"):
        sys.exit("failed: " + json.dumps(result.get("error")))
    print(json.dumps(result.get("result"), indent=2) if len(sys.argv) == 2 else "saved")


if __name__ == "__main__":
    main()
