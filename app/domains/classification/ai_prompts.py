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
