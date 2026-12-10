"""ЭТАП 15 [HW3]. Таблица символов: дерево областей видимости.

Подэтапы (поиск: Ctrl+Shift+F -> «ЭТАП 15»):
  ЭТАП 15.1. Symbol — одна запись: имя, вид, тип, где объявлено
  ЭТАП 15.2. Scope — одна область видимости, поиск имени вверх по дереву
  ЭТАП 15.3. Печать таблицы (python3 main.py prog.funny --semantic --symbols)
  ЭТАП 15.4. SymbolTable — стек областей: enter_scope / exit_scope / declare / lookup

Какие бывают области:
    builtins            — встроенные функции (length, str)
    └── global          — функции программы: видны везде, в том числе ДО своего
        │                 определения (поэтому работает взаимная рекурсия)
        └── function f  — параметры, переменная результата и переменные верхнего блока тела
            └── block   — каждый вложенный { ... }: тело if / else / while, просто блок

Пример:
    function f(x: int) returns r: int {      scope function f:  x (param), r (return), t (local)
      var t = x + 1;
      if (t > 0) { var k = t; r = k; }       scope block:       k (local) — после '}' не виден
    }
Имя ищется от текущей области к корню (lookup): сначала block, потом function f, потом
global, потом builtins. Объявить имя второй раз в ТОЙ ЖЕ области — ошибка (E102);
объявить его во ВЛОЖЕННОЙ области — можно, но внешнее имя скрывается (предупреждение W301).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

import ftypes as T

KIND_TEXT = {
    "param": "parameter",
    "return": "return variable",
    "local": "local variable",
    "func": "function",
    "builtin": "built-in function",
}


# ЭТАП 15.1. Запись таблицы символов.
#   kind     — param / return / local / func / builtin;
#   type     — тип (ftypes.Type); у локальной без аннотации — переменная типа ?T (бонус);
#   line/col — где объявлено (на это место указывают примечания «declared at ...»);
#   флаги нужны для диагностики: implicit — объявлена первым присваиванием без var,
#   assigned — ей что-то присвоено, used — её значение где-то читается.
@dataclass(eq=False)
class Symbol:
    name: str
    kind: str
    type: Optional[T.Type]
    line: int
    col: int
    implicit: bool = False
    inferred: bool = False
    assigned: bool = False
    used: bool = False
    warned_unassigned: bool = False
    scope: "Scope" = None
    doc: str = ""                  # у встроенных: список перегрузок
    node: object = None            # у функций: узел Function (для примечаний про параметры)

    @property
    def kind_text(self) -> str:
        return KIND_TEXT[self.kind]

    @property
    def where(self) -> str:
        return f"{self.line}:{self.col}"


# ЭТАП 15.2. Область видимости.
class Scope:
    def __init__(self, kind: str, name: Optional[str], parent: Optional["Scope"], pos=(0, 0)):
        self.kind, self.name, self.parent = kind, name, parent
        self.line, self.col = pos
        self.symbols: Dict[str, Symbol] = {}
        self.children: List[Scope] = []
        if parent is not None:
            parent.children.append(self)

    def lookup_local(self, name: str) -> Optional[Symbol]:
        """Только в этой области — для проверки повторного объявления."""
        return self.symbols.get(name)

    def lookup(self, name: str) -> Optional[Symbol]:
        """От этой области к корню — так ищется любое использование имени."""
        s = self
        while s is not None:
            if name in s.symbols:
                return s.symbols[name]
            s = s.parent
        return None

    def visible_names(self) -> List[str]:
        """Все видимые имена — для подсказки «did you mean ...?»."""
        names, s = [], self
        while s is not None:
            names += list(s.symbols)
            s = s.parent
        return names

    # ЭТАП 15.3. Печать: имя, вид, тип, где объявлено, флаги.
    def dump(self, indent: int = 0) -> str:
        pad = "  " * indent
        title = self.kind + (f" {self.name}" if self.name else "")
        where = f"  @{self.line}:{self.col}" if self.line else ""
        lines = [f"{pad}scope {title}{where}"]
        for sym in self.symbols.values():
            ty = sym.doc if sym.kind == "builtin" else T.show(T.zonk(sym.type))
            flags = [f for f, on in (("implicit", sym.implicit), ("inferred", sym.inferred),
                                     ("unused", sym.kind == "local" and not sym.used)) if on]
            pos = sym.where if sym.line else "-"
            lines.append(f"{pad}  {sym.name:<12} {sym.kind:<8} {ty:<28} {pos:<7} {' '.join(flags)}".rstrip())
        for child in self.children:
            lines.append(child.dump(indent + 1))
        return "\n".join(lines)


# ЭТАП 15.4. Таблица символов = СТЕК областей (слайд «Области видимости: стек областей»).
# ВОПРОС ЗАЩИТЫ: зачем нужна таблица символов, почему стек областей
#   enter_scope — push новой области (вход в функцию или в блок { });
#   exit_scope  — pop (вышли из блока — его имена больше не видны);
#   declare     — только в верхнюю область scopes[-1];
#   lookup      — снизу вверх: от scopes[-1] к scopes[0]; первое найденное и есть ответ,
#                 поэтому внутреннее имя скрывает внешнее.
# Почему стек: области вложены строго, как скобки { }, — какая открылась последней,
# та и закроется первой. Пример (слайд «Что видно где»):
#     function f(x) {        scopes = [builtins, global, f{x}]
#       var y = 1;           scopes = [builtins, global, f{x, y}]
#       if (...) {           scopes = [builtins, global, f{x, y}, block{}]
#         var z = 2;         scopes = [..., block{z}]     видны x, y, z
#       }                    pop -> [builtins, global, f{x, y}]     z не виден
#     }                      pop -> [builtins, global]              x, y не видны
# Области не выбрасываются после pop: у каждой есть parent/children, и всё дерево
# печатается флагом --symbols.
class SymbolTable:
    def __init__(self):
        self.root = Scope("builtins", None, None)
        self.scopes: List[Scope] = [self.root]

    @property
    def current(self) -> Scope:
        return self.scopes[-1]

    def enter_scope(self, kind: str, name: Optional[str] = None, pos=(0, 0)) -> Scope:
        scope = Scope(kind, name, self.current, pos)
        self.scopes.append(scope)
        return scope

    def exit_scope(self) -> Scope:
        return self.scopes.pop()

    def declare(self, sym: Symbol) -> Optional[Symbol]:
        """Объявить в верхней области. Если имя там уже есть — вернуть ПРЕЖНИЙ символ
        (это повторное объявление, ошибку пишет вызывающий), иначе None."""
        prev = self.current.lookup_local(sym.name)
        if prev is not None:
            return prev
        sym.scope = self.current
        self.current.symbols[sym.name] = sym
        return None

    # ВОПРОС ЗАЩИТЫ: почему lookup идёт снизу вверх — с вершины стека (самая внутренняя
    # область), поэтому внутреннее объявление x скрывает внешнее (тест pos_shadowing).
    def lookup(self, name: str) -> Optional[Symbol]:
        for scope in reversed(self.scopes):          # снизу вверх
            if name in scope.symbols:
                return scope.symbols[name]
        return None

    def lookup_outer(self, name: str) -> Optional[Symbol]:
        """То же, но без верхней области — для предупреждения о сокрытии имени."""
        for scope in reversed(self.scopes[:-1]):
            if name in scope.symbols:
                return scope.symbols[name]
        return None

    def visible_names(self) -> List[str]:
        return [n for scope in reversed(self.scopes) for n in scope.symbols]

    def dump(self) -> str:
        return self.root.dump()
