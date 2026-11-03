"""Auditable repair of alignment-held silence before learning-word timing."""
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol
from jp_learning_platform.domain import Segment
from jp_learning_platform.workflow.runtime import StageResult


@dataclass(frozen=True)
class AlignmentTailRepair:
    segments: tuple[Segment, ...]
    decisions: tuple[dict, ...] = ()


class AlignmentTailRepairer(Protocol):
    def repair(self, source_path: Path, segments: tuple[Segment, ...]) -> AlignmentTailRepair: ...


@dataclass(frozen=True)
class AlignmentTailRepairStage:
    repairer: AlignmentTailRepairer
    name: str = 'alignment-tail-repair'

    def run(self, context):
        result = self.repairer.repair(context.document.source_path, context.document.segments)
        return StageResult(stage_name=self.name,
            context=replace(context, document=replace(context.document, segments=result.segments)),
            data={'decisions': result.decisions})
