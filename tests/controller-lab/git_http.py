"""Private, read-only smart Git HTTP for the disposable runner fixture.

Argo CD's go-git ref discovery cannot use dumb static HTTP. Never permit
receive-pack, non-fixture repositories, arbitrary CGI handlers or public binds.
"""

import argparse
import http.server
import ipaddress
import os
import pathlib
import subprocess
import urllib.parse


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def _handle(self):
        parts = urllib.parse.urlsplit(self.path)
        allowed = (
            self.command == "GET"
            and parts.path == "/release.git/info/refs"
            and parts.query == "service=git-upload-pack"
        ) or (
            self.command == "POST"
            and parts.path == "/release.git/git-upload-pack"
            and not parts.query
        )
        if not allowed:
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if not 0 <= length <= 2 * 1024 * 1024:
            self.send_error(413)
            return
        body = self.rfile.read(length)
        env = {
            **os.environ,
            "GIT_PROJECT_ROOT": str(self.server.repo_root),
            "GIT_HTTP_EXPORT_ALL": "1",
            "PATH_INFO": parts.path,
            "REQUEST_METHOD": self.command,
            "QUERY_STRING": parts.query,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(length),
            "REMOTE_ADDR": self.client_address[0],
            "GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
        }
        try:
            proc = subprocess.run(
                ["git", "http-backend"],
                input=body,
                env=env,
                capture_output=True,
                timeout=60,
                check=True,
            )
            headers, data = proc.stdout.split(b"\r\n\r\n", 1)
            entries = [line.decode("ascii").split(":", 1) for line in headers.split(b"\r\n")]
            status = next(
                (int(v.strip().split()[0]) for k, v in entries if k.lower() == "status"), 200
            )
        except (subprocess.SubprocessError, ValueError):
            self.send_error(502, "Git backend failure")
            return
        self.send_response(status)
        for key, value in entries:
            if key.lower() not in ("status", "content-length", "connection", "transfer-encoding"):
                self.send_header(key, value.strip())
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", required=True)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--root", type=pathlib.Path, required=True)
    args = parser.parse_args()
    address = ipaddress.ip_address(args.bind)
    if not address.is_private or address.is_unspecified:
        raise SystemExit("Bind to an explicit private address only")
    if not (args.root / "release.git" / "HEAD").is_file():
        raise SystemExit("Missing fixture repository")
    server = http.server.ThreadingHTTPServer((args.bind, args.port), Handler)
    server.repo_root = args.root
    server.serve_forever()


if __name__ == "__main__":
    main()
