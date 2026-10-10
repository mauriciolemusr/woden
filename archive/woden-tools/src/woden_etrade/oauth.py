"""OAuth 1.0a out-of-band flow: request token, authorize URL, access token, renew.

Lane 2 (browser login) calls these three functions:

    get_request_token() -> (request_token, request_secret, authorize_url)
    exchange_verifier(request_token, request_secret, verifier) -> StoredToken
    renew() -> StoredToken

The authorize URL holds the consumer key and the request token. Print it only
where the login step needs it. See tokens.py for the token model.
"""

from urllib.parse import urlencode

from . import config, secrets, tokens
from .deadline import Deadline
from .errors import ApiError, Unauthorized, UsageError
from .http import Client, parse_form


def authorize_url(consumer_key: str, request_token: str) -> str:
    return f"{config.AUTHORIZE_URL}?{urlencode({'key': consumer_key, 'token': request_token})}"


def get_request_token(deadline: Deadline | None = None) -> tuple[str, str, str]:
    with Client(deadline) as client:
        try:
            reply = client._request("GET", "/oauth/request_token", callback="oob", expect="text")
        except Unauthorized:
            raise ApiError("E*TRADE rejected the consumer key") from None
        fields = parse_form(reply)
        token, secret = fields.get("oauth_token"), fields.get("oauth_token_secret")
        if not token or not secret:
            raise ApiError("request token reply is missing fields")
        secrets.register(token, secret)
        return token, secret, authorize_url(client.consumer()[0], token)


def exchange_verifier(
    request_token: str,
    request_secret: str,
    verifier: str,
    deadline: Deadline | None = None,
) -> tokens.StoredToken:
    verifier = (verifier or "").strip()
    if not verifier:
        raise UsageError("verifier is empty")
    secrets.register(request_token, request_secret, verifier)
    with Client(deadline) as client:
        try:
            reply = client._request(
                "GET",
                "/oauth/access_token",
                token=request_token,
                token_secret=request_secret,
                verifier=verifier,
                expect="text",
            )
        except Unauthorized:
            raise ApiError("E*TRADE rejected the verifier") from None
        fields = parse_form(reply)
        token, secret = fields.get("oauth_token"), fields.get("oauth_token_secret")
        if not token or not secret:
            raise ApiError("access token reply is missing fields")
        stored = tokens.new_token(token, secret)
        tokens.save(stored)
        return stored


def renew(deadline: Deadline | None = None) -> tokens.StoredToken:
    with Client(deadline) as client:
        return client.renew()
