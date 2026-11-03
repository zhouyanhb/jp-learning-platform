"""Identity of the installed Sudachi analysis environment.

Cached stage results that depend on Sudachi output are only reusable while the
analyzer and dictionary are the ones that produced them. Dictionary packages
are date-versioned, so the installed distribution versions identify both.
Stages expose this through ``cache_fingerprint_identity`` and the pipeline
runner mixes it into their stage fingerprint.

Not covered: user dictionaries and edited dictionary files that keep the same
package version.
"""

from __future__ import annotations

from functools import cache
from importlib import metadata

_PACKAGE_PREFIXES = ("sudachipy", "sudachidict")


def _distribution_versions() -> tuple[tuple[str, str], ...]:
    found: dict[str, str] = {}
    for distribution in metadata.distributions():
        name = (distribution.metadata["Name"] or "").lower().replace("_", "-")
        if name.startswith(_PACKAGE_PREFIXES):
            found[name] = distribution.version
    return tuple(sorted(found.items()))


@cache
def sudachi_environment_identity() -> str:
    """Stable text naming the installed sudachipy and dictionary versions."""
    versions = _distribution_versions()
    if not versions:
        return "sudachi:not-installed"
    return "sudachi:" + ";".join(f"{name}={version}" for name, version in versions)


@cache
def ginza_environment_identity() -> str:
    """Identify the installed parser and model used for subtitle boundaries."""
    names = ("spacy", "ginza", "ja-ginza")
    versions = []
    for name in names:
        try:
            version = metadata.version(name)
        except metadata.PackageNotFoundError:
            version = "not-installed"
        versions.append(f"{name}={version}")
    return "ginza:" + ";".join(versions)


__all__ = ["ginza_environment_identity", "sudachi_environment_identity"]
