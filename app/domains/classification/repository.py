from typing import List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.domains.classification.models import CategoryTypeMapping


class ClassificationRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_mappings(self, user_id: UUID) -> List[CategoryTypeMapping]:
        return (
            self.db.query(CategoryTypeMapping)
            .filter(CategoryTypeMapping.user_id == user_id)
            .order_by(CategoryTypeMapping.taxonomy_key)
            .all()
        )

    def get_mapping(
        self, user_id: UUID, taxonomy_key: str
    ) -> Optional[CategoryTypeMapping]:
        return self.db.get(CategoryTypeMapping, (user_id, taxonomy_key))
