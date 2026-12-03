"""OPTIONAL MCP client adapter used by the agent loop.  Owner: B.  STRETCH.

Must expose the same (schemas, impls) shape as agent.tool_registry.ToolRegistry.tools()
so conversation.handle_message can swap it in without other changes.
"""


def mcp_tools(ctx):  # pragma: no cover
    raise NotImplementedError("TODO(B): stretch goal")
