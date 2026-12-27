from __future__ import annotations

from typing import Any, Callable

from backend.brain.tools import search_real_estate_inventory


ToolCallable = Callable[
    [dict[str, Any], dict[str, Any]],
    dict[str, Any],
]


def _inventory_search(
    tenant: dict[str, Any],
    arguments: dict[str, Any],
) -> dict[str, Any]:
    return search_real_estate_inventory(
        tenant,
        arguments,
        limit=min(
            int(arguments.get("_limit") or 5),
            10,
        ),
    )


_TOOLS: dict[str, ToolCallable] = {
    "inventory.search": _inventory_search,
}


def available_tools(
    context,
) -> list[str]:
    industry_tools = set(
        context.industry_module.tool_names()
    )

    return sorted(
        name
        for name in _TOOLS
        if name in industry_tools
    )


def execute_tool(
    context,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Execute a deterministic tool inside the already resolved tenant context.

    A tool never receives an arbitrary tenant ID from the LLM.
    The tenant comes only from TenantBrainContext.
    """

    allowed = set(
        available_tools(context)
    )

    if tool_name not in allowed:
        raise ValueError(
            f"Tool is not available for industry {context.industry_code}: {tool_name}"
        )

    tool = _TOOLS.get(tool_name)

    if not tool:
        raise ValueError(
            f"Tool is not registered: {tool_name}"
        )

    return tool(
        context.tenant,
        arguments or {},
    )
