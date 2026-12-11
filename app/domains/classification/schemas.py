from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel


class TypeResponse(BaseModel):
    key: str
    label_en: str
    label_pt: str
    ambiguous: bool


class FamilyResponse(BaseModel):
    key: str
    kind: Literal["expense", "income", "none"]
    label_en: str
    label_pt: str
    types: List[TypeResponse]


class TaxonomyResponse(BaseModel):
    version: int
    families: List[FamilyResponse]


class MappingResponse(BaseModel):
    taxonomy_key: str
    category_id: UUID

    class Config:
        from_attributes = True


class MappingsResponse(BaseModel):
    mappings: List[MappingResponse]


class MappingUpdate(BaseModel):
    # null removes the mapping
    category_id: Optional[UUID] = None


class StarterCategoryPreview(BaseModel):
    name: str
    taxonomy_keys: List[str]


class StarterGroupPreview(BaseModel):
    name: str
    kind: Literal["expense", "income"]
    categories: List[StarterCategoryPreview]


class StarterSetResponse(BaseModel):
    groups: List[StarterGroupPreview]
