from datetime import date, datetime
from enum import Enum
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.domains.brokers.schemas import Broker


# Enum for account types
class AccountType(str, Enum):
    SAVINGS = "savings"
    CREDIT = "credit"
    CASH = "cash"
    INVESTMENT = "investment"
    OTHER = "other"


# Base schema with shared properties (used for input)
class AccountBase(BaseModel):
    name: str
    description: Optional[str] = None
    type: AccountType
    currency: str = "BRL"
    broker_id: UUID  # Keep broker_id for input validation
    is_active: bool = True


# Schema for creating an account with initial balance
class AccountCreateIn(AccountBase):
    balance: float = Field(default=0.0, ge=0.0)
    # Date of the opening balance. Defaults to the day the account is created;
    # set it to start tracking an existing account from a past date.
    opening_date: Optional[date] = None

    @field_validator("opening_date")
    @classmethod
    def validate_opening_date_not_in_future(cls, value: Optional[date]):
        if value is not None and value > date.today():
            raise ValueError("opening_date can't be in the future")
        return value


# Schema for updating an account. Only descriptive fields are editable: the
# balance comes from balance points, and changing currency or broker would leave
# existing transactions and credit cards inconsistent.
class AccountUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1)
    # null clears the description
    description: Optional[str] = None
    is_active: Optional[bool] = None

    @field_validator("name", "is_active")
    @classmethod
    def reject_null(cls, value):
        # These columns are NOT NULL: they can be omitted, but not cleared
        if value is None:
            raise ValueError("can't be null")
        return value


# Internal schema for database operations
class AccountWithBroker(AccountBase):
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime
    broker: Broker

    class Config:
        from_attributes = True


# Schema for API responses (excludes broker_id since we include the full broker object)
class Account(BaseModel):
    id: UUID
    name: str
    description: Optional[str] = None
    type: AccountType
    currency: str
    is_active: bool
    broker: Broker
    user_id: UUID

    class Config:
        from_attributes = True


# Simplified response schema (excludes timestamps)
class AccountWithBalance(Account):
    balance: float

    class Config:
        from_attributes = True
