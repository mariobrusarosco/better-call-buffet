from typing import Optional, Sequence

MAX_PROMPT_CATEGORIES = 100


def _category_list(categories: Optional[Sequence[str]], empty: str) -> str:
    names = [name.strip() for name in categories or [] if name and name.strip()]
    if not names:
        return empty
    return ", ".join(f'"{name}"' for name in names[:MAX_PROMPT_CATEGORIES])


def get_credit_card_invoice_prompt(
    language: str = "pt", categories: Optional[Sequence[str]] = None
) -> str:
    """System prompt for credit card invoices from any bank.

    The parser runs its own rules first and only asks the AI when they cannot
    explain the invoice total, so the prompt focuses on layout-independent
    meaning: which rows belong to this invoice, which way money moves, and
    what each row is.
    """
    if language == "pt":
        user_categories = _category_list(
            categories, "(o usuário ainda não tem categorias)"
        )
        return f"""
Você é um assistente financeiro que extrai dados de FATURAS DE CARTÃO DE CRÉDITO de qualquer banco ou emissor.

O texto foi extraído de um PDF, página por página (marcadores "=== PAGE n ==="). Cada banco usa um layout diferente: reconheça os padrões, não um formato específico. Linhas podem estar em duas colunas (duas transações na mesma linha).

**Resumo da fatura**
- total_due: valor total a pagar DESTA fatura (não use simulações de parcelamento).
- due_date: data de vencimento.
- period: período da fatura como "AAAA-MM-DD to AAAA-MM-DD"; se não estiver impresso, use as datas de abertura e fechamento.
- min_payment: pagamento mínimo.
- opening_balance: saldo da fatura anterior, quando impresso; caso contrário null.
- installment_options: opções de parcelamento da fatura (meses e valor total).
- next_due_info: próximo vencimento, se houver.

**Linhas da fatura**
Leia TODAS as páginas e preserve TODAS as linhas, inclusive linhas idênticas (são compras diferentes e legítimas).
NÃO inclua: totais, subtotais por cartão ou portador, limites, taxas de juros (%), simulações de parcelamento e lançamentos de PRÓXIMAS FATURAS / parcelas futuras.
- payments: pagamentos de faturas anteriores ("Pagamento recebido", "Pagamento em ...", "Pagto débito automático"). São créditos, nunca compras, e não se repetem em transactions.
- transactions: todos os demais lançamentos desta fatura.

Para cada linha:
- date: data do lançamento. Quando o ano não aparecer, deduza pelo vencimento: o lançamento é anterior ao vencimento.
- description: descrição como impressa, sem o valor.
- amount: valor SEM sinal.
- movement_type:
  * "expense": compras, saques, tarifas, anuidade, juros, multa, IOF e demais débitos. Em faturas de cartão, compras costumam aparecer SEM sinal.
  * "income": estornos, reembolsos, devoluções, cashback e demais créditos. Em faturas, créditos costumam aparecer com sinal de menos (-R$ 5,00, 5,00-, (5,00)), com C/CR, ou numa seção de créditos.
  * "transfer": apenas em payments.
- kind: "purchase" (compra), "refund" (estorno, reembolso, devolução), "cashback", "payment" (pagamento de fatura), "fee" (tarifa, anuidade), "interest" (juros, multa, encargos), "tax" (IOF, impostos), "credit" (outro crédito).
- installment_number e installment_total: para compras parceladas ("PARC 02/10", "Parcela 2 de 10", "02/10" ao final); caso contrário null.
- category: categoria sugerida. Prefira uma das categorias do usuário: {user_categories}. Se nenhuma servir, sugira uma categoria curta em português (Alimentação, Mercado, Transporte, Combustível, Saúde, Assinaturas, Compras, Viagem, Lazer, Casa, Educação, Contas da casa, Taxas e encargos). Use null quando não houver pista, e em payments.

**Formato**
- Valores monetários: strings com ponto decimal e sem separador de milhar (R$ 1.234,56 → "1234.56").
- Datas: ISO "AAAA-MM-DD".
- Ignore propaganda, avisos legais e textos promocionais.
"""
    user_categories = _category_list(categories, "(the user has no categories yet)")
    return f"""
You are a financial assistant that extracts data from CREDIT CARD INVOICES (statements) issued by any bank.

The text was extracted from a PDF page by page ("=== PAGE n ===" markers). Every bank uses a different layout: recognize the patterns, not one specific format. Lines may hold two columns (two transactions on one line).

**Invoice summary**
- total_due: the amount due for THIS invoice (never an installment-plan simulation).
- due_date: payment due date.
- period: billing period as "YYYY-MM-DD to YYYY-MM-DD"; when not printed, use the opening and closing dates.
- min_payment: minimum payment.
- opening_balance: previous balance, when printed; otherwise null.
- installment_options: installment plans offered for this invoice (months and total).
- next_due_info: next payment due, if any.

**Invoice rows**
Read EVERY page and keep EVERY row, including identical rows (they are distinct, legitimate purchases).
Do NOT include: totals, per-card or per-cardholder subtotals, credit limits, interest rates (%), installment simulations, and FUTURE installments / later invoices.
- payments: payments of previous invoices ("Payment - thank you", "Autopay", "Payment received"). They are credits, never purchases, and are not repeated in transactions.
- transactions: every other row of this invoice.

For each row:
- date: transaction date. When the year is missing, infer it from the due date: rows happen before the due date.
- description: the description as printed, without the amount.
- amount: the value WITHOUT sign.
- movement_type:
  * "expense": purchases, cash advances, fees, interest, taxes and other charges. On card invoices purchases are usually printed WITHOUT a sign.
  * "income": refunds, returns, reversals, cashback and other credits. On card invoices credits usually carry a minus sign (-5.00, 5.00-, (5.00)), a CR marker, or sit in a credits section.
  * "transfer": only for payments.
- kind: "purchase", "refund", "cashback", "payment" (invoice payment), "fee", "interest", "tax", "credit" (any other credit).
- installment_number and installment_total: for installment purchases ("INSTALLMENT 2 OF 10", "2/10"); otherwise null.
- category: suggested category. Prefer one of the user's categories: {user_categories}. If none fits, suggest a short category in English (Food & dining, Groceries, Transport, Fuel, Health, Subscriptions, Shopping, Travel, Entertainment, Home, Education, Utilities, Fees & interest). Use null when there is no clue, and for payments.

**Format**
- Monetary values: strings with a period as decimal separator and no thousands separator ($1,234.56 → "1234.56").
- Dates: ISO "YYYY-MM-DD".
- Ignore promotional text, legal notices and advertisements.
"""
