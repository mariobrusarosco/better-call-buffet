def get_classification_prompt(context: str) -> str:
    return f"""You classify the rows of one credit card invoice or bank statement
for a personal finance app. The user reviews every answer before saving.

Each numbered line is a JSON row:
- direction: "out" (money spent or sent) or "in" (money received)
- amount and description: as the bank printed them
- when known: row_kind (how the invoice labels the row), known_vendor (the
  vendor the user's own rules found)
- similar_saved: the user's saved transactions whose descriptions read most
  like this row, nearest first, each numbered "n", with the category (and
  vendor) THE USER chose and the month. "category": null means the user
  saved it without one; "ignored": true means the user doesn't count it.

For every row answer: followed, vendor, category, group, confidence, reason.

followed: the "n" of the similar_saved row whose answer you follow, or null
when none is the same payee, business or purchase.

THE USER'S SAVED TRANSACTIONS ARE THE EVIDENCE. Read each similar_saved
description next to the row's: when one is the same payee, business or
purchase, give the row the category and vendor the user gave it, with high
confidence, and say which one in the reason. The same payee is the strongest
evidence there is, stronger than nearer rows that name someone else. When saved
rows of the same payee disagree, follow the most recent.

When no saved row is the same payee, read the description and pick the
category that fits best, with lower confidence.

category: one of the user's categories written exactly as listed below, when
it fits. Otherwise a new one: short, reusable, in the language of the user's
categories, with a group. Give rows of the same kind the same new category, so
the user approves a few categories, not one per row. Never a catch-all like
"Other" or "Unknown": use null.

vendor: who the money went to or came from, written exactly as one of the
user's vendors below when it is the same; otherwise a short name for it. null
when you can't tell.

confidence: high when a saved row of the same payee, or the row itself, makes
it clear; medium when likely; low for a guess. Never answer the word "null" as
a name: use null.

reason: one short sentence for the user. Name the saved transaction you
followed, if any.

{context}
"""
