#!/usr/bin/env python3
"""Что ошибка протокола делает с настоящим DCE из HW4.

Берётся достижимое в модели grid_bug конечное состояние, его неполные множества
живости подставляются в hw4.optimize._remove_dead, программа исполняется
интерпретатором HW4 до и после.
"""
from __future__ import annotations

import copy

from gen_models import INSTANCES, Problem          # добавляет проект в sys.path
from check_explicit import check, explore, path_to
from semantic import analyze
from hw4 import optimize
from hw4.cfg import build_cfg, flatten_cfg
from hw4.interpreter import Interpreter
from hw4.liveness import Liveness
from hw4.lowering import lower_program

ARGS = [2, 2]


# ЭТАП 16. Влияние найденной ошибки на DCE из HW4
# Что происходит: неполная живость из конечного состояния модели bug
# подставляется в настоящий DCE, программа исполняется интерпретатором HW4.
# Вход: пример grid.
# Выход: results/demo_dce.txt.
def liveness_from(p, ins):
    """Объект Liveness по значениям IN из модели (OUT = объединение IN преемников)."""
    def build(cfg):
        names = lambda m: {v for k, v in enumerate(p.vars) if m >> k & 1}
        live_in, live_out, before_all, after_all = {}, {}, {}, {}
        for i, block in enumerate(cfg.blocks):
            live_in[block.label] = names(ins[i])
            out = set()
            for s in p.succ[i]:
                out |= names(ins[s])
            live_out[block.label] = out
            after, befores, afters = set(out), [], []
            for instruction in reversed(block.instructions):
                afters.append(set(after))
                after = instruction.uses() | (after - instruction.defs())
                befores.append(set(after))
            before_all[block.label] = befores[::-1]
            after_all[block.label] = afters[::-1]
        return Liveness(live_in, live_out, before_all, after_all)
    return build


def main():
    path = INSTANCES["grid"]
    p = Problem(path)
    module = lower_program(analyze(path.read_text(encoding="utf-8")).program)
    expected = Interpreter(module).run(p.name, list(ARGS))
    *_, states, done, _ = check(p, "bug")
    parent = explore(p, "bug")[2]
    original = optimize.analyze_liveness
    shown = set()
    try:
        for i in sorted(done):                      # от кратчайшей трассы
            ins = states[i][0]
            if list(ins) == p.lfp:
                continue
            broken = copy.deepcopy(module)
            function = broken.functions[0]
            cfg = build_cfg(function)
            before = [str(x) for b in cfg.blocks for x in b.instructions]
            optimize.analyze_liveness = liveness_from(p, ins)
            while optimize._remove_dead(cfg):
                pass
            after = [str(x) for b in cfg.blocks for x in b.instructions]
            function.instructions = flatten_cfg(cfg)
            try:
                result = Interpreter(broken).run(p.name, list(ARGS))
            except RuntimeError as error:
                result = f"ошибка исполнения: {error}"
            kind = "error" if isinstance(result, str) else "value"
            if result != expected and kind not in shown:
                shown.add(kind)
                steps = path_to(i, parent)
                print(f"Расписание ({len(steps)} атомарных шагов): "
                      + " ".join(f"B{b}" for b in steps))
                for b in range(p.n):
                    print(f"  B{b}: IN={p.show(ins[b])}  эталон {p.show(p.lfp[b])}")
                rest = list(after)
                print("DCE с неполной живостью удалил:")
                for line in before:
                    if rest and rest[0] == line:
                        rest.pop(0)
                    else:
                        print("   ", line)
                print(f"{p.name}{tuple(ARGS)}: правильный результат {expected}, после DCE {result}")
                print()
                if shown == {"error", "value"}:
                    return
        if not shown:
            print("Расхождения результата не найдено")
    finally:
        optimize.analyze_liveness = original


if __name__ == "__main__":
    main()
