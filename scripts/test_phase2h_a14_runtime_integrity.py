from __future__ import annotations

import builtins
import symtable
import sys
from pathlib import Path


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]


def undefined_globals(
    path: Path,
) -> dict[str, list[str]]:
    source = path.read_text(
        encoding="utf-8"
    )

    table = symtable.symtable(
        source,
        str(path),
        "exec",
    )

    module_names = set()

    for symbol in table.get_symbols():
        if (
            symbol.is_assigned()
            or symbol.is_imported()
            or symbol.is_namespace()
        ):
            module_names.add(
                symbol.get_name()
            )

    builtin_names = set(
        dir(
            builtins
        )
    )

    problems: dict[
        str,
        list[str],
    ] = {}

    def walk(
        current,
        prefix="",
    ):
        for child in current.get_children():
            missing = []

            for symbol in child.get_symbols():
                if (
                    symbol.is_global()
                    and symbol.is_referenced()
                ):
                    name = symbol.get_name()

                    if (
                        name not in module_names
                        and name not in builtin_names
                    ):
                        missing.append(
                            name
                        )

            if missing:
                problems[
                    prefix
                    + child.get_name()
                ] = sorted(
                    set(
                        missing
                    )
                )

            walk(
                child,
                prefix
                + child.get_name()
                + ".",
            )

    walk(
        table
    )

    return problems


def main():
    runtime_path = (
        PROJECT_ROOT
        / "backend"
        / "brain"
        / "agent_runtime.py"
    )

    website_path = (
        PROJECT_ROOT
        / "backend"
        / "brain"
        / "channels"
        / "website.py"
    )

    runtime_missing = (
        undefined_globals(
            runtime_path
        )
    )

    website_missing = (
        undefined_globals(
            website_path
        )
    )

    if runtime_missing:
        raise AssertionError(
            "agent_runtime.py has undefined globals: "
            + repr(
                runtime_missing
            )
        )

    if website_missing:
        raise AssertionError(
            "website.py has undefined globals: "
            + repr(
                website_missing
            )
        )

    source = runtime_path.read_text(
        encoding="utf-8"
    )

    required = [
        "def _compact_planner_prompt(",
        "def _provider_generate_with_rejection_retry(",
        "def _prefer_compact_brain(",
        "def _plan(",
        "def _generate_tool_reply(",
        "def run_turn(",
    ]

    for item in required:
        if item not in source:
            raise AssertionError(
                f"Missing required runtime component: {item}"
            )

    print("")
    print("PASS")
    print(
        "Phase 2H-A14 runtime integrity checks passed."
    )


if __name__ == "__main__":
    main()
