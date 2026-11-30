async (page, origin = 'http://127.0.0.1:8876', axeSource = '') => {
  const assert = (value, message = 'Assertion failed') => { if (!value) throw new Error(message); };
  assert.equal = (actual, expected) => assert(actual === expected, `${actual} !== ${expected}`);
  assert.deepEqual = (actual, expected, message) => assert(JSON.stringify(actual) === JSON.stringify(expected), message || JSON.stringify(actual));
  if (!axeSource) axeSource = await (await fetch('https://cdn.jsdelivr.net/npm/axe-core@4.11.0/axe.min.js')).text();
  assert.equal(new URL(origin).hostname, '127.0.0.1');
  await page.emulateMedia({ forcedColors: 'none', reducedMotion: 'no-preference' });
  const results = [];
  const requests = [];
  const errors = [];
  let failCamera = false;
  let failSave = false;
  let failConfig = false;
  let delayCommands = 0;
  let snapshotActive = 0;
  let snapshotMaximum = 0;
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jhE0AAAAASUVORK5CYII=', 'base64');
  const presets = [
    { number: 1, label: 'Wide stage', image: 'wide.jpg' },
    { number: 2, label: 'Lectern', image: 'lectern.jpg' }
  ];
  const sequences = [{
    name: 'Stage sweep', speed: '550',
    steps: [{ preset: 1, delay: 1, label: 'Wide' }, { preset: 2, delay: 0, label: 'Lectern' }]
  }];
  page.on('pageerror', error => errors.push(error.message));
  await page.context().unroute('**/*');
  await page.context().route('**/*', async route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (url.origin !== origin) return route.abort();
    requests.push({ path, query: url.search, body: route.request().postData() });
    if (path.endsWith('/config/cameras.json')) {
      if (failConfig) return route.fulfill({ status: 503, body: 'Unavailable' });
      return route.fulfill({ json: { cameras: {
        1: { ip: '192.168.1.200', type: 'panasonic', name: 'Stage', config: 'camera1.json' },
        2: { ip: '192.168.1.201', type: 'panasonic', name: 'Lectern', config: 'camera1.json' },
        5: { ip: '192.168.1.100', type: 'onvif', name: 'Lobby' }
      } } });
    }
    if (path.endsWith('/config/camera1.json')) return route.fulfill({ json: { presets, sequences } });
    if (path.endsWith('/presets.json')) return route.fulfill({ json: presets.map(p => ({ ...p, image: 'images/' + p.image })) });
    if (path.endsWith('/sequences.json')) return route.fulfill({ json: sequences });
    if (path.endsWith('/config.json')) return route.fulfill({ json: { camera_ip: '192.168.1.200' } });
    if (path.endsWith('/save-preset.php')) return route.fulfill({ status: failSave ? 500 : 200, json: { ok: !failSave, error: 'Synthetic write failure' } });
    if (path.endsWith('/capture-image.php')) return route.fulfill({ status: 500, json: { ok: false, error: 'Synthetic capture failure' } });
    if (path.endsWith('/list-captures.php')) return route.fulfill({ json: [{ filename: 'audit.jpg', path: 'captures/audit.jpg', label: 'Stage capture' }] });
    if (path.includes('/onvif-proxy.php')) {
      if (url.searchParams.get('action') === 'snapshot') {
        snapshotActive++;
        snapshotMaximum = Math.max(snapshotMaximum, snapshotActive);
        await new Promise(resolve => setTimeout(resolve, 700));
        snapshotActive--;
        return route.fulfill({ contentType: 'image/png', body: png }).catch(() => {});
      }
      return route.fulfill({ status: failCamera ? 503 : 200, json: { ok: !failCamera, presets: [{ name: 'Lobby entrance', token: 'opaque-token' }] } });
    }
    if (path.endsWith('/status')) return route.fulfill({ body: 'Model:AW-HE40\nPower:On' });
    if (path.includes('mjpeg') || path.includes('/cgi-bin/') || /\.(jpg|png)$/.test(path)) return route.fulfill({ contentType: 'image/png', body: png });
    if (path.includes('/cam/') || path.includes('/switcher/')) {
      if (delayCommands) await new Promise(resolve => setTimeout(resolve, delayCommands));
      return route.fulfill({ status: failCamera ? 503 : 200, body: 'd11' });
    }
    if (/\.(htm|html)$/.test(path)) return route.continue();
    return route.abort();
  });
  async function open(path) {
    await page.evaluate(origin => {
      if (location.origin === origin) localStorage.setItem('darkMode', '0');
    }, origin);
    await page.goto(origin + path);
    await page.waitForTimeout(150);
  }
  async function audit(label) {
    if (!axeSource) return;
    await page.addScriptTag({ content: axeSource });
    const violations = await page.evaluate(async () => {
      const result = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] } });
      return result.violations.map(v => ({ id: v.id, nodes: v.nodes.map(n => ({ target: n.target, summary: n.failureSummary })) }));
    });
    assert.deepEqual(violations, [], label);
    results.push(label);
  }
  for (const path of ['/multicamera/index.htm', '/multicamera/controller.html?cam=1', '/cameracontrol/index.htm', '/cameracontrol/ptz-control.htm']) {
    for (const width of [320, 720, 1440]) {
      await page.setViewportSize({ width, height: 740 });
      await open(path);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${path} reflow at ${width}`);
      await audit(`${path} accessibility at ${width}`);
    }
    await page.evaluate(() => {
      if (typeof toggleDarkMode === 'function') {
        document.getElementById('darkToggle').checked = true;
        toggleDarkMode();
      } else document.body.classList.add('dark');
    });
    await page.waitForTimeout(200);
    await audit(`${path} dark mode`);
    await page.emulateMedia({ forcedColors: 'active', reducedMotion: 'reduce' });
    await page.setViewportSize({ width: 720, height: 320 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${path} short landscape`);
    await audit(`${path} forced colors and short landscape`);
    await page.emulateMedia({ forcedColors: 'none', reducedMotion: 'no-preference' });
  }
  await page.setViewportSize({ width: 1440, height: 740 });
  await open('/multicamera/index.htm');
  const nativeSource = await page.evaluate(() => {
    const video = document.getElementById('programHLS');
    video.canPlayType = () => 'probably';
    showHLS();
    const source = video.getAttribute('src');
    showMJPEG();
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
    return { source, hiddenSource: document.getElementById('programMJPEG').getAttribute('src') };
  });
  assert.equal(nativeSource.source, '/hls/2.m3u8');
  assert.equal(nativeSource.hiddenSource, null);
  await page.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new Event('visibilitychange'));
  });
  const frame = page.frames().find(f => f.url().includes('cam=1'));
  assert(frame);
  await frame.evaluate(() => window.__retained = true);
  await page.locator('#drawer-toggle').click();
  await page.locator('#camera-choice-2').uncheck();
  await page.waitForTimeout(100);
  assert(await frame.evaluate(() => window.__retained));
  assert(await frame.locator('#presetPanel').evaluate(e => e.clientHeight > 0));
  await page.locator('#camera-choice-5').check();
  await page.keyboard.press('Escape');
  assert(await page.locator('#drawer').evaluate(e => e.hidden));
  assert.equal(await page.locator('#drawer-toggle').getAttribute('aria-expanded'), 'false');
  results.push('Camera selection retains unrelated controllers and drawer focus');
  for (const path of ['/multicamera/controller.html?cam=1', '/cameracontrol/ptz-control.htm']) {
    await open(path);
    if (path.includes('controller')) await page.getByRole('tab', { name: 'Movement', exact: true }).click();
    const before = requests.length;
    const box = await page.locator('#joystick').boundingBox();
    await page.mouse.move(box.x + box.width * .8, box.y + box.height * .3);
    await page.mouse.down();
    await page.waitForTimeout(50);
    await page.locator('#joystick').dispatchEvent('pointercancel', { pointerId: 1 });
    await page.mouse.up();
    await page.waitForTimeout(100);
    assert(requests.slice(before).some(r => r.query.includes('PTS5050')));
    await page.locator('#zoomSlider').focus();
    await page.keyboard.press('ArrowRight');
    await page.waitForTimeout(100);
    assert.equal(await page.locator('#zoomSlider').inputValue(), '0');
    delayCommands = 100;
    const restart = requests.length;
    await page.evaluate(() => {
      if (typeof moveCamera === 'function') moveCamera(.5, .5);
      else moveCommand('PTS7575');
    });
    await page.waitForTimeout(20);
    await page.evaluate(() => {
      if (typeof moveCamera === 'function') { stopAllMovement(); moveCamera(-.5, .5); }
      else { stopMovement(); moveCommand('PTS2575'); }
    });
    await page.waitForTimeout(400);
    assert(requests.slice(restart).some(r => /PTS(?:25|26)75/.test(r.query)), 'New gesture was stranded behind a stop');
    delayCommands = 0;
    failCamera = true;
    const failedStop = requests.length;
    await page.evaluate(async () => {
      try {
        if (typeof stopAllMovement === 'function') await stopAllMovement(true);
        else await stopMovement(true);
      } catch {}
    });
    for (const cmd of ['PTS5050', 'Z50', 'F50']) assert(requests.slice(failedStop).some(r => r.query.includes(cmd)), 'Every stop axis must be attempted');
    failCamera = false;
    await page.locator('#afBtn').click();
    await page.waitForTimeout(100);
    assert.equal(await page.locator('#afBtn').getAttribute('aria-pressed'), 'true');
    failCamera = true;
    await page.locator('#afBtn').click();
    await page.waitForTimeout(100);
    assert.equal(await page.locator('#afBtn').getAttribute('aria-pressed'), null);
    assert((await page.locator('#afBtn').innerText()).includes('unknown'));
    failCamera = false;
    await audit(path + ' movement accessibility');
    results.push(path + ' cancelled motion and keyboard slider stopping');
  }
  await open('/multicamera/controller.html?cam=1');
  await page.locator('#settingsBtn').click();
  await page.getByRole('button', { name: 'Camera Info', exact: false }).click();
  assert(await page.locator('#camInfoOverlay').evaluate(e => e.open));
  await audit('Camera information dialog');
  await page.keyboard.press('Escape');
  assert(!(await page.locator('#camInfoOverlay').evaluate(e => e.open)));
  await page.locator('#previewToggle').click();
  assert.equal(await page.locator('#preview').getAttribute('src'), null);
  await page.locator('#captureBtn').click();
  await page.waitForTimeout(100);
  assert((await page.locator('#cameraStatus').innerText()).includes('Synthetic capture failure'));
  await page.getByRole('tab', { name: 'Sequences' }).click();
  failCamera = true;
  await page.getByRole('button', { name: 'Auto', exact: false }).first().click();
  await page.waitForTimeout(150);
  assert(await page.getByRole('button', { name: 'Retry this step' }).isVisible());
  const failed = requests.length;
  await page.waitForTimeout(1200);
  assert.equal(requests.length, failed);
  failCamera = false;
  await page.getByRole('button', { name: 'Retry this step' }).click();
  await page.waitForTimeout(100);
  await page.locator('#globalStopBtn').click();
  results.push('Capture errors visible; sequences remain paused until explicit retry');
  await open('/cameracontrol/index.htm');
  await page.getByRole('button', { name: 'Captures', exact: true }).click();
  await page.waitForTimeout(100);
  assert(await page.locator('#galleryGrid').evaluate(e => e.closest('dialog').open));
  await page.locator('#gallerySelectBtn').click();
  await page.locator('#galleryGrid .gallery-item').first().click();
  await audit('Capture gallery selection');
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'Captures', exact: true }).click();
  assert.equal(await page.locator('#gallerySelectBtn').innerText(), 'Select');
  await page.keyboard.press('Escape');
  await page.evaluate(() => {
    window.__destroyed = 0;
    window.Hls = class {
      static Events = { MANIFEST_PARSED: 'manifest', ERROR: 'error' };
      static isSupported() { return true; }
      loadSource() {}
      attachMedia() {}
      on() {}
      destroy() { window.__destroyed++; }
    };
    switchToHLS();
    switchToHLS();
    switchToMJPEG();
  });
  assert.equal(await page.evaluate(() => window.__destroyed), 2);
  await page.evaluate(() => startTutorial());
  await page.waitForTimeout(100);
  await audit('Legacy tutorial dialog');
  await page.keyboard.press('Escape');
  assert(!(await page.locator('#tutorialOverlay').evaluate(e => e.open)));
  await page.getByRole('tab', { name: 'Sequences' }).click();
  failCamera = true;
  await page.getByRole('button', { name: 'Auto', exact: false }).first().click();
  await page.waitForTimeout(150);
  assert(await page.getByRole('button', { name: 'Retry this step' }).isVisible());
  await page.evaluate(() => stopSequence());
  failCamera = false;
  results.push('Legacy gallery resets on Escape; HLS instances released; tutorial and failed sequence accessible');
  await open('/cameracontrol/ptz-control.htm');
  await page.locator('#presetName').fill('Audit preset');
  failCamera = true;
  const beforeSave = requests.length;
  await page.locator('#saveBtn').click();
  await page.waitForTimeout(100);
  assert(!requests.slice(beforeSave).some(r => r.path.endsWith('/save-preset.php')));
  assert((await page.locator('#saveError').innerText()).includes('not confirmed'));
  failCamera = false;
  failSave = true;
  await page.locator('#saveBtn').click();
  await page.waitForTimeout(100);
  assert((await page.locator('#saveError').innerText()).includes('metadata failed'));
  assert.equal(await page.locator('#presetName').inputValue(), 'Audit preset');
  failSave = false;
  results.push('Camera failure prevents metadata save; partial save retains inputs');
  await page.evaluate(() => startPtzTutorial());
  await page.waitForTimeout(100);
  await audit('PTZ tutorial dialog');
  await page.keyboard.press('Escape');
  await open('/multicamera/controller.html?cam=5');
  await page.waitForTimeout(1600);
  assert(await page.locator('#preview').evaluate(e => e.naturalWidth > 0), 'ONVIF snapshot must render');
  assert.equal(snapshotMaximum, 1);
  await page.locator('#settingsBtn').click();
  assert(!(await page.locator('#streamModeSeg').isVisible()));
  await page.locator('#settingsBtn').click();
  await page.locator('#previewToggle').click();
  await page.waitForTimeout(100);
  const paused = requests.length;
  await page.waitForTimeout(800);
  assert.equal(requests.length, paused);
  results.push('ONVIF polling is serialized and pausable; incompatible source controls hidden');
  failConfig = true;
  await open('/multicamera/controller.html?cam=1');
  assert((await page.locator('#cameraStatus').innerText()).includes('configuration unavailable'));
  failConfig = false;
  assert.deepEqual(errors, []);
  return results;
}
