"""Run with Playwright, its WebKit browser, installed Edge, and Pillow; no cameras used."""

import argparse
import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
STATE = {"fail_camera": False, "stream_requests": 0, "commands": [], "delay_motion": 0, "sequences": []}
PRESETS = [
    {"number": 1, "label": "Choir loft and lectern wide view", "image": "images/stage.jpg"},
    {"number": 2, "label": "Sanctuary entrance and baptismal font", "image": "images/entry.jpg"},
    {"number": 3, "label": "Averylongpresetidentifierwithoutspaces", "image": "images/entry.jpg"},
]


def frame(number):
    image = Image.new("RGB", (640, 360), "#34383c")
    drawing = ImageDraw.Draw(image)
    drawing.rectangle((64, 48, 576, 280), fill="#56534b")
    drawing.rectangle((280, 180, 360, 320), fill="#91836d")
    drawing.text((16, 336), f"Synthetic camera frame {number}", fill="#eeeeee")
    output = io.BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, content, kind="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/cameracontrol/index.htm", "/cameracontrol/ptz-control.htm"):
            self.send((ROOT / "cameracontrol" / path.rsplit("/", 1)[1]).read_bytes(), "text/html; charset=utf-8")
        elif path.endswith(("/favicon.svg", "/favicon.ico")):
            name = path.rsplit("/", 1)[1]
            kind = "image/svg+xml" if name.endswith(".svg") else "image/vnd.microsoft.icon"
            self.send((ROOT / "cameracontrol" / name).read_bytes(), kind)
        elif path == "/cameracontrol/config.json":
            self.send(json.dumps({"camera_ip": "192.168.1.200"}).encode())
        elif path == "/cameracontrol/presets.json":
            self.send(json.dumps(PRESETS).encode())
        elif path == "/cameracontrol/sequences.json":
            self.send(json.dumps(STATE["sequences"]).encode())
        elif path == "/cameracontrol/list-captures.php":
            self.send(b"[]")
        elif path.endswith(".jpg"):
            self.send(frame(0), "image/jpeg")
        elif path.startswith("/cam/"):
            command = parse_qs(urlsplit(self.path).query).get("cmd", [""])[0].removeprefix("#")
            if command:
                STATE["commands"].append(command)
                if command.startswith("PTS") and command != "PTS5050":
                    time.sleep(STATE["delay_motion"])
            self.send(b"d11", "text/plain", 503 if STATE["fail_camera"] else 200)
        elif path == "/mjpeg":
            STATE["stream_requests"] += 1
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                for number in range(150):
                    image = frame(number)
                    self.wfile.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(image)).encode() + b"\r\n\r\n" + image + b"\r\n"
                    )
                    self.wfile.flush()
                    time.sleep(.1)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
        else:
            self.send(b"Not a fixture endpoint", "text/plain", 404)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_port}"
    with urlopen("https://cdn.jsdelivr.net/npm/axe-core@4.11.0/axe.min.js", timeout=30) as response:
        axe = response.read().decode()
    try:
        with sync_playwright() as runner:
            for name, browser_type, options in (
                ("edge", runner.chromium, {"channel": "msedge"}),
                ("webkit", runner.webkit, {}),
            ):
                browser = browser_type.launch(headless=True, **options)
                context = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    is_mobile=True, has_touch=True, device_scale_factor=2,
                )
                context.route("**/*", lambda route: route.continue_()
                              if urlsplit(route.request.url).netloc == urlsplit(origin).netloc
                              else route.abort())
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(origin + "/cameracontrol/index.htm", wait_until="domcontentloaded")
                page.wait_for_function("document.querySelectorAll('.preset').length === 3")
                page.wait_for_function("document.getElementById('liveFeed').naturalWidth === 640")
                page.add_script_tag(content=axe)
                for width, height in ((320, 740), (390, 844), (568, 320), (844, 390), (932, 430), (390, 844)):
                    old_source = page.locator("#liveFeed").get_attribute("src")
                    page.set_viewport_size({"width": width, "height": height})
                    page.evaluate("""() => {
                        if (screen.orientation) screen.orientation.dispatchEvent(new Event('change'));
                        else window.dispatchEvent(new Event('orientationchange'));
                    }""")
                    page.wait_for_timeout(200)
                    page.wait_for_function("document.getElementById('liveFeed').naturalWidth === 640")
                    metrics = page.evaluate("""() => {
                        const box = e => e.getBoundingClientRect();
                        const tabs = [...document.querySelectorAll('.tab-btn')];
                        const toolbar = document.querySelector('.tab-bar');
                        const labels = [...document.querySelectorAll('.preset-label')];
                        return {
                            width: innerWidth, scroll: document.documentElement.scrollWidth,
                            headerHeight: box(document.querySelector('header')).height,
                            tabsY: tabs.map(e => box(e).y),
                            toolbarRight: box(toolbar).right,
                            settingsRight: box(document.querySelector('.settings-btn')).right,
                            sliderBackground: getComputedStyle(document.getElementById('speedRange')).backgroundColor,
                            labelsWrap: labels.every(e => box(e).height > 20),
                            labelsFit: labels.every(e => e.scrollWidth <= e.clientWidth),
                            mainCount: document.querySelectorAll('main.layout').length,
                            headerCount: document.querySelectorAll('header').length,
                            previewPosition: getComputedStyle(document.querySelector('.preview')).position,
                            landscapeColumns: box(document.querySelector('.preview')).right <= box(document.querySelector('.right-col')).left,
                        };
                    }""")
                    assert metrics["scroll"] <= width, (name, width, metrics)
                    assert metrics["headerHeight"] <= 48, (name, width, metrics)
                    assert max(metrics["tabsY"]) - min(metrics["tabsY"]) < 1, metrics
                    assert metrics["settingsRight"] <= metrics["toolbarRight"], metrics
                    assert metrics["sliderBackground"] == "rgba(0, 0, 0, 0)", metrics
                    assert metrics["labelsWrap"] and metrics["labelsFit"], metrics
                    assert page.locator(".preset-label").first.inner_text() == "1. Choir loft and lectern wide view"
                    assert metrics["mainCount"] == metrics["headerCount"] == 1, metrics
                    assert metrics["previewPosition"] == "relative", metrics
                    assert page.get_by_role("heading", name="Camera Presets", exact=True).is_visible()
                    assert page.get_by_role("button", name="Capture", exact=True).locator('[aria-hidden="true"]').count() == 1
                    assert page.get_by_role("button", name="Captures", exact=True).locator('[aria-hidden="true"]').count() == 1
                    assert page.locator(".preview > #pausePreview").count() == 1
                    assert page.locator("#pausePreview").evaluate("""e => {
                        const p = e.parentElement.getBoundingClientRect(), b = e.getBoundingClientRect();
                        return Math.abs(b.left - p.left - 8) < 1 && Math.abs(p.bottom - b.bottom - 8) < 1
                            && document.elementFromPoint(b.left + b.width/2, b.top + b.height/2) === e;
                    }""")
                    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight + 1")
                    if width < 560 or width < height:
                        feed = page.locator(".preview").bounding_box()
                        controls = page.locator(".right-col").bounding_box()
                        assert feed["y"] + feed["height"] <= controls["y"], (name, width, feed, controls)
                    if width >= 560 and width > height:
                        assert metrics["landscapeColumns"], metrics
                    assert page.locator("#liveFeed").get_attribute("src") != old_source
                    assert page.get_by_role("button", name="Settings", exact=True).locator("svg").count() == 1
                    assert page.get_by_role("slider", name="Recall speed").count() == 1
                    page.get_by_role("button", name="Settings", exact=True).click()
                    menu = page.locator("#settingsDropdown")
                    menu.evaluate("e => { e.scrollTop = e.scrollHeight; }")
                    final_link = page.get_by_role("link", name="Movement & preset creation")
                    final_link.focus()
                    menu_box = menu.bounding_box()
                    link_box = final_link.bounding_box()
                    assert menu_box["y"] >= 0 and menu_box["y"] + menu_box["height"] <= height + 1
                    assert link_box["y"] >= menu_box["y"] and link_box["y"] + link_box["height"] <= menu_box["y"] + menu_box["height"]
                    violations = page.evaluate("""async () => (await axe.run(document, {
                        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] }
                    })).violations.map(v => ({ id: v.id, nodes: v.nodes.map(n => n.failureSummary) }))""")
                    assert not violations, (name, width, violations)
                    if args.screenshots:
                        page.screenshot(path=str(args.screenshots / f"{name}-settings-{width}x{height}.png"), scale="css")
                    page.keyboard.press("Escape")
                    if args.screenshots:
                        page.screenshot(path=str(args.screenshots / f"{name}-{width}x{height}.png"), scale="css")
                    print(f"{name}: {width}x{height} compact toolbar, wrapping, live MJPEG rotation, and axe passed")
                page.evaluate("""() => {
                    const grid = document.getElementById('presetGrid');
                    for (let i = 0; i < 20; i++) grid.append(grid.firstElementChild.cloneNode(true));
                }""")
                before = page.locator(".preview").bounding_box()
                page.locator(".content-area").evaluate("e => { e.scrollTop = e.scrollHeight; }")
                page.evaluate("window.scrollTo(0, 1000)")
                assert page.locator(".content-area").evaluate("e => e.scrollTop > 0")
                assert page.locator(".preview").bounding_box() == before
                assert page.evaluate("scrollY === 0")
                page.get_by_role("button", name="Settings", exact=True).click()
                popover = page.locator("#settingsDropdown")
                assert popover.evaluate("e => e.matches(':popover-open')")
                popover.evaluate("e => { e.scrollTop = e.scrollHeight; }")
                link = page.get_by_role("link", name="Movement & preset creation")
                link.focus()
                bounds = popover.bounding_box()
                assert bounds["y"] >= 0 and bounds["y"] + bounds["height"] <= 845
                assert link.bounding_box()["y"] >= bounds["y"]
                page.keyboard.press("Escape")
                assert page.get_by_role("button", name="Settings", exact=True).get_attribute("aria-expanded") == "false"
                assert page.get_by_role("button", name="Settings", exact=True).evaluate("e => e === document.activeElement")
                page.get_by_role("button", name="Settings", exact=True).click()
                page.get_by_role("button", name="Tutorial", exact=True).focus()
                page.keyboard.press("Tab")
                assert popover.is_hidden()
                assert page.locator(".preset").first.evaluate("e => e === document.activeElement")
                page.locator(".content-area").evaluate("e => { e.scrollTop = 0; }")
                pause_box = page.locator("#pausePreview").bounding_box()
                assert page.locator("#pausePreview").inner_text() == "\u23f8\ufe0f"
                page.get_by_role("button", name="Pause preview", exact=True).click()
                assert page.locator("#pausePreview").inner_text() == "\u25b6\ufe0f"
                assert page.locator("#pausePreview").get_attribute("title") == "Resume preview"
                resumed_box = page.get_by_role("button", name="Resume preview", exact=True).bounding_box()
                assert all(resumed_box[key] == pause_box[key] for key in ("x", "y", "height"))
                stopped = STATE["stream_requests"]
                page.evaluate("""() => {
                    if (screen.orientation) screen.orientation.dispatchEvent(new Event('change'));
                    else window.dispatchEvent(new Event('orientationchange'));
                }""")
                page.wait_for_timeout(200)
                assert STATE["stream_requests"] == stopped
                assert page.locator("#operationStatus").inner_text() == ""
                page.get_by_role("button", name="Resume preview", exact=True).click()
                assert page.locator("#pausePreview").inner_text() == "\u23f8\ufe0f"
                page.locator("#liveFeed").dispatch_event("error")
                assert page.locator("#operationStatus").inner_text() == ""
                page.get_by_role("button", name="Settings", exact=True).click()
                page.get_by_role("button", name="Encoder (HLS)", exact=True).click()
                page.locator("#liveFeedVideo").dispatch_event("error")
                assert page.locator("#operationStatus").inner_text() == ""
                if page.get_by_role("button", name="Settings", exact=True).get_attribute("aria-expanded") == "false":
                    page.get_by_role("button", name="Settings", exact=True).click()
                page.get_by_role("button", name="MJPEG", exact=True).click()
                page.keyboard.press("Escape")
                page.evaluate("document.body.classList.add('dark')")
                violations = page.evaluate("async () => (await axe.run(document)).violations.map(v => v.id)")
                assert not violations, (name, "dark", violations)
                page.evaluate("""() => {
                    if (screen.orientation) screen.orientation.dispatchEvent(new Event('change'));
                    else window.dispatchEvent(new Event('orientationchange'));
                    toggleLivePreview();
                }""")
                page.wait_for_timeout(100)
                assert page.locator("#liveFeed").get_attribute("src") is None
                assert page.locator("#operationStatus").inner_text() == ""
                page.get_by_role("button", name="Resume preview", exact=True).click()
                for command in (
                    "goToPreset(1, document.querySelector('.preset'))",
                    "setDayNight('auto')",
                    "setDayNightLevel(1)",
                    """autoAdjustImage(document.querySelector('[onclick="autoAdjustImage(this)"]'))""",
                ):
                    page.evaluate("operationStatus('Previous request failed')")
                    page.evaluate(f"async () => await {command}")
                    assert page.locator("#operationStatus").inner_text() == ""
                page.evaluate("operationStatus('Previous request failed')")
                with page.expect_response(lambda response: "/cam/ptz?cmd=%23UPVS" in response.url):
                    page.get_by_role("slider", name="Recall speed").press("ArrowRight")
                page.wait_for_function("document.getElementById('operationStatus').textContent === ''")
                STATE["fail_camera"] = True
                page.locator(".preset").first.click()
                page.wait_for_function("document.getElementById('operationStatus').textContent.includes('HTTP 503')")
                STATE["fail_camera"] = False
                page.locator(".preset").first.click()
                page.wait_for_function("document.getElementById('operationStatus').textContent === ''")
                assert not errors, (name, errors)
                print(f"{name}: routine confirmations removed; failures retained and cleared on successful retry")
                page.goto(origin + "/cameracontrol/ptz-control.htm", wait_until="domcontentloaded")
                page.wait_for_function("document.getElementById('liveFeed').naturalWidth === 640")
                page.wait_for_function("document.getElementById('presetNum').options.length === 100")
                assert page.locator('#presetNum option[value="1"]').inner_text() == "1. Choir loft and lectern wide view (in use)"
                assert page.locator('#presetNum option[value="4"]').inner_text() == "4. available"
                assert page.get_by_role("radio", name="Joystick", exact=True).is_checked()
                page.add_script_tag(content=axe)
                for width, height in ((320, 740), (390, 844), (568, 320), (844, 390), (1440, 740)):
                    page.set_viewport_size({"width": width, "height": height})
                    page.wait_for_timeout(100)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight + 1")
                    feed = page.locator(".preview-col").bounding_box()
                    assert page.get_by_role("heading", name="Camera 1 movement and presets", exact=True).is_visible()
                    assert page.locator(".preview-col > .preview-toggle").evaluate("""e => {
                        const p = e.parentElement.getBoundingClientRect(), b = e.getBoundingClientRect();
                        return Math.abs(b.left - p.left - 8) < 1 && Math.abs(p.bottom - b.bottom - 8) < 1
                            && document.elementFromPoint(b.left + b.width/2, b.top + b.height/2) === e;
                    }""")
                    controls = page.locator(".controls-col").bounding_box()
                    if width < 560 or width < height:
                        assert feed["y"] + feed["height"] <= controls["y"], (name, width, feed, controls)
                    else:
                        assert feed["x"] + feed["width"] <= controls["x"], (name, width, feed, controls)
                    page.locator(".controls-col").evaluate("e => { e.scrollTop = e.scrollHeight; }")
                    page.get_by_role("textbox", name="Preset name").focus()
                    page.evaluate("window.scrollTo(0, 1000)")
                    assert page.locator(".controls-col").evaluate("e => e.scrollTop > 0")
                    assert page.locator(".preview-col").bounding_box() == feed
                    assert feed["y"] >= 0 and feed["y"] + feed["height"] <= height + 1
                    assert page.evaluate("scrollY === 0")
                    if args.screenshots:
                        page.screenshot(path=str(args.screenshots / f"{name}-ptz-{width}x{height}.png"), scale="css")
                    page.locator(".controls-col").evaluate("e => { e.scrollTop = 0; }")
                    assert page.locator("#joystick").evaluate("""e => {
                        const box = e.getBoundingClientRect();
                        return [...e.querySelectorAll('.joystick-crosshair')].every(line => {
                            const bounds = line.getBoundingClientRect();
                            return bounds.left >= box.left && bounds.top >= box.top
                                && bounds.right <= box.right && bounds.bottom <= box.bottom;
                        });
                    }""")
                    if args.screenshots:
                        page.screenshot(path=str(args.screenshots / f"{name}-movement-{width}x{height}.png"), scale="css")
                    violations = page.evaluate("async () => (await axe.run(document)).violations.map(v => v.id)")
                    assert not violations, (name, "movement", width, violations)
                page.evaluate("document.body.classList.add('dark')")
                page.wait_for_timeout(250)
                violations = page.evaluate("async () => (await axe.run(document)).violations.map(v => ({id:v.id,nodes:v.nodes.map(n=>n.failureSummary)}))")
                assert not violations, (name, "movement dark", violations)
                preview_button = page.locator(".preview-col > .preview-toggle")
                before_pause = preview_button.bounding_box()
                preview_button.click()
                assert preview_button.inner_text() == "\u25b6\ufe0f"
                assert preview_button.get_attribute("aria-label") == "Resume preview"
                assert preview_button.get_attribute("title") == "Resume preview"
                assert page.locator("#liveFeed").get_attribute("src") is None
                after_pause = preview_button.bounding_box()
                assert all(before_pause[key] == after_pause[key] for key in ("x", "y", "height"))
                preview_button.click()
                assert preview_button.inner_text() == "\u23f8\ufe0f"
                assert preview_button.get_attribute("aria-label") == "Pause preview"
                page.wait_for_function("document.getElementById('liveFeed').naturalWidth === 640")
                page.evaluate("captureThumb()")
                page.wait_for_function("capturedBlob !== null")
                assert page.locator("#captureCanvas").evaluate("e => e.width === 640 && e.height === 360")
                page.get_by_role("radio", name="Buttons", exact=True).check()
                assert page.locator("#joystick").is_hidden()
                assert page.get_by_role("button", name="Up", exact=True).is_visible()
                page.get_by_role("button", name="Up", exact=True).focus()
                start = len(STATE["commands"])
                page.keyboard.down("Space")
                page.wait_for_timeout(100)
                page.keyboard.up("Space")
                page.wait_for_timeout(100)
                assert "PTS5075" in STATE["commands"][start:]
                assert all(cmd in STATE["commands"][start:] for cmd in ("PTS5050", "Z50", "F50"))
                page.reload(wait_until="domcontentloaded")
                assert page.get_by_role("radio", name="Buttons", exact=True).is_checked()
                page.get_by_role("radio", name="Joystick", exact=True).check()
                joystick = page.get_by_role("button", name="Pan and tilt joystick")
                joystick.focus()
                start = len(STATE["commands"])
                page.keyboard.down("ArrowRight")
                page.wait_for_timeout(100)
                page.keyboard.up("ArrowRight")
                page.wait_for_timeout(100)
                assert "PTS7550" in STATE["commands"][start:]
                assert all(cmd in STATE["commands"][start:] for cmd in ("PTS5050", "Z50", "F50"))
                page.keyboard.down("ArrowRight")
                page.wait_for_timeout(50)
                page.keyboard.press("Enter")
                page.wait_for_timeout(100)
                stopped = len(STATE["commands"])
                joystick.dispatch_event("keydown", {"key": "ArrowRight", "repeat": True})
                page.wait_for_timeout(50)
                page.keyboard.up("ArrowRight")
                assert len(STATE["commands"]) == stopped, "A held key restarted movement after Stop"
                box = joystick.bounding_box()
                start = len(STATE["commands"])
                STATE["delay_motion"] = .2
                page.mouse.move(box["x"] + box["width"] * .8, box["y"] + box["height"] * .3)
                page.mouse.down()
                page.wait_for_timeout(50)
                page.evaluate("setMovementMode('buttons')")
                page.mouse.move(box["x"] + box["width"] * .9, box["y"] + box["height"] * .1)
                page.mouse.up()
                page.wait_for_timeout(400)
                STATE["delay_motion"] = 0
                commands = STATE["commands"][start:]
                assert any(cmd.startswith("PTS") and cmd != "PTS5050" for cmd in commands)
                assert all(cmd in commands for cmd in ("PTS5050", "Z50", "F50"))
                stop = commands.index("PTS5050")
                assert not any(cmd.startswith("PTS") and cmd != "PTS5050" for cmd in commands[stop + 1:]), commands
                page.get_by_role("radio", name="Joystick", exact=True).check()
                box = joystick.bounding_box()
                start = len(STATE["commands"])
                page.mouse.move(box["x"] + box["width"] * .8, box["y"] + box["height"] * .3)
                page.mouse.down()
                page.wait_for_timeout(50)
                joystick.dispatch_event("pointercancel", {"pointerId": 1})
                page.mouse.up()
                page.wait_for_timeout(100)
                assert all(cmd in STATE["commands"][start:] for cmd in ("PTS5050", "Z50", "F50"))
                assert page.locator("#toast").inner_text() == ""
                start = len(STATE["commands"])
                page.mouse.move(box["x"] + box["width"] * .8, box["y"] + box["height"] * .3)
                page.mouse.down()
                page.wait_for_timeout(50)
                page.locator(".controls-col").evaluate("e => { e.scrollTop = e.scrollHeight; }")
                page.wait_for_timeout(100)
                page.mouse.up()
                assert all(cmd in STATE["commands"][start:] for cmd in ("PTS5050", "Z50", "F50"))
                page.locator(".controls-col").evaluate("e => { e.scrollTop = 0; }")
                STATE["fail_camera"] = True
                start = len(STATE["commands"])
                joystick.focus()
                page.keyboard.press("ArrowRight")
                page.wait_for_function("document.getElementById('toast').textContent.includes('HTTP 503')")
                assert all(cmd in STATE["commands"][start:] for cmd in ("PTS5050", "Z50", "F50"))
                STATE["fail_camera"] = False
                assert not errors, (name, errors)
                print(f"{name}: pinned movement preview, persisted modes, keyboard and pointer stop safety passed")
                fallback = context.new_page()
                fallback.add_init_script("""
                    HTMLElement.prototype.showPopover = undefined;
                    HTMLElement.prototype.hidePopover = undefined;
                """)
                fallback.goto(origin + "/cameracontrol/index.htm", wait_until="domcontentloaded")
                fallback.locator(".settings-btn").evaluate("e => e.removeAttribute('popovertarget')")
                fallback.get_by_role("button", name="Settings", exact=True).click()
                assert fallback.locator("#settingsDropdown").is_visible()
                fallback.keyboard.press("Escape")
                assert fallback.locator("#settingsDropdown").is_hidden()
                fallback.close()
                print(f"{name}: scrollable settings popover and manual older-browser fallback passed")
                browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
