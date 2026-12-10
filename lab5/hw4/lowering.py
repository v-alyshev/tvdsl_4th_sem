"""Lower checked HW3 AST to typed, explicit-control-flow three-address IR."""
from __future__ import annotations

import ftypes
import funny_ast as A
from hw4.ir import FunctionIR, Instruction, ModuleIR, Operand


def typename(ty) -> str:
    if ty is None:
        raise ValueError("HW4 requires an annotated AST: call semantic.analyze first")
    return ftypes.show(ftypes.zonk(ty))


class Lowerer:
    # ЗАЩИТА_HW4_В01: Вход только после HW3: нужны semantic-аннотации scope/ty/symbol.
    def __init__(self, function: A.Function):
        if not hasattr(function, "scope") or not hasattr(function, "ty"):
            raise ValueError("function has no HW3 semantic annotations")
        self.source = function
        self.code: list[Instruction] = []
        self.var_by_symbol: dict[int, Operand] = {}
        self.all_vars: list[Operand] = []
        self.temp_no = 0
        self.label_no = 0

        params = [self.variable(function.scope.symbols[name]) for name in function.params]
        result = self.variable(function.scope.symbols[function.returns])
        self.ir = FunctionIR(function.name, params, result, typename(function.ty.ret),
                             self.code, self.all_vars)

    def variable(self, symbol) -> Operand:
        if symbol is None:
            raise ValueError("missing Symbol in annotated AST")
        key = id(symbol)  # avoids aliasing a shadowed local with the same text name
        if key not in self.var_by_symbol:
            op = Operand("var", f"{symbol.name}@{len(self.all_vars)}", typename(symbol.type))
            self.var_by_symbol[key] = op
            self.all_vars.append(op)
        return self.var_by_symbol[key]

    # ЗАЩИТА_HW4_В05: Компилятор, а не пользователь, создаёт уникальные временные %tN.
    # ЗАЩИТА_HW4_В12: Нумерация временных ведётся внутри одной функции.
    def temporary(self, type_: str) -> Operand:
        self.temp_no += 1
        return Operand("temp", f"%t{self.temp_no}", type_)

    # ЗАЩИТА_HW4_В12_LABEL: В метке есть имя функции, назначение и счётчик.
    def new_label(self, purpose: str) -> str:
        self.label_no += 1
        return f"{self.source.name}_{purpose}_{self.label_no}"

    def emit(self, op, *, pos=None, **kwargs):
        self.code.append(Instruction(op, pos=pos, **kwargs))

    def mark(self, label):
        self.emit("label", label=label)

    def checked_var(self, ident: A.Ident) -> Operand:
        return self.variable(getattr(ident, "symbol", None))

    def literal(self, value, ty, pos=None):
        dst = self.temporary(ty)
        self.emit("const", dst=dst, args=(Operand("const", value, ty),), pos=pos)
        return dst

    # ЗАЩИТА_HW4_В04: AST-выражения по типам узлов переводятся в плоский TAC.
    def expression(self, node) -> Operand:
        if isinstance(node, A.Int):
            if not -(2**31) <= node.value <= 2**31 - 1:
                raise ValueError(f"integer literal {node.value} at {node.pos} is outside JVM int32")
            return self.literal(node.value, typename(node.ty), node.pos)
        if isinstance(node, A.Bool):
            return self.literal(node.value, "bool", node.pos)
        if isinstance(node, A.Str):
            return self.literal(node.value, "string", node.pos)
        if isinstance(node, A.Ident):
            return self.checked_var(node)
        if isinstance(node, A.ArrayLit):
            values = tuple(self.expression(x) for x in node.elems)
            result = self.temporary(typename(node.ty))
            self.emit("array_new", dst=result, args=values, pos=node.pos)
            return result
        if isinstance(node, A.ArrayIndex):
            base = self.expression(node.base)
            idx = self.expression(node.index)
            result = self.temporary(typename(node.ty))
            self.emit("array_get", dst=result, args=(base, idx), pos=node.pos)
            return result
        if isinstance(node, A.Call):
            args = tuple(self.expression(arg) for arg in node.args)
            result = self.temporary(typename(node.ty))
            symbol = node.symbol
            kind = "builtin:" if symbol.kind == "builtin" else ""
            self.emit("call", dst=result, args=args, callee=kind + node.name,
                      signature=typename(node.signature), pos=node.pos)
            return result
        if isinstance(node, A.UnaryOp):
            # The token 2147483648 by itself doesn't fit JVM int, but the
            # *expression* -2147483648 is the representable INT_MIN.
            if node.op == "-" and isinstance(node.operand, A.Int) and node.operand.value == 2**31:
                return self.literal(-(2**31), "int", node.pos)
            value = self.expression(node.operand)
            result = self.temporary(typename(node.ty))
            self.emit("unop", dst=result, args=(value,), operator=node.op, pos=node.pos)
            return result
        # ЗАЩИТА_HW4_В07: Одна binop-инструкция = один оператор; x+a+b даёт два binop и move.
        if isinstance(node, A.BinaryOp):
            if node.op in ("and", "or"):
                return self.short_circuit(node)
            left = self.expression(node.left)
            right = self.expression(node.right)
            result = self.temporary(typename(node.ty))
            self.emit("binop", dst=result, args=(left, right), operator=node.op, pos=node.pos)
            return result
        raise TypeError(f"unsupported AST expression: {node!r}")

    def short_circuit(self, node: A.BinaryOp) -> Operand:
        # RHS isn't evaluated when LHS already determines the outcome.
        left = self.expression(node.left)
        rhs_label = self.new_label("logic_rhs")
        shortcut_label = self.new_label("logic_short")
        end_label = self.new_label("logic_end")
        result = self.temporary("bool")
        if node.op == "and":
            self.emit("branch", args=(left,), target=rhs_label, false_target=shortcut_label)
            short_value = False
        else:
            self.emit("branch", args=(left,), target=shortcut_label, false_target=rhs_label)
            short_value = True
        self.mark(rhs_label)
        right = self.expression(node.right)
        self.emit("move", dst=result, args=(right,))
        self.emit("jump", target=end_label)
        self.mark(shortcut_label)
        self.emit("const", dst=result, args=(Operand("const", short_value, "bool"),))
        self.emit("jump", target=end_label)
        self.mark(end_label)
        return result

    def block(self, block):
        for statement in block.stmts:
            self.statement(statement)

    def statement(self, s):
        if isinstance(s, A.Block):
            self.block(s)
        elif isinstance(s, A.VarDecl):
            dst = self.variable(s.symbol)
            if s.init is not None:
                src = self.expression(s.init)
                self.emit("move", dst=dst, args=(src,), pos=s.pos)
        elif isinstance(s, A.Assign):
            if isinstance(s.target, A.Ident):
                dst = self.checked_var(s.target)
                src = self.expression(s.value)
                self.emit("move", dst=dst, args=(src,), pos=s.pos)
            else:
                # Evaluate base, all indices, then value, in source order.
                base = self.expression(s.target.base)
                idx = self.expression(s.target.index)
                value = self.expression(s.value)
                self.emit("array_set", args=(base, idx, value), pos=s.pos)
        # ЗАЩИТА_HW4_В10: if превращаем в branch + метки yes/no/end + jump.
        elif isinstance(s, A.If):
            yes = self.new_label("if_true")
            no = self.new_label("if_false")
            end = self.new_label("if_end")
            cond = self.expression(s.cond)
            self.emit("branch", args=(cond,), target=yes, false_target=no, pos=s.pos)
            self.mark(yes)
            self.block(s.then)
            self.emit("jump", target=end)
            self.mark(no)
            if s.else_ is not None:
                self.block(s.else_)
            self.emit("jump", target=end)
            self.mark(end)
        # ЗАЩИТА_HW4_В10_LOOP: while превращаем в cond/body/end с обратным jump.
        elif isinstance(s, A.While):
            head = self.new_label("while_cond")
            body = self.new_label("while_body")
            end = self.new_label("while_end")
            self.emit("jump", target=head)
            self.mark(head)
            if s.invariant is not None:
                inv = self.expression(s.invariant)
                self.emit("assert", args=(inv,), pos=s.invariant.pos)
            cond = self.expression(s.cond)
            self.emit("branch", args=(cond,), target=body, false_target=end, pos=s.pos)
            self.mark(body)
            self.block(s.body)
            self.emit("jump", target=head)
            self.mark(end)
        elif isinstance(s, A.Assert):
            value = self.expression(s.expr)
            self.emit("assert", args=(value,), pos=s.pos)
        elif isinstance(s, A.Assume):
            value = self.expression(s.expr)
            self.emit("assume", args=(value,), pos=s.pos)
        else:
            raise TypeError(f"unsupported statement in HW4: {s!r}")

    # ЗАЩИТА_HW4_В08_RETURN: В Funny нет оператора return: возвращаем именованный result.
    def lower(self) -> FunctionIR:
        f = self.source
        self.mark(f"{f.name}_entry")
        if f.requires is not None:
            self.emit("assert", args=(self.expression(f.requires),), pos=f.requires.pos)
        self.block(f.body)
        if f.ensures is not None:
            self.emit("assert", args=(self.expression(f.ensures),), pos=f.ensures.pos)
        self.emit("return", args=(self.ir.result,), pos=f.pos)
        return self.ir


def lower_program(program: A.Program) -> ModuleIR:
    return ModuleIR([Lowerer(f).lower() for f in program.functions])
