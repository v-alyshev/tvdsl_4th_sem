#!/usr/bin/env python3
"""Генератор моделей Promela и SMV из CFG, построенного кодом лабораторной №4.

Вход: .funny -> semantic.analyze -> hw4.lowering -> hw4.cfg -> USE/DEF блоков.
Эталон (LFP) берётся из hw4.liveness.analyze_liveness.

Три варианта алгоритма живости:
  wl    - процесс на блок, рабочий список; dirty сбрасывается ПРИ ЧТЕНИИ (верно)
  bug   - то же, но dirty сбрасывается ПРИ ЗАПИСИ (потерянное уведомление)
  chaos - без рабочего списка: любой блок пересчитывается когда угодно
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

from semantic import analyze            # noqa: E402
from hw4.cfg import build_cfg           # noqa: E402
from hw4.liveness import analyze_liveness  # noqa: E402
from hw4.lowering import lower_program  # noqa: E402

VARIANTS = ("wl", "bug", "chaos")
INSTANCES = {  # имя экземпляра -> файл .funny (первая функция)
    "sum_to": HERE.parent / "hw4" / "examples" / "loop.funny",
    "grid": HERE / "examples" / "nested.funny",
}


class Problem:
    """Конечная задача живости: преемники, USE/DEF и эталонный LFP битовыми масками."""

    def __init__(self, path: Path):
        # ЭТАП 1. Загрузка программы и построение CFG
        # Что происходит: исходник Funny проходит конвейер HW3/HW4: анализ -> IR -> CFG.
        # Вход: файл .funny (берётся первая функция).
        # Выход: CFG из базовых блоков и результат analyze_liveness.
        checked = analyze(path.read_text(encoding="utf-8"))
        if not checked.ok:
            raise SystemExit(f"{path}: {checked.errors}")
        function = lower_program(checked.program).functions[0]
        cfg = build_cfg(function)
        reference = analyze_liveness(cfg)
        self.name = function.name
        self.labels = [b.label for b in cfg.blocks]
        # ЭТАП 2. USE/DEF, кодирование множеств и эталон LFP
        # Что происходит: для каждого блока считаются USE и DEF; множества имён
        # кодируются битами; из analyze_liveness берётся эталонный ответ LFP.
        # Вход: CFG и эталонная живость.
        # Выход: vars, use, define, succ, pred, lfp.
        index = {label: i for i, label in enumerate(self.labels)}
        use, define = [], []
        for block in cfg.blocks:
            u, d = set(), set()
            for ins in block.instructions:
                u.update(ins.uses() - d)
                d.update(ins.defs())
            use.append(u)
            define.append(d)
        # Моделируются только имена, способные пересечь границу блока.
        self.vars = sorted(set().union(*use))
        assert all(set(reference.live_in[x]) <= set(self.vars) for x in self.labels)
        assert len(self.vars) <= 8, "модель Promela хранит множество в byte"
        mask = lambda names: sum(1 << k for k, v in enumerate(self.vars) if v in names)
        self.use = [mask(u) for u in use]
        self.define = [mask(d) for d in define]
        self.lfp = [mask(reference.live_in[x]) for x in self.labels]
        self.succ = [sorted(index[s] for s in b.successors) for b in cfg.blocks]
        self.pred = [sorted(index[p] for p in b.predecessors) for b in cfg.blocks]
        assert all(i not in s for i, s in enumerate(self.succ)), "петли не поддержаны"
        self.n = len(self.labels)

    def f(self, b: int, ins) -> int:
        out = 0
        for s in self.succ[b]:
            out |= ins[s]
        return self.use[b] | (out & ~self.define[b])

    def show(self, m: int) -> str:
        return "{" + ",".join(v for k, v in enumerate(self.vars) if m >> k & 1) + "}"

    def header(self, c: str) -> str:
        rows = [f"{c} функция {self.name}; биты: " +
                ", ".join(f"{k}={v}" for k, v in enumerate(self.vars))]
        rows += [f"{c} ПАРАМЕТРЫ (модель конечна, неограниченных счётчиков нет):",
                 f"{c}   участников (процессов-блоков): {self.n}; переменных: {len(self.vars)} "
                 f"(множество IN/tmp: 0..{(1 << len(self.vars)) - 1})",
                 f"{c}   буферов и каналов: нет; счётчиков: нет; dirty, busy, shrunk: 0/1"]
        for i, label in enumerate(self.labels):
            rows.append(f"{c}  B{i} {label}: succ={self.succ[i]} USE={self.show(self.use[i])} "
                        f"DEF={self.show(self.define[i])} LFP_IN={self.show(self.lfp[i])}")
        return "\n".join(rows)


# ЭТАП 3. Состояние модели и атомарные высказывания (Promela)
# Что происходит: объявляются переменные состояния и предикаты eq, over, exact, done.
# Вход: Problem и имя варианта.
# Выход: начало файла .pml.
# Далее внутри этой же функции идут этапы 4 и 5.
def promela(p: Problem, variant: str) -> str:
    n = p.n
    rng = range(n)

    def fexpr(b):
        out = " | ".join(f"IN[{s}]" for s in p.succ[b]) or "0"
        return f"({p.use[b]} | (({out}) & {255 & ~p.define[b]}))"

    L = ["/* Сгенерировано gen_models.py - не редактировать вручную.",
         f"   Вариант: {variant}", p.header("  "), "*/", "",
         "/* ЭТАП 3. Состояние модели и атомарные высказывания (Promela) */", "/* IN - ответ, dirty/busy - протокол; #define - то, о чём говорят формулы. */",
         f"byte IN[{n}];          /* текущее приближение IN[B] */",
         "bool shrunk = false;   /* хоть раз множество потеряло элемент */"]
    if variant != "chaos":
        L += [f"bool dirty[{n}] = true; /* блок надо пересчитать */",
              f"bool busy[{n}];        /* значение прочитано, но ещё не записано */"]
    L.append("")
    for b in rng:
        L.append(f"#define eq{b} (IN[{b}] == {fexpr(b)})")
    L.append("#define over (" + " || ".join(f"((IN[{b}] & {255 & ~p.lfp[b]}) != 0)" for b in rng) + ")")
    L.append("#define exact (" + " && ".join(f"(IN[{b}] == {p.lfp[b]})" for b in rng) + ")")
    if variant == "chaos":
        L.append("#define done (" + " && ".join(f"eq{b}" for b in rng) + ")")
    else:
        L.append("#define done (" + " && ".join(f"!dirty[{b}] && !busy[{b}]" for b in rng) + ")")
    L.append("")
    # ЭТАП 4. Процессы блоков: шаги READ/WRITE и варианты wl/bug/chaos
    # Что происходит: на каждый базовый блок создаётся свой процесс; варианты
    # различаются тем, где сбрасывается dirty (или рабочего списка нет).
    # Вход: succ/pred/use/define.
    # Выход: процессы B0..Bn.
    L += ["/* ЭТАП 4. Процессы блоков: шаги READ/WRITE и варианты wl/bug/chaos */", "/* Один процесс на блок: прочитать преемников, затем записать IN. */"]
    for b in rng:
        L.append(f"active proctype B{b}() {{    /* {p.labels[b]} */")
        L.append("  byte tmp = 0;")
        write = [f"if :: (IN[{b}] & (255 - tmp)) != 0 -> shrunk = true :: else fi;"]
        if variant == "chaos":
            L += ["  do", "  :: atomic {",
                  f"       tmp = {fexpr(b)};",
                  "       " + write[0],
                  f'       printf("B{b} recompute: IN=%d -> %d\\n", IN[{b}], tmp);',
                  f"       IN[{b}] = tmp; tmp = 0 }}", "  od"]
        else:
            clear_read = f"dirty[{b}] = false; " if variant == "wl" else ""
            marks = " ".join(f"dirty[{q}] = true;" for q in p.pred[b]) or "skip;"
            L += ["end:", "  do", f"  :: atomic {{ dirty[{b}] ->",
                  f"       {clear_read}busy[{b}] = true;",
                  f"       tmp = {fexpr(b)};",
                  f'       printf("B{b} READ  -> tmp=%d\\n", tmp) }};',
                  "     atomic {",
                  f'       printf("B{b} WRITE IN=%d -> %d\\n", IN[{b}], tmp);',
                  "       if",
                  f"       :: tmp != IN[{b}] ->",
                  "          " + write[0],
                  f"          IN[{b}] = tmp; {marks}",
                  "       :: else",
                  "       fi;"]
            if variant == "bug":
                L.append(f"       dirty[{b}] = false;   /* ОШИБКА: стирает новое уведомление */")
            L += [f"       busy[{b}] = false; tmp = 0 }}", "  od"]
        L += ["}", ""]
    # ЭТАП 5. Спецификации LTL (Promela)
    # Что происходит: записываются 4 свойства безопасности и 2 живости.
    # Вход: предикаты этапа 3.
    # Выход: блоки ltl в конце .pml.
    L += ["#define consistent (" + " && ".join(f"eq{b}" for b in rng) + ")", ""]
    L += ["/* ЭТАП 5. Спецификации LTL (Promela) */", "/* G1-G4 - безопасность, F1-F2 - живость. */"]
    L += ["/* G1 «Лишних живых переменных не появляется» - G !over - SAFETY */",
          "ltl sound    { [] !over }",
          "/* G2 «Множества только растут» - G !shrunk - SAFETY */",
          "ltl monotone { [] !shrunk }",
          "/* G3 «Если остановились, ответ точный» - G (done -> exact) - SAFETY */",
          "ltl correct  { [] (done -> exact) }",
          "/* G4 «Остановка окончательна» - G (done -> G done) - SAFETY */",
          "ltl stable   { [] (done -> [] done) }",
          "/* F1 «Алгоритм когда-нибудь завершается» - F done - LIVENESS */",
          "ltl term     { <> done }",
          "/* F2 «Несогласованность когда-нибудь исправят» - G (!consistent -> F consistent) - LIVENESS (response) */",
          "ltl response { [] (!consistent -> <> consistent) }", ""]
    return "\n".join(L)


# ЭТАП 6. Та же модель на SMV: переменные, переходы, планировщик
# Что происходит: тот же алгоритм описывается переменными и next-переходами;
# sel выбирает блок, INVAR разрешает только способный сделать шаг.
# Вход: Problem и имя варианта.
# Выход: модель .smv.
# Далее внутри этой же функции идёт этап 7.
def smv(p: Problem, variant: str) -> str:
    n, k = p.n, len(p.vars)
    rng, bits = range(n), range(k)
    has = lambda m, v: bool(m >> v & 1)
    chaos = variant == "chaos"
    join = lambda items, op, empty: ("(" + f" {op} ".join(items) + ")") if items else empty

    L = ["-- Сгенерировано gen_models.py - не редактировать вручную.",
         f"-- Вариант: {variant}", p.header("--"),
         "-- ЭТАП 6. Та же модель на SMV: переменные, переходы, планировщик", "-- VAR - состояние, ASSIGN - переходы, INVAR - планировщик.",
         "MODULE main", "VAR",
         f"  sel : 0..{n - 1};   -- какой блок делает шаг", "  shrunk : boolean;"]
    for b in rng:
        L += [f"  in{b}_{v} : boolean;" for v in bits]
        if not chaos:
            L += [f"  dirty{b} : boolean;", f"  busy{b} : boolean;"]
            L += [f"  tmp{b}_{v} : boolean;" for v in bits]
    L.append("DEFINE")
    for b in rng:
        for v in bits:
            if has(p.use[b], v):
                e = "TRUE"
            elif has(p.define[b], v):
                e = "FALSE"
            else:
                e = join([f"in{s}_{v}" for s in p.succ[b]], "|", "FALSE")
            L.append(f"  f{b}_{v} := {e};")
        L.append(f"  eq{b} := " + join([f"(in{b}_{v} <-> f{b}_{v})" for v in bits], "&", "TRUE") + ";")
    L.append("  over := " + join([f"in{b}_{v}" for b in rng for v in bits if not has(p.lfp[b], v)], "|", "FALSE") + ";")
    L.append("  exact := " + join([f"in{b}_{v}" if has(p.lfp[b], v) else f"!in{b}_{v}"
                                   for b in rng for v in bits], "&", "TRUE") + ";")
    if chaos:
        L.append("  done := " + join([f"eq{b}" for b in rng], "&", "TRUE") + ";")
    else:
        L.append("  done := " + join([f"(!dirty{b} & !busy{b})" for b in rng], "&", "TRUE") + ";")
        for b in rng:
            L.append(f"  write{b} := sel = {b} & busy{b};")
            L.append(f"  read{b} := sel = {b} & !busy{b} & dirty{b};")
            L.append(f"  changed{b} := " + join([f"(tmp{b}_{v} xor in{b}_{v})" for v in bits], "|", "FALSE") + ";")
    L.append("  consistent := " + join([f"eq{b}" for b in rng], "&", "TRUE") + ";")
    L.append("ASSIGN")
    L.append("  init(shrunk) := FALSE;")
    if chaos:
        lost = [f"(sel = {b} & in{b}_{v} & !f{b}_{v})" for b in rng for v in bits]
    else:
        lost = [f"(write{b} & in{b}_{v} & !tmp{b}_{v})" for b in rng for v in bits]
    L.append("  next(shrunk) := shrunk | " + join(lost, "|", "FALSE") + ";")
    for b in rng:
        for v in bits:
            L.append(f"  init(in{b}_{v}) := FALSE;")
            if chaos:
                L.append(f"  next(in{b}_{v}) := sel = {b} ? f{b}_{v} : in{b}_{v};")
            else:
                L.append(f"  next(in{b}_{v}) := write{b} ? tmp{b}_{v} : in{b}_{v};")
                L.append(f"  init(tmp{b}_{v}) := FALSE;")
                L.append(f"  next(tmp{b}_{v}) := case read{b} : f{b}_{v}; write{b} : FALSE; "
                         f"TRUE : tmp{b}_{v}; esac;")
        if not chaos:
            marks = join([f"(write{s} & changed{s})" for s in p.succ[b]], "|", "FALSE")
            clear = f"read{b}" if variant == "wl" else f"write{b}"
            L += [f"  init(dirty{b}) := TRUE;",
                  f"  next(dirty{b}) := case {marks} : TRUE; {clear} : FALSE; TRUE : dirty{b}; esac;",
                  f"  init(busy{b}) := FALSE;",
                  f"  next(busy{b}) := case read{b} : TRUE; write{b} : FALSE; TRUE : busy{b}; esac;"]
    if not chaos:
        # Аналог правила Spin: выбирается только процесс, способный сделать шаг.
        enabled = " | ".join(f"(sel = {b} & (dirty{b} | busy{b}))" for b in rng)
        L += ["INVAR", f"  !done -> ({enabled});"]
    # ЭТАП 7. Спецификации LTL, CTL и FAIRNESS (SMV)
    # Что происходит: добавляются LTL- и CTL-свойства (FAIRNESS дописывает этап 8).
    # Вход: определения этапа 6.
    # Выход: блок спецификаций .smv.
    L += ["", "-- ЭТАП 7. Спецификации LTL, CTL и FAIRNESS (SMV)", "-- LTL совпадают с Promela, CTL есть только здесь.",
          "-- те же LTL-свойства, что в Promela",
          "-- G1 «Лишних живых переменных не появляется» - G !over - SAFETY",
          "LTLSPEC NAME sound := G !over;",
          "-- G2 «Множества только растут» - G !shrunk - SAFETY",
          "LTLSPEC NAME monotone := G !shrunk;",
          "-- G3 «Если остановились, ответ точный» - G (done -> exact) - SAFETY",
          "LTLSPEC NAME correct := G (done -> exact);",
          "-- G4 «Остановка окончательна» - G (done -> G done) - SAFETY",
          "LTLSPEC NAME stable := G (done -> G done);",
          "-- F1 «Алгоритм когда-нибудь завершается» - F done - LIVENESS",
          "LTLSPEC NAME term := F done;",
          "-- F2 «Несогласованность когда-нибудь исправят» - G (!consistent -> F consistent) - LIVENESS (response)",
          "LTLSPEC NAME response := G (!consistent -> F consistent);",
          "", "-- CTL (только NuSMV)",
          "-- C1 «Из любого состояния можно завершиться» - AG EF done - LIVENESS (возможность)",
          "CTLSPEC NAME can_finish := AG EF done;",
          "-- C2 «Из остановки не выйти» - AG (done -> AG done) - SAFETY",
          "CTLSPEC NAME done_closed := AG (done -> AG done);",
          "-- C3 «Существует неверная остановка» - EF (done & !exact) - достижимость (отрицание SAFETY G3)",
          "CTLSPEC NAME wrong_stop := EF (done & !exact);",
          "-- C4 «Существует вечная работа без остановки» - EG !done - отрицание LIVENESS C5",
          "CTLSPEC NAME may_run_forever := EG !done;",
          "-- C5 «На всех путях есть остановка» - AF done - LIVENESS",
          "CTLSPEC NAME must_finish := AF done;", ""]
    return "\n".join(L)


# ЭТАП 8. Запись файлов моделей
# Что происходит: для каждого примера и варианта пишутся .pml и .smv,
# для chaos дополнительно .smv с FAIRNESS.
# Вход: список INSTANCES.
# Выход: каталог models/.
def main():
    out = HERE / "models"
    out.mkdir(exist_ok=True)
    for inst, path in INSTANCES.items():
        problem = Problem(path)
        for variant in VARIANTS:
            (out / f"{inst}_{variant}.pml").write_text(promela(problem, variant), encoding="utf-8")
            text = smv(problem, variant)
            (out / f"{inst}_{variant}.smv").write_text(text, encoding="utf-8")
            if variant == "chaos":  # тот же алгоритм со справедливым планировщиком
                fair = "".join(f"FAIRNESS sel = {b};\n" for b in range(problem.n))
                (out / f"{inst}_chaos_fair.smv").write_text(text + fair, encoding="utf-8")
        print(problem.header(""))


if __name__ == "__main__":
    main()
