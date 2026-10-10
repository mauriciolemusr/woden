"""OAuth 1.0a HMAC-SHA1 signing. Returns an Authorization header only.

The header carries the signature, so it is a secret: never log or print it.
"""

from oauthlib.oauth1 import SIGNATURE_HMAC_SHA1, SIGNATURE_TYPE_AUTH_HEADER, Client


def sign_headers(
    url: str,
    *,
    consumer_key: str,
    consumer_secret: str,
    token: str | None = None,
    token_secret: str | None = None,
    callback: str | None = None,
    verifier: str | None = None,
    nonce: str | None = None,
    timestamp: str | None = None,
    accept: str = "application/json",
) -> dict[str, str]:
    client = Client(
        consumer_key,
        client_secret=consumer_secret,
        resource_owner_key=token or None,
        resource_owner_secret=token_secret or None,
        callback_uri=callback,
        verifier=verifier,
        signature_method=SIGNATURE_HMAC_SHA1,
        signature_type=SIGNATURE_TYPE_AUTH_HEADER,
        nonce=nonce,
        timestamp=timestamp,
    )
    _, headers, _ = client.sign(url, http_method="GET", headers={"Accept": accept})
    return dict(headers)
