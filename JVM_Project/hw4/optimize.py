"""Optional block-local constant propagation/folding, algebra, CSE and safe DCE.

After transformations the unreachable blocks are removed, and liveness is solved
across CFG edges to avoid eliminating a definition consumed in a successor.
"""
from __future__ import annotations

from dataclasses import dataclass
from hw4.cfg import build_cfg, flatten_cfg, reachable_blocks
from hw4.ir import FunctionIR, Instruction, ModuleIR, Operand
from hw4.liveness import analyze_liveness


@dataclass(frozen=True)
class OptimizationOptions:
    # ЗАЩИТА_HW4_В24_OPTIONS: Все четыре оптимизации независимо выключены по умолчанию.
    const_prop: bool = False
    algebra: bool = False
    dce: bool = False
    cse: bool = False


def _wrap32(value):
    return ((value + 2**31) % (2**32)) - 2**31


def _utf16_bytes(value):
    return value.encode("utf-16-be", errors="surrogatepass")


# ЗАЩИТА_HW4_В20_FOLD: Константная свёртка 2*3 -> 6 с семантикой JVM int32.
def _evaluate(op, args):
    """Fold only operations with precisely known Funny/JVM semantics."""
    v = [arg.value for arg in args]
    types = [arg.type for arg in args]
    try:
        if op == "-" and len(v) == 1 and types[0] == "int":
            return _wrap32(-v[0])
        if op == "not" and len(v) == 1 and types[0] == "bool":
            return not v[0]
        if len(v) != 2:
            return None
        a, b = v
        if op in ("+", "-", "*", "/") and types == ["int", "int"]:
            if op == "+": return _wrap32(a + b)
            if op == "-": return _wrap32(a - b)
            if op == "*": return _wrap32(a * b)
            if op == "/":
                if b == 0:
                    return None  # preserve runtime division-by-zero
                q = abs(a) // abs(b)
                return _wrap32(-q if (a < 0) != (b < 0) else q)
        if op == "+" and types == ["string", "string"]:
            return a + b
        if op in ("and", "or") and types == ["bool", "bool"]:
            return (a and b) if op == "and" else (a or b)
        if op in ("==", "!="):
            return a == b if op == "==" else a != b
        if op in ("<", "<=", ">", ">=") and types[0] == types[1] and types[0] in ("int", "string"):
            if types[0] == "string":
                a, b = _utf16_bytes(a), _utf16_bytes(b)
            return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
    except (TypeError, ValueError, OverflowError):
        return None
    return None


def _constant(dst, value):
    return Instruction("const", dst=dst, args=(Operand("const", value, dst.type),))


def _move(dst, src):
    if src.kind == "const":
        return _constant(dst, src.value)
    return Instruction("move", dst=dst, args=(src,))


def _zero(arg):
    return arg.kind == "const" and arg.type == "int" and arg.value == 0


def _one(arg):
    return arg.kind == "const" and arg.type == "int" and arg.value == 1


# ЗАЩИТА_HW4_В21: +0, -0, *1, /1, *0 и пустая строка.
# Все аргументы уже вычислены до операции; *0 не должен удалять побочные эффекты.
def _algebra(ins):
    if ins.op != "binop" or ins.dst is None:
        return ins
    a, b = ins.args
    op = ins.operator
    if ins.dst.type == "int":
        if op == "+" and _zero(a): return _move(ins.dst, b)
        if op == "+" and _zero(b): return _move(ins.dst, a)
        if op == "-" and _zero(b): return _move(ins.dst, a)
        if op == "*" and (_one(a) or _one(b)):
            return _move(ins.dst, b if _one(a) else a)
        if op == "/" and _one(b): return _move(ins.dst, a)
        if op == "*" and (_zero(a) or _zero(b)):
            return _constant(ins.dst, 0)
    if ins.dst.type == "string" and op == "+":
        if a.kind == "const" and a.value == "": return _move(ins.dst, b)
        if b.kind == "const" and b.value == "": return _move(ins.dst, a)
    return ins


# ЗАЩИТА_HW4_В20_PROP: Карта env подставляет известные константы только в своём блоке.
# ЗАЩИТА_HW4_В23: CSE хранит seen + versions и инвалидируется после записи переменной.
def optimize_block(block, options: OptimizationOptions):
    env: dict[str, Operand] = {}
    versions: dict[str, int] = {}
    seen: dict[tuple, Operand] = {}
    const_for_cse: dict[str, Operand] = {}
    new = []
    for original in block.instructions:
        args = tuple(env.get(str(a.value), a) if a.kind in ("temp", "var")
                     and options.const_prop else a for a in original.args)
        ins = original.copy(args=args)
        if options.const_prop:
            if ins.op in ("binop", "unop") and all(a.kind == "const" for a in args):
                val = _evaluate(ins.operator, args)
                if val is not None:
                    ins = _constant(ins.dst, val).copy(pos=original.pos)
            elif ins.op == "move" and args[0].kind == "const":
                ins = _constant(ins.dst, args[0].value).copy(pos=original.pos)
            elif ins.op == "branch" and args[0].kind == "const":
                target = ins.target if args[0].value else ins.false_target
                ins = Instruction("jump", target=target, pos=original.pos)
        if options.algebra:
            after = _algebra(ins)
            if after is not ins:
                ins = after.copy(pos=original.pos)
        if options.cse and ins.op in ("binop", "unop") and ins.dst is not None:
            # Include versions to invalidate expressions across reassignments.
            def key_for(a):
                # Literal loads are distinct temporaries but the same value.
                # This information is for CSE only; --no-const-prop still means
                # the instructions themselves are not constant-folded.
                literal = const_for_cse.get(str(a.value)) if a.kind == "temp" else None
                if literal is not None:
                    return ("const", literal.value, literal.type)
                return (a.kind, a.value, versions.get(str(a.value), 0), a.type)

            expr_key = (ins.op, ins.operator, tuple(key_for(a) for a in ins.args))
            prior = seen.get(expr_key)
            if prior is not None and prior != ins.dst:
                ins = _move(ins.dst, prior).copy(pos=original.pos)
            else:
                seen[expr_key] = ins.dst
        new.append(ins)
        if ins.dst and ins.dst.kind != "const":
            key = str(ins.dst.value)
            versions[key] = versions.get(key, 0) + 1
            env.pop(key, None)
            const_for_cse.pop(key, None)
            if ins.op == "const":
                const_for_cse[key] = ins.args[0]
            if options.const_prop and ins.op == "const":
                env[key] = ins.args[0]
            # Invalidation of CSE result when a variable/temp was redefined.
            if options.cse:
                seen = {k: dst for k, dst in seen.items() if str(dst.value) != key or
                        (ins.op in ("binop", "unop") and dst == ins.dst)}
    block.instructions = new


# ЗАЩИТА_HW4_В22: DCE удаляет только чистое определение, не живое на выходе.
# Деление/array_get/call/array_set/проверки не удаляем: возможны исключения/эффекты.
def _remove_dead(cfg) -> bool:
    live = analyze_liveness(cfg)
    changed = False
    for b in cfg.blocks:
        kept = []
        for ins, after in zip(b.instructions, live.instruction_out[b.label]):
            # No side-effecting op (including potentially trapping division)
            # is removed. array_get may throw bounds/null errors; keep it.
            pure = ins.op in ("const", "move", "unop") or (
                ins.op == "binop" and ins.operator != "/")
            if (pure and ins.dst is not None and str(ins.dst.value) not in after):
                changed = True
            else:
                kept.append(ins)
        b.instructions = kept
    return changed


def _remove_unreachable(cfg):
    reachable = reachable_blocks(cfg)
    if len(reachable) != len(cfg.blocks):
        cfg.blocks = [b for b in cfg.blocks if b.label in reachable]
        return True
    return False


# ЗАЩИТА_HW4_В19: Оптимизируем копию, не меняем исходный IR; сохраняем поведение.
def optimize_function(function: FunctionIR, options: OptimizationOptions) -> FunctionIR:
    result = FunctionIR.from_dict(function.to_dict())
    if not any((options.const_prop, options.algebra, options.dce, options.cse)):
        return result
    cfg = build_cfg(result)
    for block in cfg.blocks:
        optimize_block(block, options)
    result.instructions = flatten_cfg(cfg)
    cfg = build_cfg(result)  # branches may have become jumps
    if _remove_unreachable(cfg):
        result.instructions = flatten_cfg(cfg)
        cfg = build_cfg(result)
    if options.dce:
        # Transitive dead assignments: removing t3 may make t1 and t2 dead.
        while _remove_dead(cfg):
            result.instructions = flatten_cfg(cfg)
            cfg = build_cfg(result)
    result.instructions = flatten_cfg(cfg)
    return result


def optimize_program(module: ModuleIR, options: OptimizationOptions) -> ModuleIR:
    return ModuleIR([optimize_function(f, options) for f in module.functions], module.version)
