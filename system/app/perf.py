"""Speed (mohamad 16-12): gzip the pages (big lists are 1-1.5 MB of HTML, about a
tenth when zipped) and log any request slower than a second, so the slow screens
show in the server log ("SLOW 2.31s /s/PCOrders")."""
import gzip, time
from flask import request, g

SLOW = 1.0


def init(app):
    @app.before_request
    def _start():
        g._t0 = time.perf_counter()

    @app.after_request
    def _finish(resp):
        took = time.perf_counter() - g.get("_t0", time.perf_counter())
        if took > SLOW:
            app.logger.warning("SLOW %.2fs %s", took, request.full_path.rstrip("?"))
        if (resp.status_code == 200 and not resp.direct_passthrough and "Content-Encoding" not in resp.headers
                and "gzip" in request.headers.get("Accept-Encoding", "")
                and (resp.mimetype or "").startswith(("text/", "application/json", "application/javascript"))):
            data = resp.get_data()
            if len(data) > 1500:
                resp.set_data(gzip.compress(data, 5))
                resp.headers["Content-Encoding"] = "gzip"
                resp.headers["Vary"] = "Accept-Encoding"
        return resp
