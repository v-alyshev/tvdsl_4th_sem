"""ЭТАП 20 [JVM]. Аннотированный AST -> TAC-IR (формат HW4) с семантикой JVM-бэкенда.

Берём Lowerer из HW4 (hw4/lowering.py) и меняем только то, что отличается:

  20.1. Массивы — значения. a[i] = v НЕ меняет массив на месте (array_set из HW4),
        а строит новый (функциональное обновление, обессахаривание a = store(a, i, v)):
            a[i] = v        ->   a = call builtin:store(a, i, v)
            a[i][j] = v     ->   %t = array_get a[i];  %t2 = store(%t, j, v);  a = store(a, i, %t2)
        На JVM store — это ImmutableIntArray.with(i, v): при i >= length массив растёт,
        пропуски заполняются нулями (growarray: [42] -> [42, 0, 0, 17]).
  20.2. Начальные значения. Все результаты функции получают значение по умолчанию в начале
        вызова (int -> 0, bool -> false, int[] -> пустой массив ImmutableIntArray.of()),
        локальные — в точке объявления var x: T; (если нет инициализатора).
  20.3. Несколько результатов:  returns q: int, r: int
            в конце функции:  %t = tuple_new(q, r) : (int, int);  return %t
            у вызывающего:    q, r = f(x)  ->  %t = call f(x);  q = tuple_get %t, 0;  r = tuple_get %t, 1
  20.4. Контракты (requires / ensures / invariant / assert / assume) попадают в IR только с флагом
        runtime_checks (бонус «Runtime assert/assume по флагу»). Без флага их выражения вообще
        не вычисляются: проверка не может ни упасть, ни замедлить программу. Вид проверки
        (requires, assert, ...) записан в поле operator инструкции assert/assume.
"""
from __future__ import annotations

import funny_ast as A
from hw4.ir import FunctionIR, Instruction, ModuleIR, Operand
from hw4.lowering import Lowerer, typename

def default_literal(ty: str):
    """Значение по умолчанию для типа IR: (op, value). Массив — пустой array_new."""
    if ty == "int":
        return "const", 0
    if ty == "bool":
        return "const", False
    if ty == "string":
        return "const", ""
    if ty.startswith("array<"):
        return "array_new", None
    raise ValueError(f"no default value for type {ty}")


def local_array_symbols(node):
    """Символы всех локальных переменных-массивов функции (во всех блоках), по порядку объявления."""
    out, seen = [], set()

    def walk(n):
        if isinstance(n, A.VarDecl):
            sym = getattr(n, "symbol", None)
            if sym is not None and typename(sym.type).startswith("array<") and id(sym) not in seen:
                seen.add(id(sym))
                out.append(sym)
        if isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, A.Node):
            for v in vars(n).values():
                if isinstance(v, (list, A.Node)):
                    walk(v)
    walk(node)
    return out


class JvmLowerer(Lowerer):
    def __init__(self, function: A.Function, runtime_checks: bool = False):
        super().__init__(function)
        self.runtime_checks = runtime_checks
        syms = getattr(function, "return_symbols", None) or [function.scope.symbols[function.returns]]
        self.results = [self.variable(s) for s in syms]
        if len(self.results) > 1:
            self.ir.return_type = "(" + ", ".join(r.type for r in self.results) + ")"
        self.ir.result_names = [s.name for s in syms]      # имена результатов (поля record-ABI)

    # 20.2. Значение по умолчанию: int 0, bool false, массив — пустой.
    def init_default(self, var: Operand, pos=None):
        op, value = default_literal(var.type)
        if op == "const":
            self.emit("const", dst=var, args=(Operand("const", value, var.type),), pos=pos)
        else:
            self.emit("array_new", dst=var, args=(), pos=pos)

    # 20.4. Проверка контракта (только с runtime_checks).
    def check(self, kind: str, expr, pos):
        if not self.runtime_checks or expr is None:
            return
        value = self.expression(expr)
        self.emit("assume" if kind == "assume" else "assert", args=(value,), operator=kind, pos=pos)

    def store(self, target: A.ArrayIndex, value_node, pos) -> None:
        """20.1. a[i] = v  ->  a = store(a, i, v);  a[i][j] = v  ->  a = store(a, i, store(a[i], j, v)).
        Порядок вычисления как в HW4: индексы слева направо, потом значение."""
        chain, t = [], target
        while isinstance(t, A.ArrayIndex):
            chain.append(t)
            t = t.base
        chain.reverse()                                   # a[i] , a[i][j]
        root = self.checked_var(t)
        idxs = [self.expression(c.index) for c in chain]
        rows = [root]
        for k in range(1, len(chain)):                    # строки a[i], a[i][j], ... без последней
            row = self.temporary(typename(chain[k - 1].ty))
            self.emit("array_get", dst=row, args=(rows[-1], idxs[k - 1]), pos=pos)
            rows.append(row)
        new = self.expression(value_node)
        for k in range(len(chain) - 1, -1, -1):
            dst = root if k == 0 else self.temporary(rows[k].type)
            self.emit("call", dst=dst, args=(rows[k], idxs[k], new), callee="builtin:store",
                      signature=self.store_sig(rows[k].type), pos=pos)
            new = dst

    @staticmethod
    def store_sig(array_type: str) -> str:
        elem = array_type[len("array<"):-1]
        return f"func({array_type}, int, {elem}) -> {array_type}"

    def statement(self, s):
        if isinstance(s, A.VarDecl) and s.init is None:
            var = self.variable(s.symbol)
            if not var.type.startswith("array<"):                      # массивы уже = [] в начале вызова
                self.init_default(var, s.pos)                          # var x: int;  -> x = 0
        elif isinstance(s, A.Assign) and isinstance(s.target, A.ArrayIndex):
            self.store(s.target, s.value, s.pos)
        elif isinstance(s, A.TupleAssign):
            tup = self.expression(s.value)                 # %t = call f(...) : (int, int)
            for k, tgt in enumerate(s.targets):
                dst = self.checked_var(tgt)
                self.emit("tuple_get", dst=dst, args=(tup, Operand("const", k, "int")), pos=tgt.pos)
        elif isinstance(s, A.While):
            head = self.new_label("while_cond")
            body = self.new_label("while_body")
            end = self.new_label("while_end")
            self.emit("jump", target=head)
            self.mark(head)
            self.check("invariant", s.invariant, s.invariant.pos if s.invariant is not None else s.pos)
            cond = self.expression(s.cond)
            self.emit("branch", args=(cond,), target=body, false_target=end, pos=s.pos)
            self.mark(body)
            self.block(s.body)
            self.emit("jump", target=head)
            self.mark(end)
        elif isinstance(s, A.Assert):
            self.check("assert", s.expr, s.pos)
        elif isinstance(s, A.Assume):
            self.check("assume", s.expr, s.pos)
        else:
            super().statement(s)

    def lower(self) -> FunctionIR:
        f = self.source
        self.mark(f"{f.name}_entry")
        for r in self.results:                                  # 20.2: результаты = 0 / []
            self.init_default(r, f.pos)
        for sym in local_array_symbols(f.body):                 # 20.2: все локальные int[] = []
            self.init_default(self.variable(sym), f.pos)        #       (и с выведенным типом)
        self.check("requires", f.requires, f.requires.pos if f.requires is not None else f.pos)
        self.block(f.body)
        self.check("ensures", f.ensures, f.ensures.pos if f.ensures is not None else f.pos)
        if len(self.results) == 1:
            self.emit("return", args=(self.results[0],), pos=f.pos)
        else:                                                   # 20.3: кортеж результатов
            tup = self.temporary(self.ir.return_type)
            self.emit("tuple_new", dst=tup, args=tuple(self.results), pos=f.pos)
            self.emit("return", args=(tup,), pos=f.pos)
        return self.ir


def lower_program(program: A.Program, runtime_checks: bool = False) -> ModuleIR:
    module = ModuleIR([JvmLowerer(f, runtime_checks).lower() for f in program.functions])
    return module
