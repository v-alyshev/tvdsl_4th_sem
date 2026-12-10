"""python -m hw4 FILE.funny [--opt=const,algebraic,dce] [--out DIR]."""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

from semantic import analyze
from hw4.cfg import build_cfg
from hw4.interpreter import Interpreter
from hw4.ir import ModuleIR
from hw4.liveness import analyze_liveness, interference_graph
from hw4.lowering import lower_program
from hw4.optimize import OptimizationOptions, optimize_program


# ЗАЩИТА_HW4_В24_METRICS: Считаем инструкции без label, %t, блоки и цвета.
def metrics(module: ModuleIR):
    by_function = {}
    for f in module.functions:
        cfg = build_cfg(f)
        graph = interference_graph(f, cfg)
        by_function[f.name] = {
            "instructions": sum(ins.op != "label" for ins in f.instructions),
            "temporaries": len(graph.types),
            "basic_blocks": len(cfg.blocks),
            "cfg_edges": sum(len(b.successors) for b in cfg.blocks),
            "interference_edges": len(graph.edges),
            "colors": graph.color_count,
        }
    return by_function


# ЗАЩИТА_HW4_В11_OUTPUT: Дампы IR в .txt/.json, графы в .dot/.txt.
def write_outputs(before, after, directory: Path, output_format: str):
    directory.mkdir(parents=True, exist_ok=True)
    if output_format in ("text", "both"):
        (directory / "ir.before.txt").write_text(before.text(), encoding="utf-8")
        (directory / "ir.after.txt").write_text(after.text(), encoding="utf-8")
    if output_format in ("json", "both"):
        for name, module in (("before", before), ("after", after)):
            (directory / f"ir.{name}.json").write_text(
                json.dumps(module.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, module in (("before", before), ("after", after)):
        for f in module.functions:
            cfg = build_cfg(f)
            live = analyze_liveness(cfg)
            graph = interference_graph(f, cfg, live)
            (directory / f"cfg.{name}.{f.name}.dot").write_text(cfg.to_dot(), encoding="utf-8")
            (directory / f"interference.{name}.{f.name}.dot").write_text(graph.to_dot(), encoding="utf-8")
            (directory / f"interference.{name}.{f.name}.txt").write_text(graph.text(), encoding="utf-8")
            (directory / f"liveness.{name}.{f.name}.json").write_text(
                json.dumps(live.to_dict(), indent=2) + "\n", encoding="utf-8")
    return {"before": metrics(before), "after": metrics(after)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="HW4: annotated Funny AST -> typed IR, CFG, optimization, coloring")
    parser.add_argument("source", type=Path, help="Funny source file")
    parser.add_argument("--out", type=Path, default=Path("hw4/out"), help="output directory")
    parser.add_argument("--format", choices=("text", "json", "both"), default="both")
    parser.add_argument("--no-opt", action="store_true", help="disable every optimization")
    parser.add_argument("--opt", metavar="LIST", default=None,
                        help="comma-separated optimizations: const,algebraic,dce,cse (default: none)")
    # Explicit positive/negative flags work on Python 3.8 as well.
    for opt_name in ("const-prop", "algebra", "dce", "cse"):
        group = parser.add_mutually_exclusive_group()
        attr = opt_name.replace("-", "_")
        group.add_argument("--" + opt_name, dest=attr, action="store_true")
        group.add_argument("--no-" + opt_name, dest=attr, action="store_false")
        parser.set_defaults(**{attr: None})
    parser.add_argument("--implicit", action="store_true", help="enable HW3 implicit declaration")
    parser.add_argument("--run", metavar="FUNCTION", help="execute this function in IR interpreter")
    parser.add_argument("--args", default="[]", help='JSON array of arguments to --run, e.g. "[5]"')
    parser.add_argument("--verify", action="store_true", help="compare before/after return and array effects")
    args = parser.parse_args(argv)
    if args.verify and not args.run:
        parser.error("--verify requires --run FUNCTION")
    try:
        source = args.source.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"file error: {exc}", file=sys.stderr)
        return 2
    # ЗАЩИТА_HW4_В01_PIPELINE: Сначала HW3, а IR строим только для успешного анализа.
    analysis = analyze(source, implicit=args.implicit)
    if not analysis.ok:
        for diagnostic in analysis.errors:
            print(diagnostic.with_code(), file=sys.stderr)
        print("HW4 generation aborted: HW3 semantic analysis failed", file=sys.stderr)
        return 1
    try:
        before = lower_program(analysis.program)
        # ЗАЩИТА_HW4_В24: --opt=const,algebraic,dce и отдельные --[no-]... .
        opt_names = {"const": "const_prop", "const-prop": "const_prop", "const_prop": "const_prop",
                     "algebraic": "algebra", "algebra": "algebra", "dce": "dce", "cse": "cse"}
        selected = {name: False for name in ("const_prop", "algebra", "dce", "cse")}
        if args.opt is not None:
            for raw_name in args.opt.split(","):
                name = raw_name.strip().lower()
                if name not in opt_names:
                    parser.error(f"unknown optimization {raw_name!r}; choose const,algebraic,dce,cse")
                selected[opt_names[name]] = True
        for name in selected:
            cli_value = getattr(args, name)
            if cli_value is not None:
                selected[name] = cli_value
        if args.no_opt:
            selected = {key: False for key in selected}
        options = OptimizationOptions(**selected)
        after = optimize_program(before, options)
        stats = write_outputs(before, after, args.out, args.format)
        report = {"options": vars(options), "functions": stats}
        (args.out / "metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        for name, old in stats["before"].items():
            new = stats["after"][name]
            print(f"{name}: instructions {old['instructions']} -> {new['instructions']}, "
                  f"temps {old['temporaries']} -> {new['temporaries']}, "
                  f"colors {old['colors']} -> {new['colors']}")
        if args.run:
            call_args = json.loads(args.args)
            if not isinstance(call_args, list):
                raise ValueError("--args must be a JSON array")
            if args.run not in {f.name for f in before.functions}:
                raise ValueError(f"function {args.run!r} not found")
            previous_inputs = copy.deepcopy(call_args)
            result_before = Interpreter(before).run(args.run, previous_inputs)
            report = {"function": args.run, "input": call_args, "before": result_before,
                      "args_after_before": previous_inputs}
            # ЗАЩИТА_HW4_В30: --verify: одинаковые входы, сравнение возврата и мутаций.
            if args.verify:
                next_inputs = copy.deepcopy(call_args)
                result_after = Interpreter(after).run(args.run, next_inputs)
                report.update({"after": result_after, "args_after_after": next_inputs,
                               "equivalent": result_before == result_after and previous_inputs == next_inputs})
                if not report["equivalent"]:
                    (args.out / "execution.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
                    print("IR VERIFICATION FAILED", file=sys.stderr)
                    return 1
            (args.out / "execution.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            print(f"result {args.run}{tuple(call_args)} = {result_before!r}")
            if args.verify:
                print("verification: PASS (return value and mutated inputs)")
        print(f"artifacts: {args.out}")
        return 0
    except (TypeError, ValueError, KeyError, RuntimeError, IndexError, AssertionError, ZeroDivisionError) as exc:
        print(f"HW4 error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
