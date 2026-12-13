"""Invoice text in the shapes different banks print, written for the tests.

None of them is a real invoice. Each one exercises a pattern the generic
parser must understand without knowing which bank printed it.
"""

# Textual dates ("29 SET"), card digits, "-R$" credits, cardholder subtotal
# lines, the due date only after the word "FATURA", a promotional line that
# reuses the "Total a pagar" label, and a payment of the previous invoice.
NUBANK_STYLE = (
    "Nubank\nFATURA 06 NOV 2026\nPeríodo vigente: 29 SET a 30 OUT\n"
    "Total a pagar R$ 1.000,00 R$ 2.000,00\n"
    "RESUMO DA FATURA ATUAL\nFatura anterior R$ 100,00\n"
    "Pagamento recebido -R$ 100,00\n"
    "Total a pagar R$ 95,00\n"
    "Pagamento mínimo para não ficar em atraso R$ 14,25\n1 de 3",
    "TRANSAÇÕES DE 29 SET A 30 OUT\nMario Example R$ 95,00\n"
    "29 SET •••• 1234 Earlier charge R$ 40,00\n"
    "06 OUT •••• 1234 Same legitimate charge R$ 30,00\n2 de 3",
    "TRANSAÇÕES DE 29 SET A 30 OUT\n"
    "06 OUT •••• 1234 Same legitimate charge R$ 30,00\n"
    "07 OUT Estorno Earlier charge -R$ 5,00\nPagamentos -R$ 100,00\n"
    "06 OUT Pagamento em 06 OUT -R$ 100,00\n3 de 3",
)

# Two transactions per line (two-column PDF), DD/MM dates, trailing "02/10"
# installments, unsigned purchases with "-" credits, and a section of future
# installments that must not be imported.
TWO_COLUMN_STYLE = (
    "Resumo da fatura\n"
    "Total desta fatura R$ 996,48\n"
    "Vencimento: 10/11/2026\n"
    "Pagamento mínimo R$ 149,47\n"
    "Fatura anterior R$ 980,00\n"
    "Pagamentos efetuados -R$ 980,00\n"
    "Fechamento da fatura 03/11/2026\n"
    "Lançamentos: compras e saques\n"
    "DATA ESTABELECIMENTO VALOR EM R$ DATA ESTABELECIMENTO VALOR EM R$\n"
    "05/10 UBER *TRIP 25,90 06/10 IFOOD *RESTAURANTE 45,00\n"
    "07/10 MAGAZINE LUIZA 02/10 199,90 08/10 DROGASIL 89,90\n"
    "09/10 NETFLIX.COM 55,90 12/10 POSTO IPIRANGA 250,00\n"
    "15/10 ESTORNO AMAZON -30,00 18/10 AMAZON MARKETPLACE 120,00\n"
    "20/10 PAGAMENTO EFETUADO -980,00",
    "Lançamentos: produtos e serviços\n"
    "21/10 ANUIDADE 6/12 35,00 22/10 IOF COMPRA INTERNACIONAL 4,98\n"
    "25/10 SPOTIFY 21,90 28/10 SUPERMERCADO EXTRA 178,00\n"
    "Compras parceladas - próximas faturas\n"
    "07/10 MAGAZINE LUIZA 03/10 199,90\n"
    "Total dos lançamentos atuais 996,48",
)

# Labels above their values, textual "02 out" dates, unsigned credits that
# only their section identifies, "+ R$" for a payment, "Parcela 2 de 10".
SECTIONED_STYLE = (
    "Fatura do cartão\n"
    "Vencimento Valor da fatura Pagamento mínimo\n"
    "15/11/2026 R$ 432,30 R$ 64,85\n"
    "Compras\n"
    "02 out Padaria Pão Quente R$ 18,50\n"
    "05 out Mercado Livre - Parcela 2 de 10 R$ 120,00\n"
    "11 out Smart Fit R$ 109,90\n"
    "18 out Uber Eats R$ 64,00\n"
    "19 out Cinemark R$ 60,00\n"
    "22 out Hotel Ibis R$ 89,90\n"
    "Créditos e estornos\n"
    "14 out Cinemark R$ 30,00\n"
    "Pagamentos\n"
    "03 out Pagamento on-line + R$ 500,00",
)

# US statement: MM/DD dates, "$1,234.56", payments and credits section,
# "New Balance" carrying the previous balance.
US_STYLE = (
    "ACCOUNT SUMMARY\n"
    "Previous Balance $1,050.25\n"
    "Payment, Credits -$1,080.25\n"
    "Purchases +$842.17\n"
    "Fees Charged $0.00\n"
    "Interest Charged $0.00\n"
    "New Balance $812.17\n"
    "Opening/Closing Date 09/14/26 - 10/13/26\n"
    "Payment Due Date 11/07/26\n"
    "Minimum Payment Due $40.00\n"
    "ACCOUNT ACTIVITY\n"
    "Date of Transaction Merchant Name or Transaction Description $ Amount\n"
    "PAYMENTS AND OTHER CREDITS\n"
    "09/20 Payment Thank You-Mobile -1,050.25\n"
    "09/28 AMAZON.COM REFUND -30.00\n"
    "PURCHASE\n"
    "09/15 UBER *TRIP HELP.UBER.COM 18.45\n"
    "09/18 WHOLE FOODS MARKET #10234 112.30\n"
    "09/22 SHELL OIL 57444 45.00\n"
    "09/30 NETFLIX.COM 15.49\n"
    "10/02 STARBUCKS STORE 1234 6.75\n"
    "10/05 DELTA AIR LINES 512.18\n"
    "10/09 CVS/PHARMACY #1234 22.00\n"
    "10/12 TRADER JOE S #552 110.00",
)

# Amounts printed on their own line: the rules cannot pair them with rows.
AMOUNTS_BELOW_STYLE = (
    "Fatura Banco Exemplo\n"
    "Vencimento 10/12/2026\n"
    "Total da fatura R$ 150,00\n"
    "Data Descrição\n"
    "03/11 Livraria Leitura\n"
    "R$ 100,00\n"
    "07/11 Restaurante Bom Prato\n"
    "R$ 50,00",
)
