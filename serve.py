import http.server
import socketserver
import os

PORT = 8080
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

class GodotWebHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def end_headers(self):
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

GodotWebHandler.extensions_map.update({
    ".wasm": "application/wasm",
    ".pck": "application/octet-stream",
    ".js": "application/javascript",
})

with socketserver.ThreadingTCPServer(("0.0.0.0", PORT), GodotWebHandler) as httpd:
    print(f"Serving Virtual Cottage 1.5.4 (Godot 3.2 Web) at http://0.0.0.0:{PORT}/")
    httpd.serve_forever()
