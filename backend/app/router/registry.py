"""Analyzer registry (FR-RTE-01; ARCH-02, ARCH-03; architecture ADR-28).

The production registry is an explicit list naming only `transport_disruption`.
Tests build their own registries, which may hold a test-only stub; the stub
never appears here (AC-24).
"""

from collections.abc import Sequence

from app.analyzers.base import _ScenarioAnalyzer
from app.analyzers.transport_disruption.analyzer import TransportDisruptionAnalyzer


class RegistryInvalid(ValueError):
    pass


class _AnalyzerRegistry:
    def __init__(self, analyzers: Sequence[_ScenarioAnalyzer]) -> None:
        ids = [analyzer.analyzer_id for analyzer in analyzers]
        if len(ids) != len(set(ids)):
            raise RegistryInvalid("analyzer IDs must be unique")
        self._analyzers = tuple(analyzers)

    @property
    def analyzers(self) -> tuple[_ScenarioAnalyzer, ...]:
        return self._analyzers


def _build_production_registry() -> _AnalyzerRegistry:
    return _AnalyzerRegistry([TransportDisruptionAnalyzer()])
