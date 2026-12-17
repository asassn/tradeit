"""Notifications to the owner's own phone, encrypted end to end.

The phone's browser hands over an address at its maker's push service and two
keys. A message is encrypted to those keys here (RFC 8291) and posted to that
address signed with this machine's own key (RFC 8292). **The push service
carries it and cannot read it**; it sees a size and a time.

Written out rather than taken from ``pywebpush``, which brings two more HTTP
clients for what is sixty lines over ``cryptography``. The encryption is checked
against the standard's own worked example.

**An address is a capability.** Whoever holds one can be sent this portfolio's
summary, so addresses are never printed or logged, the file holding them is
readable by the owner alone, and only the push services of real browsers are
accepted (`PUSH_HOSTS`): the route that stores one must not become a way to make
this machine post to anywhere.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

__all__ = [
    "MAX_DEVICES",
    "Delivery",
    "PhoneBook",
    "SentLog",
    "Subscription",
    "encrypt",
    "notify",
    "valid_subscription",
]

#: Chrome and the browsers built on it, Firefox, Edge on Windows, Safari.
PUSH_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    ".notify.windows.com",
    "web.push.apple.com",
)
#: One person's devices. A bound, so a fault cannot grow the file for ever.
MAX_DEVICES = 5
#: How long the push service holds a message for a phone that is switched off.
KEEP_FOR = dt.timedelta(days=3)
#: Push services refuse a body over 4,096 bytes. Left well short of it.
MAX_TEXT = 3_000
_RECORD = 4096


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


@dataclass(frozen=True, slots=True)
class Subscription:
    """One browser's address and keys. ``repr`` hides all three."""

    endpoint: str
    p256dh: str
    auth: str

    def __repr__(self) -> str:
        return "Subscription(hidden)"


def valid_subscription(body: dict[str, Any]) -> Subscription:
    """What a browser sent, checked. Raises ``ValueError`` without echoing it."""
    endpoint, keys = body.get("endpoint"), body.get("keys")
    if not isinstance(endpoint, str) or not isinstance(keys, dict) or len(endpoint) > 1024:
        raise ValueError("not a browser's notification address")
    parts = urlsplit(endpoint)
    host = parts.hostname or ""
    known = any(host == h or (h.startswith(".") and host.endswith(h)) for h in PUSH_HOSTS)
    if parts.scheme != "https" or not known or parts.netloc != host:
        raise ValueError("this browser's notification service is not one TradeIt sends to")
    p256dh, auth = keys.get("p256dh"), keys.get("auth")
    if not isinstance(p256dh, str) or not isinstance(auth, str):
        raise ValueError("not a browser's notification keys")
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(p256dh))
        if len(_unb64(auth)) != 16:
            raise ValueError
    except ValueError:
        raise ValueError("not a browser's notification keys") from None
    return Subscription(endpoint, p256dh, auth)


def _hkdf(salt: bytes, secret: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def _content_keys(
    shared: bytes, auth: bytes, ua: bytes, sender: bytes, salt: bytes
) -> tuple[bytes, bytes]:
    secret = _hkdf(auth, shared, b"WebPush: info\0" + ua + sender, 32)
    return (
        _hkdf(salt, secret, b"Content-Encoding: aes128gcm\0", 16),
        _hkdf(salt, secret, b"Content-Encoding: nonce\0", 12),
    )


def encrypt(
    message: bytes,
    to: Subscription,
    *,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """RFC 8291, one record. ``salt`` and ``sender`` are fresh unless a test fixes them."""
    salt = salt or os.urandom(16)
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    ua = _unb64(to.p256dh)
    theirs = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua)
    ours = _point(sender.public_key())
    key, nonce = _content_keys(sender.exchange(ec.ECDH(), theirs), _unb64(to.auth), ua, ours, salt)
    sealed = AESGCM(key).encrypt(nonce, message + b"\x02", None)
    return salt + _RECORD.to_bytes(4, "big") + bytes([len(ours)]) + ours + sealed


def _authorization(endpoint: str, key: ec.EllipticCurvePrivateKey, now: dt.datetime) -> str:
    """RFC 8292: proof the message comes from whoever the phone agreed to hear."""
    parts = urlsplit(endpoint)
    claims = {
        "aud": f"{parts.scheme}://{parts.netloc}",
        "exp": int((now + dt.timedelta(hours=12)).timestamp()),
        # The standard wants a contact. The owner's address is not given to a
        # push service, and nor is the project's name.
        "sub": "mailto:push@example.com",
    }
    head = {"typ": "JWT", "alg": "ES256"}
    signed = ".".join(_b64(json.dumps(p, separators=(",", ":")).encode()) for p in (head, claims))
    r, s = decode_dss_signature(key.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
    signature = _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={signed}.{signature}, k={_b64(_point(key.public_key()))}"


class PhoneBook:
    """This machine's signing key and the browsers that asked to be told.

    One small file, mode 600, outside the repository. A file and not a table:
    the stores this service reads are opened read-only, and it should stay so.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"key": None, "devices": []}
        held: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
        return held

    def _write(self, held: dict[str, Any]) -> None:
        part = self.path.with_suffix(".tmp")
        part.unlink(missing_ok=True)
        # Created 600, never created and then narrowed.
        with os.fdopen(os.open(part, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
            json.dump(held, out)
        part.replace(self.path)

    def key(self) -> ec.EllipticCurvePrivateKey:
        """The signing key, made once. A new one would silence every phone."""
        held = self._read()
        if held["key"] is None:
            made = ec.generate_private_key(ec.SECP256R1())
            held["key"] = made.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode("ascii")
            self._write(held)
            return made
        loaded = serialization.load_pem_private_key(held["key"].encode("ascii"), None)
        assert isinstance(loaded, ec.EllipticCurvePrivateKey)
        return loaded

    def public_key(self) -> str:
        return _b64(_point(self.key().public_key()))

    def devices(self) -> list[Subscription]:
        return [Subscription(**d) for d in self._read()["devices"]]

    def add(self, device: Subscription) -> None:
        self.key()
        kept = [d for d in self._read()["devices"] if d["endpoint"] != device.endpoint]
        if len(kept) >= MAX_DEVICES:
            raise ValueError(f"notifications are already on for {MAX_DEVICES} browsers")
        new = {"endpoint": device.endpoint, "p256dh": device.p256dh, "auth": device.auth}
        self._write({**self._read(), "devices": [*kept, new]})

    def remove(self, endpoint: str) -> None:
        held = self._read()
        kept = [d for d in held["devices"] if d["endpoint"] != endpoint]
        if len(kept) != len(held["devices"]):
            self._write({**held, "devices": kept})


class SentLog:
    """Every nightly notification sent, in full, for the page a tap opens.

    A phone shows the first few lines and forgets them once tapped, so the whole
    text has to be somewhere. One JSON line each, beside the file of browsers.
    **What was sent, kept as sent**: rebuilding one from tonight's records would
    show a figure the notification never said.
    """

    def __init__(self, phones: Path) -> None:
        self.path = phones.with_name("nightly_notifications_sent.jsonl")

    def add(self, title: str, body: str, at: dt.datetime) -> None:
        line = {"id": sent_id(at), "at": at.isoformat(), "title": title, "body": body}
        with self.path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(line, ensure_ascii=False) + "\n")

    def newest(self, most: int) -> tuple[list[dict[str, str]], int]:
        """``(the newest first, how many there are in all)``."""
        if not self.path.exists():
            return [], 0
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in reversed(lines[-most:])], len(lines)


def sent_id(at: dt.datetime) -> str:
    """What a notification and its page agree to call one: the second it was sent."""
    return at.astimezone(dt.UTC).strftime("%Y%m%dT%H%M%SZ")


@dataclass(frozen=True, slots=True)
class Delivery:
    """How many push services accepted it. Accepted is not seen."""

    accepted: int
    gone: int
    failed: tuple[str, ...]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The address was checked; one it redirects to was not."""

    def redirect_request(self, *_: Any, **__: Any) -> None:
        return None


def _post(url: str, body: bytes, headers: dict[str, str]) -> int:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=30) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return exc.code


def _fitted(body: str) -> str:
    """Whole lines from the top, so a news-heavy night loses its tail, not its figures."""
    lines = body.split("\n")
    if len(body.encode()) <= MAX_TEXT:
        return body
    while len(lines) > 1 and len("\n".join(lines).encode()) > MAX_TEXT:
        lines.pop()
    short = "\n".join(lines).encode()[:MAX_TEXT].decode(errors="ignore")
    return short + "\nMore in TradeIt."


def notify(
    book: PhoneBook,
    title: str,
    body: str,
    *,
    only: Subscription | None = None,
    opens: str | None = None,
    post: Callable[[str, bytes, dict[str, str]], int] = _post,
    now: dt.datetime | None = None,
) -> Delivery:
    """Send one notification to every browser that asked, or to ``only`` one.

    ``opens`` is the `sent_id` a tap should show in full.

    A browser whose push service says it is gone (404 or 410: permission
    withdrawn, or the browser removed) is dropped. Any other refusal is kept and
    reported, because it may be ours.
    """
    moment = now or dt.datetime.now(dt.UTC)
    said = {"title": title, "body": _fitted(body)} | ({"opens": opens} if opens else {})
    message = json.dumps(said, ensure_ascii=False).encode()
    key = book.key()
    accepted = gone = 0
    failed: list[str] = []
    for device in [only] if only is not None else book.devices():
        try:
            status = post(
                device.endpoint,
                encrypt(message, device),
                {
                    "Authorization": _authorization(device.endpoint, key, moment),
                    "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream",
                    "TTL": str(int(KEEP_FOR.total_seconds())),
                    # Otherwise a phone lying still holds it until it is next used.
                    "Urgency": "high",
                },
            )
        except OSError as exc:
            # The kind of failure only: the exception's words may hold the address.
            failed.append(type(exc).__name__)
            continue
        if 200 <= status < 300:
            accepted += 1
        elif status in (404, 410):
            book.remove(device.endpoint)
            gone += 1
        else:
            failed.append(f"refused with {status}")
    return Delivery(accepted, gone, tuple(failed))
