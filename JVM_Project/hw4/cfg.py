"""Basic blocks / directed CFG from explicit label, jump, branch and return."""
from __future__ import annotations
from dataclasses import dataclass, field
from hw4.ir import FunctionIR, Instruction


TERMINATORS = {"jump", "branch", "return"}


@dataclass
class BasicBlock:
    label: str
    instructions: list[Instruction] = field(default_factory=list)
    predecessors: set[str] = field(default_factory=set)
    successors: set[str] = field(default_factory=set)


@dataclass
class CFG:
    name: str
    blocks: list[BasicBlock]

    @property
    def by_label(self):
        return {b.label: b for b in self.blocks}

    def to_dot(self):
        lines = [f'digraph "cfg_{self.name}" {{', '  node [shape=box, fontname="monospace"];']
        for b in self.blocks:
            # Preserve Graphviz line breaks: quote individual text before joining.
            quoted = "\\l".join([_escape(b.label + ":")] + [_escape(str(i)) for i in b.instructions]) + "\\l"
            lines.append(f'  "{b.label}" [label="{quoted}"];')
            for succ in sorted(b.successors):
                lines.append(f'  "{b.label}" -> "{succ}";')
        lines.append("}")
        return "\n".join(lines) + "\n"


def _escape(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


# ЗАЩИТА_HW4_В13: Базовый блок = единственная точка входа и выход в конце.
# ЗАЩИТА_HW4_В14: Лидеры: первая команда, цель перехода, команда после перехода.
# Здесь генератор IR заранее ставит label у всех лидеров, поэтому разрезаем по label.
def build_cfg(function: FunctionIR) -> CFG:
    blocks: list[BasicBlock] = []
    current = None
    for ins in function.instructions:
        if ins.op == "label":
            if current is not None:
                blocks.append(current)
            if not ins.label:
                raise ValueError("empty IR label")
            current = BasicBlock(ins.label)
        else:
            if current is None:
                raise ValueError(f"IR instruction before a basic-block label in {function.name}")
            if current.instructions and current.instructions[-1].op in TERMINATORS:
                raise ValueError("instruction after terminator without label")
            current.instructions.append(ins)
    if current is not None:
        blocks.append(current)
    if not blocks:
        raise ValueError(f"function {function.name} has no basic blocks")
    lookup = {b.label: b for b in blocks}
    if len(lookup) != len(blocks):
        raise ValueError("duplicate IR label")
    # ЗАЩИТА_HW4_В15: CFG: вершины BasicBlock, рёбра successors/predecessors.
    # ЗАЩИТА_HW4_В16: jump -> одна цель, branch -> две, return -> ноль, иначе fall-through.
    for idx, block in enumerate(blocks):
        last = block.instructions[-1] if block.instructions else None
        if last and last.op == "jump":
            targets = [last.target]
        elif last and last.op == "branch":
            targets = [last.target, last.false_target]
        elif last and last.op == "return":
            targets = []
        elif idx + 1 < len(blocks):
            targets = [blocks[idx + 1].label]  # explicit or implicit fallthrough
        else:
            raise ValueError(f"missing return in {function.name}:{block.label}")
        for target in targets:
            if target not in lookup:
                raise ValueError(f"undefined IR block target {target!r}")
            block.successors.add(target)
            lookup[target].predecessors.add(block.label)
    return CFG(function.name, blocks)


def flatten_cfg(cfg: CFG) -> list[Instruction]:
    result = []
    for b in cfg.blocks:
        result.append(Instruction("label", label=b.label))
        result.extend(b.instructions)
    return result


# ЗАЩИТА_HW4_В18: Проходим CFG из entry и определяем достижимые блоки.
def reachable_blocks(cfg: CFG) -> set[str]:
    reachable = set()
    pending = [cfg.blocks[0].label]
    while pending:
        block = pending.pop()
        if block not in reachable:
            reachable.add(block)
            pending.extend(cfg.by_label[block].successors - reachable)
    return reachable
