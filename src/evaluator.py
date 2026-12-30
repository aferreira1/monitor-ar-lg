import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.collectors import normalize_text
from src.models import EvaluationResult, Offer, ProductConfig


def classify_price(product: ProductConfig, best_offer: Optional[Offer]) -> str:
    """Classifica o menor preço atual nas faixas definidas para compra."""
    if best_offer is None:
        return "SEM_ESTOQUE"
    if best_offer.spot_price <= product.super_deal:
        return "SUPER_OFERTA"
    if best_offer.spot_price <= product.good_price:
        return "BOM_PRECO"
    return "ACIMA_DA_META"


def evaluate_product(
    product: ProductConfig,
    offers: List[Offer],
    previous_state: Dict[str, Any],
    min_further_drop: float = 30.0,
) -> EvaluationResult:
    """
    Avalia as ofertas coletadas, destaca o menor preço geral, WebContinental e Loja LG,
    e aplica deduplicação anti-spam para só alertar em novas oportunidades reais.
    """
    sorted_offers = sorted(offers, key=lambda o: o.spot_price)
    best_overall = sorted_offers[0] if sorted_offers else None

    wc_candidates = [
        o for o in sorted_offers if "webcontinental" in normalize_text(o.store)
    ]
    best_wc = wc_candidates[0] if wc_candidates else None

    lg_candidates = [
        o
        for o in sorted_offers
        if "loja online lg" in normalize_text(o.store)
        or "lg.com" in normalize_text(o.url)
    ]
    best_lg = lg_candidates[0] if lg_candidates else None

    status = classify_price(product, best_overall)
    should_alert = False
    reason = ""

    prev_prod = (previous_state.get("products") or {}).get(product.id) or {}
    last_alerted_price = prev_prod.get("last_alerted_price")
    last_alerted_status = prev_prod.get("last_alerted_status")

    if best_overall and status in ("SUPER_OFERTA", "BOM_PRECO"):
        if last_alerted_price is None:
            should_alert = True
            reason = (
                f"Atingiu {status} por R$ {best_overall.spot_price:,.2f} "
                f"na loja {best_overall.store}"
            )
        elif status == "SUPER_OFERTA" and last_alerted_status != "SUPER_OFERTA":
            should_alert = True
            reason = (
                f"Entrou em SUPER OFERTA (R$ {best_overall.spot_price:,.2f} "
                f"<= R$ {product.super_deal:,.2f})"
            )
        elif best_overall.spot_price <= (float(last_alerted_price) - min_further_drop):
            drop = float(last_alerted_price) - best_overall.spot_price
            should_alert = True
            reason = (
                f"Caiu mais R$ {drop:,.2f} desde o último alerta "
                f"(novo mínimo: R$ {best_overall.spot_price:,.2f})"
            )

    return EvaluationResult(
        product=product,
        status=status,
        best_overall=best_overall,
        best_webcontinental=best_wc,
        best_lg_store=best_lg,
        all_offers=sorted_offers,
        should_alert=should_alert,
        alert_reason=reason,
    )


def load_state(state_path: Path) -> Dict[str, Any]:
    if not state_path.exists():
        return {"products": {}}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"products": {}}


def save_state_and_history(
    results: List[EvaluationResult],
    previous_state: Dict[str, Any],
    state_path: Path,
    history_csv_path: Path,
    email_sent: bool,
    timestamp_iso: Optional[str] = None,
) -> Dict[str, Any]:
    """Atualiza o estado anti-spam e registra uma linha no histórico CSV."""
    now_iso = timestamp_iso or datetime.now(timezone.utc).isoformat(timespec="seconds")
    state_products: Dict[str, Any] = dict(previous_state.get("products") or {})

    state_path.parent.mkdir(parents=True, exist_ok=True)
    history_csv_path.parent.mkdir(parents=True, exist_ok=True)

    csv_exists = history_csv_path.exists() and history_csv_path.stat().st_size > 0
    with history_csv_path.open("a", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        if not csv_exists:
            writer.writerow(
                [
                    "timestamp_utc",
                    "product_id",
                    "btus",
                    "status",
                    "best_price",
                    "best_store",
                    "webcontinental_price",
                    "lg_official_price",
                    "alert_sent",
                ]
            )

        for res in results:
            prev_entry = dict(state_products.get(res.product.id) or {})
            best_price = res.best_overall.spot_price if res.best_overall else None
            best_store = res.best_overall.store if res.best_overall else ""
            wc_price = (
                res.best_webcontinental.spot_price if res.best_webcontinental else None
            )
            lg_price = res.best_lg_store.spot_price if res.best_lg_store else None

            # Se o preço voltou a subir acima da meta, rearma o gatilho para futura queda
            if res.status == "ACIMA_DA_META":
                prev_entry["last_alerted_price"] = None
                prev_entry["last_alerted_status"] = None
            elif email_sent and res.should_alert and best_price is not None:
                prev_entry["last_alerted_price"] = best_price
                prev_entry["last_alerted_status"] = res.status
                prev_entry["last_alerted_at"] = now_iso

            prev_entry["latest_checked_at"] = now_iso
            prev_entry["latest_best_price"] = best_price
            prev_entry["latest_best_store"] = best_store
            prev_entry["latest_webcontinental_price"] = wc_price
            prev_entry["latest_status"] = res.status
            state_products[res.product.id] = prev_entry

            writer.writerow(
                [
                    now_iso,
                    res.product.id,
                    res.product.btus,
                    res.status,
                    f"{best_price:.2f}" if best_price is not None else "",
                    best_store,
                    f"{wc_price:.2f}" if wc_price is not None else "",
                    f"{lg_price:.2f}" if lg_price is not None else "",
                    "true" if (email_sent and res.should_alert) else "false",
                ]
            )

    new_state = {
        "updated_at_utc": now_iso,
        "products": state_products,
    }
    state_path.write_text(
        json.dumps(new_state, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return new_state
