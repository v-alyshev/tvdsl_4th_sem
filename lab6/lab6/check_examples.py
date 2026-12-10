#!/usr/bin/env python3
"""ВСПОМОГАТЕЛЬНЫЙ скрипт: проверка спецификаций на конкретных входах (доказательство не заменяет).

Для каждой функции из .funny:
  1. перебираются входы (малая сетка + случайные), остаются те, где верно P;
  2. функция исполняется по AST с наблюдением: перед каждой проверкой условия while
     проверяется инвариант I, а после каждой итерации - что вариант V >= 0 и убыл;
  3. на выходе проверяется Q;
  4. та же функция исполняется конвейером HW4 (AST -> IR -> hw4.interpreter),
     результаты сравниваются: проверяем, что спецификации относятся к той же программе,
     которую исполняет компилятор проекта.

Запуск (из lab6/):  python3 check_examples.py programs.funny
                    python3 check_examples.py examples/bad.funny
"""
from __future__ import annotations

import argparse
import itertools
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True

from funny_ast import Assert, Assign, Assume, Block, Ident, If, VarDecl, While  # noqa: E402
from hw4.lowering import lower_program          # noqa: E402
from hw4.interpreter import Interpreter         # noqa: E402
from vcgen import evaluate, inv_of, load, post_of, pre_of, show, var_types  # noqa: E402


class SpecViolation(Exception):
    pass


# ЭТАП 9. Исполнение по AST с проверкой инвариантов и вариантов
# ЗАЩИТА_HW6_В24: Скрипт проверяет P/Q, I и вариант только на конечном наборе входов - это тест.
class Monitor:
    def __init__(self, ann, max_steps=10**6):
        self.ann = ann
        self.variants = ann.variants
        self.max_steps = max_steps
        self.steps = 0
        self.iterations = 0

    def exec(self, s, env):
        if isinstance(s, Block):
            for x in s.stmts:
                self.exec(x, env)
        elif isinstance(s, Assign):
            env[s.target.name] = evaluate(s.value, env)
        elif isinstance(s, VarDecl):
            env[s.name] = evaluate(s.init, env) if s.init is not None else 0
        elif isinstance(s, If):
            if evaluate(s.cond, env):
                self.exec(s.then, env)
            elif s.else_ is not None:
                self.exec(s.else_, env)
        elif isinstance(s, Assert):
            if not evaluate(s.expr, env):
                raise SpecViolation(f"assert {show(s.expr)}")
        elif isinstance(s, Assume):
            pass
        elif isinstance(s, While):
            self.loop(s, env)
        else:
            raise NotImplementedError(type(s).__name__)

    def loop(self, s: While, env):
        line = s.pos[0]
        var = self.variants.get(line)
        inv = inv_of(s, self.ann)
        while True:
            if inv is not None and not evaluate(inv, env):
                raise SpecViolation(f"инвариант while@{line} ложен при {self.state(env)}")
            if not evaluate(s.cond, env):
                return
            before = evaluate(var, env) if var is not None else None
            if before is not None and before < 0:
                raise SpecViolation(f"вариант while@{line} = {before} < 0")
            self.exec(s.body, env)
            self.iterations += 1
            self.steps += 1
            if self.steps > self.max_steps:
                raise SpecViolation("слишком много итераций (зацикливание?)")
            if var is not None and not evaluate(var, env) < before:
                raise SpecViolation(f"вариант while@{line} не убыл: {before} -> {evaluate(var, env)}")

    @staticmethod
    def state(env):
        env = {k: v for k, v in env.items() if not isinstance(v, list) or len(v) <= 8}
        return ", ".join(f"{k}={v}" for k, v in env.items())


def inputs_for(f, seed=6):
    """Целые: сетка [-8, 8]; массивы: все списки длины 0..3 из чисел -2..2.
    Плюс 300 случайных: целые из [-1000, 1000], массивы длины 0..20 из [-100, 100]."""
    types = var_types(f)
    grid = []
    for p in f.params:
        if types[p] == "array":
            grid.append([list(t) for n in range(4) for t in itertools.product(range(-2, 3), repeat=n)])
        else:
            grid.append(list(range(-8, 9)))
    for point in itertools.product(*grid):
        yield tuple(list(v) if isinstance(v, list) else v for v in point)
    rnd = random.Random(seed)
    for _ in range(300):
        yield tuple([rnd.randint(-100, 100) for _ in range(rnd.randint(0, 20))]
                    if types[p] == "array" else rnd.randint(-1000, 1000) for p in f.params)


def check_function(f, ann, module_ir):
    tested = failed = iterations = 0
    first_error = None
    for args in inputs_for(f):
        env = dict(zip(f.params, args))
        try:
            if not evaluate(pre_of(f, ann), env):
                continue
        except IndexError:
            continue
        tested += 1
        mon = Monitor(ann)
        try:
            env[f.returns] = 0
            mon.exec(f.body, env)
            iterations += mon.iterations
            if not evaluate(post_of(f, ann), env):
                raise SpecViolation(f"постусловие ложно: {f.returns}={env[f.returns]}")
            ir_args = [list(v) if isinstance(v, list) else v for v in args]
            ir_result = Interpreter(module_ir, call_limit=10**7).run(f.name, ir_args)
            if ir_result != env[f.returns]:
                raise SpecViolation(f"HW4 IR вернул {ir_result}, AST - {env[f.returns]}")
        except IndexError as e:
            failed += 1
            if first_error is None:
                first_error = f"{dict(zip(f.params, args))}: индекс вне массива {e}"
        except SpecViolation as e:
            failed += 1
            if first_error is None:
                first_error = f"{dict(zip(f.params, args))}: {e}"
    return tested, failed, iterations, first_error


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", type=Path)
    args = ap.parse_args(argv)
    analysis, ann = load(args.file)
    if not analysis.ok:
        print(analysis.summary())
        return 2
    # ЗАЩИТА_HW6_В27_IR: Для сверки исполняем тот же AST через IR и интерпретатор HW4.
    module_ir = lower_program(analysis.program)
    bad = 0
    print(f"{'функция':<12} {'входов с P':>10} {'итераций':>9} {'нарушений':>9}  первое нарушение")
    for f in analysis.program.functions:
        tested, failed, iterations, err = check_function(f, ann, module_ir)
        bad += failed
        print(f"{f.name:<12} {tested:>10} {iterations:>9} {failed:>9}  {err or '-'}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
