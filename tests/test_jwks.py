"""Der Schlüssel der Plattform wird geholt (und nur im Speicher gehalten) — hier gegen eine Attrappe."""

from __future__ import annotations

import json

import httpx
import pytest

from app.keys import public_jwks
from app.verify import JwksCache, LaunchError, verify_launch
from .conftest import ISSUER, TARGET, mint_token
from app.state import seal


def plattform(settings):
    return settings.platform(ISSUER)


def attrappe(private_key, *, kid="plattform-1", status=200, aufrufe=None):
    body = json.dumps(public_jwks(private_key, kid)).encode()

    async def handler(request):
        if aufrufe is not None:
            aufrufe.append(str(request.url))
        return httpx.Response(status, content=body)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_schluessel_kommt_aus_der_menge(platform_key, settings):
    async with attrappe(platform_key) as client:
        cache = JwksCache(client=client)
        key = await cache.public_key(plattform(settings), "plattform-1")
    assert key.public_numbers().n == platform_key.public_key().public_numbers().n


async def test_nur_einmal_holen(platform_key, settings):
    aufrufe: list[str] = []
    async with attrappe(platform_key, aufrufe=aufrufe) as client:
        cache = JwksCache(client=client)
        await cache.public_key(plattform(settings), "plattform-1")
        await cache.public_key(plattform(settings), "plattform-1")
    assert len(aufrufe) == 1


async def test_unbekannte_kennung(platform_key, settings):
    async with attrappe(platform_key) as client:
        cache = JwksCache(client=client)
        await cache.public_key(plattform(settings), "plattform-1")
        with pytest.raises(LaunchError) as failure:
            await cache.public_key(plattform(settings), "gibtsnicht")
        assert failure.value.code == "unknown_key"


async def test_plattform_nicht_erreichbar(platform_key, settings):
    async with attrappe(platform_key, status=500) as client:
        with pytest.raises(LaunchError) as failure:
            await JwksCache(client=client).public_key(plattform(settings), "plattform-1")
        assert failure.value.code == "keys_unreachable"


async def test_durchlauf_ueber_die_attrappe(platform_key, settings):
    async with attrappe(platform_key) as client:
        cache = JwksCache(client=client)
        token = mint_token(platform_key)
        launch = await verify_launch(
            id_token=token,
            state=sealed_state(settings),
            settings=settings,
            keys=cache,
        )
    assert launch.mode == "learner" and launch.custom == {"link": "KODE-1"}
    assert TARGET.endswith("/lti/launch")


def sealed_state(settings):
    from app.state import open_sealed

    return open_sealed(settings.state_key, seal(key=settings.state_key, nonce="nonce-1", issuer=ISSUER, target=TARGET))
