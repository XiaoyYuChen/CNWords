"""简单的支持中文路径的 HTTP server (for local preview only)"""
import os
import urllib.parse
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

class UTF8Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        # 对 path 做 URL 解码，让 Python 能正确处理中文文件名
        path = urllib.parse.unquote(path)
        path = path.split("?", 1)[0].split("#", 1)[0]
        # SimpleHTTPRequestHandler 的基类 translate_path 用当前目录为 root
        return super().translate_path(path)

    def log_message(self, fmt, *args):
        # 安静点，减少日志
        print(f"[{self.log_date_time_string()}] {args[0]}")

if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), UTF8Handler)
    print(f"Preview server: http://localhost:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
