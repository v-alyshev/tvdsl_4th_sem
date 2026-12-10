#!/usr/bin/env python3
"""Независимая проверка тех же моделей явным перебором состояний (без Spin/NuSMV).

Нужна для сверки вердиктов Spin, для кратчайших контрпримеров и для CTL-формул.
Скрипт строит граф по семантике моделей; файлы .smv он не читает.
"""
from __future__ import annotations

from collections import deque

from gen_models import INSTANCES, Problem


# ЭТАП 13. Построение графа достижимых состояний
# Что происходит: обход в ширину всех состояний протокола.
# Вход: Problem и вариант.
# Выход: состояния, переходы, предки для восстановления пути.
def explore(p: Problem, variant: str):
    n = p.n
    # состояние: (IN, dirty, busy, tmp); busy - битовая маска блоков
    init = ((0,) * n, 0 if variant == "chaos" else (1 << n) - 1, 0, (0,) * n)

    def step(state):
        ins, dirty, busy, tmp = state
        for b in range(n):
            bit = 1 << b
            if variant == "chaos":
                new = list(ins)
                new[b] = p.f(b, ins)
                yield b, (tuple(new), 0, 0, tmp)
            elif busy & bit:                                  # запись
                new, d = list(ins), dirty
                if tmp[b] != ins[b]:
                    new[b] = tmp[b]
                    for q in p.pred[b]:
                        d |= 1 << q
                if variant == "bug":
                    d &= ~bit
                t = list(tmp)
                t[b] = 0
                yield b, (tuple(new), d, busy & ~bit, tuple(t))
            elif dirty & bit:                                 # чтение
                t = list(tmp)
                t[b] = p.f(b, ins)
                d = dirty & ~bit if variant == "wl" else dirty
                yield b, (ins, d, busy | bit, tuple(t))

    index, states, edges, parent = {init: 0}, [init], [], [None]
    i = 0
    while i < len(states):                                    # BFS
        out = []
        for b, t in step(states[i]):
            j = index.get(t)
            if j is None:
                j = index[t] = len(states)
                states.append(t)
                parent.append((i, b))
            out.append((b, j))
        edges.append(out)
        i += 1
    return states, edges, parent


# ЭТАП 14. Поиск циклов и обратная достижимость
# Что происходит: компоненты сильной связности (алгоритм Тарьяна) дают циклы;
# обратный обход даёт множества состояний для EF/EG.
# Вход: граф этапа 13.
# Выход: множества состояний.
def sccs(nodes: set, edges):
    """Итеративный алгоритм Тарьяна на подграфе nodes."""
    idx, low, stack, on, counter = {}, {}, [], set(), 0
    for root in nodes:
        if root in idx:
            continue
        work = [(root, iter(edges[root]))]
        idx[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on.add(root)
        while work:
            v, it = work[-1]
            for _, w in it:
                if w not in nodes:
                    continue
                if w not in idx:
                    idx[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(edges[w])))
                    break
                if w in on:
                    low[v] = min(low[v], idx[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == idx[v]:
                    comp = set()
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        comp.add(w)
                        if w == v:
                            break
                    yield comp


def exists_eg(region: set, edges, n: int, fair: bool) -> set:
    """Состояния, из которых есть бесконечный путь внутри region (EG).

    Тупик считается самозацикливанием (так Spin продлевает конечные трассы).
    fair=True: на цикле каждый блок обязан выполняться бесконечно часто.
    """
    good = set()
    for comp in sccs(region, edges):
        inner = [(b, w) for v in comp for b, w in edges[v] if w in comp]
        dead = any(not edges[v] for v in comp)
        if fair:
            if {b for b, _ in inner} == set(range(n)):
                good |= comp
        elif inner or dead:
            good |= comp
    return backward(good, edges, region)


def backward(target: set, edges, allowed: set) -> set:
    rev = [[] for _ in edges]
    for v, out in enumerate(edges):
        for _, w in out:
            rev[w].append(v)
    seen, queue = set(target), deque(target)
    while queue:
        w = queue.popleft()
        for v in rev[w]:
            if v in allowed and v not in seen:
                seen.add(v)
                queue.append(v)
    return seen


def path_to(i, parent):
    out = []
    while parent[i] is not None:
        i, b = parent[i]
        out.append(b)
    return out[::-1]


# ЭТАП 15. Вычисление LTL/CTL и кратчайшего контрпримера
# Что происходит: по множествам состояний вычисляются вердикты LTL и CTL,
# проверяется инвариант и находится кратчайший путь к ошибке.
# Вход: этапы 13 и 14.
# Выход: results/explicit_check.txt.
def check(p: Problem, variant: str):
    states, edges, parent = explore(p, variant)
    n, every = p.n, set(range(len(states)))
    eq = [[s[0][b] == p.f(b, s[0]) for b in range(n)] for s in states]
    consistent = {i for i in every if all(eq[i])}
    done = consistent if variant == "chaos" else {
        i for i, s in enumerate(states) if not s[1] and not s[2]}
    exact = {i for i, s in enumerate(states) if list(s[0]) == p.lfp}
    wrong = done - exact
    results = {
        "sound": all(s[0][b] & ~p.lfp[b] == 0 for s in states for b in range(n)),
        "monotone": all(states[i][0][b] & ~states[j][0][b] == 0
                        for i in every for _, j in edges[i] for b in range(n)),
        "correct": not wrong,
        "stable": all(j in done for i in done for _, j in edges[i]),
    }
    fairs = [False, True] if variant == "chaos" else [False]
    ltl = {}
    for fair in fairs:
        avoid_done = exists_eg(every - done, edges, n, fair)
        avoid_cons = exists_eg(every - consistent, edges, n, fair)
        ltl[fair] = dict(results, term=0 not in avoid_done,
                         response=not (avoid_cons - consistent))
    ctl, sets = {}, {}
    ef_wrong = backward(wrong, edges, every)
    ef_done = backward(done, edges, every)
    for fair in fairs:
        eg = exists_eg(every - done, edges, n, fair)
        ctl[fair] = {
            "can_finish": len(ef_done) == len(states),            # AG EF done
            "done_closed": results["stable"],                      # AG(done -> AG done)
            "wrong_stop": 0 in backward(wrong, edges, every),      # EF(done & !exact)
            "may_run_forever": 0 in eg,                            # EG !done
            "must_finish": 0 not in eg,                            # AF done
        }
        sets[fair] = (f"|SAT(EF(done&!exact))|={len(ef_wrong)}, начальное в нём: {'да' if 0 in ef_wrong else 'нет'}; "
                      f"|SAT(EG !done)|={len(eg)}, начальное в нём: {'да' if 0 in eg else 'нет'}")
    witness = None
    if wrong:
        i = min(wrong)                     # номера BFS => кратчайший путь
        witness = (path_to(i, parent), states[i])
    return len(states), len(done), len(wrong), ltl, ctl, witness, states, done, sets


def inductive_facts(p: Problem, states):
    """Инвариант верного протокола: чистый и свободный блок согласован с IN преемников;
    занятый чистый блок держит в tmp актуальное значение."""
    for ins, dirty, busy, tmp in states:
        for b in range(p.n):
            if not dirty >> b & 1:
                value = tmp[b] if busy >> b & 1 else ins[b]
                if value != p.f(b, ins):
                    return False
    return True


def main():
    for name, path in INSTANCES.items():
        p = Problem(path)
        for variant in ("wl", "bug", "chaos"):
            total, ndone, nwrong, ltl, ctl, witness, states, done, sets = check(p, variant)
            print(f"== {name} / {variant}: состояний={total} done={ndone} done&!exact={nwrong}")
            for fair in ltl:
                tag = "справедливо" if fair else "без справедливости"
                print(f"  LTL ({tag}): " + " ".join(f"{k}={str(v).lower()}" for k, v in ltl[fair].items()))
                print(f"  CTL ({tag}): " + " ".join(f"{k}={str(v).lower()}" for k, v in ctl[fair].items()))
                print(f"  множества ({tag}): {sets[fair]}")
            if variant == "wl":
                print(f"  инвариант 'чистый блок согласован' на всех состояниях: {inductive_facts(p, states)}")
            if witness:
                steps, (ins, *_) = witness
                print(f"  кратчайший путь до неверной остановки: {len(steps)} атомарных шагов, блоки "
                      + " ".join(f"B{b}" for b in steps))
                for b in range(p.n):
                    out = 0
                    good = 0
                    for s in p.succ[b]:
                        out |= ins[s]
                        good |= p.lfp[s]
                    if ins[b] != p.lfp[b] or out != good:
                        print(f"    B{b}: IN={p.show(ins[b])} (надо {p.show(p.lfp[b])}), "
                              f"OUT={p.show(out)} (надо {p.show(good)})")


if __name__ == "__main__":
    main()
