"""Outbound-reachability diagnostic: which layer of the network path is broken.

Why this exists. The deployment can retrieve from Qdrant Cloud but every call to
the LLM provider dies with `ConnectTimeout('_ssl.c:999: The handshake operation
timed out')`. Two explanations were left standing and the evidence to hand could
not separate them:

  * Hugging Face Spaces cannot open **port 443** outbound at all, or
  * something specific to the **provider's host** refuses this egress range.

Neither was testable from outside, and the deployed evidence isolates neither
variable: QDRANT_URL is `https://...:6333`, so the one working connection differs
from the failing one in *both* host and port. This module measures the variables
one at a time, from inside the container.

What it separates, per target:

  * **DNS** — does the name resolve, and to what. A resolver failure and a
    filtered packet look identical from a `requests` traceback.
  * **TCP** — does a socket connect. This is the layer a firewall drops.
  * **TLS** — does the handshake complete, and with what protocol/cipher/issuer.
    An unexpected issuer means something is intercepting, not blocking.

and across targets:

  * **port**   — 443 against a known-good 6333 control,
  * **host**   — the provider's API host against another host on the same CDN,
                 against a host on an unrelated CDN.

It also tests the one hypothesis nothing else has: `llm.py` calls
`httpx.post(...)` at module level, which means `trust_env=True` — httpx honours
`HTTPS_PROXY`/`ALL_PROXY` from the environment. If the platform injects a proxy,
a raw socket reaches the host while the production code path does not, and the
handshake timeout is ours rather than the network's. So each HTTPS target is
also probed through httpx twice, with the environment trusted and ignored, and
the proxy variables actually present are reported (credentials stripped).

**Targets are a fixed list derived from configuration — never from the request.**
An operator endpoint that connects to a caller-supplied host is a port scanner
and an SSRF pivot. Nothing here reads a query parameter.

No credential is sent to any target: the HTTP probes are unauthenticated GETs,
so this costs no provider quota and cannot leak the API key.
"""

from __future__ import annotations

import os
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlparse, urlunparse

import httpx

from .config import settings

# Per-phase budgets. Generous enough that a slow-but-working path is not
# misreported as a dead one, small enough that the whole endpoint answers inside
# a normal gateway timeout: phases run in sequence per target, targets in
# parallel, so the wall clock is roughly one target's worst case.
DNS_TIMEOUT = 5.0
TCP_TIMEOUT = 8.0
TLS_TIMEOUT = 10.0
HTTP_TIMEOUT = 10.0

# Proxy-ish variables httpx/urllib consult. Reported by name because their mere
# presence changes which socket the production code opens.
PROXY_VARS = (
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
)


@dataclass(frozen=True)
class Target:
    """One host:port to probe, and the question it answers."""
    name: str
    host: str
    port: int
    why: str
    https: bool = True


def _host_port(url: str, default_port: int) -> tuple[str, int]:
    parts = urlparse(url)
    return (parts.hostname or ""), (parts.port or default_port)


def targets() -> list[Target]:
    """The fixed probe set, with the two live hosts read from configuration.

    Reading the provider and store hosts from settings rather than hard-coding
    them keeps the diagnostic honest if either is repointed — it always probes
    what this process would actually talk to.
    """
    llm_host, llm_port = _host_port(settings.llm_base_url, 443)
    qdrant_host, qdrant_port = _host_port(settings.qdrant_url, 6333)

    out: list[Target] = []
    if llm_host:
        out.append(Target(
            "llm-provider", llm_host, llm_port,
            "the host every failing chat call tries to reach",
        ))
    if qdrant_host:
        out.append(Target(
            "qdrant-store", qdrant_host, qdrant_port,
            "known-good control: retrieval works, so this must pass — if it "
            "fails, the diagnostic is wrong, not the network",
            https=str(settings.qdrant_url).startswith("https"),
        ))
    out += [
        Target("same-cdn-443", "cloudflare.com", 443,
               "same CDN as the provider, different host: separates 'this host' "
               "from 'this network'"),
        Target("other-cdn-443", "pypi.org", 443,
               "unrelated CDN on 443: is port 443 open outbound at all"),
        Target("hf-router-443", "router.huggingface.co", 443,
               "Option A's endpoint: would moving provider actually help"),
    ]
    return out


def _redact(url: str) -> str:
    """Strip userinfo from a proxy URL — it routinely carries credentials."""
    parts = urlparse(url)
    if parts.hostname is None:
        return "(unparseable)"
    netloc = parts.hostname + (f":{parts.port}" if parts.port else "")
    if parts.username:
        netloc = f"***@{netloc}"
    return urlunparse((parts.scheme, netloc, parts.path, "", "", ""))


def proxy_env() -> dict:
    """Which proxy variables are set in this container, values redacted."""
    found = {k: _redact(os.environ[k]) for k in PROXY_VARS if os.environ.get(k)}
    return {
        "set": found,
        "any": bool(found),
        "note": (
            "llm.py calls httpx.post() with trust_env defaulting to True, so any "
            "value above is already changing the production request path."
            if found else
            "no proxy variables set; httpx connects directly"
        ),
    }


def _phase(fn) -> dict:
    """Run one phase, timing it, turning any failure into data rather than 500."""
    started = time.perf_counter()
    try:
        extra = fn() or {}
        return {"ok": True, "ms": round((time.perf_counter() - started) * 1000, 1), **extra}
    except Exception as exc:  # noqa: BLE001 — every failure mode is a result here
        return {
            "ok": False,
            "ms": round((time.perf_counter() - started) * 1000, 1),
            "error": type(exc).__name__,
            "detail": str(exc)[:300],
        }


def probe(target: Target) -> dict:
    """DNS, then TCP, then TLS — stopping at the first layer that fails.

    Stopping matters: a TLS result after a failed TCP connect would be noise, and
    "the handshake timed out" has been read once already as a TLS-layer fact when
    it may only mean the packets never arrived.
    """
    result = {"name": target.name, "host": target.host, "port": target.port,
              "why": target.why}
    addrs: list[str] = []

    def _dns() -> dict:
        socket.setdefaulttimeout(DNS_TIMEOUT)
        infos = socket.getaddrinfo(target.host, target.port, proto=socket.IPPROTO_TCP)
        addrs.extend(sorted({i[4][0] for i in infos}))
        return {"addresses": addrs[:6]}

    result["dns"] = _phase(_dns)
    if not result["dns"]["ok"]:
        result["verdict"] = "DNS failed — the name never resolved"
        return result

    sock_holder: list[socket.socket] = []

    def _tcp() -> dict:
        sock = socket.create_connection((addrs[0], target.port), timeout=TCP_TIMEOUT)
        sock_holder.append(sock)
        return {"peer": f"{addrs[0]}:{target.port}"}

    result["tcp"] = _phase(_tcp)
    if not result["tcp"]["ok"]:
        for s in sock_holder:
            s.close()
        result["verdict"] = "TCP blocked — no socket to this host:port"
        return result

    if not target.https:
        for s in sock_holder:
            s.close()
        result["verdict"] = "TCP reachable (plaintext target, no TLS attempted)"
        return result

    def _tls() -> dict:
        ctx = ssl.create_default_context()
        raw = sock_holder[0]
        raw.settimeout(TLS_TIMEOUT)
        with ctx.wrap_socket(raw, server_hostname=target.host) as tls:
            cert = tls.getpeercert() or {}
            issuer = dict(x[0] for x in cert.get("issuer", ()) if x)
            subject = dict(x[0] for x in cert.get("subject", ()) if x)
            return {
                "protocol": tls.version(),
                "cipher": (tls.cipher() or ("", "", ""))[0],
                "cert_subject": subject.get("commonName", ""),
                "cert_issuer": issuer.get("organizationName", "")
                               or issuer.get("commonName", ""),
            }

    result["tls"] = _phase(_tls)
    for s in sock_holder:
        try:
            s.close()
        except OSError:
            pass

    if result["tls"]["ok"]:
        result["verdict"] = "reachable — TLS completed"
    else:
        result["verdict"] = ("TCP connects but TLS does not complete — "
                             "consistent with interception or a filtering middlebox")
    return result


def http_probe(target: Target, *, trust_env: bool) -> dict:
    """Unauthenticated GET through httpx, the library the failing call uses.

    Run twice per target — trusting and ignoring the environment — because that
    pair is the only thing that distinguishes "the network refuses us" from "our
    client was handed a proxy".
    """
    url = f"https://{target.host}:{target.port}/"
    started = time.perf_counter()
    try:
        with httpx.Client(trust_env=trust_env, timeout=HTTP_TIMEOUT,
                          follow_redirects=False) as client:
            resp = client.get(url)
        return {"ok": True, "status": resp.status_code,
                "ms": round((time.perf_counter() - started) * 1000, 1)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:300],
                "ms": round((time.perf_counter() - started) * 1000, 1)}


def run() -> dict:
    """Probe every target in parallel and summarise what the pattern implies."""
    started = time.perf_counter()
    probes = targets()

    with ThreadPoolExecutor(max_workers=max(1, len(probes))) as pool:
        socket_results = list(pool.map(probe, probes))
        https = [t for t in probes if t.https and t.port == 443]
        trusted = list(pool.map(lambda t: http_probe(t, trust_env=True), https))
        direct = list(pool.map(lambda t: http_probe(t, trust_env=False), https))

    http_results = [
        {"name": t.name, "host": t.host, "trust_env": a, "no_env": b}
        for t, a, b in zip(https, trusted, direct)
    ]

    by_name = {r["name"]: r for r in socket_results}

    def reached(name: str) -> bool | None:
        r = by_name.get(name)
        if r is None:
            return None
        return bool(r.get("tls", {}).get("ok") or
                    (not r.get("tls") and r.get("tcp", {}).get("ok")))

    return {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": round(time.perf_counter() - started, 1),
        "proxy_env": proxy_env(),
        "targets": socket_results,
        "http": http_results,
        "reachable": {t.name: reached(t.name) for t in probes},
        "interpretation": _interpret(reached),
    }


def _interpret(reached) -> str:
    """State what the pattern rules out. Deliberately narrow — this measures
    reachability from one container at one moment, and nothing more."""
    llm = reached("llm-provider")
    control = reached("qdrant-store")
    same_cdn = reached("same-cdn-443")
    other_cdn = reached("other-cdn-443")
    hf = reached("hf-router-443")

    if control is False:
        return ("The known-good control failed. Retrieval works in this same "
                "container, so this diagnostic is unreliable — do not draw a "
                "conclusion from the other rows.")
    if llm:
        return ("The provider host is reachable right now. The chat failure is "
                "therefore not a blanket egress block; re-test a real call.")
    if other_cdn is False and same_cdn is False and hf is False:
        return ("Nothing on 443 completes while 6333 does. This is a PORT "
                "restriction, not a provider one — changing provider will not "
                "help; Option A would fail too.")
    if other_cdn or hf:
        return ("Port 443 is open outbound (another host completes a handshake) "
                "while the provider host does not. The block is specific to that "
                "host, not to the port or to egress generally.")
    return "Mixed result — read the per-target rows; no single explanation fits."
