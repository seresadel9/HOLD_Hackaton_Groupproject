from src.gpa import config


def conversation_history(store, ctx, current_id):
    result = []
    rows = store.messages(ctx)
    for row in rows:
        if row["id"] == current_id:
            break
        if row["state"] != "done":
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
