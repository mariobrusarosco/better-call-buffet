"""Deprecated AI client factory and interface.

Keep this module for existing bank statement and credit card invoice parsing
flows while newer AI client implementations evolve separately.
"""
from typing import Dict, Any, List, Optional, Union, cast
import structlog

from .base import BaseAIProvider
from .providers import OpenAIProvider, OllamaProvider
from .models.requests import FinancialParsingRequest
from .models.responses import (
    CategoryRecommendationResponse,
    CategoryRecommendations,
    FinancialParsingResponse,
    RowReadings,
    RowUnderstandingResponse,
)


logger = structlog.get_logger(__name__)

# Multi-page invoices run well past the default 12k characters; a truncated
# invoice silently loses its last pages. ~200k characters fit current models.
INVOICE_MAX_TEXT_LENGTH = 200_000


class DeprecatedAIClient:
    def __init__(self, provider: str, config: Dict[str, Any]):
        self.provider_name = provider
        self.config = config
        self._provider = self._create_provider(provider, config)
    
    def _create_provider(self, provider: str, config: Dict[str, Any]) -> BaseAIProvider:
        providers = {
            "openai": OpenAIProvider,
            "ollama": OllamaProvider
        }
        
        if provider not in providers:
            raise ValueError(f"Unsupported AI provider: {provider}. Available: {list(providers.keys())}")
        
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
            logger.error("AI health check failed", error=str(e), provider=self.provider_name)
            return False
    
    # ============================================================================
    # SPECIALIZED AI OPERATIONS - NO SHARED LOGIC
    # ============================================================================
    
    async def parse_bank_statement(
        self,
        text: str,
        language: str = "pt",
        model: Optional[str] = None,
        temperature: float = 0.3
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
            language=language
        )
        
        try:
            response = await self._provider.parse_bank_statement(request)
            return response
            
        except Exception as e:
            logger.error(
                "Bank statement parsing failed",
                provider=self.provider_name,
                model=request.model,
                error=str(e)
            )
            return FinancialParsingResponse(
                provider=self.provider_name,
                model=request.model,
                success=False,
                error=str(e)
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
                error=str(e)
            )
            return FinancialParsingResponse(
                provider=self.provider_name,
                model=request.model,
                success=False,
                error=str(e)
            )
    
    
    async def understand_rows(
        self, rows: List[str], type_list: str, model: Optional[str] = None
    ) -> RowUnderstandingResponse:
        """Read cleaned bank texts into vendor names and types from the list."""
        from app.domains.classification.ai_prompts import get_row_understanding_prompt

        model_name = model or str(self.config.get("model") or "")
        try:
            answer = await self._structured_rows(
                get_row_understanding_prompt(type_list), rows, RowReadings, model_name
            )
            return RowUnderstandingResponse(
                provider=self.provider_name,
                model=model_name,
                success=True,
                readings=cast(RowReadings, answer).rows,
            )
        except Exception as e:
            logger.error("Row understanding failed", error=str(e))
            return RowUnderstandingResponse(
                provider=self.provider_name, model=model_name, success=False, error=str(e)
            )

    async def recommend_categories(
        self,
        rows: List[str],
        categories: List[str],
        model: Optional[str] = None,
    ) -> CategoryRecommendationResponse:
        """Recommend a category for each row: one of the user's, or a new one."""
        from app.domains.classification.ai_prompts import (
            get_category_recommendation_prompt,
        )

        model_name = model or str(self.config.get("model") or "")
        try:
            answer = await self._structured_rows(
                get_category_recommendation_prompt(categories),
                rows,
                CategoryRecommendations,
                model_name,
            )
            return CategoryRecommendationResponse(
                provider=self.provider_name,
                model=model_name,
                success=True,
                recommendations=cast(CategoryRecommendations, answer).rows,
            )
        except Exception as e:
            logger.error("Category recommendation failed", error=str(e))
            return CategoryRecommendationResponse(
                provider=self.provider_name, model=model_name, success=False, error=str(e)
            )

    async def _structured_rows(
        self, system_prompt: str, rows: List[str], schema: Any, model: str
    ) -> Any:
        # Both providers implement it; BaseAIProvider does not declare it.
        # Temperature 0: the same rows should always read the same way.
        structured_rows = getattr(self._provider, "structured_rows")
        return await structured_rows(system_prompt, rows, schema, model, 0.0)

    # Provider-specific methods
    def get_provider_info(self) -> Dict[str, Any]:
        return {
            "provider": self.provider_name,
            "config": self.config
        }
    
