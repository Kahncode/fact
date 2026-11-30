"""
Replace the git LFS pointers under a folder with their objects, from GitHub's LFS API (`docker/api.Dockerfile`).

Railway builds from a GitHub checkout without LFS, so the UI's brand images (`web/public/brand/*.png`, LFS in
`.gitattributes`) arrive as pointer files. The `api` image's `lfs` stage runs this over `web/public/` before the UI
is built: each pointer is swapped for its object, checked against the pointer's size and SHA-256; a file that is not a
pointer is left alone, so a checkout with LFS (CI, a local build) downloads nothing. Any failure fails the build.

Usage: python lfs_fetch.py <folder> [--repository owner/name]. Standard library only: the stage has no packages.
"""

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

POINTER_HEADER = b"version https://git-lfs.github.com/spec/v1\n"
MAX_POINTER_BYTES = 1024  # git-lfs writes pointers well under this
TIMEOUT_S = 60
LFS_MEDIA_TYPE = "application/vnd.git-lfs+json"


def read_pointer(path: Path) -> tuple[str, int] | None:
    """Return the (oid, size) of an LFS pointer file, or None when `path` is not one."""
    if path.stat().st_size > MAX_POINTER_BYTES:
        return None
    data = path.read_bytes()
    if not data.startswith(POINTER_HEADER):
        return None
    fields = dict(line.split(" ", 1) for line in data.decode().splitlines() if " " in line)
    return fields["oid"].removeprefix("sha256:"), int(fields["size"])


def download_urls(repository: str, objects: dict[str, int]) -> dict[str, str]:
    """Ask the repository's LFS batch API where to download each object (public repository: no credentials)."""
    body = {
        "operation": "download",
        "transfers": ["basic"],
        "objects": [{"oid": oid, "size": size} for oid, size in objects.items()],
    }
    request = urllib.request.Request(
        f"https://github.com/{repository}.git/info/lfs/objects/batch",
        data=json.dumps(body).encode(),
        headers={"Accept": LFS_MEDIA_TYPE, "Content-Type": LFS_MEDIA_TYPE},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
        answer = json.load(response)
    urls = {}
    for item in answer["objects"]:
        if "error" in item:
            msg = f"LFS object {item['oid']}: {item['error'].get('message', item['error'])}"
            raise RuntimeError(msg)
        urls[item["oid"]] = item["actions"]["download"]["href"]
    return urls


def fetch(url: str, oid: str, size: int) -> bytes:
    """Download one object and check it is the one the pointer names."""
    with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:  # noqa: S310 - the LFS API's https URL
        data = response.read()
    if len(data) != size or hashlib.sha256(data).hexdigest() != oid:
        msg = f"LFS object {oid}: the download does not match the pointer's size and SHA-256"
        raise RuntimeError(msg)
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repository", default="Kahncode/fact", help="the GitHub repository holding the objects")
    args = parser.parse_args()
    pointers = {
        path: pointer for path in sorted(args.folder.rglob("*")) if path.is_file() and (pointer := read_pointer(path))
    }
    if not pointers:
        print(f"lfs_fetch: no LFS pointer under {args.folder}")
        return
    try:
        urls = download_urls(args.repository, dict(pointers.values()))
        for path, (oid, size) in pointers.items():
            path.write_bytes(fetch(urls[oid], oid, size))
            print(f"lfs_fetch: {path} ({size} bytes)")
    except (OSError, RuntimeError, KeyError, ValueError) as exc:
        sys.exit(f"lfs_fetch: {exc}")


if __name__ == "__main__":
    main()
