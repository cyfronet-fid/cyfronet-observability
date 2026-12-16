# pylint: disable=missing-module-docstring,missing-function-docstring
from importlib.metadata import requires

import pytest
from packaging.requirements import Requirement

from tests.conftest import import_without

# The module of each extra, and the package that the module needs.
PACKAGES = {"web": "starlette", "sqlalchemy": "sqlalchemy", "celery": "celery"}


class TestModules:
    """Each extra has one module with the same name."""

    def test_core_needs_no_extra(self) -> None:
        result = import_without("cyfronet_observability", *PACKAGES.values())

        assert result.returncode == 0, result.stderr

    @pytest.mark.parametrize("extra", PACKAGES)
    def test_module_needs_only_its_own_extra(self, extra: str) -> None:
        others = [name for key, name in PACKAGES.items() if key != extra]

        result = import_without(f"cyfronet_observability.{extra}", *others)

        assert result.returncode == 0, result.stderr

    @pytest.mark.parametrize("extra", PACKAGES)
    def test_missing_extra_is_in_the_error(self, extra: str) -> None:
        result = import_without(
            f"cyfronet_observability.{extra}", PACKAGES[extra]
        )

        assert result.returncode != 0
        assert f"cyfronet-observability[{extra}]" in result.stderr

    @pytest.mark.parametrize("extra", PACKAGES)
    def test_package_is_installed_with_its_extra_only(
        self, extra: str
    ) -> None:
        requirements = map(
            Requirement, requires("cyfronet-observability") or []
        )

        markers = [
            str(requirement.marker)
            for requirement in requirements
            if requirement.name == PACKAGES[extra]
        ]
        assert markers == [f'extra == "{extra}"']
