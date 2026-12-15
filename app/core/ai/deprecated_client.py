"""Deprecated AI client factory and interface.

Keep this module for existing bank statement and credit card invoice parsing
flows while newer AI client implementations evolve separately.
"""

from typing import Any, Dict, List, Optional, Tuple, Union, cast

import structlog

from .base import BaseAIProvider
from .models.requests import FinancialParsingRequest
from .models.responses import (
    FinancialParsingResponse,
    InstallmentMatches,
    InstallmentMatchResponse,
    RowClassificationResponse,
    RowClassifications,
    TokenUsage,
)
from .providers import OllamaProvider, OpenAIProvider

logger = structlog.get_logger(__name__)

# Multi-page invoices run well past the default 12k characters; a truncated
# invoice silently loses its last pages. ~200k characters fit current models.
INVOICE_MAX_TEXT_LENGTH = 200_000
# A whole import with its similar saved rows: a reasoning model needs minutes
CLASSIFICATION_TIMEOUT = 300


class DeprecatedAIClient:
    def __init__(self, provider: str, config: Dict[str, Any]):
        self.provider_name = provider
        self.config = config
        self._provider = self._create_provider(provider, config)

    def _create_provider(self, provider: str, config: Dict[str, Any]) -> BaseAIProvider:
        providers = {"openai": OpenAIProvider, "ollama": OllamaProvider}

        if provider not in providers:
            raise ValueError(
                f"Unsupported AI provider: {provider}. Available: {list(providers.keys())}"
            )

        return providers[provider](config)

    @classmethod
    def from_config(cls, ai_config: Dict[str, Any]) -> "DeprecatedAIClient":
        provider = ai_config.get("provider", "openai")
        return cls(provider, ai_config)

    async def health_check(self) -> bool:
        """Check if AI provider is available and healthy"""
        try:
            return await self._provider.health_check()
        except Exception as e:
            logger.error(
                "AI health check failed", error=str(e), provider=self.provider_name
            )
            return False

    # ============================================================================
    # SPECIALIZED AI OPERATIONS - NO SHARED LOGIC
    # ============================================================================

    async def parse_bank_statement(
        self,
        text: str,
        language: str = "pt",
        model: Optional[str] = None,
        temperature: float = 0.3,
    ) -> FinancialParsingResponse:
        """
        Parse BANK ACCOUNT STATEMENT into structured data.

        ONLY for bank statements - NOT for credit card invoices.
        """

        request = FinancialParsingRequest(
            provider=self.provider_name,
            model=model or self.config.get("model"),
            temperature=temperature,
            text=text,
            document_type="statement",  # Hardcoded for bank statements
            language=language,
        )

        try:
            response = await self._provider.parse_bank_statement(request)
            return response

        except Exception as e:
            logger.error(
                "Bank statement parsing failed",
                provider=self.provider_name,
                model=request.model,
                error=str(e),
            )
            return FinancialParsingResponse(
                provider=self.provider_name,
                model=request.model,
                success=False,
                error=str(e),
            )

    async def parse_credit_card_invoice(
        self,
        text: str,
        language: str = "pt",
        model: Optional[str] = None,
        temperature: float = 0.3,
        categories: Optional[List[str]] = None,
        max_text_length: int = INVOICE_MAX_TEXT_LENGTH,
    ) -> FinancialParsingResponse:
        """
        Parse CREDIT CARD INVOICE into structured data.

        ONLY for credit card invoices - NOT for bank statements.
        `categories` are the user's own category names, offered as suggestions.
        """

        request = FinancialParsingRequest(
            provider=self.provider_name,
            model=model or self.config.get("model"),
            temperature=temperature,
            text=text,
            document_type="invoice",  # Hardcoded for invoices
            language=language,
            categories=categories or [],
            max_text_length=max_text_length,
        )

        try:
            response = await self._provider.parse_credit_card_invoice(request)
            return response

        except Exception as e:
            logger.error(
                "Credit card invoice parsing failed",
                provider=self.provider_name,
                model=request.model,
                error=str(e),
            )
            return FinancialParsingResponse(
                provider=self.provider_name,
                model=request.model,
                success=False,
                error=str(e),
            )

    async def classify_rows(
        self,
        rows: List[str],
        context: str,
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
    ) -> RowClassificationResponse:
        """Vendor and category for every row of an import, in one call.

        `rows` are JSON rows, each with the user's most similar saved
        transactions; `context` lists the user's categories, vendors and cards.
        `reasoning_effort`: None leaves the model's default.
        """
        from app.domains.classification.ai_prompts import get_classification_prompt

        model_name = model or str(self.config.get("model") or "")
        try:
            answer, usage = await self._structured_rows(
                get_classification_prompt(context),
                rows,
                RowClassifications,
                model_name,
                timeout=CLASSIFICATION_TIMEOUT,
                reasoning_effort=reasoning_effort,
            )
            logger.info(
                "Import classified",
                model=model_name,
                rows=len(rows),
                reasoning_effort=reasoning_effort,
                **(usage.model_dump() if usage else {}),
            )
            return RowClassificationResponse(
                provider=self.provider_name,
                model=model_name,
                success=True,
                rows=cast(RowClassifications, answer).rows,
                usage=usage,
            )
        except Exception as e:
            logger.error("Import classification failed", error=str(e))
            return RowClassificationResponse(
                provider=self.provider_name,
                model=model_name,
                success=False,
                error=str(e),
            )

    async def match_installments(
        self,
        rows: List[str],
        context: str,
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
    ) -> InstallmentMatchResponse:
        """The import rows that pay an installment, and the plan each pays.

        `rows` are JSON rows; `context` lists the user's open installment plans.
        """
        from app.domains.classification.ai_prompts import get_installment_prompt

        model_name = model or str(self.config.get("model") or "")
        try:
            answer, usage = await self._structured_rows(
                get_installment_prompt(context),
                rows,
                InstallmentMatches,
                model_name,
                timeout=CLASSIFICATION_TIMEOUT,
                reasoning_effort=reasoning_effort,
            )
            logger.info(
                "Installments matched",
                model=model_name,
                rows=len(rows),
                reasoning_effort=reasoning_effort,
                **(usage.model_dump() if usage else {}),
            )
            return InstallmentMatchResponse(
                provider=self.provider_name,
                model=model_name,
                success=True,
                rows=cast(InstallmentMatches, answer).rows,
                usage=usage,
            )
        except Exception as e:
            logger.error("Installment matching failed", error=str(e))
            return InstallmentMatchResponse(
                provider=self.provider_name,
                model=model_name,
                success=False,
                error=str(e),
            )

    async def embed(self, texts: List[str], model: str) -> List[List[float]]:
        """One embedding per text, in order. Raises on failure."""
        # Only OpenAI embeds; BaseAIProvider does not declare it.
        embed = getattr(self._provider, "embed")
        return cast(List[List[float]], await embed(texts, model))

    async def _structured_rows(
        self,
        system_prompt: str,
        rows: List[str],
        schema: Any,
        model: str,
        timeout: float = 60,
        reasoning_effort: Optional[str] = None,
    ) -> Tuple[Any, Optional[TokenUsage]]:
        # Both providers implement it; BaseAIProvider does not declare it.
        # Temperature 0: the same rows should always read the same way (models
        # that refuse it run at their default).
        structured_rows = getattr(self._provider, "structured_rows")
        return await structured_rows(
            system_prompt,
            rows,
            schema,
            model,
            0.0,
            timeout=timeout,
            reasoning_effort=reasoning_effort,
        )

    # Provider-specific methods
    def get_provider_info(self) -> Dict[str, Any]:
        return {"provider": self.provider_name, "config": self.config}
