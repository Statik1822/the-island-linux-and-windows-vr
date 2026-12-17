"""SpaceGame - VR test server.

Sends the game in ../web to any headset on the same Wi-Fi, over HTTPS
(the Quest browser only allows VR on secure pages).
Run by start_vr_test.bat - you don't need to run it by hand.
"""
import http.server
import os
import socket
import ssl
import subprocess
import sys

PORT = 8443
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
CERT = os.path.join(ROOT, "certs", "cert.pem")
KEY = os.path.join(ROOT, "certs", "key.pem")
IPFILE = os.path.join(ROOT, "certs", "ip.txt")
MKCERT = os.path.join(ROOT, "tools", "mkcert.exe")


def lan_ip():
    """The laptop's address on the home network (no data is actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
                      ".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".json": "application/json"}

    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB, **k)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")   # always send the newest version while we're testing
        super().end_headers()

    def log_message(self, fmt, *args):
        if args and str(args[1]) not in ("200", "304"):
            sys.stdout.write(f"  {self.client_address[0]}  {fmt % args}\n")


def make_cert(ip):
    """(Re)make the HTTPS certificate whenever the laptop's Wi-Fi address changes."""
    os.makedirs(os.path.dirname(CERT), exist_ok=True)
    old = open(IPFILE).read().strip() if os.path.exists(IPFILE) else ""
    if old == ip and os.path.exists(CERT) and os.path.exists(KEY):
        return
    if not os.path.exists(MKCERT):
        print("  mkcert.exe is missing from the tools folder - can't make a certificate.")
        return
    print(f"  Making a certificate for {ip}...")
    r = subprocess.run([MKCERT, "-cert-file", CERT, "-key-file", KEY, "localhost", "127.0.0.1", ip],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode == 0 and os.path.exists(CERT):
        open(IPFILE, "w").write(ip)
    else:
        print("  mkcert failed:\n" + (r.stderr or r.stdout))


def main():
    ip = lan_ip()
    make_cert(ip)
    httpd = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    if os.path.exists(CERT) and os.path.exists(KEY):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERT, KEY)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        url = f"https://{ip}:{PORT}"
    else:
        url = f"http://{ip}:{PORT}   (no certificate - VR won't start, check start_vr_test.bat)"
    line = "=" * 60
    print(f"\n{line}\n  SpaceGame is running.\n\n  On your Quest, open the Browser and go to:\n\n      {url}\n")
    print("  First time only: it says the connection isn't private.")
    print("  Tap Advanced, then Proceed. Then press Enter VR.\n")
    print(f"  Keep this window open while you play. Close it to stop.\n{line}\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
