"""Exercise both hands-on tutorials with local camera/sequence/save fixtures only."""

import argparse
import importlib.util
import json
import threading
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

spec = importlib.util.spec_from_file_location("mobile", Path(__file__).with_name("cameracontrol-mobile.py"))
mobile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mobile)
SEQUENCES = [{
    "name": "Stage sweep", "speed": "550",
    "steps": [{"preset": 1, "delay": 120, "label": "Choir"}, {"preset": 2, "delay": 120, "label": "Entrance"}],
}]


def geometry(page):
    page.wait_for_timeout(80)
    result = page.evaluate("""() => {
        const target = tutorialTarget(), tip = document.getElementById('tutorialTooltip');
        const spot = document.getElementById('tutorialSpotlight');
        const box = e => e.getBoundingClientRect();
        const full = box(target), visible = {left: Math.max(0, full.left), top: Math.max(0, full.top),
            right: Math.min(innerWidth, full.right), bottom: Math.min(innerHeight, full.bottom)};
        for (let p = target.parentElement; p; p = p.parentElement) {
            const s = getComputedStyle(p), b = box(p);
            if (/auto|scroll|hidden|clip/.test(s.overflowX)) {
                visible.left = Math.max(visible.left, b.left + p.clientLeft);
                visible.right = Math.min(visible.right, b.left + p.clientLeft + p.clientWidth);
            }
            if (/auto|scroll|hidden|clip/.test(s.overflowY)) {
                visible.top = Math.max(visible.top, b.top + p.clientTop);
                visible.bottom = Math.min(visible.bottom, b.top + p.clientTop + p.clientHeight);
            }
        }
        const s = box(spot), t = box(tip), preview = box(document.querySelector('.preview, .preview-col'));
        const image = box(document.getElementById('liveFeed'));
        const intersects = visible.right > visible.left && visible.bottom > visible.top;
        const hit = intersects ? document.elementFromPoint((visible.left + visible.right)/2, (visible.top + visible.bottom)/2) : null;
        return {
            title: document.getElementById('tutorialTitle').textContent,
            target: target.id || target.className, visible, spot: {left:s.left, top:s.top, right:s.right, bottom:s.bottom},
            hidden: spot.hidden, intersects, hit: !hit || !hit.closest('#tutorialOverlay'),
            dock: {top:t.top, bottom:t.bottom, left:t.left, right:t.right},
            preview: {top:preview.top, bottom:preview.bottom, height:preview.height, imageHeight:image.height},
            scrollWidth: document.documentElement.scrollWidth, scrollHeight: document.documentElement.scrollHeight,
            width:innerWidth, height:innerHeight,
            buttons: [...tip.querySelectorAll('button')].filter(e => box(e).height).map(e => {
                const b = box(e), h = document.elementFromPoint(b.left + b.width/2, b.top + b.height/2);
                return {text:e.textContent, width:b.width, height:b.height, visible:b.top >= t.top && b.bottom <= t.bottom + 1,
                    hit: h === e || e.contains(h)};
            })
        };
    }""")
    assert result["hit"], result
    assert result["scrollWidth"] <= result["width"], result
    assert result["scrollHeight"] <= result["height"] + 1, result
    assert result["dock"]["top"] >= 0 and result["dock"]["bottom"] <= result["height"] + 1, result
    assert result["preview"]["height"] > 0 and result["preview"]["top"] >= 0, result
    assert result["preview"]["imageHeight"] > 0, result
    assert result["preview"]["bottom"] <= result["dock"]["top"] + 1, result
    assert all(b["visible"] and b["hit"] and b["width"] >= 24 and b["height"] >= 24 for b in result["buttons"]), result
    if result["intersects"]:
        assert not result["hidden"], result
        assert all(abs(result["visible"][edge] - result["spot"][edge]) < 1.5 for edge in ("left", "top", "right", "bottom")), result
    else:
        assert result["hidden"], result
    return result


def audit(page, axe):
    page.add_script_tag(content=axe)
    violations = page.evaluate("""async () => (await axe.run(document, {
        runOnly: {type:'tag', values:['wcag2a','wcag2aa','wcag21aa','wcag22aa']}
    })).violations.map(v => ({id:v.id, nodes:v.nodes.map(n => ({target:n.target, summary:n.failureSummary}))}))""")
    assert not violations, violations


def step(page, title):
    while page.locator("#tutorialTitle").inner_text() != title:
        page.locator("#tutorialNextBtn").click()
    return geometry(page)


def exercise_main(page, origin, axe, screenshots, name):
    mobile.STATE["sequences"] = SEQUENCES
    page.goto(origin + "/cameracontrol/index.htm", wait_until="domcontentloaded")
    page.wait_for_function("document.querySelectorAll('.preset').length === 3 && sequences.length === 1")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Tutorial", exact=True).click()
    assert page.locator("#tutorialNextBtn").evaluate("e => e === document.activeElement")
    initial = len(mobile.STATE["commands"])
    step(page, "Recall a preset")
    assert len(mobile.STATE["commands"]) == initial, "Tour navigation sent camera commands"
    page.locator(".preset").first.click()
    page.wait_for_function("!document.querySelector('.preset').disabled")
    assert "R00" in mobile.STATE["commands"][initial:]
    assert page.evaluate("tutorialOpen")
    step(page, "Recall speed")
    page.locator("#tutorialUseBtn").click()
    assert page.locator("#speedRange").evaluate("e => e === document.activeElement")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(80)
    step(page, "Preview format")
    page.locator("#tutorialBackBtn").focus()
    assert page.evaluate("settingsIsOpen()"), "Tour navigation focus closed Settings"
    page.get_by_role("button", name="Encoder (HLS)", exact=True).click()
    assert page.evaluate("liveMode === 'hls' && tutorialOpen && settingsIsOpen()")
    page.get_by_role("button", name="MJPEG", exact=True).click()
    geometry(page)
    step(page, "Day / Night")
    page.get_by_role("button", name="Day", exact=True).click()
    page.wait_for_timeout(80)
    assert "D60" in mobile.STATE["commands"]
    step(page, "Run a sequence")
    page.locator("#tutorialUseBtn").click()
    assert page.evaluate("document.activeElement.dataset.mode === 'semi'")
    page.keyboard.press("Enter")
    page.wait_for_function("document.getElementById('speedModalOverlay').open")
    page.wait_for_timeout(80)
    assert page.locator("#tutorialTooltip").is_hidden()
    audit(page, axe)
    page.locator("#smUseDefault").click()
    page.wait_for_function("activeSequence !== null && document.querySelector('.seq-controls.visible')")
    step(page, "Sequence status")
    page.locator("#seqNextArea button").click()
    page.wait_for_function("activeSequence.stepIndex === 1")
    geometry(page)
    page.locator("#seqNextArea button").click()
    page.wait_for_function("activeSequence === null")
    page.wait_for_function("document.getElementById('tutorialText').textContent.startsWith('No sequence')")
    geometry(page)
    page.locator("#tutorialBackBtn").click()
    page.locator('[data-mode="auto"]').click()
    page.wait_for_function("activeSequence && activeSequence.mode === 'auto'")
    page.locator("#tutorialNextBtn").click()
    geometry(page)
    page.get_by_role("button", name="Next now", exact=False).click()
    page.wait_for_function("activeSequence.stepIndex === 1")
    page.get_by_role("button", name="Stop sequence", exact=True).click()
    step(page, "Capture")
    capture_icon = page.locator("#captureStillBtn").inner_html()
    page.locator("#captureStillBtn").click()
    page.wait_for_function("document.getElementById('operationStatus').textContent.includes('Capture saved')")
    assert page.locator("#captureStillBtn").inner_html() == capture_icon
    assert page.locator("#captureStillBtn").get_attribute("aria-busy") is None
    geometry(page)
    step(page, "Captures")
    page.locator("#capturesBtn").click()
    page.wait_for_timeout(80)
    assert page.locator("#tutorialTooltip").is_hidden()
    page.locator("#galleryOverlay").get_by_role("button", name="Close", exact=True).click()
    geometry(page)
    step(page, "Movement & preset creation")
    assert page.locator("#tutorialPtzBtn").is_visible()
    audit(page, axe)
    if screenshots:
        page.screenshot(path=str(screenshots / f"{name}-main-tutorial.png"), scale="css")
    step(page, "Guide complete")
    page.locator("#tutorialNextBtn").click()
    assert not page.evaluate("tutorialOpen")
    assert page.locator("#tutorialOverlay").is_hidden()
    mobile.STATE["sequences"] = []
    page.reload(wait_until="domcontentloaded")
    page.wait_for_function("sequences.length === 0")
    page.evaluate("startTutorial()")
    step(page, "Sequence status")
    assert page.locator("#tutorialText").inner_text().startswith("No sequence")
    audit(page, axe)
    page.keyboard.press("Escape")
    assert not page.evaluate("tutorialOpen")


def exercise_ptz(page, origin, axe, screenshots, name, saves):
    page.goto(origin + "/cameracontrol/ptz-control.htm?tutorial=1", wait_until="domcontentloaded")
    page.wait_for_function("tutorialOpen && document.getElementById('presetNum').options.length === 100")
    page.wait_for_function("document.getElementById('liveFeed').naturalWidth === 640")
    start = len(mobile.STATE["commands"])
    step(page, "Movement style")
    page.get_by_role("radio", name="Buttons", exact=True).check()
    step(page, "Pan / Tilt")
    page.get_by_role("button", name="Up", exact=True).focus()
    page.keyboard.down("Space")
    page.wait_for_timeout(80)
    page.keyboard.up("Space")
    page.wait_for_timeout(80)
    assert "PTS5075" in mobile.STATE["commands"][start:]
    assert all(c in mobile.STATE["commands"][start:] for c in ("PTS5050", "Z50", "F50"))
    page.get_by_role("radio", name="Joystick", exact=True).check()
    page.locator("#tutorialUseBtn").click()
    geometry(page)
    assert page.evaluate("tutorialTarget().id === 'joystick'")
    joystick = page.locator("#joystick")
    b = joystick.bounding_box()
    start = len(mobile.STATE["commands"])
    page.mouse.move(b["x"] + b["width"] * .8, b["y"] + b["height"] * .3)
    page.mouse.down()
    page.wait_for_timeout(80)
    page.mouse.up()
    page.wait_for_timeout(80)
    assert any(c.startswith("PTS") and c != "PTS5050" for c in mobile.STATE["commands"][start:])
    assert all(c in mobile.STATE["commands"][start:] for c in ("PTS5050", "Z50", "F50"))
    for width, height in ((844, 390), (320, 740), (1440, 740), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        geometry(page)
    page.locator(".controls-col").evaluate("e => { e.scrollTop += 64; }")
    geometry(page)
    page.locator("#tutorialUseBtn").click()
    audit(page, axe)
    if screenshots:
        page.screenshot(path=str(screenshots / f"{name}-joystick-tutorial.png"), scale="css")
    joystick.focus()
    start = len(mobile.STATE["commands"])
    page.keyboard.down("ArrowRight")
    page.wait_for_timeout(80)
    page.locator("#tutorialNextBtn").click()
    page.keyboard.up("ArrowRight")
    page.wait_for_timeout(80)
    assert all(c in mobile.STATE["commands"][start:] for c in ("PTS5050", "Z50", "F50"))
    for title, selector, command in (("Zoom: wide / tele", "#zoomSlider", "Z"), ("Focus: near / far", "#focusSlider", "F")):
        step(page, title)
        page.locator("#tutorialUseBtn").click()
        start = len(mobile.STATE["commands"])
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(100)
        assert any(c.startswith(command) and c != command + "50" for c in mobile.STATE["commands"][start:])
        assert command + "50" in mobile.STATE["commands"][start:]
        assert page.locator(selector).input_value() == "0"
        geometry(page)
    step(page, "Autofocus")
    page.locator("#afBtn").click()
    step(page, "Focus once")
    page.locator("#focusOnceBtn").click()
    step(page, "Preset number")
    page.locator("#presetNum").select_option("4")
    step(page, "Preset name")
    page.locator("#presetName").fill("Choir rehearsal framing")
    step(page, "Capture thumbnail")
    page.locator("#captureThumbBtn").click()
    page.wait_for_function("capturedBlob !== null")
    step(page, "Save preset")
    audit(page, axe)
    if screenshots:
        page.screenshot(path=str(screenshots / f"{name}-save-tutorial.png"), scale="css")
    before = len(saves)
    page.locator("#saveBtn").click()
    page.wait_for_function("document.getElementById('toast').textContent.includes('metadata saved')")
    assert len(saves) == before + 1 and "Choir rehearsal framing" in saves[-1]
    assert "M03" in mobile.STATE["commands"]
    assert page.evaluate("tutorialOpen")
    geometry(page)
    step(page, "Back to Presets")
    page.locator("#tutorialNextBtn").click()
    page.wait_for_url("**/index.htm")
    page.wait_for_function("tutorialOpen && document.getElementById('tutorialTitle').textContent === 'Guide complete'")
    geometry(page)
    page.keyboard.press("Escape")


def layout_matrix(page, origin, axe, screenshots, name):
    for filename in ("index.htm", "ptz-control.htm"):
        page.goto(origin + "/cameracontrol/" + filename, wait_until="domcontentloaded")
        page.wait_for_function("document.getElementById('liveFeed').naturalWidth === 640")
        page.evaluate("typeof startTutorial === 'function' ? startTutorial() : startPtzTutorial()")
        count = page.evaluate("typeof tutorialSteps !== 'undefined' ? tutorialSteps.length : ptzTutorialSteps.length")
        for width, height in ((320, 256), (320, 740), (844, 390), (1440, 740)):
            page.set_viewport_size({"width": width, "height": height})
            for index in range(count):
                page.evaluate("""index => {
                    tutorialStep = index;
                    if (typeof renderTutorialStep === 'function') renderTutorialStep(); else renderPtzTutorialStep();
                }""", index)
                geometry(page)
                if width == 320 and height == 740:
                    audit(page, axe)
            if height <= 480:
                page.locator("#tutorialDetailsBtn").click()
                geometry(page)
                assert page.locator(".tutorial-copy").is_visible()
                page.locator(".tutorial-copy").evaluate("e => { e.scrollTop = e.scrollHeight; }")
                page.locator("#tutorialDetailsBtn").click()
            audit(page, axe)
            print(f"{name}: {filename} all {count} steps at {width}x{height}: outlines, hit targets, pinned preview, reflow, axe")
        page.evaluate("document.body.classList.add('dark')")
        page.wait_for_timeout(250)
        audit(page, axe)
        page.emulate_media(forced_colors="active", reduced_motion="reduce")
        geometry(page)
        backgrounds = page.evaluate("""() => ['tutorialOverlay', 'tutorialSpotlight'].map(id =>
            getComputedStyle(document.getElementById(id)).backgroundColor)""")
        assert all(color == "transparent" or color.endswith(", 0)") for color in backgrounds), backgrounds
        audit(page, axe)
        page.emulate_media(forced_colors="none", reduced_motion="no-preference")
        page.keyboard.press("Escape")
        assert page.locator("#tutorialOverlay").is_hidden()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--browser", choices=("all", "edge", "webkit"), default="all")
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    server = mobile.ThreadingHTTPServer(("127.0.0.1", 0), mobile.Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_port}"
    with urlopen("https://cdn.jsdelivr.net/npm/axe-core@4.11.0/axe.min.js", timeout=30) as response:
        axe = response.read().decode()
    try:
        with sync_playwright() as runner:
            for name, browser_type, options in (("edge", runner.chromium, {"channel": "msedge"}), ("webkit", runner.webkit, {})):
                if args.browser not in ("all", name):
                    continue
                browser = browser_type.launch(headless=True, **options)
                try:
                    for fallback in (False, True):
                        context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
                        saves, errors = [], []
                        def route_request(route):
                            request = route.request
                            if urlsplit(request.url).netloc != urlsplit(origin).netloc:
                                return route.abort()
                            if request.url.endswith("/save-preset.php"):
                                saves.append(request.post_data)
                                return route.fulfill(json={"ok": True})
                            if request.url.endswith("/capture-image.php"):
                                return route.fulfill(json={"ok": True, "filename": "fixture.jpg"})
                            return route.continue_()
                        context.route("**/*", route_request)
                        context.add_init_script("""window.Hls = class {
                            static Events = {MANIFEST_PARSED:'parsed', ERROR:'error'};
                            static isSupported(){return true} loadSource(){} attachMedia(){} on(){} destroy(){}
                        };""")
                        if fallback:
                            context.add_init_script("""HTMLElement.prototype.showPopover = undefined;
                                HTMLElement.prototype.hidePopover = undefined;
                                document.addEventListener('DOMContentLoaded', () => {
                                    document.querySelectorAll('[popovertarget]').forEach(e => e.removeAttribute('popovertarget'));
                                    const style = document.createElement('style');
                                    style.textContent = '.tutorial-spotlight.native-anchor { top:var(--tour-top); left:var(--tour-left); width:var(--tour-width); height:var(--tour-height); }';
                                    document.head.append(style);
                                });""")
                        page = context.new_page()
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        label = name + ("-fallback" if fallback else "")
                        exercise_main(page, origin, axe, args.screenshots, label)
                        exercise_ptz(page, origin, axe, args.screenshots, label, saves)
                        if not fallback:
                            layout_matrix(page, origin, axe, args.screenshots, label)
                        assert not errors, (label, errors)
                        print(f"{label}: actual preset/sequence/movement/focus/capture/save actions and modal handoffs passed")
                        context.close()
                finally:
                    browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
