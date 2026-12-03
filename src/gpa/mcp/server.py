"""OPTIONAL narrow MCP tool facade.  Owner: B.  STRETCH — do not start before the
hour-8 gates (web MVP + held-out results + video) pass.

Scope: private stdio server launched by the backend, read-only tools only:
    get_my_status(), get_my_context()
bound to ONE server-side RequestContext at startup. No send/approve tools.
Traces that go through here must be labeled transport="mcp".
"""


def serve(ctx) -> None:  # pragma: no cover
    raise NotImplementedError("TODO(B): stretch goal — see HACKATHON_BUILD_PLAN.md section 5")
