# Repository instructions

## Build, test, and validation

This is plain HTML/CSS/JavaScript with PHP endpoints, served by Apache. There is
no build step or package-manager setup. HLS.js is loaded from a CDN.

Run commands from the repository root. Deployment commands target Debian/Ubuntu;
use Linux or WSL when working from Windows.

```bash
# All automated encoding checks; no network or camera required
php cameracontrol/drivers/test-encode.php

# One isolated encoding check (panTiltHome); exits nonzero on failure
php -r 'require "cameracontrol/drivers/ViscaClient.php"; $c = new ViscaClient("127.0.0.1"); exit($c->panTiltHome() === [0x81, 0x01, 0x06, 0x04, 0xFF] ? 0 : 1);'

# Syntax-check an individual changed PHP endpoint or the installer
php -l multicamera/onvif-proxy.php
bash -n install.sh

# Validate the deployed Apache configuration
sudo apache2ctl configtest
```

The encoding runner executes all checks without a case selector. Browser testing
is the application validation described in CONTRIBUTING.md: exercise the affected
page through Apache, including preset recall, PTZ stop behavior, previews,
sequences, or captures as appropriate. Camera operations require reachable
hardware; static serving alone does not provide the proxy routes.

`sudo ./install.sh` installs dependencies and deploys both apps to
`/var/www/html`. It changes system packages, Apache configuration, and deployed
files; it is a deployment operation, not a test command.

## Architecture

- `cameracontrol/index.htm` is the legacy single-camera console, with inline
  styles/scripts, preset sequences, and a capture gallery.
  `ptz-control.htm` handles manual movement and preset creation;
  `save-preset.php` saves thumbnails and updates preset definitions.
- `multicamera/index.htm` manages camera selection, embeds independent
  `controller.html?cam=N` iframes, displays the program preview and capture
  gallery, and sends video-switcher routing requests. Each controller loads its
  own camera settings, presets, and sequences.
- Panasonic commands go directly from browser fetches through Apache:
  `/cam/ptz`, `/cam/cam`, and `/cam/status` target camera 1;
  `/multicamera/cam/<ip>/...` targets configured cameras. The routes template
  explicitly lists allowed IPs. Keep frontend URLs, template routes, and
  installer rendering consistent; do not replace this with an arbitrary-host
  proxy. `/mjpeg`, `/hls/`, and `/multicamera/switcher` are also proxy routes.
- ONVIF controllers instead use `multicamera/onvif-proxy.php`, which resolves
  camera IDs from configuration, handles SOAP/WS-Security authentication,
  discovers presets, and proxies JPEG snapshots. ONVIF preview polls snapshots,
  while Panasonic preview uses MJPEG.
- Capture endpoints write to each app's own `captures/` directory. Panasonic
  stills use ffmpeg; ONVIF stills use the snapshot proxy. Single-camera capture
  calls the local Apache `/mjpeg` route, and ONVIF capture calls the local
  Apache PHP proxy, so these flows depend on the deployed server configuration.
- `cameracontrol/drivers/ViscaClient.php` is standalone groundwork, not a live
  camera backend. Neither UI uses it, and the installer excludes `drivers/`.
  Consult its README and the brand API references before integrating a new
  protocol; preserve the existing Panasonic path.

## Repository conventions

- Keep styles and scripts in the existing all-in-one pages; the project uses
  no frameworks or transpilers. PHP endpoints are standalone scripts with
  server-side input validation, HTTP status codes, and JSON responses, commonly
  `{ "ok": false, "error": "..." }` on failure.
- Config formats differ between apps. Single-camera `config.json` contains
  `camera_ip`; `presets.json` and `sequences.json` are top-level arrays.
  Multi-camera `config/cameras.json` contains a `cameras` map keyed by camera
  number; entries have `ip`, `type`, `name`, and optional `config`. Controllers
  also accept legacy plain-IP entries and default missing types to `panasonic`.
  Referenced per-camera JSON files contain `presets` and `sequences` arrays.
- Preset numbers displayed by the Panasonic UI are one-based; recall/store
  commands subtract one and pad the wire index to two digits (`#R00` / `#M00`).
  Encode `#` as `%23` in query strings. ONVIF preset tokens are opaque values,
  not Panasonic indices. See `cameracontrol/AW-HE40-API-REFERENCE.md` for commands.
- Single-camera preset image paths include `images/`; multi-camera preset
  images resolve under `/multicamera/thumbnails/<camera-number>/`. Preserve
  these different path conventions when changing config loading or galleries.
- Treat deployed configs, credentials, presets, sequences, thumbnails, and
  captures as site-owned data. Update `.example.json` files for defaults rather
  than committing local configs. Keep ONVIF credentials in the server-side
  `multicamera/config/onvif-credentials.php`, never browser-visible JSON.
  Use `192.168.1.x` and `<control-server>` placeholders in documentation.
- The installer preserves site data through rsync exclusions and seeds missing
  configs. Normal updates regenerate `/etc/apache2/cameras/cameras.conf` from
  `/etc/cameras/settings.json`; `--reconfigure` merges camera settings while
  preserving names, extra cameras, and other keys. Non-TTY runs reuse settings.
  The installer adds one Include inside the existing port-80 VirtualHost and
  owns a separate camera-web-admin site. Apache changes must retain configtest
  validation and rollback behavior.
- Releases use `VERSION` and `v*` SemVer tags. The release workflow checks that
  VERSION matches the tag's base version, publishes a source archive containing
  `RELEASE.json`, and marks suffixed tags as prereleases. The installer records
  deployment metadata in `/etc/cameras/installed-version.json`.
