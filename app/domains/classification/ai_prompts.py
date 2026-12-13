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


def get_category_pick_prompt(categories: list) -> str:
    names = "\n".join(f"- {name}" for name in categories)
    return f"""Each numbered line is a purchase from a card or bank statement: what was
bought, where, and sometimes the amount. Pick the one category from the user's
list below it most likely belongs to.

Use exactly a name from the list, as written. Answer null when the line does not
say enough to tell: the user will choose, and a wrong guess costs them more than
none. Answer every line, keeping its index.

The user's categories:
{names}
"""
