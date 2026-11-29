"""A tiny local HTTP server for the install-engine tests (Range-capable, with fault injection)."""
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHUNK = 4096


def serve(files: dict[str, bytes], drop_after: int | None = None, fail: int | None = None,
          delay: float = 0.0, drop_always: bool = False, fail_times: int | None = None,
          ignore_range: bool = False):
    """Serve `files` (path without leading slash -> bytes) on 127.0.0.1:<free port>.

    drop_after: close the connection after that many body bytes of the first request
        (of every request with drop_always).
    fail: answer every request with that HTTP status (only the first `fail_times` ones if given).
    ignore_range: answer 200 with the whole file even to a Range request.
    delay: sleep that many seconds after each body chunk of CHUNK bytes.
    Returns (base_url, stop); `stop()` shuts the server down and `stop.log` lists the
    requests as (method, path, Range header or None).
    """
    log: list[tuple[str, str, str | None]] = []
    first = {"pending": True, "count": 0}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            rng = self.headers.get("Range")
            with lock:
                log.append(("GET", self.path, rng))
                is_first, first["pending"] = first["pending"], False
                first["count"] += 1
                count = first["count"]
            if fail and (fail_times is None or count <= fail_times):
                self.send_error(fail)
                return
            data = files.get(self.path.lstrip("/"))
            if data is None:
                self.send_error(404)
                return
            start = 0
            m = None if ignore_range else re.fullmatch(r"bytes=(\d+)-", rng or "")
            if m:
                start = int(m.group(1))
                if start >= len(data):
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(data)}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(data) - start))
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            body = data[start:]
            limit = drop_after if (drop_after is not None and (is_first or drop_always)) else None
            sent = 0
            try:
                while sent < len(body):
                    n = CHUNK if limit is None else min(CHUNK, limit - sent)
                    if n <= 0:
                        break
                    self.wfile.write(body[sent:sent + n])
                    self.wfile.flush()
                    sent += n
                    if delay:
                        time.sleep(delay)
            except (ConnectionError, OSError):
                pass
            self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()

    stop.log = log
    return f"http://127.0.0.1:{server.server_address[1]}", stop
