import socket
import pytest

from app.dramatiq.services import validate_url

def test_public_ipv4_allowed(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("8.8.8.8", 0)
            )
        ]
    )

    validate_url("https://example.com")


# IPv4 validation

@pytest.mark.parametrize("ip", [
    "127.0.0.1",       # Loopback
    "10.0.0.1",        # Private
    "192.168.1.1",     # Private
    "169.254.169.254", # Link-local
    "224.0.0.1",       # Multicast
    "0.0.0.0",         # Unspecified
    "100.64.0.1",      # Shared address space
])
def test_prohibited_ipv4_rejected(monkeypatch, ip):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (ip, 0)
            )
        ]
    )
    with pytest.raises(ValueError):
        validate_url("https://example.com")

#IPv6 Validation
@pytest.mark.parametrize("ip", [
    "::1",                 # Loopback
    "fc00::1",             # Unique local
    "fe80::1",             # Link-local
    "ff02::1",             # Multicast
    "::",                  # Unspecified
    "::ffff:127.0.0.1",    # IPv4-mapped loopback
    "fe80::1%eth0",        # Scoped address
])
def test_prohibited_ipv6_rejected(monkeypatch, ip):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                (ip, 0,0,0)
            )
        ]
    )
    with pytest.raises(ValueError):
        validate_url("https://example.com")

#Mixed DNS
def test_mixed_dns_results_rejected(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("8.8.8.8", 0)
            ),
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("10.0.0.1", 0)
            )
        ]
    )

    with pytest.raises(ValueError, match="Prohibited IP address"):
        validate_url("https://example.com")

#Invalid url formats
@pytest.mark.parametrize("url", [
    "ftp://example.com",
    "file:///etc/passwd",
    "https:///health",
    "https://user:password@example.com",
    "https://@example.com",
    "https://example.com:0",
    "https://example.com:65536",
    "https://example.com:abc",
])
def test_invalid_url_rejected(url):
    with pytest.raises(ValueError):
        validate_url(url)

#DNS resolution failure
def test_dns_failure_rejected(monkeypatch):
    def mock_resolve(*args, **kwargs):
        raise socket.gaierror("Resolution failed")

    monkeypatch.setattr(socket, "getaddrinfo", mock_resolve)

    with pytest.raises(ValueError, match="Hostname resolution failed"):
        validate_url("https://example.com")

#Empty DNS results

def test_empty_dns_results_rejected(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda *args, **kwargs: []
    )

    with pytest.raises(ValueError, match="No resolved addresses"):
        validate_url("https://example.com")


#Public IPv6 
def test_public_ipv6_allowed(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                ("2606:4700:4700::1111", 0, 0, 0)
            )
        ]
    )

    validate_url("https://example.com")

def test_ipv6_scope_id_rejected(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                ("2606:4700:4700::1111", 0, 0, 2)
            )
        ]
    )

    with pytest.raises(ValueError, match="Scoped IPv6"):
        validate_url("https://example.com")