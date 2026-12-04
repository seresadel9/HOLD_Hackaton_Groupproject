import json
import os
import re
import time

from src.gpa import config
from src.gpa.agent.llm import llm_configured, parley_client
from src.gpa.agent.loop import run_agent
from src.gpa.agent.prompts import AGENT_SYSTEM
from src.gpa.agent.skills import choose_skill, instructions
from src.gpa.agent.validators import decision_problem, normalize_text, wording_problem  # noqa: F401 (re-exported)
from src.gpa.agent.tool_registry import NEW_INFO, ToolRegistry, accepts_offer, is_outbound_request, pending_offer, is_recall_only, requested_duration
from src.gpa.contracts import AgentReply
from src.gpa.services.context import conversation_history
from src.gpa.storage.repository import ServiceError


class BudgetedLLM:
    def __init__(self, store, ctx, deadline):
        self.client = parley_client(max_retries=0)
        self.store, self.ctx, self.deadline = store, ctx, deadline
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0}

    def create(self, system, messages, tools=None, **_):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ServiceError("Turn time limit reached.")
        payload = {"system": system, "messages": messages, "tools": tools or []}
        # Reserve an estimate of input tokens (~4 UTF-8 bytes per token, rounded up) plus the full output
        # allowance (added by reserve_llm). One unit per byte overcounted ~4x and capped the whole deployment
        # at ~26 AI turns a day. This is a budget guard, not a billing claim.
        size = len(json.dumps(payload, default=str).encode("utf-8"))
        self.store.reserve_llm(self.ctx, -(-size // 4))
        self.usage["calls"] += 1
        # Current models reject temperature; effort is the supported control (unset = model default).
        effort = os.environ.get("LLM_EFFORT", "").strip()
        response = self.client.messages.create(
            model=config.ANTHROPIC_MODEL, max_tokens=config.LLM_OUTPUT_TOKENS,
            timeout=min(remaining, config.PROVIDER_TIMEOUT_SECONDS),
            system=system, messages=messages, tools=tools or [],
            **({"output_config": {"effort": effort}} if effort in {"low", "medium", "high"} else {}),
        )
        self.usage["input_tokens"] += response.usage.input_tokens
        self.usage["output_tokens"] += response.usage.output_tokens
        return response


# The gateway answers some requests (insults, threats, extortion) with its own moderation notice
# as if it were the model's reply. Never show that: it names the provider and is not our voice.
PROVIDER_BLOCK = re.compile(r"content moderation|moderation guardrails|parley-support|"
                            r"\b(?:request|input|prompt) (?:was |has been )?(?:blocked|flagged)\b", re.I)
ABUSIVE_REFUSAL = ("I can't help write that. Check-ins from FairShare stay factual and respectful: "
                   "no insults, threats or demands for money. I can prepare a neutral reminder based on "
                   "the contribution numbers instead, and your teammates confirm it first.")
DEADLINE_UNCHANGED = re.compile(r"\bproject deadline\b|\bdeadline (?:has not|hasn't|did not|didn't|does not|doesn't|will not|won't) "
                                r"(?:change|move)|\bdeadline (?:is|stays|remains) (?:the same|unchanged)", re.I)


def decision_text(decision):
    outcome = decision["decision"]
    if outcome == "grant":
        return f"Granted: {decision['granted_hours']} hours of deferral under the calculator's rule. " \
               "The project deadline has not changed."
    if outcome == "counter":
        return f"Counter-offer: {decision['granted_hours']} hours. It uses none of your deferrals unless you " \
               "accept it; reply \"I accept\" to take it. The project deadline has not changed."
    return "Refused: the calculator cannot grant this request (" + decision.get("why", "invalid_request") + ")."


def share_text(status):
    if not status["analysis_available"]:
        return "Run analysis to load contribution evidence, or tell me about your work and blockers."
    return f"Your Git contribution share is {status['share_pct']}% versus an equal share of " \
           f"{status['fair_pct']}%. There are {status['hours_left']} hours left. " \
           "This measures repository activity, not total effort. Tell me about any blockers or off-Git work."


def recall_text(note):
    """Quote the member's earlier note and ask before anything is shared."""
    quoted = f"Earlier you said: \"{note['summary'].strip().rstrip('.!')}\"."
    if note["shared"]:
        return quoted + " You already confirmed it and chose to include it in the team report."
    return quoted + " It is saved as a private note and is not in the team report. " \
                    "Would you like a summary of it included? If so, review or edit it in the \"Worth remembering\" panel " \
                    "and choose to share it there; I cannot share it for you. Git scores are unchanged."


CHECK_QUESTION = re.compile(r"\b(teammates?|team|peers?)\b[^.?!]{0,40}\b(confirm\w*|vote\w*|check\w*|agree\w*)\b|"
                            r"\b(confirm\w*|vote\w*)\b[^.?!]{0,40}\b(teammates?|team|peers?)\b|"
                            r"\b(teammate|team|peer) checks?\b|\bwaiting for my vote\b", re.I)


def checks_text(result):
    """Template summary of get_team_checks: statuses and counts only."""
    checks = result.get("checks", [])
    lines = []
    for c in checks:
        if c["kind"] == "work_claim" and c["about"] == "you":
            v = c["votes"]
            lines.append(f"Your claim \"{c['claim_text_untrusted'][:120]}\" is {c['status']}: "
                         f"{v['yes']} yes and {v['no']} no so far ({v['needed']} answers needed).")
    waiting = sum(1 for c in checks if c["waiting_for_your_vote"])
    if waiting:
        lines.append(f"{waiting} teammate check(s) are waiting for your vote in the \"Quick team question\" panel.")
    if not lines:
        return "There are no teammate checks about your work or waiting for your vote right now. A confirmed, " \
               "shared work note can be sent to teammates for confirmation from the \"Quick team question\" panel."
    return " ".join(lines) + " Peer confirmation adds context to the report; it never changes Git scores."


def fallback_text(skill, text, status, context, ctx, call):
    """Tool-backed template reply, used without an LLM or when its output fails validation."""
    own = [n for n in context["notes"] if n.get("member_id") == ctx.member_id]
    asking = text.strip().endswith("?") or re.match(r"\s*(did|has|have|is|are|was|were|any|what|which|who|"
                                                     r"how|show|tell|list)\b", text, re.I)
    if skill in ("audit-repo", "teammate-checkin") and asking and CHECK_QUESTION.search(text):
        return checks_text(call("get_team_checks"))
    if skill == "audit-repo":
        return share_text(status)
    if is_outbound_request(text):
        return "I can't send or queue messages to teammates, and I haven't saved anything from this message. " \
               "Team check-ins go through the \"Quick team question\" panel and Approvals. If you tell me what you " \
               "want to say, I can suggest wording you could send yourself."
    if is_recall_only(text):
        if own:
            return recall_text(own[-1])
        return "I don't have anything saved from you yet. Tell me what you'd like me to remember, " \
               "such as work you did outside Git or a blocker."
    if skill == "teammate-checkin" and (NEW_INFO.search(text) or re.search(r"\b(remember|save)\b", text, re.I)):
        call("propose_context_note", summary=text[:config.NOTE_MAX_CHARS], category="other")
        return "I saved a private, unconfirmed note from your message. Review or edit it in the \"Worth remembering\" panel, " \
               "then explicitly choose whether to include it in the report. Git scores are unchanged."
    if own:
        return recall_text(own[-1])
    return share_text(status)


def handle_message(store, ctx, message, llm_factory=None):
    started = time.monotonic()
    # Route, parse and answer on a normalized view of the text, so look-alike or invisible characters
    # cannot dodge routing ("еxtension"), acceptance or recall checks. The stored message is unchanged.
    message = {**message, "text": normalize_text(message["text"])}
    skill = choose_skill(message["text"])
    offer = pending_offer(store, ctx)
    # "Yes" right after a counter-offer is an answer to that offer, whatever its wording.
    if skill != "negotiate-deferral" and (accepts_offer(store, ctx, message, offer) or
                                          (offer and re.search(r"\b(accept\w*|offer|counter)\b", message["text"], re.I))):
        skill = "negotiate-deferral"
    registry = ToolRegistry(store, ctx, message, skill)
    schemas, impls = registry.tools()
    history = conversation_history(store, ctx, message["id"])
    steps = []

    def call(name, **kwargs):
        result = impls[name](**kwargs)
        steps.append({"tool": name, "transport": "local", "input": kwargs, "output": result})
        return result

    status = call("get_my_status")
    context = call("get_my_context")
    llm, warning, text, rejected = None, None, "", None
    mode = "deterministic"
    if llm_factory or llm_configured():
        mode = "llm"
        llm = (llm_factory(store, ctx, started + config.TURN_TIMEOUT_SECONDS)
               if llm_factory else BudgetedLLM(store, ctx, started + config.TURN_TIMEOUT_SECONDS))
        # Status and context were fetched above; giving them to the model saves a full LLM round trip.
        prompt = AGENT_SYSTEM.format(skill=instructions(skill), status=json.dumps(status),
                                     context=json.dumps(context))   # get_my_context already returns the model-safe view
        result = run_agent(prompt, message["text"], schemas, impls, llm=llm,
                           history=history, deadline=started + config.TURN_TIMEOUT_SECONDS)
        for entry in result.trace:
            try:
                output = json.loads(entry["output"])
            except (ValueError, TypeError):
                output = {"notice": "Tool result truncated"}
            steps.append({"tool": entry["tool"], "transport": "local", "output": output})
        text = result.text
        member_said = " ".join([message["text"]] + [h["content"] for h in history
                                                   if h["role"] == "user" and isinstance(h["content"], str)])
        earlier = " ".join(h["content"] for h in history if h["role"] == "assistant" and isinstance(h["content"], str))
        own_notes = [n for n in context["notes"] if n.get("member_id") == ctx.member_id]
        on_record = bool(registry.note_ids) or bool(own_notes)
        member_quotes = " ".join([member_said] + [n.get("summary", "") for n in own_notes])
        rejected = "llm error" if result.error else wording_problem(text, registry.outputs, member_said,
                                                                     earlier, registry.decision, on_record,
                                                                     member_quotes)
        if text and PROVIDER_BLOCK.search(text):
            rejected, mode = "provider moderation", "fallback"
            text = ABUSIVE_REFUSAL
            warning = "The AI provider blocked this request; using FairShare's own refusal."
        elif rejected:
            mode, text = "fallback", ""
            warning = "LLM unavailable, budget exhausted, or output failed validation; using tool-backed templates."

    # A clear explicit request gets the same formula even if the model skipped the tool.
    if skill == "negotiate-deferral":
        hours = requested_duration(message["text"])
        model_decided = registry.decision is not None
        accepting = accepts_offer(store, ctx, message, offer)
        if accepting and registry.decision is None:
            call("accept_counter_offer")
        elif hours and registry.decision is None:
            call("negotiate_deferral", requested_hours=hours, reason_category="none")
        if registry.decision:
            # The model's wording is kept only if it called the calculator itself and agrees with it.
            problem = None if (text and model_decided) else "model did not decide"
            problem = problem or decision_problem(text, registry.decision)
            if problem:
                if text:
                    rejected, mode = problem, "fallback"
                    warning = "LLM wording did not match the calculator's decision; using the tool-backed template."
                text = decision_text(registry.decision)
            elif registry.decision.get("decision") in ("grant", "counter") and not DEADLINE_UNCHANGED.search(text):
                # Never leave a member thinking the real deadline moved: state it even if the model didn't.
                text = text.rstrip() + " The project deadline has not changed."
        elif hours is None and offer and (not text or rejected):
            text = f"You have an open counter-offer of {offer['hours']} hours. Accepting it uses one of your " \
                   f"{status['deferrals_left']} remaining deferrals; the project deadline has not changed. " \
                   "To accept, reply \"I accept\". If you don't want it, you can simply ignore it or say no."
        elif hours is None and offer:
            pass        # a question about the open offer: keep the model's checked answer
        elif hours is None:
            text = "How many extra hours or days are you requesting? Please specify one duration, such as 12 hours."
        else:
            text = "Run an analysis before requesting a deferral."
    elif not text:
        text = fallback_text(skill, message["text"], status, context, ctx, call)

    if skill == "audit-repo" and not any(s["tool"] == "get_project_summary" for s in steps):
        call("get_project_summary")
    tid = store.trace(ctx, {"skill": skill, "mode": mode, "steps": steps,
                           "elapsed_ms": round((time.monotonic() - started) * 1000),
                           "usage": getattr(llm, "usage", None), "warning": warning,
                           "rejected": rejected})
    reply = AgentReply(text=text, mode=mode, skill=skill, decision=registry.decision,
                       trace_id=tid, context_note_ids=registry.note_ids, warning=warning)
    return reply.model_dump()
