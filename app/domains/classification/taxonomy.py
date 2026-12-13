"""The fixed list of what a transaction can be: families of types.

A type says what kind of business or movement a row is ("ride-hailing",
"pharmacy", "card bill payment"). It is the same for every user; each user maps
types, or whole families, to their own categories.

Ambiguous types can't be decided by a mapping alone (a marketplace sells
anything), so their rows go to AI judgment or to the user.
"""

from dataclasses import dataclass
from typing import Dict, Literal, Optional, Tuple

# Bump when keys change meaning, so cached readings of bank texts are redone.
TAXONOMY_VERSION = 1

FamilyKind = Literal["expense", "income", "none"]


@dataclass(frozen=True)
class TaxonomyType:
    key: str
    family_key: str
    label_en: str
    label_pt: str
    ambiguous: bool = False


@dataclass(frozen=True)
class TaxonomyFamily:
    key: str
    # "none": not spending (transfers, card bill payments, investments); takes
    # no category.
    kind: FamilyKind
    label_en: str
    label_pt: str
    types: Tuple[TaxonomyType, ...]


def _family(
    key: str,
    kind: FamilyKind,
    label_en: str,
    label_pt: str,
    types: Tuple[Tuple[str, str, str], ...],
    ambiguous: Tuple[str, ...] = (),
) -> TaxonomyFamily:
    return TaxonomyFamily(
        key=key,
        kind=kind,
        label_en=label_en,
        label_pt=label_pt,
        types=tuple(
            TaxonomyType(
                key=type_key,
                family_key=key,
                label_en=en,
                label_pt=pt,
                ambiguous=type_key in ambiguous,
            )
            for type_key, en, pt in types
        ),
    )


FAMILIES: Tuple[TaxonomyFamily, ...] = (
    _family(
        "food_drink",
        "expense",
        "Food & drink",
        "Alimentação",
        (
            ("restaurant", "Restaurant", "Restaurante"),
            ("fast_food", "Fast food", "Fast food"),
            ("delivery", "Food delivery", "Delivery"),
            ("bar", "Bar", "Bar"),
            ("cafe", "Café", "Café"),
            ("bakery", "Bakery", "Padaria"),
        ),
    ),
    _family(
        "groceries",
        "expense",
        "Groceries",
        "Mercado",
        (
            ("supermarket", "Supermarket", "Supermercado"),
            ("produce_market", "Produce market", "Hortifruti"),
            ("butcher", "Butcher", "Açougue"),
            ("convenience_store", "Convenience store", "Loja de conveniência"),
        ),
    ),
    _family(
        "transport",
        "expense",
        "Transport",
        "Transporte",
        (
            ("ride_hailing", "Ride-hailing", "Transporte por app"),
            ("taxi", "Taxi", "Táxi"),
            ("public_transit", "Public transit", "Transporte público"),
            ("fuel", "Fuel", "Combustível"),
            ("parking", "Parking", "Estacionamento"),
            ("tolls", "Tolls", "Pedágio"),
            ("car_maintenance", "Car maintenance", "Manutenção do carro"),
            ("car_rental", "Car rental", "Aluguel de carro"),
        ),
    ),
    _family(
        "home",
        "expense",
        "Home",
        "Casa",
        (
            ("rent", "Rent", "Aluguel"),
            ("condo_fee", "Condo fee", "Condomínio"),
            ("furniture_decor", "Furniture & decor", "Móveis e decoração"),
            ("home_improvement", "Home improvement", "Reforma e manutenção"),
            ("cleaning_services", "Cleaning services", "Limpeza"),
        ),
    ),
    _family(
        "bills",
        "expense",
        "Bills",
        "Contas da casa",
        (
            ("electricity", "Electricity", "Energia"),
            ("water", "Water", "Água"),
            ("gas_utility", "Gas", "Gás"),
            ("internet_phone", "Internet & phone", "Internet e telefone"),
        ),
    ),
    _family(
        "health",
        "expense",
        "Health",
        "Saúde",
        (
            ("pharmacy", "Pharmacy", "Farmácia"),
            ("doctor", "Doctor", "Médico"),
            ("dentist", "Dentist", "Dentista"),
            ("health_plan", "Health plan", "Plano de saúde"),
            ("lab_tests", "Lab tests", "Exames"),
            ("therapy", "Therapy", "Terapia"),
            ("gym_fitness", "Gym & fitness", "Academia"),
        ),
    ),
    _family(
        "personal_care",
        "expense",
        "Personal care",
        "Cuidados pessoais",
        (
            ("beauty_salon", "Beauty salon", "Salão de beleza"),
            ("cosmetics", "Cosmetics", "Cosméticos"),
        ),
    ),
    _family(
        "shopping",
        "expense",
        "Shopping",
        "Compras",
        (
            ("clothing", "Clothing", "Roupas"),
            ("electronics", "Electronics", "Eletrônicos"),
            ("department_store", "Department store", "Loja de departamento"),
            ("sports_goods", "Sports goods", "Artigos esportivos"),
            ("marketplace", "Marketplace", "Marketplace"),
            ("general_store", "General store", "Loja variada"),
        ),
        ambiguous=("marketplace", "general_store"),
    ),
    _family(
        "subscriptions",
        "expense",
        "Subscriptions & software",
        "Assinaturas",
        (
            ("streaming", "Video streaming", "Streaming"),
            ("music", "Music", "Música"),
            ("software", "Software", "Software"),
            ("cloud_services", "Cloud services", "Serviços em nuvem"),
            ("news_media", "News & media", "Notícias"),
        ),
    ),
    _family(
        "entertainment",
        "expense",
        "Entertainment",
        "Lazer",
        (
            ("cinema", "Cinema", "Cinema"),
            ("events_shows", "Events & shows", "Eventos e shows"),
            ("games", "Games", "Jogos"),
            ("hobbies", "Hobbies", "Hobbies"),
        ),
    ),
    _family(
        "education",
        "expense",
        "Education",
        "Educação",
        (
            ("courses", "Courses", "Cursos"),
            ("school_tuition", "School tuition", "Escola"),
            ("books", "Books", "Livros"),
        ),
    ),
    _family(
        "travel",
        "expense",
        "Travel",
        "Viagem",
        (
            ("airline", "Airline", "Companhia aérea"),
            ("lodging", "Lodging", "Hospedagem"),
            ("travel_agency", "Travel agency", "Agência de viagem"),
        ),
    ),
    _family(
        "pets",
        "expense",
        "Pets",
        "Pets",
        (
            ("pet_store", "Pet store", "Pet shop"),
            ("vet", "Vet", "Veterinário"),
        ),
    ),
    _family(
        "finance",
        "expense",
        "Fees, taxes & insurance",
        "Taxas, impostos e seguros",
        (
            ("bank_fees", "Bank & card fees", "Tarifas e IOF"),
            ("interest_charges", "Interest charges", "Juros"),
            ("taxes", "Taxes", "Impostos"),
            ("insurance", "Insurance", "Seguros"),
        ),
    ),
    _family(
        "gifts_donations",
        "expense",
        "Gifts & donations",
        "Presentes e doações",
        (
            ("gifts", "Gifts", "Presentes"),
            ("donations", "Donations", "Doações"),
        ),
    ),
    _family(
        "income",
        "income",
        "Income",
        "Receitas",
        (
            ("salary", "Salary", "Salário"),
            ("freelance", "Freelance & services", "Trabalho autônomo"),
            ("interest_income", "Interest & yield", "Rendimentos"),
            ("cashback", "Cashback", "Cashback"),
            ("refund", "Refund", "Estorno"),
            ("received_from_person", "Received from a person", "Recebido de pessoa"),
        ),
        # A refund belongs to what was refunded; money from a person can be
        # anything. Neither is decided by a mapping.
        ambiguous=("refund", "received_from_person"),
    ),
    _family(
        "not_spending",
        "none",
        "Not spending",
        "Não é gasto",
        (
            ("own_transfer", "Transfer between your accounts", "Transferência"),
            ("card_bill_payment", "Card bill payment", "Pagamento de fatura"),
            ("investment", "Investment", "Investimento"),
            ("sent_to_person", "Sent to a person", "Enviado para pessoa"),
        ),
        ambiguous=("sent_to_person",),
    ),
)

FAMILIES_BY_KEY: Dict[str, TaxonomyFamily] = {family.key: family for family in FAMILIES}
TYPES_BY_KEY: Dict[str, TaxonomyType] = {
    type_.key: type_ for family in FAMILIES for type_ in family.types
}

# The invoice parser's keyword categories, as the closest family or type. Used
# when a row can't be read any other way.
KEYWORD_KEYS: Dict[str, str] = {
    "food": "food_drink",
    "groceries": "groceries",
    "transport": "transport",
    "fuel": "fuel",
    "health": "health",
    "subscriptions": "subscriptions",
    "shopping": "shopping",
    "travel": "travel",
    "education": "education",
    "entertainment": "entertainment",
    "home": "home",
    "utilities": "bills",
    "fees": "bank_fees",
}


def family_of(key: str) -> Optional[TaxonomyFamily]:
    """The family a type or family key belongs to."""
    if key in FAMILIES_BY_KEY:
        return FAMILIES_BY_KEY[key]
    type_ = TYPES_BY_KEY.get(key)
    return FAMILIES_BY_KEY[type_.family_key] if type_ else None


def is_known_key(key: str) -> bool:
    return key in FAMILIES_BY_KEY or key in TYPES_BY_KEY
