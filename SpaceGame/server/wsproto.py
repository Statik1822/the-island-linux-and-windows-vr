"""Minimal WebSocket support (RFC 6455) on plain asyncio streams - no add-ons needed.

Used for: headsets <-> laptop, the laptop keyboard page, and laptop <-> laptop links on the LAN.
"""
import asyncio
import base64
import hashlib
import json
import os
import ssl
import struct

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()


class WS:
    """One WebSocket connection. Server side sends unmasked frames; client side (peer links) masks them."""

    def __init__(self, reader, writer, client=False):
        self.r, self.w, self.client, self.closed = reader, writer, client, False
        self.lock = asyncio.Lock()

    async def recv(self):
        """Next text message as a str, or None when the connection closes."""
        buf, first_op = b"", None
        while True:
            try:
                h = await self.r.readexactly(2)
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                self.closed = True
                return None
            fin, op, masked, n = h[0] & 0x80, h[0] & 0x0F, h[1] & 0x80, h[1] & 0x7F
            if n == 126:
                n = struct.unpack(">H", await self.r.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", await self.r.readexactly(8))[0]
            if n > 4_000_000:                       # nobody needs messages this big: drop the connection
                self.closed = True
                return None
            mask = await self.r.readexactly(4) if masked else None
            data = await self.r.readexactly(n) if n else b""
            if mask:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if op == 8:                             # close
                await self.close()
                return None
            if op == 9:                             # ping -> pong
                await self._send(0xA, data)
                continue
            if op == 0xA:
                continue
            if op in (1, 2):
                first_op, buf = op, data
            elif op == 0:
                buf += data
            if fin:
                return buf.decode("utf-8", "replace") if first_op == 1 else buf.decode("latin-1")

    async def _send(self, op, payload: bytes):
        if self.closed:
            return
        n = len(payload)
        head = bytes([0x80 | op])
        mbit = 0x80 if self.client else 0
        if n < 126:
            head += bytes([mbit | n])
        elif n < 65536:
            head += bytes([mbit | 126]) + struct.pack(">H", n)
        else:
            head += bytes([mbit | 127]) + struct.pack(">Q", n)
        if self.client:
            mask = os.urandom(4)
            payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            head += mask
        try:
            async with self.lock:
                self.w.write(head + payload)
                await asyncio.wait_for(self.w.drain(), 3)   # a frozen headset mustn't hold everyone else up
        except (ConnectionError, OSError, RuntimeError, asyncio.TimeoutError):
            self.closed = True
            try:
                self.w.close()
            except Exception:
                pass

    async def send(self, msg):
        if not isinstance(msg, str):
            msg = json.dumps(msg, separators=(",", ":"))
        await self._send(1, msg.encode())

    async def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.w.write(b"\x88\x00")
                self.w.close()
            except Exception:
                pass


async def connect(url: str, timeout=5.0):
    """Open a WebSocket to another laptop, e.g. wss://192.168.1.21:8443/ws (self-made certificates are fine on a LAN)."""
    secure = url.startswith("wss://")
    rest = url.split("://", 1)[1]
    hostport, _, path = rest.partition("/")
    path = path or "ws"                                # "wss://192.168.4.111:8443" is enough
    host, _, port = hostport.partition(":")
    port = int(port or (443 if secure else 80))
    ctx = None
    if secure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    r, w = await asyncio.wait_for(asyncio.open_connection(host, port, ssl=ctx), timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    w.write((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
             f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    await w.drain()
    head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), timeout)
    if b" 101 " not in head.split(b"\r\n", 1)[0]:
        w.close()
        raise ConnectionError("peer refused the WebSocket")
    return WS(r, w, client=True)
