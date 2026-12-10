"""Финальный проект: компилятор Funny -> байт-код JVM (ЭТАП 19 и дальше).

Конвейер (ЭТАП 19 — ЭТАП 24, поиск: Ctrl+Shift+F -> «ЭТАП 2»):
  .funny --(lexer/parser, HW1–HW2)--> AST --(semantic, HW3)--> аннотированный AST
        --(jvm.lowering, ЭТАП 20)--> TAC-IR (формат HW4) --(hw4.optimize)--> TAC-IR
        --(jvm.codegen + jvm.classfile, ЭТАП 21–22)--> Module.class (+ Module$fResult.class)
        --(jvm.__main__, ЭТАП 23: funnyc build/run)--> java -cp ".:funny-runtime.jar" ...

Запуск: python3 -m jvm --help (из каталога JVM_Project).
"""
