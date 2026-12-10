"""Backward dataflow liveness, temporary interference and greedy coloring."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional
from hw4.cfg import CFG, build_cfg
from hw4.ir import FunctionIR, operand_types


@dataclass
class Liveness:
    live_in: dict[str, set[str]]
    live_out: dict[str, set[str]]
    instruction_in: dict[str, list[set[str]]]
    instruction_out: dict[str, list[set[str]]]

    def to_dict(self):
        return {
            "blocks": {key: {"in": sorted(self.live_in[key]), "out": sorted(self.live_out[key])}
                       for key in self.live_in}
        }


# ЗАЩИТА_HW4_В25: Решаем назад IN=USE U (OUT-DEF), OUT=объединение IN преемников.
# ЗАЩИТА_HW4_В18_LIVE: Это межблочный dataflow-анализ по CFG до неподвижной точки.
def analyze_liveness(cfg: CFG) -> Liveness:
    used, defined = {}, {}
    for b in cfg.blocks:
        u, d = set(), set()
        for ins in b.instructions:
            u.update(ins.uses() - d)
            d.update(ins.defs())
        used[b.label], defined[b.label] = u, d
    live_in = {b.label: set() for b in cfg.blocks}
    live_out = {b.label: set() for b in cfg.blocks}
    changed = True
    while changed:
        changed = False
        for b in reversed(cfg.blocks):
            out = set().union(*(live_in[s] for s in b.successors))
            inn = used[b.label] | (out - defined[b.label])
            if inn != live_in[b.label] or out != live_out[b.label]:
                live_in[b.label], live_out[b.label] = inn, out
                changed = True
    instr_in, instr_out = {}, {}
    for b in cfg.blocks:
        after = set(live_out[b.label])
        ins_lives, outs = [], []
        for ins in reversed(b.instructions):
            outs.append(set(after))
            before = ins.uses() | (after - ins.defs())
            ins_lives.append(before)
            after = before
        instr_in[b.label] = list(reversed(ins_lives))
        instr_out[b.label] = list(reversed(outs))
    return Liveness(live_in, live_out, instr_in, instr_out)


@dataclass
class Interference:
    types: dict[str, str]
    edges: set[tuple[str, str]]
    colors: dict[str, int]

    @property
    def color_count(self):
        return max(self.colors.values(), default=-1) + 1

    def text(self):
        lines = [f"temporary interference graph: {len(self.types)} nodes, "
                 f"{len(self.edges)} edges, {self.color_count} colors"]
        for n in sorted(self.types):
            adjacent = sorted(b if a == n else a for a, b in self.edges if n in (a, b))
            lines.append(f"  {n}:{self.types[n]} -> color {self.colors[n]}, "
                         f"neighbors: {', '.join(adjacent) or '-'}")
        return "\n".join(lines) + "\n"

    def to_dict(self):
        return {"nodes": [{"id": n, "type": self.types[n], "color": self.colors[n]}
                           for n in sorted(self.types)],
                "edges": [list(edge) for edge in sorted(self.edges)],
                "colors_used": self.color_count}

    def to_dot(self):
        lines = ['graph interference {', '  node [shape=circle, fontname="monospace"];']
        for n in sorted(self.types):
            lines.append(f'  "{n}" [label="{n}\\n{self.types[n]}\\nc{self.colors[n]}"];')
        for x, y in sorted(self.edges):
            lines.append(f'  "{x}" -- "{y}";')
        lines.append("}")
        return "\n".join(lines) + "\n"


# ЗАЩИТА_HW4_В29: Цвет -> кандидат на JVM local slot; разные типы не смешиваем.
def _slot_class(type_: str) -> str:
    # JVM int and bool both use ILOAD/ISTORE. Other types are kept separate
    # conservatively; merging reference types would require verifier-aware frames.
    return "I" if type_ in ("int", "bool") else type_


# ЗАЩИТА_HW4_В26: Ребро конфликта, когда временные одновременно живы.
# ЗАЩИТА_HW4_В27: Раскрашиваем только %t, поэтому звезды вокруг именованной x здесь нет.
def interference_graph(function: FunctionIR, cfg: Optional[CFG] = None,
                       liveness: Optional[Liveness] = None) -> Interference:
    cfg = cfg or build_cfg(function)
    liveness = liveness or analyze_liveness(cfg)
    ty = operand_types(function)
    # Temporaries only; named vars/parameters are allocated in their own slots.
    temps = {n: t for n, t in ty.items() if n.startswith("%t")}
    edges: set[tuple[str, str]] = set()

    def edge(x, y):
        if x != y and x in temps and y in temps:
            edges.add(tuple(sorted((x, y))))

    def clique(live):
        live = sorted(t for t in live if t in temps)
        for i, a in enumerate(live):
            for b in live[i+1:]:
                edge(a, b)

    for b in cfg.blocks:
        clique(liveness.live_in[b.label])
        clique(liveness.live_out[b.label])
        for ins, before, after in zip(b.instructions, liveness.instruction_in[b.label],
                                      liveness.instruction_out[b.label]):
            clique(before)  # two operands to a binary op must coexist
            clique(after)
            for written in ins.defs():
                for alive in after:
                    edge(written, alive)
    # Cross-type interference also keeps each JVM local slot type-consistent.
    for i, a in enumerate(sorted(temps)):
        for b in sorted(temps)[i+1:]:
            if _slot_class(temps[a]) != _slot_class(temps[b]):
                edge(a, b)

    neighbors = {n: set() for n in temps}
    for x, y in edges:
        neighbors[x].add(y)
        neighbors[y].add(x)
    colors = {}
    # ЗАЩИТА_HW4_В28: Жадная раскраска по убыванию степени; минимальный свободный цвет.
    # Лимит K/spill в HW4 не реализован: считаем требуемое число цветов.
    for temp in sorted(temps, key=lambda n: (-len(neighbors[n]), n)):
        banned = {colors[n] for n in neighbors[temp] if n in colors}
        color = 0
        while color in banned:
            color += 1
        colors[temp] = color
    return Interference(temps, edges, colors)
