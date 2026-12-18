"""Load frozen Round 26-28 acoustic algorithms for read-only shadow observation.

The experiment modules under ``experiments/`` are frozen research artifacts.
They are imported by file path rather than copied, so a migrated module can
never drift from its frozen source: the bytes that run are the bytes that were
audited. Each load records the source path and its SHA-256 so a later round can
prove provenance.

Nothing here authorizes a repair. The round 28 selector exposes ``choose()`` and
a ``run()`` replay entry point that consumes historical human labels; neither is
reachable from this module, and the only symbol exported for ranking is the
round 28G shadow ranker, which returns ``action='ABSTAIN'`` unconditionally.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from types import ModuleType

_EXPERIMENT_ROOT = Path(__file__).resolve().parents[3] / "experiments"

_ACOUSTIC_CORE_SOURCE = (
    "round26-local-acoustic-realigner",
    "acoustic_core.py",
)
_CTC_CORE_SOURCE = (
    "round26-local-acoustic-realigner",
    "ctc_core.py",
)
_SHADOW_RANKER_SOURCE = (
    "round28-candidate-competition",
    "round28g_shadow_ranker.py",
)
_CTC_CANDIDATE_COMPETITION_SOURCE = (
    "round27a-fix-acoustic-candidate-benchmark",
    "ctc_candidate_competition.py",
)
_ROUND31B_SOURCE = (
    "round31b",
    "round31b_window_coverage.py",
)
_ROUND31C_SOURCE = (
    "round31c",
    "round31c_one_sided_comparison.py",
)
_ROUND32A_SOURCE = (
    "round32a",
    "round32a_extension_holdout.py",
)


class AcousticShadowSourceError(RuntimeError):
    """Raised when a frozen experiment module cannot be loaded."""


@dataclass(frozen=True, slots=True)
class FrozenModuleSource:
    """Provenance of one frozen experiment module."""

    relative_path: str
    sha256: str

    def describe(self) -> dict[str, str]:
        return {"path": self.relative_path, "sha256": self.sha256}


class FrozenAcousticModules:
    """Lazy loader for the frozen acoustic modules used by Shadow Mode."""

    def __init__(self, experiment_root: Path | None = None) -> None:
        self._root = Path(experiment_root) if experiment_root is not None else _EXPERIMENT_ROOT
        self._modules: dict[str, ModuleType] = {}
        self._sources: dict[str, FrozenModuleSource] = {}
        self._loaded_sibling_modules: dict[str, list[str]] = {}

    def source(self, name: str) -> FrozenModuleSource:
        self._load(name)
        return self._sources[name]

    def acoustic_core(self) -> ModuleType:
        """Round 26B: window builder, region detector, candidate generator."""
        return self._load("acoustic_core")

    def shadow_ranker(self) -> ModuleType:
        """Round 28G V2-A ranking. Always returns action='ABSTAIN'."""
        return self._load("shadow_ranker")

    def ctc_core(self) -> ModuleType:
        """Round 26A: frozen CTC Viterbi alignment and scorer."""
        return self._load("ctc_core")

    def ctc_candidate_competition(self) -> ModuleType:
        """Round 27A frozen CTC measurement module.

        Only the pure measurement functions (``geometry``, ``frame_mask``,
        ``restricted_logp``, ``finite_or_none``) are used by the observer;
        ``run()`` and every benchmark/report side effect stay unreachable.
        """
        return self._load("ctc_candidate_competition")

    def round31b(self) -> ModuleType:
        """Round 31B frozen window planning and boundary evidence module."""
        return self._load("round31b")

    def round31c(self) -> ModuleType:
        """Round 31C frozen one-sided comparison and ranking module."""
        return self._load("round31c")

    def round32a(self) -> ModuleType:
        """Round 32A frozen post-ranking extension filter module.

        Only ``extension_allowed`` and ``conflicts`` are used by the
        experimental boundary extension hook; the experiment-only sampling,
        human-label classification, and report side effects stay unreachable.
        """
        return self._load("round32a")

    def _load(self, name: str) -> ModuleType:
        cached = self._modules.get(name)
        if cached is not None:
            return cached

        directory, filename = self._locate(name)
        source_path = self._root / directory / filename
        if not source_path.is_file():
            raise AcousticShadowSourceError(
                f"Frozen acoustic module is missing: {source_path}"
            )

        digest = sha256(source_path.read_bytes()).hexdigest()
        # Hyphenated directory names are not importable, so the module is loaded
        # under a private name. The private name is stable and never reused.
        module_name = f"_jp_lp_frozen_{name}"
        specification = importlib.util.spec_from_file_location(module_name, source_path)
        if specification is None or specification.loader is None:
            raise AcousticShadowSourceError(
                f"Cannot build an import specification for {source_path}"
            )
        module = importlib.util.module_from_spec(specification)
        sys.modules[module_name] = module
        # The frozen ranker does ``import round28e_candidate_selector_v1``, a
        # sibling file in the same experiment directory. That directory is not on
        # sys.path, so it is exposed for the duration of this load and removed
        # afterwards. Nothing in the frozen file is modified.
        sibling_directory = str(source_path.parent)
        path_entry_added = sibling_directory not in sys.path
        if path_entry_added:
            sys.path.insert(0, sibling_directory)
        loaded_modules: list[str] = []
        try:
            specification.loader.exec_module(module)
            loaded_modules = [
                key
                for key, value in list(sys.modules.items())
                if getattr(value, "__file__", None) is not None
                and Path(getattr(value, "__file__", "")).parent == source_path.parent
                and key not in self._modules
            ]
        except Exception as error:
            sys.modules.pop(module_name, None)
            raise AcousticShadowSourceError(
                f"Frozen acoustic module failed to load: {source_path}: {error}"
            ) from error
        finally:
            if path_entry_added and sibling_directory in sys.path:
                sys.path.remove(sibling_directory)

        for key in loaded_modules:
            self._loaded_sibling_modules.setdefault(name, []).append(key)

        self._modules[name] = module
        self._sources[name] = FrozenModuleSource(
            relative_path=str((source_path.relative_to(self._root))),
            sha256=digest,
        )
        return module

    def _locate(self, name: str) -> tuple[str, str]:
        if name == "acoustic_core":
            return _ACOUSTIC_CORE_SOURCE
        if name == "ctc_core":
            return _CTC_CORE_SOURCE
        if name == "shadow_ranker":
            return _SHADOW_RANKER_SOURCE
        if name == "ctc_candidate_competition":
            return _CTC_CANDIDATE_COMPETITION_SOURCE
        if name == "round31b":
            return _ROUND31B_SOURCE
        if name == "round31c":
            return _ROUND31C_SOURCE
        if name == "round32a":
            return _ROUND32A_SOURCE
        raise AcousticShadowSourceError(f"Unknown frozen acoustic module: {name}")

    def provenance(self) -> dict[str, dict[str, str]]:
        return {name: source.describe() for name, source in self._sources.items()}


__all__ = [
    "AcousticShadowSourceError",
    "FrozenAcousticModules",
    "FrozenModuleSource",
]
