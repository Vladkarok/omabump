#!/usr/bin/python3 -I
"""The lab's fake internet: one HTTPS server on 127.0.0.1:443 that the
guest's /etc/hosts points the plugin's hosts at.

    server.py <lab dir>

Answers by the Host header:
  github.com /omacom/omarchy-pkgs.git/...   git smart HTTP (git http-backend)
                                            over <lab>/git
  github.com /vladkarok/omabump/releases/latest
                                            302 to the tag in
                                            <lab>/www/github.com/self-version
  any other host and path                   the file <lab>/www/<host>/<path>

A file <path>.status next to a path (it need not exist itself) makes the
server answer that HTTP status with an empty body instead, so a world can
break a feed or a repo file on purpose. Everything else is 404. Each request
is appended to <lab>/access.log.
"""
import http.server
import os
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse

LAB = os.path.realpath(sys.argv[1])
WWW = os.path.join(LAB, "www")
GIT_ROOT = os.path.join(LAB, "git")
GIT_PREFIX = "/omacom/omarchy-pkgs.git/"
SELF_LATEST = "/vladkarok/omabump/releases/latest"
# The names the guest's /etc/hosts points here (world: hosts).
HOSTS = {"pkgs.omarchy.org", "x.ai", "storage.googleapis.com", "github.com", "api.github.com"}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "omabump-lab"

    def log_message(self, fmt, *args):
        with open(os.path.join(LAB, "access.log"), "a") as log:
            log.write("%s %s %s\n" % (time.strftime("%H:%M:%S"), self.headers.get("Host", "-"), fmt % args))

    def reply(self, code, body=b"", headers=None):
        self.send_response(code)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def body(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            data = b""
            while True:
                size = int(self.rfile.readline().strip().split(b";")[0], 16)
                if size == 0:
                    self.rfile.readline()
                    return data
                data += self.rfile.read(size)
                self.rfile.readline()
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def host(self):
        return (self.headers.get("Host") or "").split(":")[0].lower()

    def handle_any(self):
        url = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(url.path)
        host = self.host()
        if host not in HOSTS:
            return self.reply(404)
        if host == "github.com" and path.startswith(GIT_PREFIX):
            return self.git(path, url.query)
        if host == "github.com" and path == SELF_LATEST:
            try:
                with open(os.path.join(WWW, "github.com", "self-version")) as f:
                    version = f.read().strip()
            except OSError:
                return self.reply(404)
            return self.reply(302, headers={"Location": "https://github.com/vladkarok/omabump/releases/tag/v" + version})
        base = os.path.realpath(os.path.join(WWW, host))
        # The override goes by the name asked for, before a symlink
        # (omarchy.db -> omarchy.db.tar.gz) is followed.
        named = os.path.normpath(os.path.join(base, path.lstrip("/")))
        target = os.path.realpath(named)
        if not host or not (target == base or target.startswith(base + os.sep)) or not named.startswith(base + os.sep):
            return self.reply(404)
        try:
            with open(named + ".status") as f:
                return self.reply(int(f.read().strip()))
        except (OSError, ValueError):
            pass
        if not os.path.isfile(target):
            return self.reply(404)
        with open(target, "rb") as f:
            data = f.read()
        return self.reply(200, data, {"Content-Type": "application/octet-stream"})

    def git(self, path, query):
        body = self.body() if self.command == "POST" else b""
        env = {
            "PATH": "/usr/bin",
            "GIT_PROJECT_ROOT": GIT_ROOT,
            "GIT_HTTP_EXPORT_ALL": "1",
            "REQUEST_METHOD": self.command,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(len(body)),
            "REMOTE_ADDR": "127.0.0.1",
            "SERVER_PROTOCOL": "HTTP/1.1",
        }
        if self.headers.get("Content-Encoding"):
            env["HTTP_CONTENT_ENCODING"] = self.headers["Content-Encoding"]
        if self.headers.get("Git-Protocol"):
            env["HTTP_GIT_PROTOCOL"] = self.headers["Git-Protocol"]
            env["GIT_PROTOCOL"] = self.headers["Git-Protocol"]
        out = subprocess.run(["/usr/lib/git-core/git-http-backend"], input=body, env=env,
                             capture_output=True, timeout=120).stdout
        head, _, payload = out.partition(b"\r\n\r\n")
        if not _:
            head, _, payload = out.partition(b"\n\n")
        code, headers = 200, {}
        for line in head.decode("latin-1").splitlines():
            key, _, value = line.partition(":")
            if key.lower() == "status":
                code = int(value.strip().split()[0])
            elif key:
                headers[key.strip()] = value.strip()
        headers.pop("Content-Length", None)
        return self.reply(code, payload, headers)

    do_GET = do_POST = do_HEAD = handle_any


CONTEXT = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    # The TLS handshake runs in the request's own thread, bounded, so a
    # client that never finishes one cannot stall the other hosts.
    def finish_request(self, request, client_address):
        request.settimeout(30)
        try:
            request = CONTEXT.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            request.close()
            return
        super().finish_request(request, client_address)


class Server6(Server):
    address_family = socket.AF_INET6


def main():
    # systemd-resolved answers a name /etc/hosts maps to 127.0.0.1 with ::1
    # as well, so the server listens on both.
    CONTEXT.load_cert_chain(os.path.join(LAB, "ca", "server.pem"), os.path.join(LAB, "ca", "server.key"))
    servers = [Server(("127.0.0.1", 443), Handler), Server6(("::1", 443), Handler)]
    threading.Thread(target=servers[1].serve_forever, daemon=True).start()
    servers[0].serve_forever()


if __name__ == "__main__":
    main()
