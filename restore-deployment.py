#!/usr/bin/env python3
"""Verify or restore a private deployed-code snapshot without replacing site data."""

import argparse
import hashlib
import json
import os
import re
import tarfile
import tempfile
from pathlib import Path, PurePosixPath


def site_data(name):
    path = PurePosixPath(name)
    return (
        any(part in ("images", "captures", "thumbnails", ".git") for part in path.parts)
        or path.name in (
            "config.json", "presets.json", "sequences.json", "cameras.json",
            "onvif-credentials.php",
        )
        or re.fullmatch(r"camera\d+\.json", path.name) is not None
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--web-root", type=Path)
    parser.add_argument("--apply", action="store_true", help="Restore code; otherwise only verify")
    args = parser.parse_args()
    snapshot = args.snapshot.resolve()
    checks = json.loads((snapshot / "SHA256.json").read_text())
    for name, expected in checks.items():
        if Path(name).name != name:
            raise ValueError("Invalid checksum filename")
        if hashlib.sha256((snapshot / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Checksum mismatch: {name}")
    manifest = json.loads((snapshot / "manifest.json").read_text())
    root = (args.web_root or Path(manifest["web_root"])).resolve()
    if root == Path("/"):
        raise ValueError("A filesystem root is not a deployment directory")
    with tarfile.open(snapshot / "code.tar") as archive:
        members = archive.getmembers()
        names = [m.name for m in members]
        if sorted(names) != sorted(manifest["code_files"]):
            raise ValueError("Code archive does not match manifest")
        payloads = []
        for member in members:
            path = PurePosixPath(member.name)
            if (
                path.is_absolute() or ".." in path.parts
                or not path.parts or path.parts[0] not in ("cameracontrol", "multicamera")
                or not member.isfile() or site_data(member.name)
            ):
                raise ValueError(f"Unsafe archive member: {member.name}")
            destination = root / member.name
            if not destination.resolve().is_relative_to(root):
                raise ValueError(f"Destination escapes deployment: {member.name}")
            if destination.is_symlink():
                raise ValueError(f"Refusing symlink destination: {member.name}")
            data = archive.extractfile(member).read()
            if hashlib.sha256(data).hexdigest() != manifest["code_sha256"][member.name]:
                raise ValueError(f"Code checksum mismatch: {member.name}")
            payloads.append((member, data))
        if not args.apply:
            print(f"Verified {len(members)} code files; site data and Apache will be preserved.")
            return
        if root == Path("/var/www/html") and os.geteuid() != 0:
            raise PermissionError("Use sudo to restore the deployed web root")
        recovery = Path(tempfile.mkdtemp(prefix="before-restore-", dir=snapshot))
        os.chmod(recovery, 0o700)
        with tarfile.open(recovery / "code.tar", "w") as current:
            for member in members:
                path = root / member.name
                if path.is_file():
                    current.add(path, arcname=member.name, recursive=False)
        os.chmod(recovery / "code.tar", 0o600)
        for member, data in payloads:
            path = root / member.name
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(data)
                os.chmod(temp, member.mode)
                if os.geteuid() == 0:
                    os.chown(temp, member.uid, member.gid)
                os.replace(temp, path)
                os.utime(path, (member.mtime, member.mtime))
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
        print(f"Restored {len(members)} files. Pre-restore code retained at {recovery}.")
        print("Site data and Apache unchanged. Reload browser sessions and verify workflows.")


if __name__ == "__main__":
    main()
