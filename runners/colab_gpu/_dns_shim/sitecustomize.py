"""Orders IPv4 (`AF_INET`) results ahead of IPv6 (`AF_INET6`) for `colab` CLI subprocesses.

Under macOS `sandbox-exec` with `(deny network*)` + TCP 443 allow-only, macOS's
`getaddrinfo` cannot run its internal UDP reachability probe and falls back to
RFC 6724 static preference (IPv6 first). On IPv4-only hosts, `websocket-client`
attempts only the first `AF_INET6` address and fails with `Errno 65: No route to
host` without falling back. Sorting `AF_INET` ahead of `AF_INET6` keeps the
sandbox strictly locked down while allowing both IPv4 and IPv6 fallback.
"""

import socket

_orig_getaddrinfo = socket.getaddrinfo


def _prefer_ipv4(*args, **kwargs):
    results = _orig_getaddrinfo(*args, **kwargs)
    return sorted(results, key=lambda item: 0 if item[0] == socket.AF_INET else 1)


socket.getaddrinfo = _prefer_ipv4
