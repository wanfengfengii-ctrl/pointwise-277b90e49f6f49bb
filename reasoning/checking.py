from collections import defaultdict
from dataclasses import dataclass
from sqlite3 import Connection

from draft.assumptions import Assumption
from draft.steps import Step
from draft.workspace import DraftSnapshot
from lesson.versions import ProblemRevision, load_revision
from reasoning.formulas import FormulaError, parse_formula, same_formula
from reasoning.references import read_references
from reasoning.rules import RULE_LABELS, evaluate_rule
from reasoning.scope import is_visible


@dataclass(frozen=True)
class CheckIssue:
    code: str
    message: str
    step_id: int | None = None
    assumption_id: int | None = None


@dataclass(frozen=True)
class StepCheck:
    step: Step
    source: Assumption | None
    issues: tuple[CheckIssue, ...]


@dataclass(frozen=True)
class CheckedProof:
    draft: DraftSnapshot
    problem: ProblemRevision
    steps: tuple[StepCheck, ...]


@dataclass(frozen=True)
class CheckReport:
    steps: tuple[StepCheck, ...]
    issues: tuple[CheckIssue, ...]
    proof: CheckedProof | None


def _check_step(draft: DraftSnapshot, step: Step, assumption_id: int | None,
                enabled: tuple[str, ...]) -> StepCheck:
    issues = []
    formula = None
    source_formula = None
    source = None
    try:
        formula = parse_formula(step.formula)
    except FormulaError as exc:
        issues.append(CheckIssue(exc.code, str(exc), step.id))
    if not step.rule:
        issues.append(CheckIssue('missing_rule', '尚未选择规则。', step.id))
    elif step.rule not in enabled or step.rule not in RULE_LABELS:
        issues.append(CheckIssue('disabled_rule', f'题版未启用规则 {step.rule}。', step.id))
    if assumption_id is None:
        issues.append(CheckIssue('missing_reference', '尚未选择依据。', step.id))
    elif assumption_id not in draft.assumptions:
        issues.append(CheckIssue('missing_source', '已选声明已删除或被替换。', step.id))
    elif not is_visible(draft, step.id, assumption_id):
        issues.append(CheckIssue('out_of_scope', '已选声明不在当前作用域。', step.id))
    else:
        source = draft.assumptions[assumption_id]
        try:
            source_formula = parse_formula(source.formula)
        except FormulaError as exc:
            issues.append(CheckIssue('source_formula', f'依据公式：{exc}', step.id, source.id))
    if not issues:
        result = evaluate_rule(step.rule, enabled, source_formula, formula)
        if not result.passed:
            issues.append(CheckIssue(result.code, result.message, step.id))
    return StepCheck(step, source, tuple(issues))


def check_draft(db: Connection, draft: DraftSnapshot) -> CheckReport:
    problem = load_revision(db, draft.problem_revision)
    premises = tuple(parse_formula(text) for text in problem.spec.premises)
    goal = parse_formula(problem.spec.conclusion)
    references = read_references(db, draft.id)
    root = draft.root.id
    issues = []
    for assumption in draft.assumptions.values():
        if assumption.block_id == root:
            tree = parse_formula(assumption.formula)
            if not any(same_formula(tree, premise) for premise in premises):
                issues.append(CheckIssue('root_assumption', '根块声明不属于题版前提。',
                                         assumption_id=assumption.id))
    by_block = defaultdict(list)
    for step in draft.steps.values():
        by_block[step.block_id].append(step)
    steps = []
    for block in draft.ordered_blocks():
        for step in by_block[block.id]:
            result = _check_step(draft, step, references.get(step.id), problem.spec.rules)
            steps.append(result)
            issues.extend(result.issues)
    if not by_block[root]:
        issues.append(CheckIssue('missing_conclusion', '根块还没有结论步骤。'))
    else:
        final = by_block[root][-1]
        try:
            final_formula = parse_formula(final.formula)
        except FormulaError:
            pass  # 同一步骤已报告公式错误。
        else:
            if not same_formula(final_formula, goal):
                issues.append(CheckIssue('wrong_conclusion', '根块末步骤没有达到题版结论。', final.id))
    ordered = tuple(steps)
    proof = None if issues else CheckedProof(draft, problem, ordered)
    return CheckReport(ordered, tuple(issues), proof)
