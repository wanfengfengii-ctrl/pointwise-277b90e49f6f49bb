from dataclasses import dataclass
import re

ATOM = re.compile(r'[A-Z][A-Za-z0-9_]*')
TOKEN = re.compile(r'\s+|[A-Z][A-Za-z0-9_]*|[&()]')


@dataclass(frozen=True)
class Atom:
    name: str


@dataclass(frozen=True)
class Conjunction:
    left: 'Formula'
    right: 'Formula'


Formula = Atom | Conjunction


class FormulaError(ValueError):
    def __init__(self, code: str, message: str, position: int):
        self.code = code
        self.position = position
        super().__init__(message)


def parse_formula(text: str) -> Formula:
    if not text.strip():
        raise FormulaError('empty_formula', '公式为空。', 1)
    offset = 0
    groups: list[tuple[Formula | None, int]] = []
    current = None
    expecting_operand = True
    while offset < len(text):
        token = TOKEN.match(text, offset)
        position = offset + 1
        if token is None:
            raise FormulaError('formula_syntax', f'第 {position} 列有非法符号 {text[offset]!r}。', position)
        word = token[0]
        offset = token.end()
        if word.isspace():
            continue
        if expecting_operand:
            if word == '(':
                groups.append((current, position))
                current = None
                continue
            if not ATOM.fullmatch(word):
                raise FormulaError('formula_syntax', f'第 {position} 列需要原子或左括号。', position)
            operand = Atom(word)
        elif word == '&':
            expecting_operand = True
            continue
        elif word == ')' and groups:
            operand = current
            current, _ = groups.pop()
        else:
            raise FormulaError('formula_syntax', f'第 {position} 列有多余的 {word!r}。', position)
        current = operand if current is None else Conjunction(current, operand)
        expecting_operand = False
    if expecting_operand:
        raise FormulaError('formula_syntax', f'第 {offset + 1} 列缺少公式项。', offset + 1)
    if groups:
        _, position = groups[-1]
        raise FormulaError('formula_syntax', f'第 {position} 列的左括号缺少右括号。', position)
    return current


def same_formula(left: Formula, right: Formula) -> bool:
    pending = [(left, right)]
    while pending:
        first, second = pending.pop()
        if isinstance(first, Atom) and isinstance(second, Atom):
            if first.name != second.name:
                return False
        elif isinstance(first, Conjunction) and isinstance(second, Conjunction):
            pending.extend(((first.right, second.right), (first.left, second.left)))
        else:
            return False
    return True
