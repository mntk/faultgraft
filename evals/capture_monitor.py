# SPDX-License-Identifier: Apache-2.0
"""Capture actual local monitor screens for the two scripted fixtures."""
import argparse
from pathlib import Path
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from faultgraft.core.engine import begin
from faultgraft.core.monitor import make_server
from faultgraft.core.store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".faultgraft/screenshots"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory) / "evidence.sqlite3")
        begin(store, "async", "scripted")
        begin(store, "merge", "scripted")
        server = make_server(store, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 1360, "height": 1000}, device_scale_factor=1)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}")
                for case, baseline, rejected in (("merge", "3/6", "4/6"), ("async", "4/6", "5/6")):
                    page.get_by_role("button", name=f"{case} · awaiting_approval", exact=False).click()
                    page.get_by_text(f"{case} / awaiting_approval", exact=True).wait_for()
                    page.locator("#verdict").get_by_text("PASS", exact=False).wait_for()
                    assert baseline in page.locator("#metrics").inner_text()
                    assert rejected in page.locator(".node.rejected").inner_text()
                    assert "Failed checks:" in page.locator(".node.rejected").inner_text()
                    assert "6/6" in page.locator(".node.verified").inner_text()
                    assert "Provider: scripted" in page.locator("#summary").inner_text()
                    assert not errors, errors
                    page.screenshot(path=str(args.output / f"monitor-{case}.png"))
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
    print("Both scripted incident screenshots captured and browser assertions passed.")


if __name__ == "__main__":
    main()
