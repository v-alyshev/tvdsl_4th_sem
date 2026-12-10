"""ЭТАП 10. AST: узлы дерева и их вывод (JSON и S-выражения).

Подэтапы (поиск: Ctrl+Shift+F -> «ЭТАП 10»):
  ЭТАП 10.1. Узлы выражений
  ЭТАП 10.2. Узлы операторов и верхнего уровня
  ЭТАП 10.3. AST -> JSON и обратно (from_dict)
  ЭТАП 10.4. AST -> S-выражение
  ЭТАП 10.5. Сахар массивов: a[i] = v -> a = store(a, i, v)
  ЭТАП 13.3 [HW3]. Новые узлы: TypeName, VarDecl, Str, ArrayLit; типы у Function
  ЭТАП 18 [HW3]. Аннотированный AST: тип каждого выражения в JSON и S-выражении

Файл назван funny_ast.py, а не ast.py, как в формате сдачи: модуль ast.py
рядом с main.py перекрывает стандартный модуль Python `ast`, а его
импортирует dataclasses (через inspect) — программа падает при старте.
Подробнее в README.

Узлы — ровно список со слайда «AST: что строим». Дополнительно:
  * у каждого узла есть pos = (line, col) — где он начинается в исходнике;
  * у While есть поле invariant (None, если не задан) — см. grammar.txt [Δ3].
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass, replace
from typing import List, Optional, Tuple, Union

import ftypes

Pos = Tuple[int, int]


# ЭТАП 10. Что такое AST и чем он отличается от дерева разбора.
# Парсер (ЭТАПЫ 5–8) проходит по правилам грамматики, но в дерево кладёт только
# СМЫСЛ, без синтаксического шума:
#   * скобки, ';', запятые, ключевые слова в AST не попадают;
#   * вспомогательные нетерминалы LL(1)-формы (*_tail, semi, ident_tail) тоже —
#     цепочка хвостов сворачивается в BinaryOp с нужной ассоциативностью;
#   * каждому «содержательному» правилу — свой узел:
#       if_stmt -> If,  assign -> Assign,  IDENT '[' expr ']' -> ArrayIndex, ...
# Пример: r = (x + 1);  ->  Assign(target=Ident r, value=BinaryOp('+', Ident x, Int 1)),
# скобки и ';' исчезли.
#
# Узлы — ровно список со слайда «AST: что строим» (dataclass на каждый).
# У каждого узла есть pos = (строка, столбец), где он начинается: пригодится
# следующим этапам курса для сообщений об ошибках. pos не участвует в сравнении
# узлов (compare=False), поэтому тесты сравнивают только структуру дерева.
@dataclass
class Node:
    pass


# ЭТАП 10.1. Узлы выражений.
#   Int(5)  Bool(true)  Ident(x)                — листья (primary)
#   ArrayIndex(base=a, index=i)                 — a[i]
#   Call(name='f', args=[...])                  — f(x, y), length(a)
#   UnaryOp(op='-' | 'not', operand)            — -x, not b
#   BinaryOp(op, left, right)                   — x + y, a and b, x < y ...
@dataclass
class Int(Node):
    value: int
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class Bool(Node):
    value: bool
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class Ident(Node):
    name: str
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class ArrayIndex(Node):
    base: "Expr"
    index: "Expr"
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class Call(Node):
    name: str
    args: List["Expr"]
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class UnaryOp(Node):
    op: str            # '-' | 'not'
    operand: "Expr"
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class BinaryOp(Node):
    op: str            # or and == != < <= > >= + - * /
    left: "Expr"
    right: "Expr"
    pos: Pos = field(default=(0, 0), compare=False)


# ЭТАП 13.3 [HW3]. Новые узлы выражений.
#   Str("abc")             — строковый литерал "abc" (value — без кавычек)
#   ArrayLit([e1, e2])     — литерал массива [e1, e2]; [] — пустой массив
@dataclass
class Str(Node):
    value: str
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class ArrayLit(Node):
    elems: List["Expr"]
    pos: Pos = field(default=(0, 0), compare=False)


Expr = Union[Int, Bool, Str, Ident, ArrayIndex, Call, UnaryOp, BinaryOp, ArrayLit]
EXPR_NODES = (Int, Bool, Str, Ident, ArrayIndex, Call, UnaryOp, BinaryOp, ArrayLit)


# ЭТАП 13.3 [HW3]. Тип, как он написан в программе: int, bool, string и массивы.
#   x: int                      -> TypeName("int", 0)
#   a: array<array<int>>        -> TypeName("int", 2)     (то же самое, что int[][])
@dataclass
class TypeName(Node):
    base: str          # int | bool | string
    dims: int = 0      # сколько раз написано []
    pos: Pos = field(default=(0, 0), compare=False)

    def __str__(self) -> str:
        return "array<" * self.dims + self.base + ">" * self.dims


# ЭТАП 10.2. Узлы операторов.
#   Block(stmts)                         — { ... }
#   Assign(target, value)                — x = e  или  a[i] = e (target = ArrayIndex)
#   If(cond, then, else_)                — else_ = None, если else нет
#   While(cond, body, invariant)         — invariant = None, если не задан (отклонение Δ3)
#   Assert(expr), Assume(expr)
@dataclass
class Block(Node):
    stmts: List["Stmt"]
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class Assign(Node):
    target: Union[Ident, ArrayIndex]
    value: Expr
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class If(Node):
    cond: Expr
    then: Block
    else_: Optional[Block] = None
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class While(Node):
    cond: Expr
    body: Block
    invariant: Optional[Expr] = None
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class Assert(Node):
    expr: Expr
    pos: Pos = field(default=(0, 0), compare=False)


@dataclass
class Assume(Node):
    expr: Expr
    pos: Pos = field(default=(0, 0), compare=False)


# ЭТАП 13.3 [HW3]. Объявление локальной переменной.
#   var x: int = 0;  -> VarDecl("x", TypeName int, Int 0)
#   var x = 0;       -> VarDecl("x", None, Int 0)       тип выводится (бонус)
#   var x;           -> VarDecl("x", None, None)        тип — из первого присваивания
# pos — позиция ИМЕНИ переменной (на неё ссылаются сообщения «declared at ...»).
@dataclass
class VarDecl(Node):
    name: str
    type_: Optional[TypeName] = None
    init: Optional["Expr"] = None
    pos: Pos = field(default=(0, 0), compare=False)


# ЭТАП 19 [JVM]. Кортежное присваивание: результат функции с несколькими returns.
#   q, r = divmod(a, b);  ->  TupleAssign([Ident q, Ident r], Call divmod)
# Справа обязательно вызов функции; число имён = число её результатов (проверяет семантика).
@dataclass
class TupleAssign(Node):
    targets: List[Ident]
    value: "Expr"
    pos: Pos = field(default=(0, 0), compare=False)


Stmt = Union[Block, Assign, VarDecl, If, While, Assert, Assume, TupleAssign]


# ЭТАП 10.2 (продолжение). Верхний уровень.
#   Function(name, params, returns, requires, ensures, body) — requires/ensures = None, если нет
#   Program(functions)
#
# [HW3] Типы параметров и результата — в отдельных полях, а params/returns остались
# строками, как в HW2: следующие этапы, которые читают только имена, не ломаются.
#   function f(x: int, a: int[]) returns r: bool
#   -> params=['x', 'a'], param_types=[int, int[]], returns='r', returns_type=bool
# Если аннотации нет — None (грамматика это допускает, семантика ругается: E109).
@dataclass
class Function(Node):
    name: str
    params: List[str]
    returns: str
    requires: Optional[Expr]
    ensures: Optional[Expr]
    body: Block
    param_types: List[Optional[TypeName]] = field(default_factory=list)
    returns_type: Optional[TypeName] = None
    # ЭТАП 19 [JVM]. Второй и следующие результаты:  returns q: int, r: int
    #   -> returns='q', returns_type=int, returns_rest=['r'], returns_rest_types=[int].
    # Первый результат остался в старых полях, поэтому код HW3–HW6 работает без изменений.
    # В JSON эти поля пишутся, только если они не пусты (старые эталоны не меняются).
    returns_rest: List[str] = field(default_factory=list)
    returns_rest_types: List[Optional[TypeName]] = field(default_factory=list)
    pos: Pos = field(default=(0, 0), compare=False)

    @property
    def all_returns(self) -> List[str]:
        return [self.returns] + list(self.returns_rest)

    @property
    def all_return_types(self) -> List[Optional[TypeName]]:
        rest = list(self.returns_rest_types) or [None] * len(self.returns_rest)
        return [self.returns_type] + rest


@dataclass
class Program(Node):
    functions: List[Function]
    pos: Pos = field(default=(1, 1), compare=False)


# ЭТАП 10.3. AST -> JSON (формат для snapshot-тестов, слайд «AST: что строим»).
# Каждый узел превращается в словарь: "node" — имя класса, дальше поля по именам,
# в конце "pos": "строка:столбец". Списки — списками, None — null.
# Пример: x + 1  ->  {"node": "BinaryOp", "op": "+",
#                     "left": {"node": "Ident", "name": "x", "pos": "1:31"},
#                     "right": {"node": "Int", "value": 1, "pos": "1:35"}, "pos": "1:31"}
# Поле else_ называется в JSON просто "else" (в Python else_ — потому что else занято).
# from_dict делает обратное: из JSON снова узлы. Тест проверяет, что
# from_dict(to_dict(ast)) == ast для всех тестовых программ.
def _key(name: str) -> str:
    return "else" if name == "else_" else name


def to_dict(node, with_pos: bool = True, with_types: bool = False):
    """AST -> обычные dict/list, пригодные для json.dumps. Поле "node" — имя узла.
    with_types=True [HW3] — аннотированный AST (ЭТАП 18): после проверки типов."""
    if isinstance(node, list):
        return [to_dict(x, with_pos, with_types) for x in node]
    if not is_dataclass(node):
        return node
    out = {"node": type(node).__name__}
    for f in fields(node):
        if f.name == "pos":
            continue
        if f.name in _OPTIONAL_EMPTY and not getattr(node, f.name):
            continue                                    # ЭТАП 19: пустые новые поля не пишем
        out[_key(f.name)] = to_dict(getattr(node, f.name), with_pos, with_types)
    if with_types:
        out.update(_annotations(node, with_pos))
    if with_pos:
        out["pos"] = f"{node.pos[0]}:{node.pos[1]}"     # "строка:столбец"
    return out


_OPTIONAL_EMPTY = {"returns_rest", "returns_rest_types"}


def to_json(node, with_pos: bool = True, with_types: bool = False) -> str:
    return json.dumps(to_dict(node, with_pos, with_types), ensure_ascii=False, indent=2)


# ЭТАП 18 [HW3]. Аннотации, которые семантический анализ (semantic.py) кладёт в узлы.
# ВОПРОС ЗАЩИТЫ: зачем аннотировать AST — HW4 (оптимизации, кодогенерация) берёт типы
# и выбранные перегрузки отсюда, а не выводит их заново.
#   node.ty        — тип выражения (ftypes.Type) -> "type": "int[]"
#   node.symbol    — запись таблицы символов у Ident -> "ref": "param", "decl": "2:12"
#   node.signature — выбранная перегрузка у операторов и вызовов
#                    -> "signature": "func(string, string) -> string"
#   node.declares  — присваивание неявно объявило переменную (бонус) -> "declares": true
# Это атрибуты объекта, а не поля dataclass: в сравнение узлов и в from_dict не входят.
def _annotations(node, with_pos: bool) -> dict:
    out = {}
    ty = getattr(node, "ty", None)
    if ty is not None:
        out["type"] = ftypes.show(ftypes.zonk(ty))
    sym = getattr(node, "symbol", None)
    if isinstance(node, Ident) and sym is not None:
        out["ref"] = sym.kind
        if with_pos and sym.line:
            out["decl"] = f"{sym.line}:{sym.col}"
    sig = getattr(node, "signature", None)
    if sig is not None:
        out["signature"] = ftypes.show(ftypes.zonk(sig))
    if isinstance(node, Call) and sym is not None:
        out["callee"] = "builtin" if sym.kind == "builtin" else "function"
    if getattr(node, "declares", False):
        out["declares"] = True
    if isinstance(node, VarDecl) and ty is not None:
        out["inferred"] = node.type_ is None
    return out


_CLASSES = {c.__name__: c for c in (Int, Bool, Ident, ArrayIndex, Call, UnaryOp, BinaryOp,
                                    Block, Assign, If, While, Assert, Assume, Function, Program,
                                    Str, ArrayLit, TypeName, VarDecl, TupleAssign)}


def from_dict(data):
    """Обратное к to_dict — для следующих этапов (T0/T1), читающих AST из JSON."""
    if isinstance(data, list):
        return [from_dict(x) for x in data]
    if not isinstance(data, dict) or "node" not in data:
        return data
    cls = _CLASSES[data["node"]]
    kwargs = {}
    for f in fields(cls):
        key = _key(f.name)
        if f.name == "pos":
            if "pos" in data:
                line, col = data["pos"].split(":")
                kwargs["pos"] = (int(line), int(col))
        elif key in data:
            kwargs[f.name] = from_dict(data[key])
    return cls(**kwargs)


# ЭТАП 10.4. AST -> S-выражение (флаг --sexp): то же дерево в виде скобок, удобно читать.
# Операторы — по строке с отступом, выражения — в одну строку в префиксной записи:
#   x + 1 * 2   ->  (+ x (* 1 2))      a[i]  ->  (index a i)      f(x)  ->  (call f x)
# Пример целиком:
#   (program
#     (function f (params x) (returns r)
#       (block
#         (= r (+ x 1)))))
def to_sexp(node, indent: int = 0, types: bool = False) -> str:
    """types=True [HW3, ЭТАП 18]: у каждого выражения после ':' его тип —
    (+ x:int 1:int):int, у функции — сигнатура, у var — выведенный тип."""
    pad = "  " * indent
    if node is None:
        return pad + "nil"
    if isinstance(node, EXPR_NODES):
        return pad + _inline(node, types)
    if isinstance(node, Program):
        return pad + "(program" + "".join("\n" + to_sexp(f, indent + 1, types) for f in node.functions) + ")"
    if isinstance(node, Function):
        def param(name, t):
            return f"{name}:{t}" if t is not None else name
        ptypes = node.param_types or [None] * len(node.params)
        rets = " ".join(param(r, t) for r, t in zip(node.all_returns, node.all_return_types))
        head = (f"(function {node.name} (params{''.join(' ' + param(p, t) for p, t in zip(node.params, ptypes))}) "
                f"(returns {rets})")
        if types and getattr(node, "ty", None) is not None:
            head += f"  ; {ftypes.show(ftypes.zonk(node.ty))}"
        parts = [pad + head]
        if node.requires is not None:
            parts.append(pad + f"  (requires {_inline(node.requires, types)})")
        if node.ensures is not None:
            parts.append(pad + f"  (ensures {_inline(node.ensures, types)})")
        parts.append(to_sexp(node.body, indent + 1, types) + ")")
        return "\n".join(parts)
    if isinstance(node, Block):
        if not node.stmts:
            return pad + "(block)"
        return pad + "(block" + "".join("\n" + to_sexp(s, indent + 1, types) for s in node.stmts) + ")"
    if isinstance(node, Assign):
        mark = f"  ; declares {node.target.name}" if types and getattr(node, "declares", False) else ""
        return pad + f"(= {_inline(node.target, types)} {_inline(node.value, types)}){mark}"
    if isinstance(node, TupleAssign):
        names = " ".join(_inline(t, types) for t in node.targets)
        return pad + f"(= (tuple {names}) {_inline(node.value, types)})"
    if isinstance(node, VarDecl):
        ty = getattr(node, "ty", None)
        if types and ty is not None:
            head = f"{node.name}:{ftypes.show(ftypes.zonk(ty))}" + ("" if node.type_ else " [inferred]")
        else:
            head = f"{node.name}:{node.type_}" if node.type_ else node.name
        init = f" {_inline(node.init, types)}" if node.init is not None else ""
        return pad + f"(var {head}{init})"
    if isinstance(node, Assert):
        return pad + f"(assert {_inline(node.expr, types)})"
    if isinstance(node, Assume):
        return pad + f"(assume {_inline(node.expr, types)})"
    if isinstance(node, If):
        s = pad + f"(if {_inline(node.cond, types)}\n" + to_sexp(node.then, indent + 1, types)
        if node.else_ is not None:
            s += "\n" + to_sexp(node.else_, indent + 1, types)
        return s + ")"
    if isinstance(node, While):
        s = pad + f"(while {_inline(node.cond, types)}"
        if node.invariant is not None:
            s += f" (invariant {_inline(node.invariant, types)})"
        return s + "\n" + to_sexp(node.body, indent + 1, types) + ")"
    raise TypeError(node)


def _inline(e, types: bool = False) -> str:
    ty = getattr(e, "ty", None)
    t = f":{ftypes.show(ftypes.zonk(ty))}" if types and ty is not None else ""
    if e is None:
        return "nil"
    if isinstance(e, Int):
        return f"{e.value}{t}"
    if isinstance(e, Bool):
        return ("true" if e.value else "false") + t
    if isinstance(e, Str):
        return json.dumps(e.value, ensure_ascii=False) + t
    if isinstance(e, Ident):
        return e.name + t
    if isinstance(e, ArrayIndex):
        return f"(index {_inline(e.base, types)} {_inline(e.index, types)}){t}"
    if isinstance(e, Call):
        return f"(call {e.name}{''.join(' ' + _inline(a, types) for a in e.args)}){t}"
    if isinstance(e, UnaryOp):
        return f"({e.op} {_inline(e.operand, types)}){t}"
    if isinstance(e, BinaryOp):
        return f"({e.op} {_inline(e.left, types)} {_inline(e.right, types)}){t}"
    if isinstance(e, ArrayLit):
        return f"(array{''.join(' ' + _inline(x, types) for x in e.elems)}){t}"
    raise TypeError(e)


# ЭТАП 10.5. Сахар для обновления массива (требование задания).
# Массивы в Funny — значения, как числа: их нельзя «изменить на месте».
# Поэтому  a[i] = v  — это сокращение для  a = store(a, i, v):
# store строит НОВЫЙ массив, такой же, как a, но с v в ячейке i, и его присваивают a.
# Парсер хранит в AST исходную форму (как в грамматике), а desugar переписывает
# дерево по запросу (флаг --desugar):
#   a[j + 0] = t   ->   (= a (call store a (+ j 0) t))
def desugar(node):
    """a[i] = v  ->  a = store(a, i, v).

    Обновление массива — сахар для функционального копирования: создаётся
    новый массив, отличающийся от старого в одной ячейке, и он присваивается
    переменной a. Для a[i][j] = v получится вложенный store.
    """
    if isinstance(node, list):
        return [desugar(x) for x in node]
    if isinstance(node, Assign) and isinstance(node.target, ArrayIndex):
        target, value = node.target, desugar(node.value)
        while isinstance(target, ArrayIndex):
            value = Call("store", [target.base, target.index, value], pos=node.pos)
            target = target.base
        return Assign(target, value, pos=node.pos)
    if is_dataclass(node):
        changes = {f.name: desugar(getattr(node, f.name)) for f in fields(node) if f.name != "pos"}
        return replace(node, **changes)
    return node
