"""Sign in with Google or GitHub: the OAuth 2.0 authorization-code flow.

No HTTP routes and no SQL here: web.py owns the routes and the cookies,
store.py owns the `identities` table. This module holds the configuration,
the URLs, the two server-to-server calls and the username generator.

The flow, in the order it happens:

  1. /start     We send the browser to the provider with our client_id, the
                callback URL, and a random `state` that we also keep in a
                cookie. For Google we add a PKCE challenge.
  2. (provider) The person signs in THERE and approves. We never see their
                Google or GitHub password.
  3. /callback  The provider sends the browser back with a one-time `code`
                and our `state`. We check the state, then trade the code for
                an access token (server to server, with our client secret).
  4. userinfo   We ask the provider "who is this token for?" and get the
                provider's own id for the person. The token is then dropped:
                it is never stored and never logged.

Three decisions a reader should notice:

- OFF until configured. A provider is enabled only when its client id, its
  client secret and PREPGAP_BASE_URL are all set in the environment. Secrets
  live in the environment, never in this repository (see .env.example).
- The callback URL is built from PREPGAP_BASE_URL, never from the request's
  Host header. Host is chosen by whoever sends the request; a forged one must
  not be able to decide where the provider sends the code.
- An account is found by (provider, the provider's stable user id) and by
  nothing else. NEVER by email: some providers hand out email addresses the
  person never proved they own, so "same email = same person" would let a
  stranger take over an account. Email is not requested from GitHub, and what
  Google returns of it is ignored and not stored.

NOT TESTED AGAINST THE REAL PROVIDERS: the tests use an in-process fake. See
the README section "Sign-in providers".
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import auth

log = logging.getLogger("prepgap.oauth")

STATE_SECONDS = 10 * 60     # how long a started sign-in may take; also the cookies' lifetime
HTTP_TIMEOUT = 8            # seconds for each call to a provider: a hung provider must not hang a worker forever
MAX_BODY = 64 * 1024        # the replies we expect are under 2 kB; never read megabytes into memory
# Callbacks per client address per auth.THROTTLE_WINDOW. Each callback with a
# valid state makes this server call the provider, so it is capped like login
# attempts are. PROVISIONAL number.
MAX_CALLBACKS_PER_IP = 30

# The short codes that may appear in "/?auth_error=<code>". The page maps each
# to a fixed sentence; it never shows the query text itself.
ERR_DENIED = "denied"       # the person pressed Cancel at the provider
ERR_STATE = "state"         # state missing, wrong, expired or already used
ERR_FAILED = "failed"       # the provider or the exchange failed
ERR_LIMIT = "limit"         # too many attempts from this address


@dataclass(frozen=True)
class Endpoints:
    """Where one provider lives. Plain data, so tests can pass their own."""
    authorize: str
    token: str
    userinfo: str
    scope: str
    pkce: bool


# Smallest scopes that answer "who is this?".
# Google: "openid email profile" is its standard sign-in set; only `sub` (the
# stable id) and the display name are used. GitHub: "read:user" is read-only
# profile data; "user:email" is deliberately NOT requested.
ENDPOINTS = {
    "google": Endpoints(
        authorize="https://accounts.google.com/o/oauth2/v2/auth",
        token="https://oauth2.googleapis.com/token",
        userinfo="https://openidconnect.googleapis.com/v1/userinfo",
        scope="openid email profile", pkce=True),
    "github": Endpoints(
        authorize="https://github.com/login/oauth/authorize",
        token="https://github.com/login/oauth/access_token",
        userinfo="https://api.github.com/user",
        scope="read:user", pkce=False),
}


@dataclass(frozen=True)
class Provider:
    name: str
    client_id: str
    client_secret: str
    redirect_uri: str
    endpoints: Endpoints

    def __repr__(self) -> str:
        # A dataclass would print every field, the secret included, if one of
        # these ever reached a log line or a traceback. This one cannot.
        return f"Provider({self.name})"


# A second address for the same app (PREPGAP_ALT_BASE_URL), for example the
# host's own name next to a custom domain. Sign-in must start and finish on
# ONE address (the state cookie is bound to the host), so each address needs
# its own callback URL. Google and GitHub both let one client list several
# redirect URIs (GitHub: up to 10, seen in its settings page on 2026-12-22),
# so the main client is reused. ALT_<NAME>_CLIENT_ID / _SECRET override it for
# a provider that needs a separate client per address.
# Accounts are found by the provider's own user id, so a person reaches the
# same account from both addresses.


def load_alt(environ, endpoints: dict[str, Endpoints] | None = None) -> tuple[str, dict[str, Provider]]:
    """(host of the second address, its providers). ("", {}) when not set or unusable."""
    endpoints = ENDPOINTS if endpoints is None else endpoints
    base = environ.get("PREPGAP_ALT_BASE_URL", "").strip().rstrip("/")
    if not base:
        return "", {}
    problem = base_url_problem(base)
    if problem is None and base == environ.get("PREPGAP_BASE_URL", "").strip().rstrip("/"):
        problem = "it is the same as PREPGAP_BASE_URL"
    if problem:
        log.warning("PREPGAP_ALT_BASE_URL is ignored: %s.", problem)
        return "", {}
    found = {}
    for name in endpoints:
        pairs = [(f"ALT_{name.upper()}_CLIENT_ID", f"ALT_{name.upper()}_CLIENT_SECRET"),
                 (f"{name.upper()}_CLIENT_ID", f"{name.upper()}_CLIENT_SECRET")]
        for id_key, secret_key in pairs:
            cid, secret = environ.get(id_key, "").strip(), environ.get(secret_key, "").strip()
            if cid and secret:
                found[name] = Provider(name, cid, secret, f"{base}/api/auth/{name}/callback", endpoints[name])
                break
    return urllib.parse.urlsplit(base).netloc.lower(), found


class OAuthError(Exception):
    """A sign-in step failed. The message names the step and never contains a
    token, a code or a secret, so it is safe to log."""


def base_url_problem(base: str) -> str | None:
    """Why PREPGAP_BASE_URL cannot be used, or None if it is fine."""
    parts = urllib.parse.urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "it must look like https://your-host"
    if parts.path.strip("/") or parts.query or parts.fragment or parts.username:
        return "it must be only scheme and host, with no path"
    # The one-time code comes back on this URL. Over plain http anyone on the
    # network path could read it, so http is accepted only for this machine.
    if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        return "it must be https (http is accepted for localhost only)"
    return None


def load(environ, endpoints: dict[str, Endpoints] | None = None) -> dict[str, Provider]:
    """The enabled providers, read from the environment. Empty dict = all off."""
    endpoints = ENDPOINTS if endpoints is None else endpoints
    base = environ.get("PREPGAP_BASE_URL", "").strip().rstrip("/")
    wanted = {}
    for name in endpoints:
        client_id = environ.get(f"{name.upper()}_CLIENT_ID", "").strip()
        client_secret = environ.get(f"{name.upper()}_CLIENT_SECRET", "").strip()
        if client_id and client_secret:
            wanted[name] = (client_id, client_secret)
    if not wanted:
        return {}
    problem = base_url_problem(base) if base else "it is not set"
    if problem:
        # Names only. The values of the variables are never logged.
        log.warning("Sign-in providers are OFF (%s configured): PREPGAP_BASE_URL cannot be used, %s.",
                    ", ".join(sorted(wanted)), problem)
        return {}
    return {name: Provider(name, cid, secret, f"{base}/api/auth/{name}/callback", endpoints[name])
            for name, (cid, secret) in wanted.items()}


# --- state and PKCE ---------------------------------------------------------------
def new_state() -> str:
    """32 random bytes. The provider echoes it back, and the callback accepts
    the reply only if it equals the cookie this browser was given at /start.

    What that stops ("login CSRF"): an attacker starts a sign-in with THEIR
    provider account, then tricks a victim's browser into opening the callback
    URL. Without state the victim would end up signed in as the attacker and
    might save data into the attacker's account. The victim's browser never
    got the matching cookie, so the callback refuses.
    """
    return secrets.token_urlsafe(32)


def state_matches(cookie: str | None, param: str | None) -> bool:
    if not cookie or not param:
        return False
    # Constant-time, like every comparison of a secret in this project.
    return hmac.compare_digest(cookie.encode("utf-8"), param.encode("utf-8"))


def new_verifier() -> str:
    return secrets.token_urlsafe(48)      # 64 characters; RFC 7636 allows 43-128


def challenge(verifier: str) -> str:
    """PKCE (RFC 7636), method S256. We send the provider a HASH of a secret at
    /start and the secret itself with the code at the exchange. A code that
    leaked on the way back (a log, a shared screen) is then useless without
    the verifier, which never left this browser's cookie and our server."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def authorize_url(p: Provider, state: str, verifier: str | None) -> str:
    params = {"response_type": "code", "client_id": p.client_id, "redirect_uri": p.redirect_uri,
              "scope": p.endpoints.scope, "state": state}
    if p.endpoints.pkce:
        params["code_challenge"] = challenge(verifier)
        params["code_challenge_method"] = "S256"
    return p.endpoints.authorize + "?" + urllib.parse.urlencode(params)


# --- the two server-to-server calls -----------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # urllib follows redirects and re-sends the headers, the Authorization
    # header included. A redirect from a token or userinfo endpoint is never
    # expected, so it is treated as a failure, not followed.
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _request(url: str, form: dict | None = None, bearer: str | None = None) -> dict:
    """One HTTPS call that returns a JSON object. POST when `form` is given.

    Tests replace this function with a fake provider, so nothing in the test
    suite reaches the network. It blocks: web.py calls it from a plain `def`
    route, which FastAPI runs on a worker thread, not on the event loop.
    """
    # The client secret and the access token travel in these calls. The
    # endpoints are configuration, but a typo must fail closed, not send them
    # in clear text. TLS certificates are verified by urllib's default context.
    if not url.lower().startswith("https://"):
        raise OAuthError("endpoint is not https")
    headers = {"Accept": "application/json", "User-Agent": "prepgap"}   # GitHub's API rejects requests with no User-Agent
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    data = urllib.parse.urlencode(form).encode("ascii") if form is not None else None
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with _opener.open(req, timeout=HTTP_TIMEOUT) as r:
            body = r.read(MAX_BODY + 1)
    except urllib.error.HTTPError as e:
        # Only the status. The error body and str(e) are not used: a provider
        # may echo parts of the request back in them.
        raise OAuthError(f"HTTP {e.code}") from None
    except OSError as e:                    # URLError, timeouts, TLS failures
        raise OAuthError(type(e).__name__) from None
    if len(body) > MAX_BODY:
        raise OAuthError("reply too large")
    try:
        parsed = json.loads(body)
    except ValueError:
        raise OAuthError("reply is not JSON") from None
    if not isinstance(parsed, dict):
        raise OAuthError("reply is not a JSON object")
    return parsed


def exchange_code(p: Provider, code: str, verifier: str | None) -> str:
    """Trade the one-time code for an access token. The client secret proves
    to the provider that it is this server asking, not someone who saw the code."""
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": p.redirect_uri,
            "client_id": p.client_id, "client_secret": p.client_secret}
    if p.endpoints.pkce:
        form["code_verifier"] = verifier or ""
    try:
        reply = _request(p.endpoints.token, form=form)
    except OAuthError as e:
        raise OAuthError(f"token exchange failed ({e})") from None
    token = reply.get("access_token")
    if not isinstance(token, str) or not token:
        # GitHub answers 200 with {"error": ...} for a bad or reused code.
        raise OAuthError("token exchange failed (no access token in the reply)")
    return token


# The only hosts a profile picture may be loaded from. The same tuple builds the
# page's img-src rule (web.py), so a host is either allowed in both or in neither.
AVATAR_HOSTS = ("avatars.githubusercontent.com", "lh3.googleusercontent.com", "lh4.googleusercontent.com",
                "lh5.googleusercontent.com", "lh6.googleusercontent.com")
AVATAR_MAX = 512


def picture_url(value) -> str | None:
    """The provider's picture address if it is safe to put in an <img>, else None.

    The address comes from the provider's reply, which the person controls in
    part, so it is checked like any input: https only, one of AVATAR_HOSTS, no
    user:password@ part, no port, plain visible ASCII, a sane length. A value
    that fails is dropped (the page shows the initial); sign-in still works.
    """
    if not isinstance(value, str) or not 0 < len(value) <= AVATAR_MAX:
        return None
    if any(not "!" <= ch <= "~" or ch in "\\\"'<>`" for ch in value):
        return None
    try:
        url = urllib.parse.urlsplit(value)
        port = url.port
    except ValueError:
        return None
    if url.scheme != "https" or url.hostname not in AVATAR_HOSTS or port is not None or "@" in url.netloc:
        return None
    return value


def fetch_identity(p: Provider, access_token: str) -> tuple[str, str, str | None]:
    """(the provider's stable id for the person, a name to build a username
    from, their picture address or None).

    Why ask the userinfo endpoint instead of reading Google's ID token: an ID
    token is only trustworthy after its signature, issuer, audience and expiry
    have all been checked, and half-checking it is worse than not using it.
    Asking the provider directly over TLS needs no such code.

    The id (`sub` for Google, the numeric `id` for GitHub) never changes. A
    GitHub login name or an email CAN change hands, which is why neither is
    used to find the account.
    """
    try:
        info = _request(p.endpoints.userinfo, bearer=access_token)
    except OAuthError as e:
        raise OAuthError(f"profile request failed ({e})") from None
    if p.name == "github":
        subject, hint, picture = info.get("id"), info.get("login"), info.get("avatar_url")
    else:
        subject, hint, picture = info.get("sub"), info.get("name") or info.get("given_name"), info.get("picture")
    # bool is an int in Python: {"id": true} must not become the subject "True".
    if isinstance(subject, bool) or not isinstance(subject, (int, str)) or not str(subject).strip() or len(str(subject)) > 255:
        raise OAuthError("profile request failed (no user id in the reply)")
    return str(subject), hint if isinstance(hint, str) else "", picture_url(picture)


# --- usernames for provider accounts ----------------------------------------------
def username_base(hint: str, provider: str) -> str:
    """Turn a provider's login or display name into something that passes
    auth.valid_username: "Asha Rao" -> "asha-rao", "José" -> "jose"."""
    text = unicodedata.normalize("NFKD", hint).encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9_-]+", "-", text).strip("-_")[:32].rstrip("-_")
    # Too short or empty (a name in a script with no ASCII form): fall back to
    # a neutral name. The numeric suffix below keeps it unique.
    return text if auth.valid_username(text) else f"{provider}-user"


def username_candidates(hint: str, provider: str):
    """base, base-2, base-3, ... each within the 32-character limit."""
    base = username_base(hint, provider)
    yield base
    for n in range(2, 1000):
        suffix = f"-{n}"
        yield base[:32 - len(suffix)] + suffix
    while True:                              # a thousand collisions: stop counting, use random digits
        suffix = f"-{secrets.randbelow(10 ** 9)}"
        yield base[:32 - len(suffix)] + suffix


# --- keeping codes out of the access log --------------------------------------------
class RedactQuery(logging.Filter):
    """Blank the query string of /api/auth/ lines in uvicorn's access log.

    The callback URL carries the one-time code and the state. Both are dead
    within seconds, but log files get copied around, and "no credential in
    logs" is easier to keep as a rule with no exceptions.
    """
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # uvicorn's access record: (client address, method, path with query, http version, status)
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            path, sep, _query = args[2].partition("?")
            if sep and path.startswith("/api/auth/"):
                record.args = (*args[:2], path + "?[redacted]", *args[3:])
        return True
