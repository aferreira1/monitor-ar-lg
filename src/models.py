from dataclasses import dataclass, field
from typing import List, Optional


@dataclass(frozen=True)
class ProductConfig:
    id: str
    room: str
    label: str
    btus: int
    good_price: float
    super_deal: float
    min_valid_price: float
    max_valid_price: float
    required_any_keywords: List[str]
    required_cycle_keywords: List[str]
    forbidden_keywords: List[str]
    webcontinental_slugs: List[str] = field(default_factory=list)
    webcontinental_queries: List[str] = field(default_factory=list)
    buscape_urls: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class Offer:
    product_id: str
    store: str
    title: str
    spot_price: float
    installment_price: Optional[float]
    url: str
    source: str
    is_direct_seller: bool = True


@dataclass
class EvaluationResult:
    product: ProductConfig
    status: str  # "SUPER_OFERTA" | "BOM_PRECO" | "ACIMA_DA_META" | "SEM_ESTOQUE"
    best_overall: Optional[Offer]
    best_webcontinental: Optional[Offer]
    best_lg_store: Optional[Offer]
    all_offers: List[Offer]
    should_alert: bool = False
    alert_reason: str = ""
