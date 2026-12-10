"""ЭТАП 21 [JVM]. Запись .class-файла вручную (без ASM/Jasmin): JVMS, глава 4.

Формат (всё big-endian):
    u4 magic = 0xCAFEBABE; u2 minor = 0; u2 major = 52 (Java 8)
    constant_pool: Utf8, Integer, Class, String, NameAndType, Fieldref, Methodref
    u2 access_flags; u2 this_class; u2 super_class; interfaces[]; fields[]; methods[]; attributes[]
У метода — атрибут Code: max_stack, max_locals, байты кода, таблица исключений (пустая) и
вложенные атрибуты StackMapTable (обязателен с версии 50/51: кадры типов в точках перехода)
и LineNumberTable (номера строк .funny в стек-трейсах JVM).

Пример: ImmutableIntArray.of(new int[0]) -> в пуле
    #1 Utf8 "ImmutableIntArray"  #2 Class #1  #3 Utf8 "of"  #4 Utf8 "([I)LImmutableIntArray;"
    #5 NameAndType #3:#4  #6 Methodref #2.#5        и в коде: invokestatic #6
"""
from __future__ import annotations

import struct
from typing import Dict, List, Tuple

ACC_PUBLIC, ACC_PRIVATE, ACC_STATIC, ACC_FINAL, ACC_SUPER = 0x0001, 0x0002, 0x0008, 0x0010, 0x0020
JAVA8 = 52


def u1(x): return struct.pack(">B", x)
def u2(x): return struct.pack(">H", x)
def u4(x): return struct.pack(">I", x)
def s4(x): return struct.pack(">i", x)


def mutf8(s: str) -> bytes:
    """«Modified UTF-8» JVM: как UTF-8, но \\0 -> C0 80 и символы вне BMP — суррогатными парами."""
    out = bytearray()
    for ch in s.encode("utf-16-be", "surrogatepass").decode("utf-16-be", "surrogatepass"):
        c = ord(ch)
        if 0 < c < 0x80:
            out.append(c)
        elif c < 0x800:
            out += bytes((0xC0 | (c >> 6), 0x80 | (c & 0x3F)))
        elif c < 0x10000:
            out += bytes((0xE0 | (c >> 12), 0x80 | ((c >> 6) & 0x3F), 0x80 | (c & 0x3F)))
        else:                                     # пара суррогатов, каждый по 3 байта
            c -= 0x10000
            for half in (0xD800 | (c >> 10), 0xDC00 | (c & 0x3FF)):
                out += bytes((0xE0 | (half >> 12), 0x80 | ((half >> 6) & 0x3F), 0x80 | (half & 0x3F)))
    return bytes(out)


class ConstantPool:
    """Пул констант с дедупликацией: одинаковая запись получает один и тот же индекс."""

    def __init__(self):
        self.entries: List[bytes] = []
        self.index: Dict[tuple, int] = {}

    def _add(self, key: tuple, data: bytes) -> int:
        if key not in self.index:
            self.entries.append(data)
            self.index[key] = len(self.entries)          # индексы пула начинаются с 1
            if len(self.entries) > 0xFFFE:
                raise ValueError("constant pool overflow")
        return self.index[key]

    def utf8(self, s: str) -> int:
        b = mutf8(s)
        return self._add(("Utf8", s), u1(1) + u2(len(b)) + b)

    def integer(self, v: int) -> int:
        return self._add(("Integer", v), u1(3) + s4(v))

    def klass(self, internal_name: str) -> int:
        return self._add(("Class", internal_name), u1(7) + u2(self.utf8(internal_name)))

    def string(self, s: str) -> int:
        return self._add(("String", s), u1(8) + u2(self.utf8(s)))

    def name_and_type(self, name: str, desc: str) -> int:
        return self._add(("NaT", name, desc), u1(12) + u2(self.utf8(name)) + u2(self.utf8(desc)))

    def methodref(self, owner: str, name: str, desc: str) -> int:
        return self._add(("Methodref", owner, name, desc),
                         u1(10) + u2(self.klass(owner)) + u2(self.name_and_type(name, desc)))

    def fieldref(self, owner: str, name: str, desc: str) -> int:
        return self._add(("Fieldref", owner, name, desc),
                         u1(9) + u2(self.klass(owner)) + u2(self.name_and_type(name, desc)))

    def to_bytes(self) -> bytes:
        return u2(len(self.entries) + 1) + b"".join(self.entries)


class Code:
    """Готовый атрибут Code одного метода."""

    def __init__(self, code: bytes, max_stack: int, max_locals: int,
                 frames: List[Tuple[int, List[tuple]]] = (), lines: List[Tuple[int, int]] = ()):
        self.code, self.max_stack, self.max_locals = code, max_stack, max_locals
        self.frames = list(frames)       # [(смещение, [тип локала, ...])], стек в кадрах всегда пуст
        self.lines = list(lines)         # [(смещение, строка .funny)]


class ClassWriter:
    def __init__(self, name: str, super_name: str = "java/lang/Object",
                 access: int = ACC_PUBLIC | ACC_FINAL | ACC_SUPER, source_file: str = None):
        self.cp = ConstantPool()
        self.name, self.super_name, self.access = name, super_name, access
        self.source_file = source_file
        self.fields: List[bytes] = []
        self.methods: List[bytes] = []

    def add_field(self, access: int, name: str, desc: str) -> None:
        self.fields.append(u2(access) + u2(self.cp.utf8(name)) + u2(self.cp.utf8(desc)) + u2(0))

    # Тип в кадре StackMapTable (JVMS 4.7.4): ('int',) | ('null',) | ('object', "ImmutableIntArray")
    def _vtype(self, t: tuple) -> bytes:
        if t[0] == "int":
            return u1(1)
        if t[0] == "null":
            return u1(5)
        if t[0] == "object":
            return u1(7) + u2(self.cp.klass(t[1]))
        raise ValueError(t)

    def _stack_map(self, frames) -> bytes:
        """Только full_frame (тег 255): все локалы явно, стек пуст. Проще всего и всегда верно,
        потому что у меня типы локалов одинаковы во всём методе (инициализируются в прологе)."""
        out, prev = bytearray(), -1
        for offset, locals_ in frames:
            delta = offset if prev < 0 else offset - prev - 1
            out += u1(255) + u2(delta) + u2(len(locals_))
            for t in locals_:
                out += self._vtype(t)
            out += u2(0)
            prev = offset
        return u2(len(frames)) + bytes(out)

    def add_method(self, access: int, name: str, desc: str, code: Code) -> None:
        attrs = []
        if code.frames:
            body = self._stack_map(code.frames)
            attrs.append(u2(self.cp.utf8("StackMapTable")) + u4(len(body)) + body)
        if code.lines:
            body = u2(len(code.lines)) + b"".join(u2(pc) + u2(line) for pc, line in code.lines)
            attrs.append(u2(self.cp.utf8("LineNumberTable")) + u4(len(body)) + body)
        if len(code.code) >= 65536:
            raise ValueError(f"method {name} is too large for the JVM (64 KiB of bytecode)")
        inner = (u2(code.max_stack) + u2(code.max_locals) + u4(len(code.code)) + code.code
                 + u2(0) + u2(len(attrs)) + b"".join(attrs))
        code_attr = u2(self.cp.utf8("Code")) + u4(len(inner)) + inner
        self.methods.append(u2(access) + u2(self.cp.utf8(name)) + u2(self.cp.utf8(desc)) + u2(1) + code_attr)

    def to_bytes(self) -> bytes:
        this_idx, super_idx = self.cp.klass(self.name), self.cp.klass(self.super_name)
        attrs = []
        if self.source_file:
            attrs.append(u2(self.cp.utf8("SourceFile")) + u4(2) + u2(self.cp.utf8(self.source_file)))
        return (u4(0xCAFEBABE) + u2(0) + u2(JAVA8) + self.cp.to_bytes()
                + u2(self.access) + u2(this_idx) + u2(super_idx) + u2(0)
                + u2(len(self.fields)) + b"".join(self.fields)
                + u2(len(self.methods)) + b"".join(self.methods)
                + u2(len(attrs)) + b"".join(attrs))
