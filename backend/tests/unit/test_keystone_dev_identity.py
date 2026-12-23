"""Dev identity never runs in a deployed profile (#84)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from utinix.api.dev_identity import dev_principal_from_env

DEV = {
    "UTINIX_DEV_IDENTITY": "1",
    "UTINIX_DEV_USER": "dev-user",
    "UTINIX_DEV_ORG_ID": str(uuid4()),
    "UTINIX_DEV_GROUPS": "all-staff",
    "UTINIX_DEV_ROLES": "platform_admin",
}


@pytest.mark.parametrize("profile", ["production", "prod", "staging", " Production "])
def test_dev_identity_in_a_deployed_profile_refuses_to_start(profile: str) -> None:
    with pytest.raises(RuntimeError, match="must never run in a deployment"):
        dev_principal_from_env({**DEV, "UTINIX_ENV": profile})


@pytest.mark.parametrize("profile", [None, "", "dev", "ci", "local"])
def test_dev_identity_works_on_a_developer_machine(profile: str | None) -> None:
    env = DEV if profile is None else {**DEV, "UTINIX_ENV": profile}
    principal = dev_principal_from_env(env)
    assert principal is not None
    assert principal.user_id == "dev-user"


def test_a_deployed_profile_without_dev_identity_is_fine() -> None:
    assert dev_principal_from_env({"UTINIX_ENV": "production"}) is None
