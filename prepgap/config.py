"""Deployment settings, read from the environment in one place.

"Production" means: on a public host, behind the host's HTTPS proxy
(PREPGAP_ENV=production). Everything here is a pure function of the
environment mapping it is given, so tests can call it with a plain dict.
No function here returns or prints the VALUE of DATABASE_URL: it contains the
database password.
"""
import ipaddress

from .oauth import base_url_problem


def is_production(environ) -> bool:
    return environ.get("PREPGAP_ENV", "").strip().lower() == "production"


def database_url(environ) -> str | None:
    return environ.get("DATABASE_URL", "").strip() or None


def production_problems(environ) -> list[str]:
    """Why the app must not start in production; empty list = fine.

    Refusing to start beats starting half-configured: without DATABASE_URL the
    app would quietly use a SQLite file on a disk the host wipes at every
    restart, and every account would vanish with it.
    """
    problems = []
    url = database_url(environ)
    if not url:
        problems.append("DATABASE_URL is not set. Production needs a Postgres database "
                        "(for example the pooled connection string of a Neon project).")
    elif not url.startswith(("postgres://", "postgresql://")):
        problems.append("DATABASE_URL must start with postgresql:// (its value is not shown here).")
    base = environ.get("PREPGAP_BASE_URL", "").strip().rstrip("/")
    if not base:
        problems.append("PREPGAP_BASE_URL is not set. Set it to the public address of the app, "
                        "in the form https://your-host with no path.")
    else:
        problem = base_url_problem(base)
        if problem is None and not base.startswith("https://"):
            problem = "it must be https in production"
        if problem:
            problems.append(f"PREPGAP_BASE_URL cannot be used: {problem}.")
    if trusted_proxy_hops(environ) is None:
        # Guessing here would silently change whose address the limits count.
        problems.append("PREPGAP_TRUSTED_PROXY_HOPS must be a whole number from 1 to 10 "
                        "(how many proxies stand in front of the app; default 1).")
    return problems


def refusal(problems: list[str]) -> str:
    return ("prepgap will not start with PREPGAP_ENV=production:\n"
            + "\n".join(f"  - {p}" for p in problems)
            + "\nSet the variables in your host's settings (see docs/DEPLOY.md), or unset PREPGAP_ENV for local use.")


def server_options(environ, host: str | None = None, port: int | None = None) -> dict:
    """The keyword arguments for uvicorn.run."""
    production = is_production(environ)
    if port is None:
        # Hosts such as Render tell the app which port to listen on through $PORT.
        port = int(environ.get("PORT") or 8000)
    if host is None:
        # In production the host's proxy reaches the app over the container's
        # network interface, so it must listen on all of them. Locally only
        # this machine can connect.
        host = "0.0.0.0" if production else "127.0.0.1"
    # proxy_headers stays False ALWAYS, production included. With it on (and
    # forwarded_allow_ips="*", the only choice on a host whose proxy addresses
    # are not fixed) uvicorn takes the FIRST address in X-Forwarded-For. When
    # a proxy appends to the header a client sent, that first entry is
    # whatever the client typed, so every per-address limit could be dodged
    # and other people's addresses could be locked out on purpose. The app
    # reads the header itself instead, counting from the END (client_address
    # below). uvicorn's own default would also believe the header from
    # 127.0.0.1; nothing local should be able to choose its "address" either.
    return {"host": host, "port": port, "proxy_headers": False}


DEFAULT_PROXY_HOPS = 1


def trusted_proxy_hops(environ) -> int | None:
    """How many proxies WE trust sit between the internet and the app
    (PREPGAP_TRUSTED_PROXY_HOPS, default 1). None if the value is unusable."""
    raw = environ.get("PREPGAP_TRUSTED_PROXY_HOPS", "").strip()
    if not raw:
        return DEFAULT_PROXY_HOPS
    return int(raw) if raw.isascii() and raw.isdigit() and 1 <= int(raw) <= 10 else None


def client_address(forwarded_for: list[str], peer: str, hops: int) -> str:
    """The client's address in production, from X-Forwarded-For.

    WHO IS THE CLIENT? Behind a proxy every connection comes from the proxy,
    so the login throttle would see one address for everybody. The proxy
    writes the address it saw into X-Forwarded-For. But a client can send
    that header too, so only the part OUR proxy wrote may be believed:

        X-Forwarded-For: <anything the client sent>, <added by our proxy>

    Each trusted proxy appends (or, replacing, writes) exactly one entry at
    the right-hand end. With `hops` trusted proxies, the entry `hops` places
    from the right was written by the outermost one of them and is the
    address it really saw. Everything left of it is client-supplied text and
    is ignored. This is right whether the proxy appends or replaces.

    If the header has fewer entries than `hops`, or the chosen entry is not
    an IP address, the request did not come through the proxies we expect:
    fall back to the socket's peer address. The result is always a real,
    short address (it becomes part of a database key).

    NOT VERIFIED against the real host: how many hops Render's edge adds.
    Too SMALL a number is the safe mistake (everybody appears to share the
    proxy's address, so limits trip early); too LARGE lets clients choose
    their address again. docs/DEPLOY.md step C4 is the check.
    """
    entries = [e.strip() for value in forwarded_for for e in value.split(",")]
    if len(entries) >= hops:
        try:
            return str(ipaddress.ip_address(entries[-hops]))
        except ValueError:
            pass
    return peer
