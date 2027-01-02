# /// script
# requires-python = ">=3.10"
# dependencies = ["z3-solver==4.15.4.0"]
# ///
"""Check a player binary against the current app's properties and bindings."""

import argparse
import json
import struct
import sys
import zlib
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import ModuleType

import z3
from subleq import DISPATCH_LIMIT, archive, minimum_dispatches, require, transitions
from z3 import And, Not, Or

ENGINE = Path(__file__).resolve().parent
VERIFICATION = Path("generated/verification")
RESULT = VERIFICATION / "result.json"


def load(path):
    """Run trusted app code from source, even after a same-size regeneration."""
    module = ModuleType(path.stem)
    module.__file__ = str(path.resolve())
    sys.modules[path.stem] = module
    exec(compile(path.read_bytes(), module.__file__, "exec"), module.__dict__)
    return module


def check(data, modules, name, inputs, pre, expected):
    """Every feasible exit must be safe and produce the specified RAM values."""
    solver = z3.Solver()
    solver.add(*pre)
    require(solver.check() == z3.sat, f"{name}: empty or undecidable domain")
    covered = []
    for ram, guards, values, links in transitions(data, modules, inputs):
        # The sparse memory model uses simplified address expressions as keys.
        # Prove differently keyed locations cannot alias under this path guard.
        symbolic = [a for a in ram if not isinstance(a, int)]
        fixed = [a for a in ram if isinstance(a, int)]
        require(all(0 <= a < 16384 for a in fixed), "RAM bounds")
        safe = links + [And(0 <= a, a < 16384) for a in symbolic]
        if symbolic:
            safe.append(z3.Distinct(*ram.keys()))
        safe.extend(And(-(2**31) <= v, v < 2**31) for v in values)
        post = [ram[a] == value for a, value in expected.items()]
        covered.append(And(*guards))
        solver.push()
        solver.add(covered[-1], Not(And(*safe, *post)))
        result = solver.check()
        if result == z3.sat:
            model = solver.model()
            detail = ""
            if minimum_dispatches(modules) == DISPATCH_LIMIT:
                target = ram[576]
                if z3.is_expr(target):
                    target = model.eval(target, model_completion=True).as_long()
                if target:
                    detail = f", dispatch limit={DISPATCH_LIMIT} next={target}"
            raise ValueError(f"{name}: counterexample {model}{detail}")
        require(result == z3.unsat, f"{name}: {result}")
        solver.pop()
    solver.add(Not(Or(*covered)))
    require(solver.check() == z3.unsat, f"{name}: incomplete path coverage")


def verify(image):
    data = archive(image)
    root = Path.cwd()
    player = Path("player.json")
    bundle = (
        (root / json.loads(player.read_text())["bundle"]).resolve().relative_to(root)
    )
    manifest = json.loads(bundle.read_text())
    names = [manifest["entry"], *manifest.get("modules", [])]
    modules = {Path(name).stem: i for i, name in enumerate(names)}
    require(
        len(names) == len(modules) == struct.unpack_from("<I", data, 12)[0],
        "module count",
    )
    properties = Path("formal/properties.py")
    bindings = VERIFICATION / "bindings.py"
    rules = load(properties)
    adapter = load(bindings)
    init = adapter.prepare(data, modules)
    checks = {}
    for case in rules.cases():
        sequence, inputs, extra, expected = adapter.bind(case, init, modules)
        require(
            case.name not in checks and expected,
            f"empty or duplicate case: {case.name}",
        )
        chain = [modules[name] for name in sequence]
        check(data, chain, case.name, inputs, [*case.assumptions, *extra], expected)
        checks[case.name] = chain
    require(checks, "no cases")
    return {
        "status": "pass",
        "scope": "Module sequences under the stated assumptions",
        "solver": f"Z3 {z3.get_version_string()}",
        "binary": {"format": image[:4].decode(), "sha256": sha256(image).hexdigest()},
        "sha256": {
            path.as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in (Path("spec/README.md"), properties, bindings, player, bundle)
        },
        "engine_sha256": {
            name: sha256((ENGINE / name).read_bytes()).hexdigest()
            for name in ("check.py", "subleq.py")
        },
        "case_count": len(checks),
        "case_modules": checks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--write-result", action="store_true", help="save the successful report"
    )
    mode.add_argument(
        "--check-result", action="store_true", help="require the saved report to match"
    )
    args = parser.parse_args()
    report = verify(args.binary.read_bytes())
    if args.check_result:
        require(
            json.loads(RESULT.read_text()) == report,
            "result.json does not match this run",
        )
    print(
        f"PASS {report['case_count']} cases, {report['binary']['format']} "
        f"sha256={report['binary']['sha256']}"
    )
    if args.check_result:
        print("PASS result.json matches")
    if args.write_result:
        with NamedTemporaryFile("w", dir=VERIFICATION, delete=False) as out:
            json.dump(report, out, indent=2)
            out.write("\n")
        Path(out.name).replace(RESULT)
        print("Saved generated/verification/result.json")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, struct.error, zlib.error) as error:
        sys.exit(str(error))
