"""OAuth 1.0a HMAC-SHA1 signing. Returns an Authorization header only.

The header carries the signature, so it is a secret: never log or print it.
"""

from oauthlib.oauth1 import SIGNATURE_HMAC_SHA1, SIGNATURE_TYPE_AUTH_HEADER, Client


class _Client(Client):
    """oauthlib client that can leave out oauth_version.

    E*TRADE's published test vector has no oauth_version. Real calls send
    oauth_version="1.0", the normal form.
    """

    include_version = True

    def get_oauth_params(self, request):
        params = super().get_oauth_params(request)
        if not self.include_version:
            params = [p for p in params if p[0] != "oauth_version"]
        return params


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
    include_version: bool = True,
    method: str = "GET",
) -> dict[str, str]:
    client = _Client(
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
    client.include_version = include_version
    # The HTTP method is part of the signature base string. A JSON body is not:
    # only URL + oauth params are signed, so no body goes to oauthlib.
    _, headers, _ = client.sign(url, http_method=method, headers={"Accept": accept})
    return dict(headers)
