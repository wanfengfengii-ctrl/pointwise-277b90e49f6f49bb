from dataclasses import dataclass

from reasoning.formulas import Conjunction, Formula, same_formula

RULE_LABELS = {'reiterate': '重申', 'and-elim': '合取消去'}


@dataclass(frozen=True)
class RuleResult:
    passed: bool
    code: str = ''
    message: str = ''


def evaluate_rule(rule: str, enabled: tuple[str, ...], source: Formula, result: Formula) -> RuleResult:
    if not rule:
        return RuleResult(False, 'missing_rule', '尚未选择规则。')
    if rule not in enabled or rule not in RULE_LABELS:
        return RuleResult(False, 'disabled_rule', f'题版未启用规则 {rule}。')
    if rule == 'reiterate':
        if same_formula(source, result):
            return RuleResult(True)
        return RuleResult(False, 'rule_mismatch', '重申必须与引用的公式结构相同。')
    if isinstance(source, Conjunction) and (same_formula(source.left, result) or same_formula(source.right, result)):
        return RuleResult(True)
    return RuleResult(False, 'rule_mismatch', '合取消去的结果须是引用公式顶层合取的直接一支。')
