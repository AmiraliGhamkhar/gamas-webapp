"""The per-domain settings objects introduced by the Phase 4 split.

These tests pin two properties:

1. A domain's own ``from_env`` parser is the *only* thing that produces its
   values, and composing those values yields exactly the flat ``Settings`` the
   old single-function ``from_env`` produced (covered attribute by attribute in
   ``tests/test_settings_characterization.py``).
2. ``settings.<domain>`` views can never disagree with the flat attributes,
   including after ``dataclasses.replace``.
"""

from __future__ import annotations

import dataclasses
import os
from unittest import mock

import pytest

from gamas.config import Settings, from_env
from gamas.settings.domains import DOMAINS, DomainViews
from gamas.settings.primitives import EnvMode, Primitives


def parse(environment: dict[str, str]) -> Settings:
    with mock.patch.dict(os.environ, environment, clear=True):
        return from_env(env_file="/nonexistent")


def all_settings_fields() -> set[str]:
    return {item.name for item in dataclasses.fields(Settings)}


@pytest.mark.parametrize("name", sorted(DOMAINS))
def test_every_domain_field_is_a_settings_field(name: str) -> None:
    """A domain may not invent a setting ``Settings`` does not carry."""
    domain = DOMAINS[name]
    unknown = {item.name for item in dataclasses.fields(domain)} - all_settings_fields()
    assert unknown == set()


def test_every_settings_field_belongs_to_exactly_one_domain() -> None:
    """No setting may be owned twice, and none may be owned by nobody."""
    owners: dict[str, list[str]] = {field: [] for field in all_settings_fields()}
    for name, domain in DOMAINS.items():
        for item in dataclasses.fields(domain):
            owners[item.name].append(name)
    duplicated = {field: names for field, names in owners.items() if len(names) > 1}
    orphaned = [field for field, names in owners.items() if not names]
    assert duplicated == {}
    assert orphaned == []


@pytest.mark.parametrize("name", sorted(DOMAINS))
def test_domain_view_mirrors_the_flat_attributes(name: str) -> None:
    """``settings.<domain>`` equals the flat fields it covers."""
    settings = parse({"ADMIN_IDS": "3", "NOTE_CONCURRENCY": "2", "MAX_QUEUED_JOBS": "4"})
    view = getattr(settings, name)
    for item in dataclasses.fields(type(view)):
        assert getattr(view, item.name) == getattr(settings, item.name), item.name


@pytest.mark.parametrize("name", sorted(DOMAINS))
def test_domain_view_tracks_dataclasses_replace(name: str) -> None:
    """A replaced ``Settings`` yields updated views (they are not snapshotted)."""
    settings = parse({})
    view = getattr(settings, name)
    item = dataclasses.fields(type(view))[0]
    replaced_value = getattr(settings, item.name)
    replaced = dataclasses.replace(settings, **{item.name: replaced_value})
    assert getattr(replaced, name) == view
    # And the view follows a *changed* value.
    if isinstance(replaced_value, bool):
        changed = not replaced_value
    elif isinstance(replaced_value, int):
        changed = replaced_value + 1
    elif isinstance(replaced_value, float):
        changed = replaced_value + 1.0
    elif isinstance(replaced_value, tuple):
        changed = replaced_value
    else:
        changed = replaced_value
    updated = dataclasses.replace(settings, **{item.name: changed})
    assert getattr(getattr(updated, name), item.name) == changed


@pytest.mark.parametrize("name", sorted(DOMAINS))
def test_domain_from_env_matches_the_composed_settings(name: str) -> None:
    """Parsing one domain directly reproduces the composed values."""
    environment = {"ADMIN_IDS": "9", "AVALAI_API_KEY": "k", "NOTE_CONCURRENCY": "2"}
    settings = parse(environment)
    primitives = Primitives(EnvMode())
    with mock.patch.dict(os.environ, environment, clear=True):
        domain = DOMAINS[name].from_env(primitives, primitives.mode)
    for item in dataclasses.fields(domain):
        assert getattr(domain, item.name) == getattr(settings, item.name), item.name


def test_domains_are_frozen_and_slotted() -> None:
    for name, domain in DOMAINS.items():
        assert domain.__dataclass_params__.frozen, name  # type: ignore[attr-defined]
        assert domain.__slots__ == tuple(
            item.name for item in dataclasses.fields(domain)
        ), name
        instance = domain.from_settings(parse({}))
        attribute = dataclasses.fields(domain)[0].name
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(instance, attribute, None)


def test_settings_is_a_plain_frozen_dataclass() -> None:
    """The composition must not turn ``Settings`` into a proxy object."""
    assert dataclasses.is_dataclass(Settings)
    assert Settings.__dataclass_params__.frozen  # type: ignore[attr-defined]
    assert "DomainViews" in [base.__name__ for base in Settings.__mro__]
    assert issubclass(Settings, DomainViews)
