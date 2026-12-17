"""Notifications to the phone: readable only by it, and only where it asked.

No test here reaches a network: ``post`` is always replaced.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import stat
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

import tradeit.api.app as app_module
from tradeit import webpush
from tradeit.storage.tables import Base
from tradeit.webpush import MAX_DEVICES, PhoneBook, SentLog, Subscription, encrypt, notify, sent_id

SECRET = "the-address-part-nobody-may-see"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Phone:
    """A browser's half: it makes the keys and can read what was sealed to them."""

    def __init__(self, host: str = "fcm.googleapis.com", path: str = SECRET) -> None:
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"
        self.body = {
            "endpoint": f"https://{host}/fcm/send/{path}",
            "keys": {
                "p256dh": b64(webpush._point(self.private.public_key())),
                "auth": b64(self.auth),
            },
        }

    @property
    def subscription(self) -> Subscription:
        return webpush.valid_subscription(self.body)

    def read(self, sealed: bytes) -> dict[str, Any]:
        salt, size = sealed[:16], sealed[20]
        sender = sealed[21 : 21 + size]
        theirs = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender)
        key, nonce = webpush._content_keys(
            self.private.exchange(ec.ECDH(), theirs),
            self.auth,
            webpush._point(self.private.public_key()),
            sender,
            salt,
        )
        plain = AESGCM(key).decrypt(nonce, sealed[21 + size :], None)
        assert plain[-1:] == b"\x02"
        opened: dict[str, Any] = json.loads(plain[:-1])
        return opened


class Service:
    """Stands in for the push service, answering with ``status``."""

    def __init__(self, status: int = 201) -> None:
        self.status = status
        self.got: list[tuple[str, bytes, dict[str, str]]] = []

    def __call__(self, url: str, body: bytes, headers: dict[str, str]) -> int:
        self.got.append((url, body, headers))
        return self.status


def test_the_encryption_is_the_standards_own_worked_example() -> None:
    """RFC 8291 section 5 and appendix A, read from rfc-editor.org 2026-12-16."""
    sender = ec.derive_private_key(
        int.from_bytes(unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
        ec.SECP256R1(),
    )
    phone = Subscription(
        "https://push.example.net/push/JzLQ3raZJfFBR0aqvOMsLrt54w4rJUsV",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg",
    )
    sealed = encrypt(
        b"When I grow up, I want to be a watermelon",
        phone,
        salt=unb64("DGv6ra1nlYgDCS1FRnbzlw"),
        sender=sender,
    )
    assert b64(sealed) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"
        "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
        "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


def test_only_the_phone_can_read_it_and_the_sender_proves_who_it_is(tmp_path: Path) -> None:
    phone, service, book = Phone(), Service(), PhoneBook(tmp_path / "phones.json")
    book.add(phone.subscription)
    assert notify(book, "TradeIt", "down 0.5%", post=service).accepted == 1
    url, sealed, headers = service.got[0]
    assert url == phone.body["endpoint"]
    assert b"0.5%" not in sealed
    assert phone.read(sealed) == {"title": "TradeIt", "body": "down 0.5%"}

    token, key = headers["Authorization"].removeprefix("vapid t=").split(", k=")
    assert key == book.public_key()
    signed, _, signature = token.rpartition(".")
    raw = unb64(signature)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(key)).verify(
        der, signed.encode(), ec.ECDSA(hashes.SHA256())
    )
    claims = json.loads(unb64(signed.split(".")[1]))
    assert claims["aud"] == "https://fcm.googleapis.com"
    # No contact detail of the owner's, and not the project's name.
    assert claims["sub"] == "mailto:push@example.com"


def test_a_long_night_fits_and_keeps_its_first_lines(tmp_path: Path) -> None:
    phone, service, book = Phone(), Service(), PhoneBook(tmp_path / "phones.json")
    book.add(phone.subscription)
    body = "\n".join(["Swing portfolio: flat."] + ["é" * 90] * 60)
    notify(book, "TradeIt", body, post=service)
    sealed = service.got[0][1]
    assert len(sealed) <= 4096
    said = phone.read(sealed)["body"]
    assert said.startswith("Swing portfolio: flat.\n")
    assert said.endswith("\nMore in TradeIt.")


@pytest.mark.parametrize("status", [404, 410])
def test_a_phone_that_withdrew_is_forgotten(tmp_path: Path, status: int) -> None:
    book = PhoneBook(tmp_path / "phones.json")
    book.add(Phone().subscription)
    sent = notify(book, "t", "b", post=Service(status))
    assert (sent.accepted, sent.gone, sent.failed) == (0, 1, ())
    assert book.devices() == []


def test_a_refusal_that_may_be_ours_forgets_nobody(tmp_path: Path) -> None:
    """Mutant: drop on any 4xx. Caught: one bad night would switch the phone off."""
    book = PhoneBook(tmp_path / "phones.json")
    book.add(Phone().subscription)
    assert notify(book, "t", "b", post=Service(403)).failed == ("refused with 403",)
    assert len(book.devices()) == 1


def test_the_signing_key_outlives_every_change_and_the_file_is_private(tmp_path: Path) -> None:
    """Mutant: a key per run. Caught: the phone agreed to hear only the first."""
    path = tmp_path / "phones.json"
    first = PhoneBook(path).public_key()
    phone = Phone().subscription
    PhoneBook(path).add(phone)
    PhoneBook(path).remove(phone.endpoint)
    assert PhoneBook(path).public_key() == first
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_repeat_is_one_device_and_there_is_a_limit(tmp_path: Path) -> None:
    book = PhoneBook(tmp_path / "phones.json")
    phone = Phone().subscription
    book.add(phone)
    book.add(phone)
    assert len(book.devices()) == 1
    for n in range(MAX_DEVICES - 1):
        book.add(Phone(path=str(n)).subscription)
    with pytest.raises(ValueError, match="already on"):
        book.add(Phone(path="one more").subscription)


def test_an_address_is_not_in_its_own_description() -> None:
    assert SECRET not in repr(Phone().subscription)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/x",
        "https://evil.example/x",
        "https://fcm.googleapis.com.evil.example/x",
        "https://evilnotify.windows.com.example/x",
        "https://fcm.googleapis.com:8443/x",
        "https://user@fcm.googleapis.com/x",
        "https://127.0.0.1/x",
    ],
)
def test_only_a_real_push_service_is_accepted(endpoint: str) -> None:
    """Otherwise the route is a way to make this machine post anywhere."""
    with pytest.raises(ValueError, match="notification service") as refused:
        webpush.valid_subscription({**Phone().body, "endpoint": endpoint})
    assert endpoint not in str(refused.value)


# --- the routes --------------------------------------------------------------

HOME = "https://mac.tail0.ts.net"


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    service = Service()

    def told(*args: Any, **kwargs: Any) -> webpush.Delivery:
        return notify(*args, **kwargs, post=service)

    monkeypatch.setattr(app_module, "notify", told)
    return service


def _client(tmp_path: Path, phones: Path | None, base: str = HOME) -> TestClient:
    record = tmp_path / "r.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    app = app_module.create_app(f"sqlite:///{record}", notifications=phones)
    return TestClient(app, base_url=base, headers={"origin": base})


def test_turning_it_on_sends_the_first_one_and_off_forgets(
    tmp_path: Path, service: Service
) -> None:
    path = tmp_path / "phones.json"
    client, phone = _client(tmp_path, path), Phone()
    assert client.get("/notifications").json()["devices"] == 0
    assert client.post("/notifications/on", json=phone.body).json() == {"on": True}
    assert phone.read(service.got[0][1])["title"] == "TradeIt notifications are on"
    state = client.get("/notifications").json()
    assert state == {"devices": 1, "public_key": PhoneBook(path).public_key()}
    off = client.post("/notifications/off", json={"endpoint": phone.body["endpoint"]})
    assert off.json() == {"on": False}
    assert PhoneBook(path).devices() == []


def test_a_first_notification_refused_is_not_called_on(tmp_path: Path, service: Service) -> None:
    """The iMessage said accepted for a phone that could not receive one."""
    service.status = 403
    path = tmp_path / "phones.json"
    refused = _client(tmp_path, path).post("/notifications/on", json=Phone().body)
    assert refused.status_code == 502
    assert SECRET not in refused.text
    assert PhoneBook(path).devices() == []


@pytest.mark.parametrize(
    ("base", "origin"),
    [
        (HOME, "https://evil.example"),
        (HOME, None),
        # A site that pointed its own name at this machine agrees with itself.
        ("http://evil.example:8715", "http://evil.example:8715"),
    ],
)
def test_another_site_cannot_add_itself(
    tmp_path: Path, service: Service, base: str, origin: str | None
) -> None:
    """It would be sent this portfolio every night."""
    path = tmp_path / "phones.json"
    client = _client(tmp_path, path, base)
    if origin is None:
        del client.headers["origin"]
    else:
        client.headers["origin"] = origin
    assert client.post("/notifications/on", json=Phone().body).status_code == 403
    assert service.got == [] and not path.exists()


def test_a_copy_without_it_says_so_and_writes_nothing(tmp_path: Path, service: Service) -> None:
    client = _client(tmp_path, None)
    assert client.get("/notifications").status_code == 501
    assert client.post("/notifications/on", json=Phone().body).status_code == 501


def test_the_page_a_tap_opens_has_the_whole_text_that_was_sent(tmp_path: Path) -> None:
    """The phone was sent a shortened one; the page must not be."""
    at = dt.datetime(2026, 12, 17, 3, 15, 9, tzinfo=dt.UTC)
    path, phone, push = tmp_path / "phones.json", Phone(), Service()
    PhoneBook(path).add(phone.subscription)
    long = "\n".join(["Swing portfolio: flat."] + ["news " * 18] * 60)
    notify(PhoneBook(path), "TradeIt", long, opens=sent_id(at), post=push)
    SentLog(path).add("Older", "x", at - dt.timedelta(days=1))
    SentLog(path).add("TradeIt", long, at)

    opened = phone.read(push.got[0][1])
    assert len(opened["body"]) < len(long)
    got = _client(tmp_path, path).get("/notifications/sent").json()
    assert got["total"] == 2
    assert got["items"][0] == {
        "id": opened["opens"],
        "at": at.isoformat(),
        "title": "TradeIt",
        "body": long,
    }
    assert got["items"][1]["title"] == "Older"
    assert SentLog(path).newest(1)[0] == got["items"][:1]


def test_with_none_sent_the_page_is_empty_and_without_setup_it_says_so(tmp_path: Path) -> None:
    client = _client(tmp_path, tmp_path / "phones.json")
    assert client.get("/notifications/sent").json() == {"items": [], "total": 0}
    assert _client(tmp_path, None).get("/notifications/sent").status_code == 501
