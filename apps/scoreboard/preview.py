import re
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from apps import ROOT


class Preview(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        if path.startswith("/data/") and hasattr(self.server, "data"):
            return str(self.server.data / path[6:])
        return super().translate_path(path)

    def send_head(self):
        path = urlsplit(self.path).path
        if path == "/":
            path = "/index.html"
        if path in ("/index.html", "/board.js", "/style.css"):
            path = "/apps/scoreboard/web" + path
        elif path in ("/screen.html", "/screen.js", "/screen.css"):
            path = "/apps/display" + path
        elif path not in ("/config.example.json", "/tools/config.html") and not re.fullmatch(r"/(?:assets/(?:acm-logo|school-logo|favicon)\.png|assets/(?:school|acm)\.webp|"
                              r"data/(?:index|screens|contests/[\w-]+)\.json)", path, re.ASCII):
            self.send_error(404)
            return None
        self.path = path
        return super().send_head()


def main():
    from functools import partial
    with ThreadingHTTPServer(("127.0.0.1", 8000), partial(Preview, directory=str(ROOT))) as server:
        print("http://127.0.0.1:8000/  (Ctrl+C 退出)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
