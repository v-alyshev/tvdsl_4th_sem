"""ЭТАП 17 [HW3]. Ошибки семантического анализа.

SemanticError — исключение из слайдов 14–15: его бросает unify(t1, t2), если типы
не совпадают. Анализатор (semantic.py) его ловит, превращает в строку диагностики
и идёт дальше — анализ на первой ошибке НЕ останавливается.

Строка диагностики — lexer.Diagnostic, общий формат с ошибками парсера HW2:
    error: <что> at <line>:<col>                         (слайд «Диагностика: формат»)
    error: use of undeclared 'y' at 2:7
    error: cannot assign bool to int at 2:3
    error: function 'add' expects 2 args, got 1 at 2:30 (declared at 1:10: func(int, int) -> int)
Пояснение в скобках — как в HW2 («block opened at ...»). Код ошибки (E101 ...) хранится
в Diagnostic.code: он попадает в JSON (--report) и печатается флагом --codes.
"""
from __future__ import annotations

from lexer import Diagnostic


class SemanticError(Exception):
    def __init__(self, message: str, line: int = 0, col: int = 0, note: str = "", code: str = ""):
        super().__init__(message)
        self.message, self.line, self.col, self.note, self.code = message, line, col, note, code

    def to_diagnostic(self) -> Diagnostic:
        return Diagnostic(self.line, self.col, self.message, self.note, self.code, "error")


__all__ = ["SemanticError", "Diagnostic"]
