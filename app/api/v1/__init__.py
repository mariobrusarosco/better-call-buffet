from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.domains.accounts.router import router as accounts_router
from app.domains.balance_points.router import router as balance_points_router
from app.domains.brokers.router import router as brokers_router
from app.domains.budgets.router import router as budgets_router
from app.domains.categories.router import router as categories_router
from app.domains.classification.router import router as classification_router
from app.domains.credit_cards.router import router as credit_cards_router
from app.domains.data_transfer.router import router as data_transfer_router
from app.domains.forecast.router import router as forecast_router
from app.domains.installments.router import router as installments_router
from app.domains.investments.router import router as investments_router
from app.domains.invoices.router import router as invoices_router
from app.domains.net_worth.router import router as net_worth_router
from app.domains.spending.router import router as spending_router
from app.domains.statements.router import router as statements_router
from app.domains.subscriptions.router import router as subscriptions_router
from app.domains.transactions.router import router as transactions_router
from app.domains.users.router import router as users_router
from app.domains.vendors.router import router as vendors_router

api_router = APIRouter(prefix="/api/v1")

# Authentication routes (no auth required)
api_router.include_router(auth_router, prefix="/auth", tags=["authentication"])

# User management routes
api_router.include_router(users_router, prefix="/users", tags=["users"])

# Protected routes
api_router.include_router(accounts_router, prefix="/accounts", tags=["accounts"])
api_router.include_router(
    balance_points_router, prefix="/balance_points", tags=["balance_points"]
)
api_router.include_router(invoices_router, prefix="/invoices", tags=["invoices"])
api_router.include_router(brokers_router, prefix="/brokers", tags=["brokers"])
api_router.include_router(
    credit_cards_router, prefix="/credit_cards", tags=["credit_cards"]
)
api_router.include_router(statements_router, prefix="/statements", tags=["statements"])
api_router.include_router(
    transactions_router, prefix="/transactions", tags=["transactions"]
)
api_router.include_router(vendors_router, prefix="/vendors", tags=["vendors"])
api_router.include_router(categories_router, prefix="/categories", tags=["categories"])
api_router.include_router(
    classification_router, prefix="/classification", tags=["classification"]
)
api_router.include_router(spending_router, prefix="/spending", tags=["spending"])
api_router.include_router(budgets_router, prefix="/budgets", tags=["budgets"])
api_router.include_router(
    subscriptions_router, prefix="/subscriptions", tags=["subscriptions"]
)
api_router.include_router(
    installments_router, prefix="/installments", tags=["installments"]
)
api_router.include_router(forecast_router, prefix="/forecast", tags=["forecast"])
api_router.include_router(
    investments_router, prefix="/investments", tags=["investments"]
)
api_router.include_router(net_worth_router, prefix="/net_worth", tags=["net_worth"])
api_router.include_router(
    data_transfer_router, prefix="/data_transfer", tags=["data_transfer"]
)
