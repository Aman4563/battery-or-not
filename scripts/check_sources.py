"""Download every source again and report any that moved or changed. Run by hand, not in CI."""

import hashlib
import sys
import urllib.error
import urllib.request

from batteryornot.tariff import Source, sources

LIMIT = 50_000_000


def check(source: Source) -> str:
    request = urllib.request.Request(source.url, headers={"User-Agent": "Mozilla/5.0"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=90) as reply:  # noqa: S310
            body = reply.read(LIMIT + 1)
    except (urllib.error.URLError, OSError) as error:
        return f"unreachable ({error})"
    if len(body) > LIMIT:
        return "too large to check"
    if source.sha256 is None:
        return "web page, reachable"
    return "same" if hashlib.sha256(body).hexdigest() == source.sha256 else "CHANGED"


def main() -> int:
    results = {source.id: check(source) for source in sources().values()}
    for source_id, result in results.items():
        print(f"{source_id:22} {result}")
    return int(any(r not in ("same", "web page, reachable") for r in results.values()))


if __name__ == "__main__":
    sys.exit(main())
