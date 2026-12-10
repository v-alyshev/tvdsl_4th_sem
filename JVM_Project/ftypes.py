"""ЭТАП 14 [HW3]. Типы Funny и унификация.

Подэтапы (поиск: Ctrl+Shift+F -> «ЭТАП 14»):
  ЭТАП 14.1. Представление типов: Prim, ArrayT, FuncT, TVar, ERROR
  ЭТАП 14.2. prune / zonk / show — подставить известное и напечатать
  ЭТАП 14.3. Унификация (Робинсон): unify, проверка вхождения, откат

Типы печатаются как на слайдах: int, bool, string, array<int>, func(int, int) -> bool.

Пример: var xs = [];  xs = [1, 2];
  [] имеет тип array<?T1> (тип элементов пока неизвестен), [1, 2] — array<int>;
  unify(array<?T1>, array<int>) -> unify(?T1, int) -> ?T1 := int, и xs становится array<int>.

Типы:
    int, bool, string        — Prim (по одному экземпляру: INT, BOOL, STRING)
    array<T>                 — ArrayT(elem), вложенность любая: array<array<int>>
    func(T1, ..., Tn) -> R   — FuncT(params, ret): тип функции (функции не первоклассные,
                               но их сигнатуры сравниваются унификацией)
    ?T7                      — TVar: переменная типа, ещё не известный тип (вывод типов)
    <error>                  — ERROR: тип «уже сломанного» выражения; унифицируется с чем угодно,
                               чтобы одна ошибка не порождала лавину следующих

Унификация (Робинсон, union-find через ссылку TVar.ref):
    unify(a, b): обе стороны «прореживаются» (prune — идём по ссылкам до конца);
      TVar ~ t     → привязать переменную к t (с проверкой вхождения: ?T ~ ?T[] — бесконечный тип);
      Prim ~ Prim  → имена совпадают;
      array<A> ~ array<B>  → unify(A, B);
      func ~ func  → одинаковое число параметров, попарно параметры и результаты;
      ERROR ~ t    → успех без привязки.
    Все привязки пишутся в trail. Если унификация не удалась, частичные привязки откатываются,
    поэтому неудачная попытка не портит состояние. На этом же построен перебор перегрузок
    (mark → пробуем → rollback).
"""
from __future__ import annotations

from typing import List, Set


# ЭТАП 14.1. Представление типов.
class Type:
    __slots__ = ()

    def __str__(self) -> str:
        return show(self)

    __repr__ = __str__


class Prim(Type):
    __slots__ = ("name",)

    def __init__(self, name: str):
        self.name = name


class ArrayT(Type):
    __slots__ = ("elem",)

    def __init__(self, elem: Type):
        self.elem = elem


class FuncT(Type):
    __slots__ = ("params", "ret")

    def __init__(self, params: List[Type], ret: Type):
        self.params = list(params)
        self.ret = ret


# ЭТАП 19 [JVM]. Кортеж результатов функции с несколькими returns: (int, int).
# Это не тип значения: его нельзя положить в переменную, только разобрать q, r = f(x).
class TupleT(Type):
    __slots__ = ("items",)

    def __init__(self, items: List[Type]):
        self.items = list(items)


class TVar(Type):
    __slots__ = ("id", "ref")

    def __init__(self, id_: int):
        self.id = id_
        self.ref = None


class ErrorT(Type):
    __slots__ = ()


INT, BOOL, STRING = Prim("int"), Prim("bool"), Prim("string")
PRIMS = {"int": INT, "bool": BOOL, "string": STRING}
ERROR = ErrorT()


# ЭТАП 14.2. Операции над типами.
#   prune(t) — пройти по ссылкам переменной типа до конца: ?T1 -> ?T2 -> int  даёт int;
#   zonk(t)  — то же, но рекурсивно внутри массивов и функций (для печати и вывода);
#   show(t)  — строка: int, array<bool>, func(int, int) -> bool, ?T3, <error>.
def prune(t: Type) -> Type:
    while isinstance(t, TVar) and t.ref is not None:
        t = t.ref
    return t


def zonk(t: Type) -> Type:
    """Полностью подставить все известные переменные типа."""
    t = prune(t)
    if isinstance(t, ArrayT):
        return ArrayT(zonk(t.elem))
    if isinstance(t, FuncT):
        return FuncT([zonk(p) for p in t.params], zonk(t.ret))
    if isinstance(t, TupleT):
        return TupleT([zonk(x) for x in t.items])
    return t


def show(t: Type) -> str:
    t = prune(t)
    if isinstance(t, Prim):
        return t.name
    if isinstance(t, ArrayT):
        return f"array<{show(t.elem)}>"
    if isinstance(t, FuncT):
        return f"func({', '.join(show(p) for p in t.params)}) -> {show(t.ret)}"
    if isinstance(t, TupleT):
        return f"({', '.join(show(x) for x in t.items)})"
    if isinstance(t, TVar):
        return f"?T{t.id}"
    return "<error>"


def free_vars(t: Type) -> Set[int]:
    t = prune(t)
    if isinstance(t, TVar):
        return {t.id}
    if isinstance(t, ArrayT):
        return free_vars(t.elem)
    if isinstance(t, FuncT):
        out = free_vars(t.ret)
        for p in t.params:
            out |= free_vars(p)
        return out
    if isinstance(t, TupleT):
        out = set()
        for x in t.items:
            out |= free_vars(x)
        return out
    return set()


def has_error(t: Type) -> bool:
    t = prune(t)
    if isinstance(t, ErrorT):
        return True
    if isinstance(t, ArrayT):
        return has_error(t.elem)
    if isinstance(t, FuncT):
        return has_error(t.ret) or any(has_error(p) for p in t.params)
    if isinstance(t, TupleT):
        return any(has_error(x) for x in t.items)
    return False


def array_of(base: Type, dims: int) -> Type:
    for _ in range(dims):
        base = ArrayT(base)
    return base


# ЭТАП 14.3. Унификация. «Сделать два типа одинаковыми, подобрав значения
# переменных типа». Используется везде, где типы должны совпасть:
#   x = e            unify(тип x, тип e)
#   f(a1, a2)        unify(func(P1, P2) -> R, func(тип a1, тип a2) -> ?)
#   a[i]             unify(тип a, ?T[])  — a обязан быть массивом, элемент ?T
# Если не удалось (int против bool) — вызывающий пишет ошибку с позицией.
class Unifier:
    def __init__(self):
        self.trail: List[TVar] = []
        self.counter = 0
        self.occurs_failure = False      # причина последней неудачи — бесконечный тип

    def fresh(self) -> TVar:
        self.counter += 1
        return TVar(self.counter)

    def mark(self) -> int:
        return len(self.trail)

    def rollback(self, mark: int) -> None:
        while len(self.trail) > mark:
            self.trail.pop().ref = None

    def unify(self, a: Type, b: Type) -> bool:
        m = self.mark()
        self.occurs_failure = False
        ok = self._unify(a, b)
        if not ok:
            self.rollback(m)
        return ok

    def _unify(self, a: Type, b: Type) -> bool:
        a, b = prune(a), prune(b)
        if a is b:
            return True
        if isinstance(a, ErrorT) or isinstance(b, ErrorT):   # ВОПРОС ЗАЩИТЫ: фиктивный тип совместим со всем
            return True
        if isinstance(a, TVar):
            return self._bind(a, b)
        if isinstance(b, TVar):
            return self._bind(b, a)
        if isinstance(a, Prim) and isinstance(b, Prim):
            return a.name == b.name
        # ВОПРОС ЗАЩИТЫ: почему array<int> и array<bool> не унифицируются — массивы
        # унифицируются по типу элемента, а unify(int, bool) — ошибка.
        if isinstance(a, ArrayT) and isinstance(b, ArrayT):
            return self._unify(a.elem, b.elem)
        if isinstance(a, FuncT) and isinstance(b, FuncT):
            if len(a.params) != len(b.params):
                return False
            return all(self._unify(x, y) for x, y in zip(a.params, b.params)) and self._unify(a.ret, b.ret)
        if isinstance(a, TupleT) and isinstance(b, TupleT):
            return len(a.items) == len(b.items) and all(self._unify(x, y) for x, y in zip(a.items, b.items))
        return False

    def _bind(self, v: TVar, t: Type) -> bool:
        if self._occurs(v, t):
            self.occurs_failure = True
            return False
        v.ref = t
        self.trail.append(v)
        return True

    def _occurs(self, v: TVar, t: Type) -> bool:
        t = prune(t)
        if t is v:
            return True
        if isinstance(t, ArrayT):
            return self._occurs(v, t.elem)
        if isinstance(t, FuncT):
            return self._occurs(v, t.ret) or any(self._occurs(v, p) for p in t.params)
        if isinstance(t, TupleT):
            return any(self._occurs(v, x) for x in t.items)
        return False


# ЭТАП 14.4. unify в форме слайдов 14–15: вернуть общий тип или бросить SemanticError.
#   unify(int, int)                     = int
#   unify(int, bool)                    -> SemanticError: cannot unify int and bool
#   unify(array<int>, array<int>)       = array<int>
#   unify(array<int>, array<bool>)      -> SemanticError (элементы int и bool не совпадают)
# Внутри — тот же Unifier, поэтому работает и с переменными типа (?T) для вывода типов.
_DEFAULT = Unifier()


def unify(t1: Type, t2: Type, unifier: Unifier = None) -> Type:
    from errors import SemanticError
    u = unifier or _DEFAULT
    if not u.unify(t1, t2):
        raise SemanticError(f"cannot unify {show(t1)} and {show(t2)}")
    return zonk(t1)
