"""Reference executor for the HW4 IR (not JVM code generation).

Used in regression tests and --verify to compare observable results and mutated
array inputs for identical arguments, before and after optimization.
"""
from __future__ import annotations

from hw4.ir import ModuleIR, Operand


def _int32(value):
    return ((value + 2**31) % (2**32)) - 2**31


def _utf16_bytes(value):
    return value.encode("utf-16-be", errors="surrogatepass")


def _binary(op, lhs, rhs, type_):
    if op == "+":
        return lhs + rhs if type_ == "string" else _int32(lhs + rhs)
    if op == "-": return _int32(lhs - rhs)
    if op == "*": return _int32(lhs * rhs)
    if op == "/":
        if rhs == 0:
            raise ZeroDivisionError("division by zero in Funny")
        q = abs(lhs) // abs(rhs)
        return _int32(-q if (lhs < 0) != (rhs < 0) else q)
    if op == "==":
        if isinstance(lhs, list):
            return lhs is rhs  # JVM array reference equality
        return lhs == rhs
    if op == "!=":
        if isinstance(lhs, list):
            return lhs is not rhs
        return lhs != rhs
    if op in ("<", "<=", ">", ">="):
        if isinstance(lhs, str) and isinstance(rhs, str):
            lhs, rhs = _utf16_bytes(lhs), _utf16_bytes(rhs)
        return {"<": lhs < rhs, "<=": lhs <= rhs,
                ">": lhs > rhs, ">=": lhs >= rhs}[op]
    if op == "and": return lhs and rhs
    if op == "or": return lhs or rhs
    raise ValueError(f"unknown binary operator {op!r}")


def _unary(op, value):
    if op == "-": return _int32(-value)
    if op == "not": return not value
    raise ValueError(f"unknown unary operator {op!r}")


def _builtin(name, args):
    if name == "length":
        return len(_utf16_bytes(args[0])) // 2 if isinstance(args[0], str) else len(args[0])
    if name == "store":
        # [JVM] ЭТАП 20.1: функциональное обновление a[i] = v (ImmutableIntArray.with):
        # новый список, при i >= length — рост с нулями, i < 0 — ошибка индекса.
        arr, idx, val = args
        if idx < 0:
            raise IndexError(f"array index out of range: {idx}")
        new = list(arr) + [0] * max(0, idx + 1 - len(arr))
        new[idx] = val
        return new
    if name == "str":
        if type(args[0]) is bool:
            return "true" if args[0] else "false"
        return str(args[0])
    raise ValueError(f"unknown builtin {name}")


def _checked_index(arr, idx):
    if not isinstance(arr, list):
        raise TypeError("array indexing requires an array")
    if not isinstance(idx, int) or not 0 <= idx < len(arr):
        raise IndexError(f"array index out of range: {idx}")


class Interpreter:
    def __init__(self, module: ModuleIR, *, call_limit: int = 15000):
        self.functions = {f.name: f for f in module.functions}
        self.call_limit = call_limit
        self.calls = 0

    def run(self, function: str, arguments: list):
        return self._execute(function, arguments)

    def _execute(self, function: str, arguments):
        self.calls += 1
        if self.calls > self.call_limit:
            raise RecursionError("Funny IR interpreter instruction/call limit")
        f = self.functions[function]
        if len(arguments) != len(f.params):
            raise ValueError(f"{function} expects {len(f.params)} arguments")
        for p, value in zip(f.params, arguments):
            if p.type == "int" and (type(value) is not int or not -(2**31) <= value <= 2**31-1):
                raise ValueError(f"{p.value} is not a JVM int32 value: {value!r}")
        env = {str(p.value): value for p, value in zip(f.params, arguments)}
        labels = {ins.label: i for i, ins in enumerate(f.instructions) if ins.op == "label"}
        cursor = 0
        steps = 0

        def read(arg: Operand):
            if arg.kind == "const":
                return arg.value
            name = str(arg.value)
            if name not in env:
                raise RuntimeError(f"uninitialized IR operand {name}")
            return env[name]

        while cursor < len(f.instructions):
            steps += 1
            if steps > self.call_limit:
                raise RuntimeError("Funny IR interpreter instruction/call limit")
            ins = f.instructions[cursor]
            cursor += 1
            op = ins.op
            if op == "label":
                continue
            if op == "jump":
                cursor = labels[ins.target]
                continue
            if op == "branch":
                cursor = labels[ins.target if read(ins.args[0]) else ins.false_target]
                continue
            if op == "return":
                return read(ins.args[0])
            if op == "assert":
                if not read(ins.args[0]):
                    raise AssertionError(f"Funny assertion failed at {ins.pos}")
                continue
            if op == "assume":
                # Assume is an optimizer hint; evaluating its argument already
                # happened when lowering the expression. No runtime check.
                continue
            if op == "array_set":
                arr, idx, val = (read(a) for a in ins.args)
                _checked_index(arr, idx)
                arr[idx] = val
                continue
            vals = [read(a) for a in ins.args]
            if op in ("const", "move"):
                value = vals[0]
            elif op == "binop":
                value = _binary(ins.operator, vals[0], vals[1], ins.dst.type)
            elif op == "unop":
                value = _unary(ins.operator, vals[0])
            elif op == "array_new":
                value = list(vals)
            elif op == "tuple_new":                 # [JVM] ЭТАП 20.3: кортеж результатов
                value = tuple(vals)
            elif op == "tuple_get":
                value = vals[0][vals[1]]
            elif op == "array_get":
                _checked_index(vals[0], vals[1])
                value = vals[0][vals[1]]
            elif op == "call":
                if ins.callee.startswith("builtin:"):
                    value = _builtin(ins.callee.split(":", 1)[1], vals)
                else:
                    value = self._execute(ins.callee, vals)
            else:
                raise ValueError(f"unknown IR instruction {op!r}")
            env[str(ins.dst.value)] = value
        raise RuntimeError(f"no return in function {function}")
