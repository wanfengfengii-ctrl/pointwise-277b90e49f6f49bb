from dataclasses import dataclass

from reasoning.formulas import FormulaError, parse_formula

SUPPORTED_RULE_IDS = ('reiterate', 'and-elim')


@dataclass(frozen=True)
class ProblemSpec:
    title: str
    premises: tuple[str, ...]
    conclusion: str
    rules: tuple[str, ...]


def validate_problem(spec: ProblemSpec) -> None:
    if not spec.title.strip() or len(spec.title) > 120:
        raise ValueError('题名须填写，最多 120 字。')
    if not spec.rules:
        raise ValueError('至少启用一项课内规则。')
    for rule in spec.rules:
        if rule not in SUPPORTED_RULE_IDS:
            raise ValueError(f'不支持的规则：{rule}')
    if len(set(spec.rules)) != len(spec.rules):
        raise ValueError('每项规则只需勾选一次。')
    for index, formula in enumerate(spec.premises, 1):
        try:
            parse_formula(formula)
        except FormulaError as exc:
            raise ValueError(f'第 {index} 条前提：{exc}') from exc
    try:
        parse_formula(spec.conclusion)
    except FormulaError as exc:
        raise ValueError(f'结论：{exc}') from exc
