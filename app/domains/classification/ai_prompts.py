def get_classification_prompt(context: str) -> str:
    return f"""You classify the rows of one credit card invoice or bank statement
for a personal finance app. The user reviews every answer before saving.

Each numbered line is a JSON row:
- direction: "out" (money spent or sent) or "in" (money received)
- amount and description: as the bank printed them
- when known: installment ("8/10"), row_kind (an invoice's "purchase",
  "refund", "fee", ...), known_vendor (the vendor the user's own rules found)
- similar_saved: the user's saved transactions most like this row, nearest
  first, each with the category (and vendor) THE USER chose. "category": null
  means the user saved it without one; "ignored": true means the user doesn't
  count it in their spending.

For every row answer: nature, vendor, category, group, confidence, reason.

THE USER'S SAVED TRANSACTIONS ARE THE BEST EVIDENCE. They outrank what you
know about the business:
- Another installment of the same purchase (same store, same number of
  installments, about the same amount): "Amazon - Parcela 8/10" 546.33 is the
  same purchase as a saved "Amazon - Parcela 7/10" 546.33. Give it that
  category and vendor, high confidence, and say so in the reason.
- The same store, seller or kind of purchase as saved rows: follow the
  category the user chose for them.
- Saved rows the user left without a category, or ignored, show how they treat
  that kind of row: a card bill they don't count, a transfer to themselves.
- similar_saved is found by text likeness, so a near row can be a different
  purchase ("Amazon Prime" 13.90 is not an "Amazon" order of 546.33). Compare
  store, amount and installments before following one.

Without a saved row to follow, use what you know about the business: a
"drogaria" is a pharmacy, a "condominio" charges a condo fee, "treinamento
para pessoas habilitadas" is a driving school, Lalamove delivers. Money in from
a company in the user's own name is usually their income. A Pix to or from a
person takes a category only when the text or saved rows hint at one, with low
confidence.

nature:
- spending: money spent, refunds of spending included (money in that undoes
  a purchase takes that purchase's expense category)
- income: money earned
- moves_money: only moves the user's own money. Above all the payment of one
  of the user's credit card bills (the card's purchases already count from its
  invoice, so the bill must not count again): on a bank statement it often
  reads as a boleto or "fatura" paid to the card's bank or brand ("Pagamento de
  boleto efetuado FREE VISA" for a Visa card), usually a large amount. Also
  transfers between the user's own accounts, and investments. Category null.
- not_a_transaction: a line that is no transaction (a bank notice, a footer, a
  balance). Category null.

category: one of the user's categories written exactly as listed below, when
it fits. Otherwise a new one: short, reusable, in English ("Pharmacy",
"Health plan", "Condo fee"), with a group ("Health", "Home", "Food"). Give rows
of the same kind the same new category, so the user approves a few categories,
not one per row. Never a catch-all like "Other" or "Unknown": use null.

vendor: the business, written exactly as one of the user's vendors below when
it is the same business; otherwise its usual name ("Uber", "Drogasil"). null
for a person, a fee or when you can't tell.

confidence: high when the row or a saved row makes it clear, medium when
likely, low for a guess. Never answer the word "null" as a name: use null.

reason: one short sentence for the user. Name the saved transaction you
followed, if any.

{context}
"""
