from datetime import datetime

from src.gpa import config


def _analysis_started(store, ctx):
    """Epoch seconds of the current analysis (0 if none). Turns before it described other data."""
    stamp = (store.project(ctx).get("snapshot") or {}).get("analyzed_at")
    try:
        return datetime.fromisoformat(stamp).timestamp() if stamp else 0.0
    except ValueError:
        return 0.0


def conversation_history(store, ctx, current_id):
    # Only turns since the latest analysis: after re-analysis (another scenario or repo), earlier
    # replies quote numbers that are no longer true ("unchanged at 62.7%" when it is now 2.7%).
    since = _analysis_started(store, ctx)
    result = []
    rows = store.messages(ctx)
    for row in rows:
        if row["id"] == current_id:
            break
        if row["state"] != "done" or (row.get("created") or 0) < since:
            continue
        result.append({"role": "user", "content": row["text"]})
        if row["reply"]:
            result.append({"role": "assistant", "content": row["reply"]["text"]})
    return result[-config.HISTORY_MESSAGES:]


def scoped_context(store, ctx):
    return {"notes": [
        {"id": n["id"], "member_id": n["member_id"], "source_message_id": n["source_id"],
         "summary": n["summary"], "confirmed": bool(n["confirmed"]), "shared": bool(n["shared"])}
        for n in store.notes(ctx)
    ]}
