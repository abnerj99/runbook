from urllib.parse import urlsplit
from app.db.models import HTTPMethod, Job
import socket
import ipaddress

def should_retry(
    method: HTTPMethod,
    retryable_failure: bool,
    current_retries: int,
    max_retries: int
) -> bool:
    return (
        retryable_failure
        and method == HTTPMethod.GET
        and current_retries < max_retries
    )


def validate_url(url: str):
    parsed = urlsplit(url)

    if parsed.scheme not in ("http", "https"):
        raise ValueError("Unsupported URL scheme.")
    
    if not parsed.hostname:
        raise ValueError("Missing hostname.")
    
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Embedded crendentials are prohibited.")
    
    if parsed.port == 0:
        raise ValueError("Invalid port.")
    
    try:
        addresses = socket.getaddrinfo(
            parsed.hostname,
            None,
            type=socket.SOCK_STREAM
        )
    
    except socket.gaierror as e:
        raise ValueError("Hostname resolution failed.") from e
    
    if not addresses:
        raise ValueError("No resolved addresses.")

    for address in addresses:
        ip = address[4][0]
        ip_obj = ipaddress.ip_address(ip)

        if not ip_obj.is_global or ip_obj.is_multicast:
            raise ValueError("Prohibited IP address.")