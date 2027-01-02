"""A faked Neon Auth server for `respx`, shaped by what `scripts/neon_auth_check.py` recorded
against the `dev` branch (`.docs/neon-auth-plan.md`, section 9).

It keeps accounts, codes and sessions in memory and answers the Better Auth endpoints
`app.identity.Neon` calls, with Neon's status codes, error codes and cookies: the session in
`__Secure-neon-auth.session_token` (a URL-encoded `<token>.<signature>`), a JWT in
`set-auth-jwt` on `get-session`, the Google challenge under both of Neon's names,
`delete-user` answering 404, and `update-user` as Better Auth's source has it (not recorded
on `dev`). It also serves the key set, so the JWTs it signs pass `app.auth.verify_token`.
Every code is `CODE`. Set `down` to make every call answer 503.
"""

import base64
import json
import secrets
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx
import jwt
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import auth
from app.identity import NEON_CHALLENGES, NEON_SESSION
from app.settings import get_settings

CODE = "246810"
SESSION_SECONDS = 7 * 24 * 3600


@dataclass
class Account:
    id: str
    email: str
    name: str
    password: str | None
    verified: bool


@dataclass
class FakeNeon:
    base: str = field(default_factory=lambda: get_settings().neon_auth_url.rstrip("/"))
    key: Ed25519PrivateKey = field(default_factory=Ed25519PrivateKey.generate)
    kid: str = "fake-neon-1"
    accounts: dict[str, Account] = field(default_factory=dict)
    codes: dict[tuple[str, str], int] = field(default_factory=dict)  # wrong tries so far
    sessions: dict[str, tuple[str, float]] = field(default_factory=dict)  # cookie -> user, exp
    verifiers: dict[str, str] = field(default_factory=dict)  # verifier -> challenge
    requests: list[httpx.Request] = field(default_factory=list)
    down: bool = False
    delete_enabled: bool = False
    renew: bool = False  # answer get-session with the cookie sent again, as on renewal
    bad_jwt: bool = False  # answer get-session with a `set-auth-jwt` that isn't a JWT

    def add(
        self, email: str, password: str | None = "correct horse", *, verified: bool = True
    ) -> Account:
        account = Account(str(uuid.uuid4()), email, email.split("@")[0], password, verified)
        self.accounts[email] = account
        return account

    def jwks(self) -> dict[str, list[dict[str, str]]]:
        raw = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        x = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        return {"keys": [{"kty": "OKP", "crv": "Ed25519", "x": x, "kid": self.kid, "alg": "EdDSA"}]}

    def mint(self, account: Account) -> str:
        issuer = auth.neon_issuer()
        now = int(time.time())
        claims = {
            "iss": issuer,
            "aud": issuer,
            "sub": account.id,
            "id": account.id,
            "email": account.email,
            "emailVerified": account.verified,
            "name": account.name,
            "iat": now,
            "exp": now + 900,
        }
        return jwt.encode(claims, self.key, algorithm="EdDSA", headers={"kid": self.kid})

    def open(self, account: Account) -> str:
        token = secrets.token_urlsafe(24)
        cookie = token + "." + quote(base64.b64encode(secrets.token_bytes(24)).decode(), safe="")
        self.sessions[cookie] = (account.id, time.time() + SESSION_SECONDS)
        return cookie

    def paths(self) -> list[str]:
        return [
            r.url.path.removeprefix(httpx.URL(self.base).path).lstrip("/") for r in self.requests
        ]

    @staticmethod
    def _error(status: int, code: str) -> httpx.Response:
        return httpx.Response(status, json={"message": code.lower(), "code": code})

    def _session_cookie(self, cookie: str) -> str:
        return (
            f"{NEON_SESSION}={cookie}; Max-Age={SESSION_SECONDS}; Path=/; HttpOnly; Secure; "
            "SameSite=None; Partitioned"
        )

    def _signed_in(self, account: Account, body: dict[str, object]) -> httpx.Response:
        cookie = self.open(account)
        return httpx.Response(
            200,
            json={**body, "token": cookie.split(".")[0], "user": {"id": account.id}},
            headers={"set-cookie": self._session_cookie(cookie)},
        )

    def _cookie(self, request: httpx.Request, name: str) -> str | None:
        for part in str(request.headers.get("cookie", "")).split(";"):
            key, _, value = part.strip().partition("=")
            if key == name:
                return str(value)
        return None

    def _check_code(self, kind: str, email: str, otp: str) -> httpx.Response | None:
        if (kind, email) not in self.codes:
            return self._error(400, "INVALID_OTP")
        if otp != CODE:
            self.codes[(kind, email)] += 1
            if self.codes[(kind, email)] > 3:
                del self.codes[(kind, email)]
                return self._error(403, "TOO_MANY_ATTEMPTS")
            return self._error(400, "INVALID_OTP")
        del self.codes[(kind, email)]
        return None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            return httpx.Response(503, text="upstream unavailable")
        path = request.url.path.removeprefix(httpx.URL(self.base).path).lstrip("/")
        if path == ".well-known/jwks.json":
            return httpx.Response(200, json=self.jwks())
        if request.headers.get("origin") != auth.origin(get_settings().app_url):
            return self._error(403, "INVALID_ORIGIN")
        body: dict[str, str] = json.loads(request.content) if request.content else {}
        email = str(body.get("email", "")).lower()
        account = self.accounts.get(email)
        match (request.method, path):
            case ("POST", "sign-up/email"):
                if account is None:
                    self.accounts[email] = Account(
                        str(uuid.uuid4()), email, body["name"], body["password"], False
                    )
                    self.codes[("email-verification", email)] = 0
                return httpx.Response(200, json={"token": None, "user": {"id": str(uuid.uuid4())}})
            case ("POST", "sign-in/email"):
                if account is None or account.password != body["password"]:
                    return self._error(401, "INVALID_EMAIL_OR_PASSWORD")
                if not account.verified:
                    return self._error(403, "EMAIL_NOT_VERIFIED")
                return self._signed_in(account, {"redirect": False})
            case ("POST", "email-otp/send-verification-otp"):
                self.codes[(body["type"], email)] = 0
                return httpx.Response(200, json={"success": True})
            case ("POST", "email-otp/verify-email"):
                refused = self._check_code("email-verification", email, body["otp"])
                if refused is not None or account is None:
                    return refused or self._error(400, "INVALID_OTP")
                account.verified = True
                return self._signed_in(account, {"status": True})
            case ("POST", "sign-in/email-otp"):
                refused = self._check_code("sign-in", email, body["otp"])
                if refused is not None:
                    return refused
                if account is None:
                    account = Account(str(uuid.uuid4()), email, email.split("@")[0], None, True)
                    self.accounts[email] = account
                # An account that never entered its sign-up code is verified now, and keeps
                # the password that sign-up set (Better Auth's `sign-in/email-otp`).
                account.verified = True
                return self._signed_in(account, {})
            case ("POST", "email-otp/reset-password"):
                refused = self._check_code("forget-password", email, body["otp"])
                if refused is not None or account is None:
                    return refused or self._error(400, "INVALID_OTP")
                account.password = body["password"]
                for cookie, (user_id, _) in list(self.sessions.items()):
                    if user_id == account.id:
                        del self.sessions[cookie]
                return httpx.Response(200, json={"success": True})
            case ("GET", "get-session"):
                verifier = request.url.params.get("neon_auth_session_verifier")
                if verifier is not None:
                    challenge = self.verifiers.pop(verifier, None)
                    sent = [self._cookie(request, n) for n in NEON_CHALLENGES]
                    if challenge is None:  # as recorded on `dev` by `make neon-check`
                        return self._error(400, "VERIFICATION_NOT_FOUND")
                    if challenge not in sent:
                        return httpx.Response(
                            200, content=b"null", headers={"content-type": "application/json"}
                        )
                    google = self.accounts.get("google@example.com") or self.add(
                        "google@example.com", None
                    )
                    return self._signed_in(google, {"session": {}})
                found = self._live(request)
                if found is None:
                    return httpx.Response(
                        200, content=b"null", headers={"content-type": "application/json"}
                    )
                cookie, owner = found
                headers = {"set-auth-jwt": "not-a-jwt" if self.bad_jwt else self.mint(owner)}
                if self.renew:
                    headers["set-cookie"] = self._session_cookie(cookie)
                expires = time.strftime(
                    "%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(self.sessions[cookie][1])
                )
                return httpx.Response(
                    200,
                    json={"session": {"expiresAt": expires, "userId": owner.id}, "user": {}},
                    headers=headers,
                )
            case ("GET", "token"):
                found = self._live(request)
                if found is None:
                    return self._error(401, "UNAUTHORIZED")
                return httpx.Response(200, json={"token": self.mint(found[1])})
            case ("POST", "sign-out"):
                ended = self._cookie(request, NEON_SESSION)
                self.sessions.pop(ended or "", None)
                return httpx.Response(200, json={"success": True})
            case ("POST", "sign-in/social"):
                challenge = secrets.token_urlsafe(16)
                verifier = secrets.token_urlsafe(16)
                self.verifiers[verifier] = challenge
                url = f"{self.base}/sign-in/social/init?token={secrets.token_urlsafe(8)}"
                cookies = [
                    f"{name}={challenge}; Max-Age=600; Path=/; HttpOnly; Secure; SameSite=None"
                    for name in NEON_CHALLENGES
                ]
                return httpx.Response(
                    200,
                    json={"url": url, "redirect": True},
                    headers=[("set-cookie", c) for c in cookies],
                )
            case ("POST", "update-user"):
                # Better Auth's `update-user`: the session's account, `name` or `image` only,
                # `{"status": true}`, and the session cookie set again.
                found = self._live(request)
                if found is None:
                    return self._error(401, "UNAUTHORIZED")
                if "email" in body:
                    return self._error(400, "EMAIL_CAN_NOT_BE_UPDATED")
                if "name" not in body:
                    return httpx.Response(400, json={"message": "No fields to update"})
                found[1].name = body["name"]
                return httpx.Response(
                    200,
                    json={"status": True},
                    headers={"set-cookie": self._session_cookie(found[0])},
                )
            case ("POST", "delete-user"):
                if not self.delete_enabled:
                    return httpx.Response(404)
                found = self._live(request)
                if found is None:
                    return self._error(401, "UNAUTHORIZED")
                del self.accounts[found[1].email]
                return httpx.Response(200, json={"success": True})
        return httpx.Response(404)

    def _live(self, request: httpx.Request) -> tuple[str, Account] | None:
        cookie = self._cookie(request, NEON_SESSION)
        if cookie is None or cookie not in self.sessions:
            return None
        user_id, expires = self.sessions[cookie]
        owner = next((a for a in self.accounts.values() if a.id == user_id), None)
        if owner is None or expires < time.time():
            return None
        return cookie, owner

    def mount(self, mock: respx.MockRouter) -> None:
        mock.route(url__startswith=self.base).mock(side_effect=self)
