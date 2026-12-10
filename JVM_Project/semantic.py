"""ЭТАП 16 [HW3]. Семантический анализ: SymbolTable, Symbol, SemanticAnalyzer.

Подэтапы (поиск: Ctrl+Shift+F -> «ЭТАП 16»):
  ЭТАП 16.1. Проход 1: сигнатуры всех функций -> глобальная область
  ЭТАП 16.2. Проход 2: функция — параметры, контракты, тело
  ЭТАП 16.3. Объявления и поиск имён (redeclaration, use of undeclared)
  ЭТАП 16.4. Операторы: присваивание, var, if, while, assert, assume
  ЭТАП 16.5. Выражения: литералы, имена, индексация
  ЭТАП 16.6. Операторы и вызовы: правила типизации, перегрузки через унификацию
  ЭТАП 16.7. Вывод типов локальных переменных (бонус) и итоги функции
  ЭТАП 16.8. analyze(): текст -> аннотированный AST + список ошибок
  ЭТАП 19 [JVM]. Несколько результатов (кортеж), q, r = f(x); параметры только для чтения

Вход: AST из parser.py (ЭТАПЫ 5–9 + 13). Выход: те же узлы, но у каждого выражения есть
.ty (тип), у имени — .symbol (запись таблицы символов), у операторов и вызовов —
.signature (какая перегрузка выбрана); плюс список ошибок (ЭТАП 17, errors.py).

Пример со слайда «Пример neg_multiple_errors.funny»:
    function f() returns r: int {
      r = y;               -> error: use of undeclared 'y' at 2:7
      var x: bool = 1;     -> error: cannot assign int to bool at 3:17
      if (x) { r = true; } -> error: cannot assign bool to int at 4:12
    }
Три ошибки, не одна: после каждой анализ идёт дальше («фиктивный» тип, см. ниже).

«Фиктивный» тип (слайд «Не останавливаться на первой ошибке»). Выражение с ошибкой
получает тип <error> (ftypes.ERROR). Он совместим с ЛЮБЫМ типом, поэтому дальше ошибок
не порождает:  r = y + 1 + z  ->  ровно 2 ошибки (y и z), а не 5.
На слайде фиктивный тип — int; <error> лучше: с int  if (y) { }  дало бы лишнюю ошибку
«if condition must be bool, got int», а с <error> — нет.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import fields, is_dataclass
from typing import Callable, Dict, List, Optional, Tuple

import ftypes as T
from errors import SemanticError
from ftypes import BOOL, ERROR, INT, STRING, ArrayT, ErrorT, FuncT, TupleT
from funny_ast import (ArrayIndex, ArrayLit, Assert, Assign, Assume, BinaryOp, Block, Bool, Call,
                       Function, Ident, If, Int, Program, Str, TupleAssign, TypeName, UnaryOp, VarDecl,
                       While)
from lexer import Diagnostic
from symbols import Scope, Symbol, SymbolTable

__all__ = ["SymbolTable", "Symbol", "SemanticAnalyzer", "Analysis", "analyze"]

Factory = Callable[[T.Unifier], List[FuncT]]

# ЭТАП 16.6 (таблицы). Перегрузки: для каждого оператора / встроенной функции —
# список сигнатур-кандидатов (со свежими переменными типа на каждый вызов) и то,
# что печатается в ошибке как «requires ...».
BUILTINS: Dict[str, Tuple[Factory, str, str]] = {
    "length": (lambda u: [FuncT([ArrayT(u.fresh())], INT), FuncT([STRING], INT)],
               "length(array<T>) -> int, length(string) -> int", "array or string"),
    "str": (lambda u: [FuncT([INT], STRING), FuncT([BOOL], STRING)],
            "str(int) -> string, str(bool) -> string", "int or bool"),
}


def _same_type(u: T.Unifier) -> List[FuncT]:
    t = u.fresh()
    return [FuncT([t, t], BOOL)]


_ARITH = (lambda u: [FuncT([INT, INT], INT)], "int")
_LOGIC = (lambda u: [FuncT([BOOL, BOOL], BOOL)], "bool")
_ORDER = (lambda u: [FuncT([INT, INT], BOOL), FuncT([STRING, STRING], BOOL)], "int or string operands of the same type")
BINARY: Dict[str, Tuple[Factory, str]] = {
    "+": (lambda u: [FuncT([INT, INT], INT), FuncT([STRING, STRING], STRING)],
          "int or string operands of the same type"),
    "-": _ARITH, "*": _ARITH, "/": _ARITH,
    "and": _LOGIC, "or": _LOGIC,
    "<": _ORDER, "<=": _ORDER, ">": _ORDER, ">=": _ORDER,
    "==": (_same_type, "operands of the same type"),
    "!=": (_same_type, "operands of the same type"),
}
UNARY: Dict[str, Tuple[Factory, str]] = {
    "-": (lambda u: [FuncT([INT], INT)], "int"),
    "not": (lambda u: [FuncT([BOOL], BOOL)], "bool"),
}


def tstr(t) -> str:
    return T.show(T.zonk(t))


def ann_type(a: Optional[TypeName]) -> T.Type:
    """Тип из аннотации -> ftypes.Type.  array<array<int>> -> ArrayT(ArrayT(INT))."""
    if a is None:
        return ERROR
    return T.array_of(T.PRIMS[a.base], a.dims)


def walk(node):
    """Все узлы поддерева (предварительный проход по телу функции, тесты)."""
    if isinstance(node, list):
        for x in node:
            yield from walk(x)
    elif is_dataclass(node):
        yield node
        for f in fields(node):
            yield from walk(getattr(node, f.name))


class SemanticAnalyzer:
    def __init__(self, implicit_decl: bool = False, broken_functions=(), mutable_params: bool = True):
        self.diagnostics: List[Diagnostic] = []
        self.u = T.Unifier()
        self.implicit_decl = implicit_decl        # флаг --implicit: x = e; без var объявляет x (как в HW2)
        self.broken = set(broken_functions)       # функции со сломанным заголовком (ошибка уже есть)
        # ЭТАП 19: параметры только для чтения (требование ABI). mutable_params=True — как в HW3.
        self.mutable_params = mutable_params
        self.tuple_call = None                    # Call справа от q, r = f(x) — там кортеж разрешён
        self.table = SymbolTable()                # стек областей: [builtins, global, function, block...]
        for name, (_, doc, _) in BUILTINS.items():
            self.table.declare(Symbol(name, "builtin", None, 0, 0, doc=doc))
        self.globals = self.table.enter_scope("global")
        # состояние текущей функции
        self.fsyms: List[Symbol] = []
        self.closed: List[Symbol] = []
        self.fexprs: list = []
        self.deferred: list = []
        self.later: Dict[str, List[Tuple[int, int]]] = {}
        self.premature: set = set()
        self.current_decl: Optional[str] = None
        self.in_contract = False

    # ЭТАП 17. Запись ошибки: позиция узла + сообщение + пояснение. Анализ продолжается.
    def error(self, code: str, pos, msg: str, note: str = "") -> None:
        self.diagnostics.append(Diagnostic(pos[0], pos[1], msg, note, code, "error"))

    def warn(self, code: str, pos, msg: str, note: str = "") -> None:
        self.diagnostics.append(Diagnostic(pos[0], pos[1], msg, note, code, "warning"))

    def unify(self, t1, t2) -> bool:
        """Слайд «Унификация типов»: unify бросает SemanticError — здесь она ловится,
        и возвращается False, а сообщение (с позицией) пишет вызывающий."""
        try:
            T.unify(t1, t2, self.u)
            return True
        except SemanticError:
            return False

    # ЭТАП 16.1. Проход 1 (слайд «Порядок проверки: два прохода»): собрать сигнатуры
    # ВОПРОС ЗАЩИТЫ: почему сигнатуры функций собираются до проверки тел
    # ВСЕХ функций в глобальную область ДО проверки тел. Иначе в
    #   function a() returns r: int { r = b(); }
    #   function b() returns r: int { r = a(); }
    # при проверке a функция b ещё неизвестна -> ложная ошибка unknown function 'b'.
    #   function add(a: int, b: int) returns r: int   ->   global: add : func(int, int) -> int
    def check(self, prog: Program) -> None:
        for f in prog.functions:
            ptypes = f.param_types or [None] * len(f.params)
            for name, t, pos in zip(f.params, ptypes, self._param_pos(f)):
                if t is None:
                    self.error("E109", pos, f"missing type annotation for parameter '{name}'", f"write {name}: int")
            for rname, rt, rpos in zip(f.all_returns, f.all_return_types, self._returns_pos(f)):
                if rt is None:
                    self.error("E109", rpos, f"missing type annotation for return variable '{rname}'",
                               f"write returns {rname}: int")
            # ВОПРОС ЗАЩИТЫ: что такое сигнатура — имя + типы параметров + тип результата
            # ЭТАП 19: у функции с несколькими returns результат — кортеж (int, int).
            rtypes = [ann_type(t) for t in f.all_return_types]
            f.ty = FuncT([ann_type(t) for t in ptypes], rtypes[0] if len(rtypes) == 1 else TupleT(rtypes))
            name_pos = getattr(f, "name_pos", f.pos)
            sym = Symbol(f.name, "func", f.ty, *name_pos, node=f)
            prev = self.table.declare(sym)
            if prev is not None:
                if prev.kind == "builtin":
                    self.error("E108", name_pos, f"redeclaration of built-in function '{f.name}'", prev.doc)
                else:
                    self.error("E108", name_pos, f"redeclaration of function '{f.name}'",
                               f"first defined at {prev.where}")
            elif self.table.lookup_outer(f.name) is not None:      # имя встроенной функции
                builtin = self.table.lookup_outer(f.name)
                del self.globals.symbols[f.name]
                self.error("E108", name_pos, f"redeclaration of built-in function '{f.name}'", builtin.doc)
            else:
                f.symbol = sym
        for f in prog.functions:                     # проход 2: тела (все сигнатуры уже известны)
            self.check_function(f)

    @staticmethod
    def _param_pos(f: Function):
        return getattr(f, "param_pos", None) or [f.pos] * len(f.params)

    @staticmethod
    def _returns_pos(f: Function):
        rest = getattr(f, "returns_rest_pos", None) or [f.pos] * len(f.returns_rest)
        return [getattr(f, "returns_pos", f.pos)] + list(rest)

    @staticmethod
    def return_types(f: Function):
        """Типы всех результатов функции (у одного результата — список из одного)."""
        ret = f.ty.ret
        return list(T.prune(ret).items) if isinstance(T.prune(ret), TupleT) else [ret]

    # ЭТАП 16.2. Проход 2: одна функция.
    #   1) enter_scope: параметры; requires видит только их;
    #   2) переменная результата; ensures видит параметры и её;
    #   3) тело — в той же области (поэтому `var n` при параметре n — redeclaration);
    #   4) отложенные перегрузки и итоги (ЭТАП 16.7); exit_scope.
    def check_function(self, f: Function) -> None:
        self.fsyms, self.closed, self.fexprs, self.deferred = [], [], [], []
        self.premature = set()
        self.later = self._prescan(f.body)
        f.scope = self.table.enter_scope("function", f.name, f.pos)
        for name, t, pos in zip(f.params, f.ty.params, self._param_pos(f)):
            self.declare(name, "param", t, pos, assigned=True)
        if f.requires is not None:
            self.in_contract = True
            self.expect_bool(f.requires, "requires condition")
            self.in_contract = False
        rets = [self.declare(name, "return", t, pos) for name, t, pos in
                zip(f.all_returns, self.return_types(f), self._returns_pos(f))]
        ret = rets[0]
        f.return_symbols = rets                     # ЭТАП 19: для кодогенерации (все результаты)
        if f.ensures is not None:
            self.in_contract = True
            self.expect_bool(f.ensures, "ensures condition")
            self.in_contract = False
        f.body.scope = f.scope
        for s in f.body.stmts:
            self.check_stmt(s)
        self.flush_deferred()
        for r in rets[1:]:
            self.finish_function_return(r)
        self.finish_function(f, ret)
        self.table.exit_scope()

    @staticmethod
    def _prescan(body) -> Dict[str, List[Tuple[int, int]]]:
        """Где в теле объявляются имена — чтобы для  r = y; ... var y = 1;  сказать,
        что y объявлен ниже (пояснение к use of undeclared)."""
        out: Dict[str, List[Tuple[int, int]]] = {}
        for n in walk(body):
            if isinstance(n, VarDecl):
                out.setdefault(n.name, []).append(n.pos)
        return out

    # ЭТАП 16.3. Объявление: только в верхнюю область стека (scopes[-1]).
    # Уже есть в ЭТОЙ области -> redeclaration; есть во ВНЕШНЕЙ -> разрешено (скрытие,
    # тест pos_shadowing), только предупреждение W301 (видно с флагом --warnings).
    def declare(self, name: str, kind: str, type_: T.Type, pos,
                implicit=False, assigned=False, inferred=False) -> Symbol:
        sym = Symbol(name, kind, type_, pos[0], pos[1], implicit=implicit, assigned=assigned, inferred=inferred)
        outer = self.table.lookup_outer(name) if kind == "local" else None
        prev = self.table.declare(sym)
        if prev is not None:
            what = {"param": "parameter ", "return": "return variable "}.get(kind, "")
            self.error("E107" if kind == "param" and prev.kind == "param" else "E102", pos,
                       f"redeclaration of {what}'{name}'",
                       f"previous declaration at {prev.where}: {prev.kind_text} of type {tstr(prev.type)}")
            return prev
        if outer is not None:
            where = "" if outer.kind == "builtin" else f"declared at {outer.where}"
            self.warn("W301", pos, f"local variable '{name}' shadows {outer.kind_text} '{name}'", where)
        self.fsyms.append(sym)
        return sym

    def undeclared(self, name: str, pos, hint: str = "") -> None:
        """use of undeclared 'y' — и пояснение, ПОЧЕМУ имя не найдено."""
        pos = tuple(pos)
        if name == self.current_decl:                           # var x = x + 1;
            self.premature.add(name)
            self.error("E103", pos, f"use of undeclared '{name}'", f"'{name}' is used in its own initializer")
            return
        later = [p for p in self.later.get(name, []) if p > pos]
        if later:                                               # r = y;  ...  var y = 1;
            self.premature.add(name)
            self.error("E103", pos, f"use of undeclared '{name}'",
                       f"it is declared later, at {later[0][0]}:{later[0][1]}")
            return
        hidden = [s for s in self.closed if s.name == name and (s.line, s.col) < pos]
        if hidden:                                              # { var t = 1; }  r = t;
            self.error("E101", pos, f"use of undeclared '{name}'",
                       f"'{name}' was declared at {hidden[-1].where} in a block that has already ended")
            return
        sug = difflib.get_close_matches(name, [n for n in self.table.visible_names() if n != name],
                                        n=1, cutoff=0.6)
        self.error("E101", pos, f"use of undeclared '{name}'", hint or (f"did you mean '{sug[0]}'?" if sug else ""))

    # ЭТАП 16.4. Операторы. Каждый вложенный { } — enter_scope / exit_scope.
    def check_block(self, block: Block) -> None:
        block.scope = self.table.enter_scope("block", None, block.pos)
        for s in block.stmts:
            self.check_stmt(s)
        scope = self.table.exit_scope()
        self.closed.extend(scope.symbols.values())          # имена блока больше не видны

    # почему if (x) требует x : bool, а не x : int
    # Условие if / while / контракт обязано быть bool:
    #   Γ ⊢ e : bool  — иначе  error: if condition must be bool, got int
    # Почему не int (как в C)? В Funny нет неявных приведений: 0/1 не превращаются
    # в false/true, и условие должно быть логическим значением.
    def expect_bool(self, e, what: str) -> None:
        if e is None:                                        # условие не разобралось (паника HW2)
            return
        t = self.check_expr(e)
        if not self.unify(t, BOOL):
            self.error("E202", e.pos, f"{what} must be bool, got {tstr(t)}")

    def check_stmt(self, s) -> None:
        if isinstance(s, Assign):
            self.check_assign(s)
        elif isinstance(s, VarDecl):
            self.check_var(s)
        elif isinstance(s, Block):
            self.check_block(s)
        elif isinstance(s, If):
            #проверяется if (cond) — здесь, сама проверка в expect_bool
            self.expect_bool(s.cond, "if condition")           # <- проверка if (cond)
            self.check_block(s.then)
            if s.else_ is not None:
                self.check_block(s.else_)
        elif isinstance(s, While):
            self.expect_bool(s.cond, "while condition")
            if s.invariant is not None:
                self.in_contract = True
                self.expect_bool(s.invariant, "loop invariant")
                self.in_contract = False
            self.check_block(s.body)
        elif isinstance(s, Assert):
            self.expect_bool(s.expr, "assert condition")
        elif isinstance(s, Assume):
            self.expect_bool(s.expr, "assume condition")
        elif isinstance(s, TupleAssign):
            self.check_tuple_assign(s)
        elif s is not None:
            raise TypeError(f"неизвестный оператор {s!r}")

    # Присваивание (слайд «Проверка типов: вызовы и индексация»):
    #   Γ(x) = T    Γ ⊢ e : T          иначе  error: cannot assign bool to int
    #   ─────────────────────
    #     Γ ⊢ x = e ; ok
    # a[i][j] = e — сахар для a = store(a, i, ...): a : array<array<T>>, индексы int, e : T.
    def check_assign(self, s: Assign) -> None:
        if isinstance(s.target, ArrayIndex):
            self.check_store(s)
            return
        vt = self.check_expr(s.value)
        tgt = s.target
        sym = self.table.lookup(tgt.name)
        if sym is None:
            if self.implicit_decl:                           # --implicit: как в HW2
                sym = self.declare(tgt.name, "local", vt, tgt.pos, implicit=True, assigned=True, inferred=True)
                s.declares = True
            else:
                # Ошибка — одна. Дальше x считаем объявленной с фиктивным типом <error>,
                # чтобы каждое следующее использование x не давало ту же ошибку снова.
                self.undeclared(tgt.name, tgt.pos)
                self.declare(tgt.name, "local", ERROR, tgt.pos, implicit=True, assigned=True)
                tgt.ty = ERROR
                return
        elif sym.kind in ("func", "builtin"):
            self.error("E106", tgt.pos, f"cannot assign to function '{tgt.name}'")
            tgt.ty = ERROR
            return
        elif sym.kind == "param" and not self.mutable_params:
            self.readonly_param(sym, tgt.pos)
            tgt.symbol, tgt.ty = sym, sym.type
            return
        elif not self.unify(sym.type, vt):
            if self.u.occurs_failure:
                self.error("E209", s.pos, f"infinite type: '{tgt.name}' would contain itself",
                           f"cannot assign {tstr(vt)} to {tstr(sym.type)}")
                self.poison(sym.type)
            else:
                self.error("E201", s.pos, f"cannot assign {tstr(vt)} to {tstr(sym.type)}")
        sym.assigned = True
        tgt.symbol, tgt.ty = sym, sym.type

    def check_store(self, s: Assign) -> None:
        chain, t = [], s.target
        while isinstance(t, ArrayIndex):
            chain.append(t)
            t = t.base
        root = t                                             # a в a[i][j]
        rt = self.check_expr(root)
        cur = rt
        for node in reversed(chain):                         # a[i], затем a[i][j]
            self._index_type(node.index)
            elem = self._as_array(cur, node.base)
            cur = elem if elem is not None else ERROR
            node.ty = cur
        vt = self.check_expr(s.value)
        if not self.unify(cur, vt):
            if self.u.occurs_failure:
                self.error("E209", s.pos, f"infinite type: array '{root.name}' would contain itself")
                self.poison(rt)
            else:
                self.error("E201", s.pos, f"cannot assign {tstr(vt)} to {tstr(cur)}",
                           f"element of '{root.name}' of type {tstr(rt)}")
        sym = getattr(root, "symbol", None)
        if sym is not None and sym.kind == "param" and not self.mutable_params:
            self.readonly_param(sym, root.pos, array=True)
        elif sym is not None:
            sym.assigned = True

    # ЭТАП 19 [JVM]. Параметры только для чтения (требование ABI задания):
    #   x = 1;      -> error: cannot assign to parameter 'x'
    #   a[i] = v;   -> error: cannot modify parameter array 'a'  (копия: var b = a; b[i] = v;)
    def readonly_param(self, sym: Symbol, pos, array: bool = False) -> None:
        if array:
            self.error("E211", pos, f"cannot modify parameter array '{sym.name}'",
                       f"parameters are read-only; copy it first: var b = {sym.name}; b[i] = v;")
        else:
            self.error("E211", pos, f"cannot assign to parameter '{sym.name}'",
                       f"parameters are read-only; use a local: var t = {sym.name};")

    # ЭТАП 19 [JVM]. Кортежное присваивание  q, r = divmod(a, b);
    #   справа — вызов функции с n результатами (тип кортеж (T1, ..., Tn)), слева — n имён;
    #   Γ(qi) = Ti (или ?T — тогда тип выводится), qi — не параметр и не функция.
    def check_tuple_assign(self, s: TupleAssign) -> None:
        n = len(s.targets)
        if isinstance(s.value, Call):
            self.tuple_call = s.value
        vt = self.check_expr(s.value)
        self.tuple_call = None
        p = T.prune(vt)
        if isinstance(p, ErrorT):
            items = [ERROR] * n
        elif not isinstance(s.value, Call) or not isinstance(p, TupleT):
            self.error("E212", s.value.pos, f"tuple assignment needs a call of a function with {n} results",
                       f"the right side has type {tstr(vt)}")
            items = [ERROR] * n
        elif len(p.items) != n:
            self.error("E212", s.pos, f"function '{s.value.name}' returns {len(p.items)} values, "
                                      f"but {n} names are assigned", f"results: {tstr(vt)}")
            items = [ERROR] * n
        else:
            items = p.items
        seen = set()
        for tgt, it in zip(s.targets, items):
            if tgt.name in seen:
                self.error("E212", tgt.pos, f"'{tgt.name}' is assigned twice in one tuple assignment")
            seen.add(tgt.name)
            sym = self.table.lookup(tgt.name)
            if sym is None:
                self.undeclared(tgt.name, tgt.pos)
                self.declare(tgt.name, "local", ERROR, tgt.pos, implicit=True, assigned=True)
                tgt.ty = ERROR
                continue
            tgt.symbol, tgt.ty = sym, sym.type
            if sym.kind in ("func", "builtin"):
                self.error("E106", tgt.pos, f"cannot assign to function '{tgt.name}'")
            elif sym.kind == "param" and not self.mutable_params:
                self.readonly_param(sym, tgt.pos)
            elif not self.unify(sym.type, it):
                self.error("E201", tgt.pos, f"cannot assign {tstr(it)} to {tstr(sym.type)}",
                           f"'{tgt.name}' receives a result of '{getattr(s.value, 'name', '?')}'")
            sym.assigned = True

    # var x: T = e;  var x = e;  var x: T;  var x;
    # Если тип e не совпал с аннотацией — ошибка, но x всё равно объявляется с типом из
    # аннотации («аннотация главнее»), чтобы дальнейший код проверялся без каскада.
    def check_var(self, s: VarDecl) -> None:
        declared = ann_type(s.type_) if s.type_ is not None else None
        self.current_decl = s.name
        it = self.check_expr(s.init) if s.init is not None else None
        self.current_decl = None
        if declared is not None and it is not None and not self.unify(declared, it):
            self.error("E201", s.init.pos, f"cannot assign {tstr(it)} to {tstr(declared)}")
        if declared is not None:
            ty = declared
        elif it is not None:
            ty = it                                         # бонус: var x = 1  ->  x : int
        else:
            ty = self.u.fresh()                             # бонус: тип придёт из первого присваивания
        sym = self.declare(s.name, "local", ty, s.pos, assigned=s.init is not None, inferred=declared is None)
        s.symbol, s.ty = sym, sym.type

    # ЭТАП 16.5. Выражения. check_expr записывает тип в узел (аннотированный AST).
    def check_expr(self, e) -> T.Type:
        t = self._expr(e)
        e.ty = t
        self.fexprs.append(e)
        return t

    def _expr(self, e) -> T.Type:
        if isinstance(e, Int):
            return INT
        if isinstance(e, Bool):
            return BOOL
        if isinstance(e, Str):
            return STRING
        if isinstance(e, Ident):
            return self.check_ident(e)
        if isinstance(e, BinaryOp):
            return self.check_binary(e)
        if isinstance(e, UnaryOp):
            return self.check_unary(e)
        if isinstance(e, Call):
            return self.check_call(e)
        if isinstance(e, ArrayLit):
            return self.check_array_lit(e)
        if isinstance(e, ArrayIndex):
            # Γ(a) = array<T>    Γ ⊢ i : int   ->   Γ ⊢ a[i] : T
            bt = self.check_expr(e.base)
            self._index_type(e.index)
            elem = self._as_array(bt, e.base)
            return elem if elem is not None else ERROR
        raise TypeError(f"неизвестное выражение {e!r}")

    # Имя: найти в таблице (lookup снизу вверх) и взять его тип.
    # Не нашли — ошибка и «фиктивный» тип <error> (слайд «Не останавливаться на первой ошибке»).
    # ЭТАП 17.1. ВОПРОС ЗАЩИТЫ: что будет без «фиктивного» типа — каскад ошибок;
    # с ним одна проблема = одно сообщение.
    def check_ident(self, e: Ident) -> T.Type:
        sym = self.table.lookup(e.name)
        if sym is None:
            self.undeclared(e.name, e.pos)
            return ERROR                                    # фиктивный тип — анализ идёт дальше
        e.symbol = sym
        if sym.kind in ("func", "builtin"):
            self.error("E106", e.pos, f"function '{e.name}' used as a value", f"call it: {e.name}(...)")
            return ERROR
        sym.used = True
        if (not sym.assigned and not self.in_contract and sym.kind in ("local", "return")
                and not sym.warned_unassigned):
            sym.warned_unassigned = True
            self.warn("W304", e.pos, f"'{e.name}' is read before any value is assigned to it")
        return sym.type

    def check_array_lit(self, e: ArrayLit) -> T.Type:
        elem = self.u.fresh()                               # [] -> array<?T>
        for i, x in enumerate(e.elems, 1):
            t = self.check_expr(x)
            if not self.unify(elem, t):
                self.error("E210", x.pos, f"array elements must have the same type: element {i} is {tstr(t)}, "
                                          f"expected {tstr(elem)}")
        return ArrayT(elem)

    def _index_type(self, idx) -> None:
        it = self.check_expr(idx)
        if not self.unify(it, INT):
            self.error("E206", idx.pos, f"array index must be int, got {tstr(it)}")

    def _as_array(self, bt: T.Type, base) -> Optional[T.Type]:
        """a обязана быть массивом: unify(тип a, array<?T>) -> тип элемента ?T."""
        elem = self.u.fresh()
        if self.unify(bt, ArrayT(elem)):
            return elem
        if self.u.occurs_failure:
            self.error("E209", base.pos, f"infinite type: {tstr(bt)} would have to be an array of itself")
            self.poison(bt)
        else:
            self.error("E207", base.pos, f"cannot index {tstr(bt)}", "only arrays can be indexed")
        return None

    def poison(self, t: T.Type) -> None:
        """После «бесконечного типа» привязать оставшиеся ?T к <error> — без каскада."""
        t = T.prune(t)
        if isinstance(t, T.TVar):
            self.u._bind(t, ERROR)
        elif isinstance(t, ArrayT):
            self.poison(t.elem)

    # ЭТАП 16.6. Операторы — правила со слайда «Проверка типов: арифметика и логика»:
    #   e1 + e2 : int, если e1, e2 : int    (и string + string : string — опциональный string)
    #   not e : bool, если e : bool;  e1 and e2 : bool, если оба bool
    #   e1 == e2 : bool, если e1 и e2 ОДНОГО типа T
    # Оператор — это функция с одной или несколькими сигнатурами. Подходящая выбирается
    # унификацией: для  s + "!"  (s : string)
    #   int + int       : unify(func(int, int) -> int, func(string, string) -> ?)  — нет
    #   string + string : да -> тип string, .signature = func(string, string) -> string
    def check_binary(self, e: BinaryOp) -> T.Type:
        lt = self.check_expr(e.left)
        rt = self.check_expr(e.right)
        factory, need = BINARY[e.op]

        def fail():
            a, b = tstr(lt), tstr(rt)
            note = ""
            if e.op == "+" and "string" in (a, b) and {a, b} & {"int", "bool"}:
                note = "there is no implicit conversion to string: use str(...)"
            self.error("E203", e.pos, f"operator '{e.op}' requires {need}, got {a} and {b}", note)

        return self.overloaded(factory, [lt, rt], e, fail)

    def check_unary(self, e: UnaryOp) -> T.Type:
        t = self.check_expr(e.operand)
        factory, need = UNARY[e.op]

        def fail():
            self.error("E203", e.pos, f"operator '{e.op}' requires {need}, got {tstr(t)}")

        return self.overloaded(factory, [t], e, fail)

    # Вызов (слайд «Проверка типов: вызовы и индексация»):
    #   Γ(f) = func(T1, ..., Tn) -> T    Γ ⊢ e1 : T1 ... Γ ⊢ en : Tn
    #   ─────────────────────────────────────────────────────────────
    #                     Γ ⊢ f(e1, ..., en) : T
    # Сначала число аргументов, потом каждый аргумент — чтобы ошибка указывала на него.
    def check_call(self, e: Call) -> T.Type:
        arg_types = [self.check_expr(a) for a in e.args]
        sym = self.table.lookup(e.name)
        if sym is None:
            if e.name in self.broken:                     # заголовок сломан — ошибка уже есть
                return ERROR
            funcs = [n for s in self.table.scopes[:2] for n in s.symbols]
            sug = difflib.get_close_matches(e.name, funcs, n=1, cutoff=0.6)
            self.error("E104", e.pos, f"unknown function '{e.name}'", f"did you mean '{sug[0]}'?" if sug else "")
            return ERROR
        e.symbol = sym
        if sym.kind not in ("func", "builtin"):
            self.error("E105", e.pos, f"'{e.name}' is not a function",
                       f"'{e.name}' is a {sym.kind_text} of type {tstr(sym.type)} declared at {sym.where}")
            return ERROR
        sym.used = True
        if sym.kind == "builtin":
            factory, doc, need = BUILTINS[e.name]
            if len(arg_types) != 1:
                self.error("E204", e.pos, f"function '{e.name}' expects 1 args, got {len(arg_types)}", doc)
                return ERROR

            def fail():
                self.error("E205", e.args[0].pos, f"argument 1 of '{e.name}': expected {need}, "
                                                  f"got {tstr(arg_types[0])}", doc)

            return self.overloaded(factory, arg_types, e, fail)
        ft: FuncT = sym.type
        e.signature = ft
        fn = sym.node
        if len(arg_types) != len(ft.params):
            self.error("E204", e.pos, f"function '{e.name}' expects {len(ft.params)} args, got {len(arg_types)}",
                       f"declared at {sym.where}: {tstr(ft)}")
        ppos = self._param_pos(fn) if fn is not None else []
        for i, (a, at, pt) in enumerate(zip(e.args, arg_types, ft.params), 1):
            if not self.unify(pt, at):
                note = (f"parameter '{fn.params[i - 1]}' declared at {ppos[i - 1][0]}:{ppos[i - 1][1]}"
                        if fn is not None and i - 1 < len(ppos) else "")
                self.error("E205", a.pos, f"argument {i} of '{e.name}': expected {tstr(pt)}, got {tstr(at)}", note)
        if isinstance(T.prune(ft.ret), TupleT) and self.tuple_call is not e:
            n = len(T.prune(ft.ret).items)
            names = ", ".join(fn.all_returns) if fn is not None else "q, r"
            self.error("E212", e.pos, f"function '{e.name}' returns {n} values and cannot be used in an expression",
                       f"use a tuple assignment: {names} = {e.name}(...);")
            return ERROR
        return ft.ret

    def overloaded(self, factory: Factory, args: List[T.Type], node, fail) -> T.Type:
        """Ровно один подходящий кандидат — берём; ни одного — ошибка; несколько
        (аргументы ещё не выведены, например элементы пустого []) — откладываем (ЭТАП 16.7)."""
        # ВОПРОС ЗАЩИТЫ: r = y + 1 + z даёт ровно 2 ошибки, а не 5 — у y и z тип <error>,
        # поэтому оба '+' сюда попадают и молчат (а присваивание молчит в unify).
        if any(isinstance(T.prune(a), ErrorT) for a in args):
            cands = factory(self.u)                       # аргумент уже ошибочный — без каскада
            rets = {tstr(c.ret) for c in cands}
            return cands[0].ret if len(rets) == 1 and not T.free_vars(cands[0].ret) else ERROR
        status, c = self.resolve(factory, args)
        if status == "ok":
            node.signature = c
            return c.ret
        if status == "fail":
            fail()
            return ERROR
        ret = self.u.fresh()
        self.deferred.append((factory, args, ret, node, fail))
        return ret

    def resolve(self, factory: Factory, args: List[T.Type], ret: T.Type = None):
        cands = factory(self.u)
        ok = []
        for c in cands:
            m = self.u.mark()
            if self.u.unify(FuncT(c.params, c.ret), FuncT(args, ret if ret is not None else c.ret)):
                ok.append(c)
            self.u.rollback(m)                            # пробная унификация — откатываем
        if len(ok) == 1:
            c = ok[0]
            self.u.unify(FuncT(c.params, c.ret), FuncT(args, ret if ret is not None else c.ret))
            return "ok", c
        return ("fail", None) if not ok else ("ambiguous", None)

    # ЭТАП 16.7. Итоги функции (бонус: вывод типов локальных).
    #   var x = 1;  -> int сразу;   var x;  x = "s";  -> string из первого присваивания;
    #   var e = [];  e = [true];   -> array<bool>.
    # Отложенные перегрузки разрешаются здесь; если неоднозначность не снялась —
    # первый кандидат (int). Тип так и не известен -> error: cannot infer the type of 'x'.
    def flush_deferred(self) -> None:
        pending, self.deferred = self.deferred, []
        while pending:
            rest, progressed = [], False
            for d in pending:
                factory, args, ret, node, fail = d
                status, c = self.resolve(factory, args, ret)
                if status == "ok":
                    node.signature = c
                    progressed = True
                elif status == "fail":
                    fail()
                    progressed = True
                else:
                    rest.append(d)
            if rest and not progressed:
                factory, args, ret, node, fail = rest.pop(0)
                c = factory(self.u)[0]
                if self.u.unify(FuncT(c.params, c.ret), FuncT(args, ret)):
                    node.signature = c
                else:
                    fail()
            pending = rest

    def finish_function(self, f: Function, ret: Symbol) -> None:
        reported = set()
        for s in self.fsyms:
            fv = T.free_vars(s.type)
            if fv and s.kind == "local":
                example = re.sub(r"[?]T[0-9]+", "int", tstr(s.type))
                self.error("E208", (s.line, s.col), f"cannot infer the type of '{s.name}'",
                           f"add a type annotation, e.g. var {s.name}: {example}")
                reported |= fv
        for e in self.fexprs:
            fv = T.free_vars(e.ty)
            if fv and not fv <= reported:
                self.error("E208", e.pos, "cannot infer the type of this expression", f"known so far: {tstr(e.ty)}")
                reported |= fv
        for s in self.fsyms:
            if s.kind == "local" and not s.used and not T.has_error(s.type) and s.name not in self.premature:
                self.warn("W302", (s.line, s.col), f"local variable '{s.name}' is never read")
        self.finish_function_return(ret)

    def finish_function_return(self, ret: Symbol) -> None:
        if not ret.assigned and ret.kind == "return":
            self.warn("W303", (ret.line, ret.col), f"return variable '{ret.name}' is never assigned")


Checker = SemanticAnalyzer          # старое имя


# ЭТАП 16.8. analyze(): текст -> (частичное) AST -> проверка -> общий список ошибок.
class Analysis:
    def __init__(self, program: Program, diagnostics: List[Diagnostic], analyzer: SemanticAnalyzer):
        self.program = program
        self.diagnostics = diagnostics        # лексер + парсер + семантика, по позициям; и предупреждения
        self.analyzer = analyzer

    @property
    def errors(self) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def warnings(self) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def symbols(self) -> str:
        return self.analyzer.table.dump()

    def summary(self) -> str:
        return f"{len(self.errors)} error(s), {len(self.warnings)} warning(s)"


def _parser_module():
    """Мой parser.py. Как в main.py: на Python 3.8–3.9 имя `parser` занято встроенным
    C-модулем, поэтому при ImportError файл грузится по пути под именем funny_parser."""
    import sys
    if "funny_parser" in sys.modules:
        return sys.modules["funny_parser"]
    try:
        import parser as mod
        if hasattr(mod, "parse_partial"):
            return mod
    except ImportError:
        pass
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("funny_parser", Path(__file__).resolve().parent / "parser.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["funny_parser"] = mod
    spec.loader.exec_module(mod)
    return mod


def analyze(text: str, implicit: bool = False, mutable_params: bool = True) -> Analysis:
    """Разбор + семантика. Синтаксические ошибки не останавливают проверку типов:
    она идёт по частичному дереву (parse_partial, ЭТАП 13.4).
    mutable_params=True (по умолчанию) — запись в параметры разрешена, как в HW3–HW6;
    компилятор в JVM (пакет jvm, ЭТАП 19) вызывает с False: параметры только для чтения."""
    program, syntax, broken = _parser_module().parse_partial(text)
    analyzer = SemanticAnalyzer(implicit_decl=implicit, broken_functions=broken, mutable_params=mutable_params)
    analyzer.check(program)
    diags = sorted(syntax + analyzer.diagnostics, key=lambda d: (d.line, d.col))
    return Analysis(program, diags, analyzer)
