from __future__ import annotations

from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import Settings
from app.verify import ANONYMOUS, LEARNER, TEACHER, LaunchError, StaticKeys, verify_launch

from .conftest import TEACHER_ROLE, mint_token, sealed


async def starten(platform_key, settings, keys, **kwargs):
    """Token minten und prüfen wie im echten Lauf."""
    token = mint_token(platform_key, **kwargs)
    return await verify_launch(id_token=token, state=sealed(settings), settings=settings, keys=keys)


async def test_lernende_bekommt_ein_pseudonym(platform_key, settings, keys):
    launch = await starten(platform_key, settings, keys)
    assert launch.mode == LEARNER
    assert len(launch.binding) == 64
    assert launch.context_id == "kurs-7"
    assert launch.resource_link_id == "link-9"
    assert launch.custom == {"link": "KODE-1"}


async def test_gleiche_person_gleiches_projekt_andere_nicht(platform_key, settings, keys):
    first = await starten(platform_key, settings, keys, subject="4711")
    again = await starten(platform_key, settings, keys, subject="4711")
    other = await starten(platform_key, settings, keys, subject="4712")
    assert first.binding == again.binding
    assert first.binding != other.binding


async def test_neues_schuljahr_neues_pseudonym(platform_key, settings, keys, monkeypatch):
    monkeypatch.setattr(Settings, "salt", lambda self, now=None: self.salts[2027])
    later = await starten(platform_key, settings, keys, subject="4711")
    monkeypatch.undo()
    before = await starten(platform_key, settings, keys, subject="4711")
    assert later.binding != before.binding


async def test_lehrkraft_und_anonym_bekommen_kein_projekt(platform_key, settings, keys):
    teacher = await starten(platform_key, settings, keys, subject="1", roles=[TEACHER_ROLE])
    assert teacher.mode == TEACHER and teacher.binding is None
    anonymous = await starten(platform_key, settings, keys, subject=None)
    assert anonymous.mode == ANONYMOUS and anonymous.binding is None


@pytest.mark.parametrize("status, kwargs", [
    (401, {"audience": "fremd"}),
    (401, {"minutes": -30}),
    (401, {"nonce": "falsch"}),
    (401, {"deployment": "anders"}),
    (401, {"azure": "fremd"}),
    (400, {"message_type": "LtiSubmissionReviewRequest"}),
    (400, {"version": "1.2.0"}),
    (400, {"target": "https://lti.opencoding.de/woanders"}),
])
async def test_abgelehnte_launches(platform_key, settings, keys, status, kwargs):
    with pytest.raises(LaunchError) as failure:
        await starten(platform_key, settings, keys, **kwargs)
    assert failure.value.status == status


async def test_unterschrift_eines_fremden_schluessels(platform_key, settings):
    foreign = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = mint_token(foreign)
    with pytest.raises(LaunchError) as failure:
        await verify_launch(id_token=token, state=sealed(settings), settings=settings,
                            keys=StaticKeys(platform_key.public_key()))
    assert failure.value.status == 401 and failure.value.code == "bad_token"


async def test_unbekannte_plattform(platform_key, settings, keys):
    token = mint_token(platform_key, issuer="https://andere.schule.de")
    with pytest.raises(LaunchError) as failure:
        await verify_launch(id_token=token, state=sealed(settings, issuer="https://andere.schule.de"),
                            settings=settings, keys=keys)
    assert failure.value.status == 400 and failure.value.code == "unknown_issuer"


def test_stichtag_31_07(settings):
    assert settings.school_year(datetime(2026, 7, 30, tzinfo=timezone.utc)) == 2025
    assert settings.school_year(datetime(2026, 7, 31, tzinfo=timezone.utc)) == 2026
    assert settings.school_year(datetime(2026, 11, 28, tzinfo=timezone.utc)) == 2026


def test_ohne_salz_des_jahres_kommt_ein_fehler(settings):
    thin = Settings(state_key=settings.state_key, salts={2020: "alt"})
    with pytest.raises(ValueError):
        thin.salt(datetime(2026, 11, 28, tzinfo=timezone.utc))


async def test_fehlendes_salz_des_jahres_wird_zur_absage(platform_key, settings, keys):
    """Wechselt das Jahr zur Laufzeit, gibt es eine Absage statt eines Absturzes mit `500`."""
    settings.salts = {2020: "veraltet"}
    with pytest.raises(LaunchError) as failure:
        await starten(platform_key, settings, keys)
    assert failure.value.status == 503 and failure.value.code == "salt_missing"


async def test_gerade_abgelaufenes_token_wird_abgelehnt(platform_key, settings, keys):
    """Die Uhrentoleranz ist klein: zwei Minuten abgelaufen heißt abgelehnt, nicht „noch gültig“."""
    with pytest.raises(LaunchError) as failure:
        await starten(platform_key, settings, keys, minutes=-2)
    assert failure.value.status == 401 and failure.value.code == "bad_token"
