"""The egress diagnostic must be safe to expose and honest about failure.

Three properties matter and each has failed in a comparable tool before:

  1. it never connects to a caller-supplied host (that is an SSRF pivot),
  2. it never echoes a proxy credential into an operator dashboard,
  3. it reports a broken layer as data rather than raising, because an endpoint
     that 500s under exactly the conditions it exists to describe is useless.

Network-free: every test here either inspects the target list or points a probe
at an address that cannot answer.
"""

import inspect

import pytest

from ritaj import egress


def test_targets_take_no_caller_input():
    """The probe set is derived from configuration, never from a request.

    Guards the SSRF property structurally rather than by review: if someone adds
    a parameter to widen the probe set, this fails.
    """
    assert inspect.signature(egress.targets).parameters == {}
    assert inspect.signature(egress.run).parameters == {}

    from ritaj import api

    route = next(r for r in api.app.routes if getattr(r, "path", "") == "/admin/egress")
    params = inspect.signature(route.endpoint).parameters
    assert params == {}, f"/admin/egress must accept nothing, got {list(params)}"


def test_target_set_covers_both_ports_and_a_control():
    """The point of the diagnostic is separating variables, so the set must
    contain a 443 host, a non-443 control, and more than one distinct host."""
    ts = egress.targets()
    names = {t.name for t in ts}
    assert {"llm-provider", "same-cdn-443", "other-cdn-443", "hf-router-443"} <= names
    assert any(t.port == 443 for t in ts)
    assert len({t.host for t in ts}) >= 4


@pytest.mark.parametrize("url,expected", [
    ("http://user:secret@proxy.internal:3128", "***@proxy.internal:3128"),
    ("http://proxy.internal:3128", "proxy.internal:3128"),
])
def test_redact_strips_proxy_credentials(url, expected):
    out = egress._redact(url)
    assert "secret" not in out
    assert expected in out


def test_proxy_env_reports_presence_without_values(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://bob:hunter2@proxy.internal:3128")
    snapshot = egress.proxy_env()
    assert snapshot["any"] is True
    assert "hunter2" not in repr(snapshot)
    assert "trust_env" in snapshot["note"]


def test_probe_reports_a_dead_host_as_data(monkeypatch):
    """A name that cannot resolve must come back as a failed DNS phase, not an
    exception — and must not go on to claim anything about TCP or TLS."""
    monkeypatch.setattr(egress, "DNS_TIMEOUT", 1.0)
    t = egress.Target("bad", "no-such-host.invalid", 443, "unresolvable")
    result = egress.probe(t)
    assert result["dns"]["ok"] is False
    assert "tcp" not in result and "tls" not in result
    assert "DNS" in result["verdict"]


def test_probe_reports_a_refused_port_as_data(monkeypatch):
    """TCP refused on a resolvable host stops before TLS: the handshake layer
    must not be blamed for packets that never arrived."""
    monkeypatch.setattr(egress, "TCP_TIMEOUT", 1.0)
    t = egress.Target("closed", "127.0.0.1", 9, "discard port, nothing listening")
    result = egress.probe(t)
    assert result["dns"]["ok"] is True
    assert result["tcp"]["ok"] is False
    assert "tls" not in result
    assert "TCP" in result["verdict"]


def test_interpretation_refuses_to_conclude_when_the_control_fails():
    """If the known-good control fails, every other row is suspect and the
    diagnostic must say so instead of naming a cause."""
    text = egress._interpret(lambda n: False)
    assert "control failed" in text
    assert "do not draw a conclusion" in text


def test_interpretation_separates_port_from_host():
    def port_blocked(name):
        return name == "qdrant-store"

    def host_blocked(name):
        return name != "llm-provider"

    assert "PORT" in egress._interpret(port_blocked)
    assert "specific to that host" in egress._interpret(host_blocked)


def test_every_admin_api_route_is_gated():
    """Structural guard, not specific to this endpoint.

    `/admin/egress` describes the container's network position, which is exactly
    the sort of route that must never be added without `dependencies=_ADMIN` —
    and nothing until now asserted that for the family as a whole. The login
    route is the documented exception: it is how the credential is obtained, and
    the HTML console page itself carries no data.
    """
    from ritaj import api

    ungated = []
    for route in api.app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/admin") or path in ("/admin", "/admin/login"):
            continue
        names = {getattr(d.dependency, "__name__", "") for d in getattr(route, "dependencies", [])}
        if "require_admin" not in names:
            ungated.append(path)

    assert not ungated, f"unauthenticated /admin routes: {ungated}"
