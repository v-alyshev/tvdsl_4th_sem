#!/usr/bin/env python3
"""Генератор условий верификации (VC) для Funny по слабейшим предусловиям (wp).

Вход: .funny -> semantic.analyze (лабораторные №2-3) -> AST функций.
Выход: для каждой функции список VC, вывод wp по шагам (--trace) и вердикт:
  z3       - доказательство (формула верна для ВСЕХ значений) или контрпример;
  перебор  - проверка VC на конечном наборе точек (не доказательство, страховка без z3).

Формулы хранятся теми же узлами AST, что и выражения Funny (BinaryOp, Ident, ArrayIndex, ...),
плюс импликация '==>' и кванторы Quant(forall/exists). Подстановка Q[e/x] - замена узлов Ident.

Аннотации в комментариях (в Funny нет кванторов и синтаксиса варианта):
  // decreases: e          в строке с while   - вариант цикла
  //@ requires F            над function       - добавляется к requires (через and)
  //@ ensures F             над function       - добавляется к ensures
  //@ invariant F           над while          - добавляется к invariant
  F - выражение Funny, а также  A ==> B,  forall k: F,  exists k: F.

Запуск (из каталога lab6/):
  python3 vcgen.py programs.funny --trace
  python3 vcgen.py examples/bad.funny
"""
from __future__ import annotations

import argparse
import itertools
import random
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

from funny_ast import (ArrayIndex, Assert, Assign, Assume, BinaryOp, Block, Bool,  # noqa: E402
                       Call, Function, Ident, If, Int, UnaryOp, VarDecl, While)
from semantic import analyze, _parser_module  # noqa: E402

try:
    import z3
except ImportError:  # без z3 остаётся проверка перебором
    z3 = None

TRUE, FALSE = Bool(True), Bool(False)


@dataclass
class Quant:
    """Квантор в спецификации: forall/exists var: body (var - целое)."""
    kind: str
    var: str
    body: object


# ЭТАП 1. Конструкторы формул и упрощение
# Что происходит: формулы собираются из узлов AST; простые случаи упрощаются сразу,
# чтобы вывод wp читался как ручная выкладка (true and P = P, P ==> true = true, 2+1 = 3).
def tdiv(a: int, b: int) -> int:
    """Деление Funny/JVM: с усечением к нулю (-7 / 2 = -3)."""
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        return -q
    return q


def mk_and(a, b):
    if a == TRUE:
        return b
    if b == TRUE:
        return a
    if FALSE in (a, b):
        return FALSE
    return BinaryOp("and", a, b)


def mk_or(a, b):
    if TRUE in (a, b):
        return TRUE
    if a == FALSE:
        return b
    if b == FALSE:
        return a
    return BinaryOp("or", a, b)


def mk_not(a):
    if isinstance(a, Bool):
        return Bool(not a.value)
    if isinstance(a, UnaryOp) and a.op == "not":
        return a.operand
    return UnaryOp("not", a)


def mk_implies(a, b):
    if a == TRUE:
        return b
    if b == TRUE or a == FALSE:
        return TRUE
    return BinaryOp("==>", a, b)


def conj(items):
    result = TRUE
    for item in items:
        result = mk_and(result, item)
    return result


def simplify(e):
    """Свёртка констант снизу вверх и тривиальные тождества (x == x, (x + 1) + 1)."""
    if isinstance(e, Quant):
        body = simplify(e.body)
        if isinstance(body, Bool):
            return body
        return Quant(e.kind, e.var, body)
    if isinstance(e, ArrayIndex):
        return ArrayIndex(simplify(e.base), simplify(e.index))
    if isinstance(e, Call):
        return Call(e.name, [simplify(a) for a in e.args])
    if isinstance(e, UnaryOp):
        x = simplify(e.operand)
        if e.op == "not":
            return mk_not(x)
        if isinstance(x, Int):
            return Int(-x.value)
        return UnaryOp(e.op, x)
    if not isinstance(e, BinaryOp):
        return e
    l, r = simplify(e.left), simplify(e.right)
    if e.op == "and":
        return mk_and(l, r)
    if e.op == "or":
        return mk_or(l, r)
    if e.op == "==>":
        return mk_implies(l, r)
    if isinstance(l, Int) and isinstance(r, Int):
        a, b = l.value, r.value
        if e.op in ("+", "-", "*"):
            return Int({"+": a + b, "-": a - b, "*": a * b}[e.op])
        if e.op == "/" and b != 0:
            return Int(tdiv(a, b))
        if e.op in ("==", "!=", "<", "<=", ">", ">="):
            return Bool({"==": a == b, "!=": a != b, "<": a < b,
                         "<=": a <= b, ">": a > b, ">=": a >= b}[e.op])
    if e.op in ("==", "<=", ">=") and l == r:      # x == x, x <= x
        return TRUE
    if e.op in ("!=", "<", ">") and l == r:
        return FALSE
    if e.op in ("+", "-") and isinstance(r, Int) and isinstance(l, BinaryOp) \
            and l.op in ("+", "-") and isinstance(l.right, Int):   # (x + 1) + 1 -> x + 2
        c = (l.right.value if l.op == "+" else -l.right.value) + (r.value if e.op == "+" else -r.value)
        return simplify(BinaryOp("+" if c >= 0 else "-", l.left, Int(abs(c))))
    if e.op == "+" and r == Int(0):
        return l
    if e.op == "+" and l == Int(0):
        return r
    if e.op == "-" and r == Int(0):
        return l
    return BinaryOp(e.op, l, r)


# ЭТАП 2. Подстановка Q[e/x] и условия определённости
def free_vars(e, acc=None, bound=()):
    if acc is None:
        acc = []
    if isinstance(e, Ident):
        if e.name not in acc and e.name not in bound:
            acc.append(e.name)
    elif isinstance(e, BinaryOp):
        free_vars(e.left, acc, bound)
        free_vars(e.right, acc, bound)
    elif isinstance(e, UnaryOp):
        free_vars(e.operand, acc, bound)
    elif isinstance(e, ArrayIndex):
        free_vars(e.base, acc, bound)
        free_vars(e.index, acc, bound)
    elif isinstance(e, Call):
        for a in e.args:
            free_vars(a, acc, bound)
    elif isinstance(e, Quant):
        free_vars(e.body, acc, bound + (e.var,))
    return acc


# ЗАЩИТА_HW6_В02: Подстановка Q[e/x] идёт в ПОСТусловие; под квантором связанная k
#                 не заменяется, а при захвате (k входит в e) переименовывается в k1.
def subst(q, name: str, value):
    """Q[value/name]: заменить свободные вхождения name. Связанную переменную квантора
    переименовываем, если она встречается в value (иначе value "захватится")."""
    if isinstance(q, Ident):
        if q.name == name:
            return value
        return q
    if isinstance(q, BinaryOp):
        return BinaryOp(q.op, subst(q.left, name, value), subst(q.right, name, value))
    if isinstance(q, UnaryOp):
        return UnaryOp(q.op, subst(q.operand, name, value))
    if isinstance(q, ArrayIndex):
        return ArrayIndex(subst(q.base, name, value), subst(q.index, name, value))
    if isinstance(q, Call):
        return Call(q.name, [subst(a, name, value) for a in q.args])
    if isinstance(q, Quant):
        if q.var == name:
            return q
        var, body = q.var, q.body
        if var in free_vars(value):
            used = set(free_vars(body)) | set(free_vars(value))
            fresh = next(f"{var}{i}" for i in itertools.count(1) if f"{var}{i}" not in used)
            body, var = subst(body, var, Ident(fresh)), fresh
        return Quant(q.kind, var, subst(body, name, value))
    return q


# ЗАЩИТА_HW6_В22_ДЕЛЕНИЕ: Условия определённости: делитель != 0, индекс в границах массива.
def defined(e):
    """def(e): выражение вычислимо без ошибки времени выполнения:
    все делители != 0 и все индексы в границах массива."""
    conds = []

    def walk(x):
        if isinstance(x, BinaryOp):
            walk(x.left)
            walk(x.right)
            if x.op == "/":
                conds.append(BinaryOp("!=", x.right, Int(0)))
        elif isinstance(x, UnaryOp):
            walk(x.operand)
        elif isinstance(x, ArrayIndex):
            walk(x.base)
            walk(x.index)
            conds.append(BinaryOp("<=", Int(0), x.index))
            conds.append(BinaryOp("<", x.index, Call("length", [x.base])))
        elif isinstance(x, Call):
            if x.name != "length":
                raise NotImplementedError(f"вызов {x.name}(...) не поддержан (нужны контракты функций)")
            for a in x.args:
                walk(a)
    walk(e)
    return conj(conds)


# ЭТАП 3. Печать формул в синтаксисе Funny (+ '==>', forall, exists), с минимумом скобок
PREC = {"==>": 0, "or": 1, "and": 2, "==": 4, "!=": 4, "<": 4, "<=": 4, ">": 4, ">=": 4,
        "+": 5, "-": 5, "*": 6, "/": 6}


def show(e, ctx: int = 0) -> str:
    if isinstance(e, Int):
        text, p = str(e.value), (7 if e.value < 0 else 8)
    elif isinstance(e, Bool):
        text, p = ("true" if e.value else "false"), 8
    elif isinstance(e, Ident):
        text, p = e.name, 8
    elif isinstance(e, ArrayIndex):
        text, p = f"{show(e.base, 8)}[{show(e.index)}]", 8
    elif isinstance(e, Call):
        text, p = f"{e.name}({', '.join(show(a) for a in e.args)})", 8
    elif isinstance(e, Quant):
        text, p = f"{e.kind} {e.var}: {show(e.body)}", 0
        if ctx > 0:
            return f"({text})"
        return text
    elif isinstance(e, UnaryOp):
        if e.op == "not":
            text, p = f"not {show(e.operand, 8)}", 3
        else:
            text, p = f"-{show(e.operand, 7)}", 7
    elif isinstance(e, BinaryOp):
        p = PREC[e.op]
        if e.op == "==>":            # правоассоциативна
            left, right = show(e.left, p + 1), show(e.right, p)
        elif p == 4:                 # сравнения неассоциативны
            left, right = show(e.left, 5), show(e.right, 5)
        elif e.op in ("and", "or"):  # ассоциативны: a and (b and c) = a and b and c
            left, right = show(e.left, p), show(e.right, p)
        else:                        # левоассоциативны
            left, right = show(e.left, p), show(e.right, p + 1)
        text = f"{left} {e.op} {right}"
    else:
        raise TypeError(f"не формула: {e!r}")
    if p < ctx:
        return f"({text})"
    return text


def show_stmt(s) -> str:
    if isinstance(s, Assign):
        return f"{show(s.target)} = {show(s.value)}"
    if isinstance(s, VarDecl):
        if s.init is None:
            return f"var {s.name}"
        return f"var {s.name} = {show(s.init)}"
    if isinstance(s, If):
        return f"if ({show(s.cond)}) ..."
    if isinstance(s, While):
        return f"while ({show(s.cond)}) ..."
    if isinstance(s, Assert):
        return f"assert {show(s.expr)}"
    if isinstance(s, Assume):
        return f"assume {show(s.expr)}"
    return type(s).__name__


# ЭТАП 4. Аннотации в комментариях: варианты и спецификации с кванторами
TOKEN = re.compile(r"\s*(==>|==|!=|<=|>=|\d+|[A-Za-z_]\w*|[-+*/<>()\[\]:,])")


class SpecParser:
    """Рекурсивный спуск для формул спецификации, уровни как в grammar.txt,
    сверху добавлены ==> (правоассоциативная) и кванторы (тело тянется до конца)."""

    def __init__(self, text: str):
        self.toks, pos = [], 0
        text = text.rstrip()
        while pos < len(text):
            m = TOKEN.match(text, pos)
            if not m:
                raise ValueError(f"не разобрать спецификацию: {text[pos:]!r}")
            self.toks.append(m.group(1))
            pos = m.end()
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self, expected=None):
        tok = self.peek()
        if tok is None or (expected and tok != expected):
            raise ValueError(f"ожидалось {expected!r}, получено {tok!r}")
        self.i += 1
        return tok

    def parse(self):
        e = self.formula()
        if self.peek() is not None:
            raise ValueError(f"лишнее в спецификации: {self.peek()!r}")
        return e

    def formula(self):
        if self.peek() in ("forall", "exists"):
            kind = self.take()
            var = self.take()
            self.take(":")
            return Quant(kind, var, self.formula())
        left = self.binary(1)
        if self.peek() == "==>":
            self.take()
            return BinaryOp("==>", left, self.formula())
        return left

    LEVELS = {1: ("or",), 2: ("and",), 5: ("+", "-"), 6: ("*", "/")}

    def binary(self, level):
        """Уровни: 1 or, 2 and, 3 not, (сравнение), 5 + -, 6 * /, 7 унарный минус."""
        if level == 7:
            return self.unary()
        if level == 3:
            if self.peek() == "not":
                self.take()
                return UnaryOp("not", self.binary(3))
            return self.cmp()
        nxt = 3 if level == 2 else level + 1
        e = self.binary(nxt)
        while self.peek() in self.LEVELS[level]:
            op = self.take()
            e = BinaryOp(op, e, self.binary(nxt))
        return e

    def cmp(self):
        e = self.binary(5)
        if self.peek() in ("==", "!=", "<", "<=", ">", ">="):
            op = self.take()
            e = BinaryOp(op, e, self.binary(5))
        return e

    def unary(self):
        if self.peek() == "-":
            self.take()
            return UnaryOp("-", self.unary())
        return self.primary()

    def primary(self):
        tok = self.take()
        if tok.isdigit():
            e = Int(int(tok))
        elif tok in ("true", "false"):
            e = Bool(tok == "true")
        elif tok == "(":
            e = self.formula()
            self.take(")")
        elif tok == "length":
            self.take("(")
            e = Call("length", [self.formula()])
            self.take(")")
        elif re.match(r"[A-Za-z_]", tok):
            e = Ident(tok)
        else:
            raise ValueError(f"неожиданный токен {tok!r}")
        while self.peek() == "[":
            self.take()
            idx = self.formula()
            self.take("]")
            e = ArrayIndex(e, idx)
        return e




@dataclass
class Annotations:
    variants: Dict[int, object] = field(default_factory=dict)            # строка while -> V
    func: Dict[int, Dict[str, list]] = field(default_factory=dict)       # строка function -> {requires, ensures}
    loop: Dict[int, list] = field(default_factory=dict)                  # строка while -> [инварианты]


# ЗАЩИТА_HW6_В25_АННОТАЦИИ: invariant, //@ (кванторы) и // decreases: - аннотации для while.
def read_annotations(text: str) -> Annotations:
    ann = Annotations()
    pending_func, pending_loop = {"requires": [], "ensures": []}, []
    for no, line in enumerate(text.splitlines(), start=1):
        code = line.split("//", 1)[0]
        m = re.search(r"\bwhile\b.*//\s*decreases:\s*(.+?)\s*$", line)
        if m:
            ann.variants[no] = SpecParser(m.group(1)).parse()
        m = re.match(r"\s*//@\s*(requires|ensures|invariant)\s+(.+?)\s*$", line)
        if m:
            formula = SpecParser(m.group(2)).parse()
            if m.group(1) == "invariant":
                pending_loop.append(formula)
            else:
                pending_func[m.group(1)].append(formula)
            continue
        if re.search(r"\bfunction\b", code):
            ann.func[no] = pending_func
            pending_func = {"requires": [], "ensures": []}
        if re.search(r"\bwhile\b", code):
            ann.loop[no] = pending_loop
            pending_loop = []
    return ann


def pre_of(f: Function, ann: Annotations):
    extra = ann.func.get(f.pos[0], {}).get("requires", [])
    return conj(([f.requires] if f.requires is not None else []) + extra)


def post_of(f: Function, ann: Annotations):
    extra = ann.func.get(f.pos[0], {}).get("ensures", [])
    return conj(([f.ensures] if f.ensures is not None else []) + extra)


def inv_of(s: While, ann: Annotations):
    extra = ann.loop.get(s.pos[0], [])
    if s.invariant is None and not extra:
        return None
    return conj(([s.invariant] if s.invariant is not None else []) + extra)


# ЭТАП 5. Правила wp для операторов Funny
@dataclass
class VC:
    name: str        # что проверяет условие
    formula: object
    rule: str        # откуда взялось


@dataclass
class Generator:
    ann: Annotations
    trace: List[str] = field(default_factory=list)
    vcs: List[VC] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    depth: int = 0

    def log(self, text: str):
        self.trace.append("  " * self.depth + text)

    # ЗАЩИТА_HW6_В08_SEQ: wp(S1; S2, Q) = wp(S1, wp(S2, Q)): обход блока С КОНЦА, R не ищем.
    # ЗАЩИТА_HW6_В22_ПОРЯДОК: Перепутанный порядок композиции - это обход блока с начала.
    def wp_block(self, stmts, q, collect=True):
        # wp(S1; S2, Q) = wp(S1, wp(S2, Q)) - идём с конца блока
        for s in reversed(stmts):
            q = self.wp(s, q, collect)
        return q

    def wp(self, s, q, collect=True):
        if isinstance(s, Block):
            return self.wp_block(s.stmts, q, collect)
        # ЗАЩИТА_HW6_В08_ASSIGN: wp(x = e, Q) = def(e) and Q[e/x] - подстановка «назад».
        # ЗАЩИТА_HW6_В22_ПОДСТАНОВКА: Подстановка делается в q (постусловие), не в предусловие.
        if isinstance(s, Assign) or (isinstance(s, VarDecl) and s.init is not None):
            # wp(x = e, Q) = def(e) and Q[e/x]
            if isinstance(s, Assign):
                if not isinstance(s.target, Ident):
                    raise NotImplementedError("запись в элемент массива не поддержана (нужен store)")
                name, value = s.target.name, s.value
            else:
                name, value = s.name, s.init
            res = simplify(mk_and(defined(value), subst(q, name, value)))
            if collect:
                self.log(f"[присв.] wp({show_stmt(s)}, {show(q)})  =  {show(res)}")
            return res
        if isinstance(s, VarDecl):
            # var x без инициализации: x произволен, Q остаётся (x свободна = "для любого x")
            if collect:
                self.log(f"[var]    wp({show_stmt(s)}, Q) = Q")
            return q
        # ЗАЩИТА_HW6_В09: wp(if) = (c ==> wp(S1,Q)) and (not c ==> wp(S2,Q)) - две импликации.
        # ЗАЩИТА_HW6_В04: Каждая ветка считается отдельно со своим условием c / not c.
        if isinstance(s, If):
            # wp(if c S1 else S2, Q) = def(c) and (c ==> wp(S1,Q)) and (not c ==> wp(S2,Q))
            if collect:
                self.log(f"[if]     {show_stmt(s)}: ветки считаются для Q = {show(q)}")
            self.depth += 1
            w1 = self.wp(s.then, q, collect)
            # ЗАЩИТА_HW6_В22_ВЕТКА: if без else - вторая ветка skip: wp(skip, Q) = Q, ветка не теряется.
            w2 = q if s.else_ is None else self.wp(s.else_, q, collect)
            self.depth -= 1
            res = simplify(conj([defined(s.cond), mk_implies(s.cond, w1),
                                 mk_implies(mk_not(s.cond), w2)]))
            if collect:
                self.log(f"[if]     wp = {show(res)}")
            return res
        if isinstance(s, Assert):
            res = simplify(conj([defined(s.expr), s.expr, q]))
            if collect:
                self.log(f"[assert] wp = {show(res)}")
            return res
        if isinstance(s, Assume):
            res = simplify(mk_implies(s.expr, q))
            if collect:
                self.log(f"[assume] wp = {show(res)}")
            return res
        if isinstance(s, While):
            return self.wp_while(s, q, collect)
        raise NotImplementedError(f"оператор {type(s).__name__} не поддержан")

    # ЭТАП 6. Цикл: инвариант вместо неподвижной точки; три свойства I и два для варианта
    # ЗАЩИТА_HW6_В26: Цикл -> список VC: сохранение I, полезность (выход), def(c),
    #                 вариант >= 0, вариант убывает; инициализация - в главном VC.
    # ЗАЩИТА_HW6_В10: Неподвижную точку не считаем: wp(while, Q) заменяется на I.
    def wp_while(self, s: While, q, collect):
        inv, c = inv_of(s, self.ann), s.cond
        line = s.pos[0]
        if inv is None:
            # ЗАЩИТА_HW6_В22_WHILE: wp(while) «в лоб» не берётся: без инварианта - ошибка.
            raise ValueError(f"строка {line}: у while нет инварианта - wp не вычислить")
        if not collect:            # повторный проход по телу (для варианта): VC уже собраны
            return inv
        self.log(f"[while]  строка {line}: инвариант I = {show(inv)}")
        self.depth += 1
        body_wp = self.wp(s.body, inv)
        self.depth -= 1
        self.vcs.append(VC(f"while@{line}: I сохраняется", simplify(mk_implies(mk_and(inv, c), body_wp)),
                           "I and c ==> wp(тело, I)"))
        self.vcs.append(VC(f"while@{line}: I на выходе даёт Q", simplify(mk_implies(mk_and(inv, mk_not(c)), q)),
                           "I and not c ==> Q"))
        dc = defined(c)
        if dc != TRUE:
            self.vcs.append(VC(f"while@{line}: условие определено", simplify(mk_implies(inv, dc)),
                               "I ==> def(c)"))
        var = self.ann.variants.get(line)
        if var is None:
            self.warnings.append(f"while@{line}: нет '// decreases:' - только частичная корректность")
        else:
            # ЗАЩИТА_HW6_В15: Завершение: I and c ==> V >= 0 и I and c and V0 == V ==> wp(тело, V < V0).
            v0 = Ident("V0")
            self.vcs.append(VC(f"while@{line}: вариант >= 0",
                               simplify(mk_implies(mk_and(inv, c), BinaryOp(">=", var, Int(0)))),
                               "I and c ==> V >= 0"))
            dec = self.wp(s.body, BinaryOp("<", var, v0), collect=False)
            self.vcs.append(VC(f"while@{line}: вариант убывает",
                               simplify(mk_implies(conj([inv, c, BinaryOp("==", v0, var)]), dec)),
                               "I and c and V0 == V ==> wp(тело, V < V0)"))
        self.log(f"[while]  wp(while, Q) = I = {show(inv)}  (+ VC сохранения и выхода)")
        return inv


# ЗАЩИТА_HW6_В25: VC = P ==> wp(тело, Q); для ; и if хватает структуры AST, для while - аннотаций.
# ЗАЩИТА_HW6_В21: Подтверждение P: главное VC P ==> wp(S, Q); опровержение = P слабее wp.
def function_vcs(f: Function, ann: Annotations) -> Generator:
    """VC функции: главное P ==> wp(тело, Q) (оно же «I верен при входе») и VC всех циклов."""
    gen = Generator(ann)
    pre, post = pre_of(f, ann), post_of(f, ann)
    gen.log(f"Q = {show(post)}")
    body = gen.wp(f.body, post)
    gen.vcs.insert(0, VC("главное: P ==> wp(тело, Q)", simplify(mk_implies(pre, body)),
                         "P ==> wp(S, Q)"))
    return gen


# ЭТАП 7. Проверка VC: z3 (доказательство) и перебор (страховка)
def var_types(f: Function) -> Dict[str, str]:
    types = {}

    def base(t):
        if t is None:
            return "int"
        if t.dims or t.base == "array":
            return "array"
        return t.base
    for name, t in zip(f.params, f.param_types or [None] * len(f.params)):
        types[name] = base(t)
    types[f.returns] = base(f.returns_type)

    def walk(node):
        if isinstance(node, VarDecl):
            types[node.name] = base(node.type_)
        for child in getattr(node, "stmts", []) or []:
            walk(child)
        for attr in ("then", "else_", "body"):
            sub = getattr(node, attr, None)
            if isinstance(sub, Block):
                walk(sub)
    walk(f.body)
    return types


def to_z3(e, env, lengths):
    if isinstance(e, Int):
        return z3.IntVal(e.value)
    if isinstance(e, Bool):
        return z3.BoolVal(e.value)
    if isinstance(e, Ident):
        return env[e.name]
    if isinstance(e, ArrayIndex):
        return z3.Select(to_z3(e.base, env, lengths), to_z3(e.index, env, lengths))
    if isinstance(e, Call):            # только length(имя массива)
        return lengths[e.args[0].name]
    if isinstance(e, Quant):
        k = z3.Int(e.var)
        inner = dict(env, **{e.var: k})
        body = to_z3(e.body, inner, lengths)
        return z3.ForAll([k], body) if e.kind == "forall" else z3.Exists([k], body)
    if isinstance(e, UnaryOp):
        x = to_z3(e.operand, env, lengths)
        if e.op == "not":
            return z3.Not(x)
        return -x
    l, r = to_z3(e.left, env, lengths), to_z3(e.right, env, lengths)
    op = e.op
    if op == "==>":
        return z3.Implies(l, r)
    if op == "and":
        return z3.And(l, r)
    if op == "or":
        return z3.Or(l, r)
    if op == "/":
        # z3 делит по Евклиду; Funny - с усечением к нулю. Выражаем через модули.
        q = z3.If(l >= 0, 1, -1) * z3.If(r >= 0, 1, -1)
        return q * (z3.If(l >= 0, l, -l) / z3.If(r >= 0, r, -r))
    return {"+": lambda: l + r, "-": lambda: l - r, "*": lambda: l * r,
            "==": lambda: l == r, "!=": lambda: l != r, "<": lambda: l < r,
            "<=": lambda: l <= r, ">": lambda: l > r, ">=": lambda: l >= r}[op]()


# ЗАЩИТА_HW6_В12: Проверяем not VC: sat -> модель z3 = показывающее состояние (контрпример).
def prove(formula, types, timeout_ms=20000):
    names = free_vars(formula)
    env, lengths = {}, {}
    for n in names:
        if types.get(n) == "array":
            env[n] = z3.Array(n, z3.IntSort(), z3.IntSort())
            lengths[n] = z3.Int(f"length({n})")
        elif types.get(n) == "bool":
            env[n] = z3.Bool(n)
        else:
            env[n] = z3.Int(n)
    solver = z3.Solver()
    solver.set("timeout", timeout_ms)
    for ln in lengths.values():
        solver.add(ln >= 0)
    solver.add(z3.Not(to_z3(formula, env, lengths)))
    res = solver.check()
    if res == z3.unsat:
        return "ДОКАЗАНО", None
    if res == z3.sat:
        m = solver.model()
        parts = []
        for n in names:
            if n in lengths:
                ln = m.eval(lengths[n], model_completion=True).as_long()
                vals = [m.eval(z3.Select(env[n], j), model_completion=True) for j in range(min(ln, 8))]
                parts.append(f"{n}=[{', '.join(map(str, vals))}]")
            else:
                parts.append(f"{n}={m.eval(env[n], model_completion=True)}")
        return "ОПРОВЕРГНУТО", ", ".join(parts)
    return "НЕ РЕШЕНО", solver.reason_unknown()


def evaluate(e, env):
    """Значение формулы/выражения в состоянии env (массивы - списки Python).
    Кванторы перебираются по [-2, max длина массива + 2] - для кванторов
    с ограждением 0 <= k < length(a) этого достаточно."""
    if isinstance(e, (Int, Bool)):
        return e.value
    if isinstance(e, Ident):
        return env[e.name]
    if isinstance(e, ArrayIndex):
        arr, idx = evaluate(e.base, env), evaluate(e.index, env)
        if not 0 <= idx < len(arr):
            raise IndexError(idx)
        return arr[idx]
    if isinstance(e, Call):
        return len(evaluate(e.args[0], env))
    if isinstance(e, Quant):
        top = max([len(v) for v in env.values() if isinstance(v, list)] + [0]) + 2
        vals = (evaluate(e.body, dict(env, **{e.var: k})) for k in range(-2, top + 1))
        return all(vals) if e.kind == "forall" else any(vals)
    if isinstance(e, UnaryOp):
        x = evaluate(e.operand, env)
        return (not x) if e.op == "not" else -x
    op = e.op
    if op == "==>":
        return (not evaluate(e.left, env)) or evaluate(e.right, env)
    if op == "and":
        return evaluate(e.left, env) and evaluate(e.right, env)
    if op == "or":
        return evaluate(e.left, env) or evaluate(e.right, env)
    a, b = evaluate(e.left, env), evaluate(e.right, env)
    if op == "/":
        return tdiv(a, b)  # ZeroDivisionError ловит вызывающий
    return {"+": a + b, "-": a - b, "*": a * b, "==": a == b, "!=": a != b,
            "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]


def sample_check(formula, types, box=4, budget=200_000, seed=6):
    """Перебор: все точки куба [-box, box]^k, если их немного; иначе (и при массивах)
    случайные точки: целые из [-50, 50] (с массивами - из [-5, 5]), массивы длины 0..5."""
    names = free_vars(formula)
    arrays = any(types.get(n) == "array" for n in names)
    choices = [[False, True] if types.get(n) == "bool" else list(range(-box, box + 1)) for n in names]
    total = 1
    for c in choices:
        total *= len(c)
    if total <= budget and not arrays:
        points = itertools.product(*choices)
    else:
        rnd = random.Random(seed)
        total = 50_000 if arrays else budget
        lim = 5 if arrays else 50

        def value(n):
            t = types.get(n)
            if t == "bool":
                return rnd.choice([False, True])
            if t == "array":
                return [rnd.randint(-3, 3) for _ in range(rnd.randint(0, 5))]
            return rnd.randint(-lim, lim)
        points = (tuple(value(n) for n in names) for _ in range(total))
    for point in points:
        env = dict(zip(names, point))
        try:
            ok = evaluate(formula, env)
        except (ZeroDivisionError, IndexError):
            continue
        if not ok:
            return False, ", ".join(f"{k}={v}" for k, v in env.items()), total
    return True, None, total


# ЭТАП 8. Отчёт по функциям
# ЗАЩИТА_HW6_В27: VC-генератор работает на AST после семантики (analyze), до IR и оптимизаций HW4.
def load(path: Path):
    text = path.read_text(encoding="utf-8")
    return analyze(text), read_annotations(text)


def run(path: Path, trace: bool, only: Optional[str]) -> int:
    analysis, ann = load(path)
    if not analysis.ok:
        for d in analysis.errors:
            print(d)
        return 2
    failed = 0
    if z3 is None:
        print("(z3 не установлен: pip install z3-solver; ниже только перебор)\n")
    for f in analysis.program.functions:
        if only and f.name != only:
            continue
        print(f"=== {f.name} ===")
        print(f"P: {show(pre_of(f, ann))}")
        print(f"Q: {show(post_of(f, ann))}")
        gen = function_vcs(f, ann)
        if trace:
            print("Вывод wp (снизу вверх по тексту программы):")
            for line in gen.trace:
                print("  " + line)
        for w in gen.warnings:
            print(f"! {w}")
        types = var_types(f)
        for i, vc in enumerate(gen.vcs, start=1):
            print(f"VC{i} [{vc.name}]  ({vc.rule})")
            print(f"    {show(vc.formula)}")
            ok_s, cex_s, n = sample_check(vc.formula, types)
            where = f"перебор ({n} точек)" if free_vars(vc.formula) else "перебор (без переменных)"
            line = f"    {where}: " + ("верно" if ok_s else f"НАРУШЕНО при {cex_s}")
            if z3 is not None:
                verdict, info = prove(vc.formula, types)
                line = f"    z3: {verdict}" + (f" ({info})" if info else "") + ";" + line[3:]
                if verdict != "ДОКАЗАНО":
                    failed += 1
            elif not ok_s:
                failed += 1
            print(line)
        print()
    print(f"Итог: {'все VC выполнены' if failed == 0 else f'не выполнено VC: {failed}'}")
    return 0 if failed == 0 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="VC-генератор (wp) для Funny")
    ap.add_argument("file", type=Path)
    ap.add_argument("--trace", action="store_true", help="печатать вывод wp по шагам")
    ap.add_argument("--function", help="только эта функция")
    args = ap.parse_args(argv)
    return run(args.file, args.trace, args.function)


if __name__ == "__main__":
    sys.exit(main())
