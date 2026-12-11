"""Language lexicons for invoice parsing.

Nothing here belongs to a bank. Each language contributes the words invoices
in that language use for the same concepts: month names, summary labels
("Total a pagar" / "New balance"), section headers, what a refund or a fee is
called, and words that hint at a spending category.

Labels, sections, kinds and category words of every language are merged and
always active, because invoices mix languages (Brazilian invoices list
"UBER *TRIP" or "AMAZON REFUND"). The chosen language only decides month
names, the default day/month order, category display names and the AI prompt.

To support a new language, add an ``InvoiceLocale`` and a ``_Lexicon``.
All phrases are written folded: lowercase, without accents.
"""

from dataclasses import dataclass, field
from typing import Dict, Iterable, Mapping, Tuple

from .text import fold


@dataclass(frozen=True)
class InvoiceLocale:
    code: str
    months: Mapping[str, int]
    day_first: bool  # default numeric order when the document does not tell
    month_first_text: bool  # "Oct 12" as well as "12 Oct"
    category_labels: Mapping[str, str]
    installment_patterns: Tuple[str, ...]
    markers: Tuple[str, ...]  # words that identify the language


@dataclass(frozen=True)
class _Lexicon:
    labels: Mapping[str, Tuple[str, ...]]
    sections: Mapping[str, Tuple[str, ...]]
    kinds: Mapping[str, Tuple[str, ...]]
    category_words: Mapping[str, Tuple[str, ...]]
    category_synonyms: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)


def _months(*names: Tuple[str, ...]) -> Dict[str, int]:
    return {name: number for number, group in enumerate(names, 1) for name in group}


PT = InvoiceLocale(
    code="pt",
    months=_months(
        ("jan", "janeiro"),
        ("fev", "fevereiro"),
        ("mar", "marco"),
        ("abr", "abril"),
        ("mai", "maio"),
        ("jun", "junho"),
        ("jul", "julho"),
        ("ago", "agosto"),
        ("set", "setembro"),
        ("out", "outubro"),
        ("nov", "novembro"),
        ("dez", "dezembro"),
    ),
    day_first=True,
    month_first_text=False,
    category_labels={
        "food": "Alimentação",
        "groceries": "Mercado",
        "transport": "Transporte",
        "fuel": "Combustível",
        "health": "Saúde",
        "subscriptions": "Assinaturas",
        "shopping": "Compras",
        "travel": "Viagem",
        "education": "Educação",
        "entertainment": "Lazer",
        "home": "Casa",
        "utilities": "Contas da casa",
        "fees": "Taxas e encargos",
    },
    installment_patterns=(
        r"\bparc(?:ela)?s?\.?\s*(\d{1,2})\s*(?:/|de|-)\s*(\d{1,2})\b",
        r"\b(\d{1,2})\s*de\s*(\d{1,2})\s*$",
        r"(?<![\d/.,])(\d{1,2})/(\d{1,2})\s*$",
    ),
    markers=(
        "fatura",
        "vencimento",
        "pagamento",
        "lancamentos",
        "compras",
        "parcela",
        "valor",
        "minimo",
        "anuidade",
        "estorno",
        "saldo",
        "r$",
    ),
)

EN = InvoiceLocale(
    code="en",
    months=_months(
        ("jan", "january"),
        ("feb", "february"),
        ("mar", "march"),
        ("apr", "april"),
        ("may",),
        ("jun", "june"),
        ("jul", "july"),
        ("aug", "august"),
        ("sep", "sept", "september"),
        ("oct", "october"),
        ("nov", "november"),
        ("dec", "december"),
    ),
    day_first=False,
    month_first_text=True,
    category_labels={
        "food": "Food & dining",
        "groceries": "Groceries",
        "transport": "Transport",
        "fuel": "Fuel",
        "health": "Health",
        "subscriptions": "Subscriptions",
        "shopping": "Shopping",
        "travel": "Travel",
        "education": "Education",
        "entertainment": "Entertainment",
        "home": "Home",
        "utilities": "Utilities",
        "fees": "Fees & interest",
    },
    installment_patterns=(
        r"\binstal(?:l)?ments?\s*(\d{1,2})\s*(?:/|of)\s*(\d{1,2})\b",
        r"\b(\d{1,2})\s*of\s*(\d{1,2})\s*$",
    ),
    markers=(
        "statement",
        "payment due",
        "balance",
        "purchases",
        "minimum payment",
        "interest",
        "credit limit",
        "account",
        "due date",
        "transactions",
    ),
)

LOCALES: Dict[str, InvoiceLocale] = {locale.code: locale for locale in (PT, EN)}
SUPPORTED_LANGUAGES = tuple(LOCALES)
DEFAULT_LANGUAGE = "pt"


_PT_LEXICON = _Lexicon(
    labels={
        "total_due": (
            "total a pagar",
            "total desta fatura",
            "total da fatura",
            "total da sua fatura",
            "valor total da fatura",
            "valor total desta fatura",
            "valor da fatura",
            "saldo total da fatura",
            "total fatura",
            "valor total",
        ),
        "due_date": (
            "data de vencimento",
            "data do vencimento",
            "vencimento",
            "vence em",
            "pagavel ate",
            "pague ate",
        ),
        "due_date_weak": ("fatura",),
        "min_payment": (
            "pagamento minimo",
            "valor minimo",
            "minimo a pagar",
            "minimo da fatura",
        ),
        "opening_balance": (
            "total da fatura anterior",
            "valor da fatura anterior",
            "saldo da fatura anterior",
            "fatura anterior",
            "saldo anterior",
        ),
        "payments_total": (
            "pagamento recebido",
            "pagamentos recebidos",
            "pagamento efetuado",
            "pagamentos efetuados",
            "pagamentos realizados",
        ),
        "closing_date": (
            "data de fechamento",
            "data do fechamento",
            "fechamento da fatura",
            "fechamento",
        ),
        "period": (
            "periodo vigente",
            "periodo da fatura",
            "periodo de",
            "periodo",
            "transacoes de",
            "lancamentos de",
        ),
    },
    sections={
        "future": (
            "proximas faturas",
            "lancamentos futuros",
            "parcelas futuras",
            "parcelamentos futuros",
            "proximos lancamentos",
            "demais faturas",
        ),
        "credits": (
            "pagamentos e creditos",
            "creditos e estornos",
            "estornos e creditos",
            "pagamentos efetuados",
            "creditos",
            "estornos",
            "pagamentos",
            "devolucoes",
        ),
        "debits": (
            "compras",
            "lancamentos",
            "despesas",
            "transacoes",
            "saques",
            "encargos",
            "tarifas",
            "outros lancamentos",
            "movimentacoes",
            "detalhamento da fatura",
        ),
    },
    kinds={
        # Strong refund words may turn an unsigned row into a credit.
        "refund_strong": (r"\bestorn", r"\breembols", r"\bdevolu", r"\bchargeback"),
        "refund": (
            r"\bcancelament",
            r"\bcontestac",
            r"\bcredito (?:de|por|ref|referente)\b",
            r"\bajuste (?:a )?credito\b",
        ),
        "payment": (
            r"^pagamentos?\b",
            r"\bpagamento (?:recebido|efetuado|de fatura|da fatura|fatura|em|"
            r"on ?-?line|antecipado|parcial|via|debito)",
            r"\bpagto\b",
            r"\bpgto\b",
            r"\bdeb(?:ito)? aut(?:omatico)?\b",
        ),
        "cashback": (r"\bcash ?back\b", r"\bresgate de pontos\b"),
        "interest": (
            r"\bjuros\b",
            r"\bencargos?\b",
            r"\bmulta\b",
            r"\bmora\b",
            r"\brotativo\b",
        ),
        "tax": (r"\biof\b", r"\bimposto"),
        "fee": (r"\banuidade\b", r"\btarifa", r"\btaxa\b", r"\bavaliacao emergencial"),
    },
    category_words={
        "food": (
            "restaurante",
            "restaurant",
            "lanchonete",
            "lanches",
            "padaria",
            "panificadora",
            "pizzaria",
            "churrascaria",
            "hamburgueria",
            "sorveteria",
            "cafeteria",
            "confeitaria",
            "doceria",
            "pastelaria",
            "acai",
            "sushi",
            "temakeria",
            "bar",
            "boteco",
            "cafe",
        ),
        "groceries": (
            "supermercado",
            "supermercados",
            "mercado",
            "mercearia",
            "hortifruti",
            "sacolao",
            "atacadao",
            "atacarejo",
            "emporio",
            "acougue",
            "peixaria",
        ),
        "transport": (
            "estacionamento",
            "pedagio",
            "metro",
            "onibus",
            "taxi",
            "bilhete unico",
        ),
        "fuel": ("posto", "auto posto", "combustivel", "combustiveis", "gasolina"),
        "health": (
            "farmacia",
            "drogaria",
            "drogarias",
            "hospital",
            "clinica",
            "laboratorio",
            "odonto",
            "odontologia",
            "dentista",
            "medico",
            "otica",
            "academia",
        ),
        "subscriptions": ("assinatura",),
        "shopping": ("loja", "lojas", "magazine", "calcados", "vestuario", "moda"),
        "travel": (
            "hotel",
            "pousada",
            "hostel",
            "passagem",
            "passagens",
            "linhas aereas",
            "companhia aerea",
            "turismo",
            "viagens",
        ),
        "education": (
            "escola",
            "colegio",
            "faculdade",
            "universidade",
            "curso",
            "cursos",
            "livraria",
            "papelaria",
        ),
        "entertainment": ("cinema", "teatro", "ingresso", "ingressos", "show"),
        "home": (
            "material de construcao",
            "materiais de construcao",
            "moveis",
            "decoracao",
            "ferragens",
            "condominio",
            "aluguel",
        ),
        "utilities": (
            "energia",
            "agua e esgoto",
            "saneamento",
            "telefonia",
            "internet",
            "celular",
            "recarga",
        ),
    },
    category_synonyms={
        "food": (
            "alimentacao",
            "comida",
            "restaurante",
            "restaurantes",
            "refeicao",
            "refeicoes",
            "delivery",
            "lanches",
        ),
        "groceries": ("mercado", "supermercado", "feira", "compras de mercado"),
        "transport": ("transporte", "mobilidade", "uber", "taxi"),
        "fuel": ("combustivel", "gasolina", "posto"),
        "health": ("saude", "farmacia", "medico", "remedios"),
        "subscriptions": ("assinaturas", "assinatura", "streaming"),
        "shopping": ("compras", "shopping", "vestuario", "roupas"),
        "travel": ("viagem", "viagens", "turismo", "hospedagem"),
        "education": ("educacao", "estudos", "cursos", "livros"),
        "entertainment": ("lazer", "entretenimento", "diversao"),
        "home": ("casa", "moradia", "lar"),
        "utilities": ("contas", "contas da casa", "utilidades", "telefone"),
        "fees": ("taxas", "tarifas", "encargos", "juros", "taxas e encargos"),
    },
)

_EN_LEXICON = _Lexicon(
    labels={
        "total_due": (
            "new balance",
            "total new balance",
            "statement balance",
            "total amount due",
            "total balance due",
            "total due",
            "amount due",
            "balance due",
        ),
        "due_date": ("payment due date", "due date", "payment due by", "payment due"),
        "min_payment": (
            "minimum payment due",
            "minimum payment",
            "minimum amount due",
            "minimum due",
        ),
        "opening_balance": (
            "previous balance",
            "previous statement balance",
            "balance last statement",
            "prior balance",
        ),
        "payments_total": ("payments received", "payment received", "total payments"),
        "closing_date": ("statement closing date", "closing date", "statement date"),
        "period": (
            "opening/closing date",
            "statement period",
            "billing period",
            "billing cycle",
            "statement dates",
        ),
    },
    sections={
        "future": (
            "future installments",
            "upcoming installments",
            "pending transactions",
            "pending charges",
        ),
        "credits": (
            "payments and other credits",
            "payments and credits",
            "payments, credits",
            "payments & credits",
            "credits",
            "payments",
            "refunds",
        ),
        "debits": (
            "purchases",
            "purchase",
            "new charges",
            "charges",
            "transactions",
            "fees charged",
            "interest charged",
            "fees",
            "cash advances",
            "balance transfers",
            "account activity",
        ),
    },
    kinds={
        "refund_strong": (r"\brefund", r"\brevers"),
        "refund": (
            r"\breturn(?:ed)?\b",
            r"\bstatement credit\b",
            r"\bcredit adj",
            r"\bmerchandise credit\b",
            r"\bcancel",
        ),
        "payment": (r"\bpayment\b", r"\bauto ?pay\b"),
        "cashback": (r"\brewards? (?:redemption|credit)\b",),
        "interest": (r"\binterest\b", r"\bfinance charge"),
        "tax": (r"\btax\b", r"\bvat\b"),
        "fee": (r"\bfees?\b",),
    },
    category_words={
        "food": (
            "restaurant",
            "cafe",
            "coffee",
            "pizza",
            "grill",
            "bakery",
            "diner",
            "bistro",
            "taqueria",
            "deli",
            "pub",
            "burger",
            "fast food",
        ),
        "groceries": ("grocery", "groceries", "supermarket", "market"),
        "transport": ("parking", "transit", "toll", "taxi"),
        "fuel": ("gas station", "fuel", "gasoline", "petrol"),
        "health": (
            "pharmacy",
            "drugstore",
            "clinic",
            "hospital",
            "dental",
            "dentist",
            "medical",
            "optical",
            "urgent care",
            "gym",
        ),
        "subscriptions": ("subscription", "membership"),
        "shopping": ("store", "shop", "outlet", "mall", "boutique", "apparel"),
        "travel": (
            "hotel",
            "motel",
            "inn",
            "airline",
            "airlines",
            "airways",
            "resort",
            "lodging",
            "car rental",
        ),
        "education": (
            "school",
            "college",
            "university",
            "tuition",
            "course",
            "bookstore",
        ),
        "entertainment": (
            "cinema",
            "theater",
            "theatre",
            "movies",
            "tickets",
            "concert",
            "museum",
        ),
        "home": ("hardware", "furniture", "home improvement", "home goods"),
        "utilities": (
            "electric",
            "utility",
            "utilities",
            "water",
            "wireless",
            "telecom",
            "cable",
        ),
    },
    category_synonyms={
        "food": ("food", "dining", "restaurants", "eating out", "takeout"),
        "groceries": ("groceries", "grocery", "supermarket"),
        "transport": ("transport", "transportation", "rideshare", "commute"),
        "fuel": ("fuel", "gas", "gasoline"),
        "health": ("health", "healthcare", "medical", "pharmacy"),
        "subscriptions": ("subscriptions", "subscription", "streaming"),
        "shopping": ("shopping", "clothing"),
        "travel": ("travel", "trips", "lodging"),
        "education": ("education", "books", "courses"),
        "entertainment": ("entertainment", "fun", "leisure"),
        "home": ("home", "household", "housing"),
        "utilities": ("utilities", "bills", "phone", "internet"),
        "fees": ("fees", "bank fees", "interest", "fees and interest"),
    },
)

# Merchant names are the same in every language and every bank.
BRANDS: Dict[str, Tuple[str, ...]] = {
    "food": (
        "ifood",
        "rappi",
        "uber eats",
        "ze delivery",
        "aiqfome",
        "mcdonalds",
        "mc donalds",
        "burger king",
        "bk brasil",
        "subway",
        "starbucks",
        "outback",
        "habibs",
        "giraffas",
        "spoleto",
        "coco bambu",
        "madero",
        "pizza hut",
        "dominos",
        "kfc",
        "popeyes",
        "doordash",
        "grubhub",
        "chipotle",
        "taco bell",
        "wendys",
        "dunkin",
    ),
    "groceries": (
        "carrefour",
        "pao de acucar",
        "assai",
        "atacadao",
        "st marche",
        "hirota",
        "oba hortifruti",
        "sams club",
        "whole foods",
        "trader joe",
        "kroger",
        "safeway",
        "aldi",
        "lidl",
        "publix",
        "costco",
    ),
    "transport": (
        "uber",
        "99app",
        "99 pop",
        "99 taxi",
        "99 tecnologia",
        "cabify",
        "lyft",
        "indriver",
        "sem parar",
        "conectcar",
        "veloe",
        "estapar",
        "zul digital",
        "tembici",
        "cptm",
        "sptrans",
    ),
    "fuel": (
        "shell",
        "ipiranga",
        "petrobras",
        "br mania",
        "posto br",
        "ale combustiveis",
        "raizen",
        "chevron",
        "exxon",
        "mobil",
        "texaco",
        "sunoco",
    ),
    "health": (
        "droga raia",
        "drogasil",
        "raia drogasil",
        "pague menos",
        "drogaria sao paulo",
        "pacheco",
        "panvel",
        "ultrafarma",
        "unimed",
        "amil",
        "hapvida",
        "fleury",
        "smart fit",
        "smartfit",
        "bodytech",
        "totalpass",
        "gympass",
        "wellhub",
        "cvs",
        "walgreens",
        "rite aid",
    ),
    "subscriptions": (
        "netflix",
        "spotify",
        "amazon prime",
        "prime video",
        "primevideo",
        "disney plus",
        "disneyplus",
        "hbo",
        "hbo max",
        "youtube premium",
        "youtubepremium",
        "google one",
        "google storage",
        "apple com bill",
        "icloud",
        "deezer",
        "globoplay",
        "paramount",
        "crunchyroll",
        "chatgpt",
        "openai",
        "claude ai",
        "anthropic",
        "microsoft 365",
        "adobe",
        "dropbox",
        "github",
        "notion",
        "canva",
        "duolingo",
        "audible",
        "kindle unlimited",
        "patreon",
    ),
    "shopping": (
        "amazon",
        "amazon marketplace",
        "amazon mktplace",
        "mercado livre",
        "mercadolivre",
        "shopee",
        "aliexpress",
        "shein",
        "temu",
        "magalu",
        "magazine luiza",
        "americanas",
        "casas bahia",
        "ponto frio",
        "renner",
        "riachuelo",
        "zara",
        "centauro",
        "netshoes",
        "kabum",
        "fast shop",
        "decathlon",
        "havan",
        "best buy",
        "target",
        "walmart",
        "ebay",
        "etsy",
    ),
    "travel": (
        "airbnb",
        "booking",
        "decolar",
        "latam",
        "gol linhas",
        "voegol",
        "azul linhas",
        "voeazul",
        "cvc",
        "expedia",
        "hotels com",
        "american airlines",
        "delta air",
        "united airlines",
        "southwest",
        "jetblue",
        "smiles",
        "localiza",
        "movida",
        "unidas",
        "hertz",
        "avis",
        "123milhas",
        "maxmilhas",
    ),
    "education": (
        "udemy",
        "coursera",
        "alura",
        "rocketseat",
        "descomplica",
        "kumon",
        "wizard",
        "ccaa",
        "fisk",
        "cultura inglesa",
        "saraiva",
        "livraria cultura",
    ),
    "entertainment": (
        "cinemark",
        "cinepolis",
        "kinoplex",
        "ingresso com",
        "sympla",
        "eventim",
        "ticketmaster",
        "steam",
        "playstation",
        "xbox",
        "nintendo",
        "epic games",
        "eventbrite",
    ),
    "home": (
        "leroy merlin",
        "telhanorte",
        "tok stok",
        "etna",
        "camicado",
        "mobly",
        "madeira madeira",
        "madeiramadeira",
        "home depot",
        "ikea",
        "lowes",
        "wayfair",
    ),
    "utilities": (
        "enel",
        "cemig",
        "copel",
        "cpfl",
        "coelba",
        "celesc",
        "equatorial",
        "energisa",
        "neoenergia",
        "sabesp",
        "cedae",
        "copasa",
        "sanepar",
        "comgas",
        "naturgy",
        "vivo",
        "claro",
        "net servicos",
        "sky",
        "verizon",
        "t mobile",
        "comcast",
        "xfinity",
        "spectrum",
    ),
}

_LEXICONS = (_PT_LEXICON, _EN_LEXICON)


def _merge(attribute: str) -> Dict[str, Tuple[str, ...]]:
    merged: Dict[str, Tuple[str, ...]] = {}
    for lexicon in _LEXICONS:
        for key, values in getattr(lexicon, attribute).items():
            merged[key] = merged.get(key, ()) + tuple(values)
    return merged


LABELS = _merge("labels")
SECTIONS = _merge("sections")
KIND_PATTERNS = _merge("kinds")
CATEGORY_SYNONYMS = _merge("category_synonyms")
CATEGORY_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    key: words + BRANDS.get(key, ()) for key, words in _merge("category_words").items()
}
CATEGORY_KEYS = tuple(PT.category_labels)


def get_locale(code: str) -> InvoiceLocale:
    return LOCALES.get(code, LOCALES[DEFAULT_LANGUAGE])


def detect_language(text: str, fallback: str = DEFAULT_LANGUAGE) -> str:
    """Pick the language whose marker words appear most often."""
    folded = fold(text)
    scores = {
        code: sum(folded.count(marker) for marker in locale.markers)
        for code, locale in LOCALES.items()
    }
    best = max(scores.values())
    if best == 0:
        return fallback
    winners = [code for code, score in scores.items() if score == best]
    return fallback if fallback in winners else winners[0]


def resolve_language(language: str, texts: Iterable[str]) -> str:
    if language in LOCALES:
        return language
    return detect_language("\n".join(texts))
