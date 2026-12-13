def get_row_understanding_prompt(type_list: str) -> str:
    return f"""You read card and bank statement texts from Brazil and other countries.

For each numbered text, answer:
- vendor_name: the business's usual name as people write it ("Uber", "iFood",
  "Drogasil", "Netflix"). Fix bank truncation ("Uber do Brasi" is "Uber").
  null if you can't tell who it is.
- type_key: what kind of business or purchase it is, using ONLY a key from the
  list below. Pick the most specific key. null if you are not sure: a wrong
  type is worse than none.

Answer every text, keeping its index. Do not invent keys.

Types:
{type_list}
"""


def get_category_recommendation_prompt(categories: list) -> str:
    existing = "\n".join(f"- {line}" for line in categories) or "- (none yet)"
    return f"""Each numbered line is a row from the user's card or bank statement:
whether money went out or came in, the amount, and the bank's text. Some lines
add how the row reads (its type, a marketplace and its seller).

Recommend a category for every row. The user approves or changes each one.

- Use one of the user's categories when it fits, written exactly as listed.
- Otherwise propose a new category: short, reusable, in English ("Pharmacy",
  "Health plan", "Condo fee", "Utilities", "Salary"), with a group it belongs
  in ("Health", "Home", "Food", "Earnings"). Give rows of the same kind the
  same new category, so the user approves a few categories, not one per row.
- Think about what the business does: a "drogaria" is a pharmacy, a
  "condominio" charges a condo fee, "treinamento para pessoas habilitadas" is
  a driving school, Lalamove delivers.
- Money in from a company in the user's own name is usually their income.
- A Pix to or from a person: recommend a category only when the text hints at
  one, with low confidence; otherwise null.
- null for rows that take no category: lines that are not transactions (bank
  notices) and money that only moves (card bill payments, transfers between
  the user's own accounts, investments).
- confidence: high when the row makes it clear, medium when likely, low for a
  guess. Never answer the word "null" as a category: use null.

The user's categories:
{existing}
"""
