"""What a price means: its currency and whether it already contains VAT. Both are settings."""

from typing import Any

from sqlalchemy.orm import Session

from core.config import MissingSettingError
from core.logistics_models import BusinessSetting


def price_terms(session: Session) -> dict[str, Any]:
    row = session.get(BusinessSetting, 1)
    if row is None:
        raise MissingSettingError("The business_settings row is missing")
    return {"currency": row.currency, "prices_include_tax": row.prices_include_tax}
