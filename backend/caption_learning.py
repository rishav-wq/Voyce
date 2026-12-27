"""Profile-local patterns from the last eight successfully published approval captions."""
from statistics import median


def shape(text):
    text = (text or "").strip()
    return {"words": len(text.split()), "question": text.endswith("?")}


def record(companies, company, pending):
    epoch = company.get("caption_learning")
    if not epoch or pending.get("post_type") == "Your post":
        return
    if not pending.get("edited"):   # approved as Voyce wrote it: that is Voyce's length and ending, not theirs
        return
    # Autosave keeps the edited flag after an undo. A reverted draft is an unchanged approval.
    if pending.get("original_text") and (pending.get("post_text") or "").split() == pending["original_text"].split():
        return
    final = shape(pending.get("post_text"))
    original = pending.get("caption_baseline") or shape(pending.get("original_text"))
    if final["words"] < 10:
        return
    sample = dict(final, shortened=original["words"] >= 1.4 * final["words"],
                  removed_question=original["question"] and not final["question"])
    # A reset or opt-out while publishing invalidates the old sample as well.
    companies.update_one({"id": company["id"], "user_id": company["user_id"], "caption_learning": epoch},
                         {"$push": {"caption_samples": {"$each": [sample], "$slice": -8}}})


def guidance(company):
    samples = company.get("caption_samples") if company.get("caption_learning") else []
    if not samples or len(samples) < 3:
        return ""
    typical = int(median(s["words"] for s in samples))
    cues = [f"The captions this author edited typically ended at {typical} words. Use that as a loose reference for "
            "similar material. Never pad a short source or cut essential evidence to match it."]
    if sum(s["shortened"] for s in samples) * 3 >= len(samples) * 2:
        cues.append("This author repeatedly shortens drafts. Lead with the decision and cut repeated explanations.")
    if sum(s["removed_question"] for s in samples) * 3 >= len(samples) * 2:
        cues.append("The author often removes closing questions. End on a useful detail unless the brief or goal requires discussion.")
    return " ".join(cues)
