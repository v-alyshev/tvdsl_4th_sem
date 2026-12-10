"""ЭТАП 22 [JVM]. TAC-IR (формат HW4) -> байт-код JVM.

ABI (требования задания):
  * модуль foo.funny -> один public final class foo; функция f -> public static метод f;
  * int -> I, bool -> Z (бонус «bool как полноценный тип»), int[] -> LImmutableIntArray;
  * несколько результатов: по умолчанию int[] фиксированной длины в порядке returns
    (tuple_abi="int"); с tuple_abi="record" (бонус) — сгенерированный класс foo$fResult
    с public final полями по именам результатов;
  * исключения — родные исключения JVM: ArithmeticException (деление на 0, idiv),
    ArrayIndexOutOfBoundsException (ImmutableIntArray.get / with с отрицательным индексом).

Схема кода (ЭТАП 22.1 — 22.5):
  22.1. Слоты локалов: сначала параметры (слоты 0..n-1), потом все переменные и временные
        IR (%tN) — у каждого свой слот и ОДИН тип на весь метод.
  22.2. Пролог: каждый не-параметр получает значение (int/bool -> 0, ссылки -> null).
        Значения Funny по умолчанию (0, пустой массив ImmutableIntArray.of()) присваивает
        уже сам IR (ЭТАП 20.2), пролог нужен верификатору JVM: после него у всех локалов
        известный тип.
  22.3. Каждая TAC-инструкция — короткая последовательность «загрузить аргументы, операция,
        сохранить результат». Между инструкциями стек операндов ПУСТ.
  22.4. Поэтому кадр StackMapTable в любой метке одинаков: все локалы своих типов, стек пуст —
        пишем full_frame в каждой метке (метки IR + внутренние метки сравнений и проверок).
  22.5. Переходы: branch c ? L1 : L2 -> iload c; ifne L1; goto L2 (лишний goto на
        следующую метку не пишем); смещения 16-битные, проставляются вторым проходом.
"""
from __future__ import annotations

import struct
from typing import Dict, List, Optional, Tuple

from hw4.ir import FunctionIR, Instruction, ModuleIR, Operand
from jvm.classfile import ACC_FINAL, ACC_PUBLIC, ACC_STATIC, ACC_SUPER, ClassWriter, Code

ARRAY_CLASS = "ImmutableIntArray"
ARRAY_DESC = "LImmutableIntArray;"

# Опкоды (JVMS глава 6), только используемые.
OP = dict(aconst_null=0x01, iconst_0=0x03, bipush=0x10, sipush=0x11, ldc=0x12, ldc_w=0x13,
          iload=0x15, aload=0x19, iaload=0x2e, istore=0x36, astore=0x3a, iastore=0x4f, dup=0x59,
          iadd=0x60, isub=0x64, imul=0x68, idiv=0x6c, ineg=0x74, iand=0x7e, ior=0x80, ixor=0x82,
          ifeq=0x99, ifne=0x9a, if_icmpeq=0x9f, if_icmpne=0xa0, if_icmplt=0xa1, if_icmpge=0xa2,
          if_icmpgt=0xa3, if_icmple=0xa4, if_acmpeq=0xa5, if_acmpne=0xa6, goto=0xa7,
          ireturn=0xac, areturn=0xb0, getfield=0xb4, putfield=0xb5, invokevirtual=0xb6,
          invokespecial=0xb7, invokestatic=0xb8, new=0xbb, newarray=0xbc, athrow=0xbf, wide=0xc4)
T_INT = 10
INT_CMP = {"==": "if_icmpeq", "!=": "if_icmpne", "<": "if_icmplt", "<=": "if_icmple",
           ">": "if_icmpgt", ">=": "if_icmpge"}
REF_CMP = {"==": "if_acmpeq", "!=": "if_acmpne"}
ARITH = {"+": "iadd", "-": "isub", "*": "imul", "/": "idiv", "and": "iand", "or": "ior"}


class CodegenError(Exception):
    def __init__(self, message: str, pos=None):
        super().__init__(message)
        self.pos = pos


def split_tuple(ty: str) -> List[str]:
    """'(int, array<int>)' -> ['int', 'array<int>'] (вложенных кортежей не бывает)."""
    inner = ty[1:-1]
    out, depth, cur = [], 0, ""
    for ch in inner:
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
            continue
        depth += ch == "<"
        depth -= ch == ">"
        cur += ch
    out.append(cur.strip())
    return out


class ModuleABI:
    """Как типы Funny выглядят на JVM в этом модуле (ЭТАП 22, ABI)."""

    def __init__(self, class_name: str, module: ModuleIR, tuple_abi: str = "int",
                 result_names: Dict[str, List[str]] = None):
        if tuple_abi not in ("int", "record"):
            raise ValueError("tuple_abi must be 'int' or 'record'")
        self.class_name, self.tuple_abi = class_name, tuple_abi
        self.functions = {f.name: f for f in module.functions}
        self.result_names = result_names or {}

    def record_class(self, function: str) -> str:
        return f"{self.class_name}${function}Result"

    def desc(self, ty: str, function: Optional[str] = None) -> str:
        """Дескриптор поля/параметра: int -> I, bool -> Z, array<int> -> LImmutableIntArray;"""
        if ty == "int":
            return "I"
        if ty == "bool":
            return "Z"
        if ty == "array<int>":
            return ARRAY_DESC
        if ty.startswith("("):
            if self.tuple_abi == "record":
                return f"L{self.record_class(function)};"
            return "[I"
        raise CodegenError(f"type {ty} is not supported by the JVM backend")

    def method_desc(self, f: FunctionIR) -> str:
        return "(" + "".join(self.desc(p.type) for p in f.params) + ")" + self.desc(f.return_type, f.name)

    def vtype(self, ty: str, function: Optional[str]) -> tuple:
        """Тип локала для StackMapTable."""
        if ty in ("int", "bool"):
            return ("int",)
        if ty == "array<int>":
            return ("object", ARRAY_CLASS)
        if ty.startswith("("):
            return ("object", self.record_class(function) if self.tuple_abi == "record" else "[I")
        raise CodegenError(f"type {ty} is not supported by the JVM backend")


class MethodAssembler:
    """Байты кода одного метода: метки, переходы с отложенными смещениями, глубина стека."""

    def __init__(self, cw: ClassWriter):
        self.cw = cw
        self.code = bytearray()
        self.stack = 0
        self.max_stack = 0
        self.labels: Dict[str, int] = {}
        self.fixups: List[Tuple[int, str]] = []     # (адрес опкода перехода, метка)
        self.frame_offsets: set = set()
        self.lines: List[Tuple[int, int]] = []
        self.internal = 0

    def op(self, name: str, delta: int, *operands: bytes) -> None:
        self.code.append(OP[name])
        for b in operands:
            self.code += b
        self.stack += delta
        if self.stack < 0:
            raise AssertionError(f"stack underflow at {name}")
        self.max_stack = max(self.max_stack, self.stack)

    def new_label(self, purpose: str) -> str:
        self.internal += 1
        return f"@{purpose}{self.internal}"

    def place(self, label: str) -> None:
        if self.stack != 0:
            raise AssertionError(f"non-empty stack at label {label}")
        self.labels[label] = len(self.code)
        self.frame_offsets.add(len(self.code))

    def jump(self, name: str, label: str, delta: int) -> None:
        self.fixups.append((len(self.code), label))
        self.op(name, delta, b"\0\0")

    def line(self, pos) -> None:
        if pos and (not self.lines or self.lines[-1][1] != pos[0]):
            if self.lines and self.lines[-1][0] == len(self.code):
                self.lines[-1] = (len(self.code), pos[0])
            else:
                self.lines.append((len(self.code), pos[0]))

    # загрузка констант
    def push_int(self, v: int) -> None:
        if -1 <= v <= 5:                                # iconst_m1 .. iconst_5 = 0x02 .. 0x08
            self.code.append(OP["iconst_0"] + v)
            self._push1()
        elif -128 <= v <= 127:
            self.op("bipush", 1, struct.pack(">b", v))
        elif -32768 <= v <= 32767:
            self.op("sipush", 1, struct.pack(">h", v))
        else:
            self.ldc(self.cw.cp.integer(v))

    def _push1(self):
        self.stack += 1
        self.max_stack = max(self.max_stack, self.stack)

    def ldc(self, index: int) -> None:
        if index < 256:
            self.op("ldc", 1, struct.pack(">B", index))
        else:
            self.op("ldc_w", 1, struct.pack(">H", index))

    def local(self, name: str, slot: int, delta: int) -> None:
        """iload/aload/istore/astore с короткими формами *_0..*_3 и wide для слота > 255."""
        short_base = {"iload": 0x1a, "aload": 0x2a, "istore": 0x3b, "astore": 0x4b}[name]
        if slot <= 3:
            self.code.append(short_base + slot)
            self.stack += delta
            self.max_stack = max(self.max_stack, self.stack)
        elif slot <= 255:
            self.op(name, delta, struct.pack(">B", slot))
        else:
            self.code.append(OP["wide"])
            self.op(name, delta, struct.pack(">H", slot))

    def finish(self) -> bytes:
        for at, label in self.fixups:
            if label not in self.labels:
                raise AssertionError(f"undefined label {label}")
            off = self.labels[label] - at
            if not -32768 <= off <= 32767:
                raise CodegenError("branch offset too large for goto/if (function is too long)")
            self.code[at + 1:at + 3] = struct.pack(">h", off)
        return bytes(self.code)


class FunctionCodegen:
    def __init__(self, abi: ModuleABI, cw: ClassWriter, f: FunctionIR, runtime_checks: bool):
        self.abi, self.cw, self.f = abi, cw, f
        self.runtime_checks = runtime_checks
        self.asm = MethodAssembler(cw)
        # 22.1. Слоты: параметры, затем остальные имена в порядке первого появления.
        self.slot: Dict[str, int] = {}
        self.types: Dict[str, str] = {}
        self.order: List[str] = []
        for p in f.params:
            self._add(str(p.value), p.type)
        self.nparams = len(self.order)
        for v in f.locals:
            self._add(str(v.value), v.type)
        self.tuple_owner: Dict[str, str] = {}        # временный кортеж -> функция, вернувшая его
        for ins in f.instructions:
            for o in (*ins.args, *((ins.dst,) if ins.dst is not None else ())):
                if o.kind != "const":
                    self._add(str(o.value), o.type)
            if ins.dst is not None and ins.dst.type.startswith("("):
                self.tuple_owner[str(ins.dst.value)] = ins.callee if ins.op == "call" else f.name

    def _add(self, name: str, ty: str) -> None:
        if name not in self.slot:
            self.slot[name] = len(self.order)
            self.order.append(name)
            self.types[name] = ty

    def owner(self, name: str) -> str:
        return self.tuple_owner.get(name, self.f.name)

    def frame_locals(self) -> List[tuple]:
        return [self.abi.vtype(self.types[n], self.owner(n)) for n in self.order]

    # --- загрузка / сохранение операндов ---
    def is_ref(self, ty: str) -> bool:
        return ty not in ("int", "bool")

    def load(self, o: Operand) -> None:
        if o.kind == "const":
            if o.type == "int":
                self.asm.push_int(o.value)
            elif o.type == "bool":
                self.asm.push_int(1 if o.value else 0)
            else:
                raise CodegenError(f"constant of type {o.type} is not supported by the JVM backend")
            return
        name = str(o.value)
        self.asm.local("aload" if self.is_ref(self.types[name]) else "iload", self.slot[name], +1)

    def store(self, o: Operand) -> None:
        name = str(o.value)
        self.asm.local("astore" if self.is_ref(self.types[name]) else "istore", self.slot[name], -1)

    def invoke(self, kind: str, owner: str, name: str, desc: str, nargs: int, returns: bool) -> None:
        ref = self.cw.cp.methodref(owner, name, desc)
        receiver = 0 if kind == "invokestatic" else 1
        self.asm.op(kind, -(nargs + receiver) + (1 if returns else 0), struct.pack(">H", ref))

    def new_empty_array(self) -> None:
        """ImmutableIntArray.of(new int[0]) — пустое значение массива (требование задания)."""
        self.asm.push_int(0)
        self.asm.op("newarray", 0, bytes([T_INT]))
        self.invoke("invokestatic", ARRAY_CLASS, "of", "([I)" + ARRAY_DESC, 1, True)

    # --- 22.2. пролог ---
    def prologue(self) -> None:
        for name in self.order[self.nparams:]:
            if self.is_ref(self.types[name]):
                self.asm.op("aconst_null", 1)
            else:
                self.asm.push_int(0)
            self.store(Operand("var", name, self.types[name]))

    # --- 22.3. инструкции ---
    def generate(self) -> Code:
        ins_list = self.f.instructions
        self.prologue()
        # 22.6. Пип-хол «слияние копии»: %t = a / b; q = move %t  ->  результат idiv сразу в q,
        # если %t больше нигде не читается (иначе было бы istore %t; iload %t; istore q).
        uses: Dict[str, int] = {}
        for ins in ins_list:
            for o in ins.args:
                if o.kind == "temp":
                    uses[str(o.value)] = uses.get(str(o.value), 0) + 1
        skip = set()
        for i, ins in enumerate(ins_list):
            if i in skip:
                continue
            if ins.op == "label":
                self.asm.place(ins.label)
                continue
            nxt_ins = ins_list[i + 1] if i + 1 < len(ins_list) else None
            if (ins.dst is not None and ins.dst.kind == "temp" and ins.op not in ("tuple_new",)
                    and nxt_ins is not None and nxt_ins.op == "move" and nxt_ins.args[0] == ins.dst
                    and uses.get(str(ins.dst.value)) == 1 and nxt_ins.dst.type == ins.dst.type):
                ins = ins.copy(dst=nxt_ins.dst)
                skip.add(i + 1)
            self.asm.line(ins.pos)
            nxt = set()
            j = i + 1 + (1 if i + 1 in skip else 0)
            while j < len(ins_list) and ins_list[j].op == "label":
                nxt.add(ins_list[j].label)
                j += 1
            self.instruction(ins, nxt)
        code = self.asm.finish()
        size = len(code)
        offsets = sorted(o for o in self.asm.frame_offsets if o < size)
        locals_ = self.frame_locals()
        frames = [(o, locals_) for o in offsets]
        return Code(code, max(self.asm.max_stack, 1), max(len(self.order), 1), frames, self.asm.lines)

    def instruction(self, ins: Instruction, next_labels: set) -> None:
        op, a = ins.op, self.asm
        if op == "const":
            self.load(ins.args[0])
            self.store(ins.dst)
        elif op == "move":
            self.load(ins.args[0])
            self.store(ins.dst)
        elif op == "binop":
            self.binop(ins)
        elif op == "unop":
            self.load(ins.args[0])
            if ins.operator == "-":
                a.op("ineg", 0)
            else:                                    # not b  ==  b xor 1
                a.push_int(1)
                a.op("ixor", -1)
            self.store(ins.dst)
        elif op == "jump":
            if ins.target not in next_labels:
                a.jump("goto", ins.target, 0)
        elif op == "branch":
            self.load(ins.args[0])
            if ins.target in next_labels:
                a.jump("ifeq", ins.false_target, -1)
            else:
                a.jump("ifne", ins.target, -1)
                if ins.false_target not in next_labels:
                    a.jump("goto", ins.false_target, 0)
        elif op == "return":
            self.load(ins.args[0])
            a.op("areturn" if self.is_ref(ins.args[0].type) else "ireturn", -1)
        elif op == "call":
            self.call(ins)
        elif op == "array_new":
            a.push_int(len(ins.args))
            a.op("newarray", 0, bytes([T_INT]))
            for k, v in enumerate(ins.args):
                a.op("dup", 1)
                a.push_int(k)
                self.load(v)
                a.op("iastore", -3)
            self.invoke("invokestatic", ARRAY_CLASS, "of", "([I)" + ARRAY_DESC, 1, True)
            self.store(ins.dst)
        elif op == "array_get":
            self.load(ins.args[0])
            self.load(ins.args[1])
            self.invoke("invokevirtual", ARRAY_CLASS, "get", "(I)I", 1, True)
            self.store(ins.dst)
        elif op == "tuple_new":
            self.tuple_new(ins)
        elif op == "tuple_get":
            self.tuple_get(ins)
        elif op in ("assert", "assume"):
            self.check(ins)
        elif op == "array_set":
            raise CodegenError("in-place array_set is not used by the JVM backend", ins.pos)
        else:
            raise CodegenError(f"unknown IR instruction {op}", ins.pos)

    def binop(self, ins: Instruction) -> None:
        a, (x, y) = self.asm, ins.args
        o = ins.operator
        if o in ARITH:
            self.load(x)
            self.load(y)
            a.op(ARITH[o], -1)
            self.store(ins.dst)
            return
        # сравнение -> 0/1 в dst; сохраняем в обеих ветках, чтобы в метках стек был пуст
        table = REF_CMP if self.is_ref(x.type) else INT_CMP
        if o not in table:
            raise CodegenError(f"operator {o} on {x.type} is not supported", ins.pos)
        yes, end = a.new_label("cmp_true"), a.new_label("cmp_end")
        self.load(x)
        self.load(y)
        a.jump(table[o], yes, -2)
        a.push_int(0)
        self.store(ins.dst)
        a.jump("goto", end, 0)
        a.place(yes)
        a.push_int(1)
        self.store(ins.dst)
        a.place(end)

    def call(self, ins: Instruction) -> None:
        callee = ins.callee
        for v in ins.args:
            self.load(v)
        if callee == "builtin:length":
            if ins.args[0].type != "array<int>":
                raise CodegenError(f"length of {ins.args[0].type} is not supported", ins.pos)
            self.invoke("invokevirtual", ARRAY_CLASS, "length", "()I", 0, True)
        elif callee == "builtin:store":                     # a[i] = v  ->  a.with(i, v)
            self.invoke("invokevirtual", ARRAY_CLASS, "with", "(II)" + ARRAY_DESC, 2, True)
        elif callee.startswith("builtin:"):
            raise CodegenError(f"built-in {callee[8:]} is not supported by the JVM backend", ins.pos)
        else:
            target = self.abi.functions[callee]
            self.invoke("invokestatic", self.abi.class_name, callee, self.abi.method_desc(target),
                        len(ins.args), True)
        self.store(ins.dst)

    def tuple_new(self, ins: Instruction) -> None:
        a = self.asm
        if self.abi.tuple_abi == "int":                    # new int[]{q, r}
            a.push_int(len(ins.args))
            a.op("newarray", 0, bytes([T_INT]))
            for k, v in enumerate(ins.args):
                if self.is_ref(v.type):
                    raise CodegenError("an array result cannot be packed into an int[] tuple; "
                                       "use --tuple-abi record", ins.pos)
                a.op("dup", 1)
                a.push_int(k)
                self.load(v)
                a.op("iastore", -3)
        else:                                              # new f$Result(q, r)
            cls = self.abi.record_class(self.f.name)
            a.op("new", 1, struct.pack(">H", self.cw.cp.klass(cls)))
            a.op("dup", 1)
            for v in ins.args:
                self.load(v)
            desc = "(" + "".join(self.abi.desc(v.type) for v in ins.args) + ")V"
            self.invoke("invokespecial", cls, "<init>", desc, len(ins.args), False)
        self.store(ins.dst)

    def tuple_get(self, ins: Instruction) -> None:
        tup, k = ins.args
        self.load(tup)
        if self.abi.tuple_abi == "int":
            self.asm.push_int(k.value)
            self.asm.op("iaload", -1)
        else:
            fn = self.owner(str(tup.value))
            names = self.abi.result_names[fn]
            types = split_tuple(self.abi.functions[fn].return_type)
            ref = self.cw.cp.fieldref(self.abi.record_class(fn), names[k.value], self.abi.desc(types[k.value]))
            self.asm.op("getfield", 0, struct.pack(">H", ref))
        self.store(ins.dst)

    def check(self, ins: Instruction) -> None:
        """Бонус: --runtime-asserts. if (!cond) throw new AssertionError("...")."""
        a = self.asm
        ok = a.new_label("check_ok")
        self.load(ins.args[0])
        a.jump("ifne", ok, -1)
        kind = ins.operator or ins.op
        where = f"{ins.pos[0]}:{ins.pos[1]}" if ins.pos else "?"
        msg = f"Funny {kind} violated in {self.f.name} at {where}"
        a.op("new", 1, struct.pack(">H", self.cw.cp.klass("java/lang/AssertionError")))
        a.op("dup", 1)
        a.ldc(self.cw.cp.string(msg))
        self.invoke("invokespecial", "java/lang/AssertionError", "<init>", "(Ljava/lang/Object;)V", 1, False)
        a.op("athrow", -1)
        a.place(ok)


def record_class_bytes(abi: ModuleABI, f: FunctionIR, source_file: str) -> bytes:
    """Бонус: public final class M$fResult { public final int q; public final int r; M$fResult(int, int) }"""
    cls = abi.record_class(f.name)
    cw = ClassWriter(cls, source_file=source_file)
    names = abi.result_names[f.name]
    types = split_tuple(f.return_type)
    for n, t in zip(names, types):
        cw.add_field(ACC_PUBLIC | ACC_FINAL, n, abi.desc(t))
    asm = MethodAssembler(cw)
    asm.local("aload", 0, +1)
    ref = cw.cp.methodref("java/lang/Object", "<init>", "()V")
    asm.op("invokespecial", -1, struct.pack(">H", ref))
    slot = 1
    for n, t in zip(names, types):
        asm.local("aload", 0, +1)
        asm.local("aload" if t not in ("int", "bool") else "iload", slot, +1)
        asm.op("putfield", -2, struct.pack(">H", cw.cp.fieldref(cls, n, abi.desc(t))))
        slot += 1
    asm.code.append(0xb1)                                   # return
    desc = "(" + "".join(abi.desc(t) for t in types) + ")V"
    cw.add_method(ACC_PUBLIC, "<init>", desc, Code(asm.finish(), asm.max_stack, slot))
    return cw.to_bytes()


def generate_module(module: ModuleIR, class_name: str, *, source_file: str = None,
                    runtime_checks: bool = False, tuple_abi: str = "int",
                    result_names: Dict[str, List[str]] = None) -> Dict[str, bytes]:
    """ModuleIR -> {имя класса: байты .class}. Основной класс + record-классы (если tuple_abi=record)."""
    abi = ModuleABI(class_name, module, tuple_abi, result_names)
    cw = ClassWriter(class_name, source_file=source_file)
    out: Dict[str, bytes] = {}
    for f in module.functions:
        code = FunctionCodegen(abi, cw, f, runtime_checks).generate()
        cw.add_method(ACC_PUBLIC | ACC_STATIC, f.name, abi.method_desc(f), code)
        if tuple_abi == "record" and f.return_type.startswith("("):
            out[abi.record_class(f.name)] = record_class_bytes(abi, f, source_file)
    out[class_name] = cw.to_bytes()
    return out
