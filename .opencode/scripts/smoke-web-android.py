#!/usr/bin/env python3
"""Headless smoke check for the browser/Android runtime lane.

Serves a tiny capability-detection page and, when Playwright + Chromium are
available, checks WebGL/WebGPU/touch/viewport detection in headless Chromium.
Without a browser it reports NOT ASSESSED instead of claiming a pass.

    python3 .opencode/scripts/smoke-web-android.py

Nothing is installed by this script. On a machine with Playwright installed run:
    playwright install chromium
"""

from __future__ import annotations

import functools
import http.server
import shutil
import tempfile
import threading
from pathlib import Path

HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>web-android smoke</title>
<script>
  // Synthetic bridge: proves the detection path, not a real Android WebView.
  window.Capacitor = { platform: 'android', isNative: true, Plugins: {} };
</script>
</head>
<body>
<canvas id="c" width="32" height="32"></canvas>
<script>
(function () {
  const canvas = document.getElementById('c');
  let webgl2 = false, webgl = false;
  try { webgl2 = Boolean(canvas.getContext('webgl2')); } catch (e) {}
  try { webgl = webgl2 || Boolean(canvas.getContext('webgl')); } catch (e) {}
  window.__SMOKE__ = {
    webgl2: webgl2,
    webgl: webgl,
    webgpu: 'gpu' in navigator,
    touch: navigator.maxTouchPoints > 0 || 'ontouchstart' in window,
    viewport: [window.innerWidth, window.innerHeight],
    capacitorBridgeStub: Boolean(window.Capacitor && window.Capacitor.isNative)
  };
})();
</script>
</body>
</html>
"""


def serve() -> tuple[http.server.ThreadingHTTPServer, threading.Thread, Path]:
    tmp = Path(tempfile.mkdtemp(prefix="ccgs-smoke-"))
    target = tmp / "index.html"
    target.write_text(HTML, encoding="utf-8")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, tmp


def main() -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "NOT ASSESSED — Playwright/Chromium indisponível. "
            "Instale com: pip install playwright && playwright install chromium"
        )
        return

    server, thread, tmp = serve()
    try:
        url = f"http://127.0.0.1:{server.server_port}/index.html"
        failures: list[str] = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--use-gl=swiftshader",
                    "--enable-unsafe-swiftshader",
                ],
            )
            try:
                page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
                page.goto(url, wait_until="load")
                page.wait_for_function("window.__SMOKE__ !== undefined")
                result = page.evaluate("window.__SMOKE__")
            finally:
                browser.close()

        if not result.get("webgl2") and not result.get("webgl"):
            failures.append("no WebGL context")
        if not result.get("touch"):
            failures.append("touch capability not detected")
        if result.get("viewport") != [390, 844]:
            failures.append(f"viewport={result.get('viewport')}")
        if not result.get("capacitorBridgeStub"):
            failures.append("capacitor bridge stub not detected")

        detail = (
            f"webgl2={result.get('webgl2')} webgl={result.get('webgl')} "
            f"webgpu={result.get('webgpu')} touch={result.get('touch')} "
            f"viewport={result.get('viewport')} stub={result.get('capacitorBridgeStub')}"
        )
        if failures:
            print("FAIL web/android smoke — " + "; ".join(failures) + " — " + detail)
            raise SystemExit(1)
        print("PASS web/android smoke — " + detail)
        print("NOT ASSESSED — real Android WebView/Capacitor device run (stub only)")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
