from draft.assumptions import Assumption
from draft.workspace import DraftSnapshot


def _ancestor_ids(draft: DraftSnapshot, block_id: int) -> tuple[int, ...]:
    chain = []
    cursor = block_id
    while cursor is not None:
        block = draft.blocks[cursor]
        chain.append(block.id)
        cursor = block.parent_id
    return tuple(reversed(chain))


def block_path(draft: DraftSnapshot, block_id: int) -> tuple[str, ...]:
    return tuple(draft.blocks[key].label for key in _ancestor_ids(draft, block_id))


def visible_assumptions(draft: DraftSnapshot, step_id: int) -> tuple[Assumption, ...]:
    step = draft.steps.get(step_id)
    if step is None:
        return ()
    order = {key: index for index, key in enumerate(_ancestor_ids(draft, step.block_id))}
    candidates = (item for item in draft.assumptions.values() if item.block_id in order)
    return tuple(sorted(candidates, key=lambda item: (order[item.block_id], item.position, item.id)))


def is_visible(draft: DraftSnapshot, step_id: int, assumption_id: int) -> bool:
    step = draft.steps.get(step_id)
    assumption = draft.assumptions.get(assumption_id)
    return (step is not None and assumption is not None
            and assumption.block_id in _ancestor_ids(draft, step.block_id))
