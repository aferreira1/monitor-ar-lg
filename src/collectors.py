import json
import logging
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from src.models import Offer, ProductConfig

LOGGER = logging.getLogger("monitor_ar.collectors")

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8",
}


def normalize_text(text: str) -> str:
    """Remove acentos e converte para minúsculas para validação segura."""
    normalized = unicodedata.normalize("NFKD", text or "")
    ascii_text = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return ascii_text.lower()


def http_get_text(
    url: str,
    timeout: int = 20,
    retries: int = 3,
    backoff_seconds: float = 1.5,
) -> str:
    """Executa GET HTTP com timeout e retry exponencial para falhas transitórias."""
    last_exc: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "ignore")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_exc = exc
            LOGGER.warning(
                "Tentativa %d/%d falhou para %s: %s", attempt, retries, url, exc
            )
            if attempt < retries:
                time.sleep(backoff_seconds * attempt)
    raise RuntimeError(f"Falha ao consultar {url}: {last_exc}")


def is_valid_offer_candidate(
    product: ProductConfig,
    title: str,
    price: float,
    extra_context: str = "",
    require_cycle_in_item: bool = True,
) -> bool:
    """
    Valida se o item pertence à capacidade correta, é Quente/Frio (220V),
    não contém termos proibidos (ex.: Só Frio / S3-Q / acessórios) e está
    dentro da faixa de preço plausível.
    """
    if price < product.min_valid_price or price > product.max_valid_price:
        return False

    combined = normalize_text(f"{title} {extra_context}")
    if "lg" not in combined:
        return False

    for forbidden in product.forbidden_keywords:
        if normalize_text(forbidden) in combined:
            return False

    if product.required_any_keywords:
        if not any(
            normalize_text(kw) in combined for kw in product.required_any_keywords
        ):
            return False

    if require_cycle_in_item and product.required_cycle_keywords:
        has_cycle_kw = any(
            normalize_text(kw) in combined for kw in product.required_cycle_keywords
        )
        has_warm_sku = any(code in combined for code in ("s3-w", "s3nw", "s3uw", "s4-w", "s4nw"))
        if not (has_cycle_kw or has_warm_sku):
            return False

    return True


def extract_vtex_offer(
    product: ProductConfig, item_payload: Dict[str, Any]
) -> Optional[Offer]:
    """Extrai preço Pix (à vista), preço parcelado e estoque de um item VTEX da WebContinental."""
    title = str(item_payload.get("productName") or "").strip()
    link = str(item_payload.get("link") or "").strip()
    if link.startswith("/"):
        link = f"https://www.webcontinental.com.br{link}"

    # Extrair especificações relevantes (ex.: Ciclo Quente e Frio, Voltagem)
    specs_parts: List[str] = [
        str(item_payload.get("productReference") or ""),
        link,
    ]
    for spec_key in ("Ciclo", "Voltagem", "Capacidade", "Modelo"):
        val = item_payload.get(spec_key)
        if isinstance(val, list):
            specs_parts.extend(str(x) for x in val)
        elif val:
            specs_parts.append(str(val))
    extra_context = " ".join(specs_parts)

    items = item_payload.get("items") or []
    if not items:
        return None

    best_spot: Optional[float] = None
    best_card: Optional[float] = None
    is_direct = True

    for sku in items:
        sku_name = str(sku.get("nameComplete") or sku.get("name") or "")
        sellers = sku.get("sellers") or []
        for seller in sellers:
            comm = seller.get("commertialOffer") or {}
            avail = int(comm.get("AvailableQuantity") or 0)
            if avail <= 0:
                continue

            card_price = float(comm.get("Price") or 0.0)
            if card_price <= 0:
                continue

            spot_price = card_price
            for inst in comm.get("Installments") or []:
                if int(inst.get("NumberOfInstallments") or 0) == 1:
                    val = float(inst.get("Value") or 0.0)
                    if 0 < val < spot_price:
                        spot_price = val

            if not is_valid_offer_candidate(
                product,
                title=f"{title} {sku_name}",
                price=spot_price,
                extra_context=extra_context,
                require_cycle_in_item=True,
            ):
                continue

            seller_id = str(seller.get("sellerId") or "1")
            seller_direct = seller_id == "1" or "/010101" in link or "-010101" in link

            if best_spot is None or spot_price < best_spot:
                best_spot = round(spot_price, 2)
                best_card = round(card_price, 2)
                is_direct = seller_direct

    if best_spot is None:
        return None

    store_label = (
        "WebContinental (Estoque Próprio)"
        if is_direct
        else "WebContinental (Marketplace)"
    )
    return Offer(
        product_id=product.id,
        store=store_label,
        title=title,
        spot_price=best_spot,
        installment_price=best_card,
        url=link,
        source="webcontinental_vtex",
        is_direct_seller=is_direct,
    )


def collect_webcontinental_offers(
    product: ProductConfig,
    fetcher: Callable[[str], str] = http_get_text,
) -> List[Offer]:
    """Consulta SKUs monitorados e busca dinâmica no catálogo VTEX da WebContinental."""
    offers_by_url: Dict[str, Offer] = {}

    for slug in product.webcontinental_slugs:
        api_url = f"https://www.webcontinental.com.br/api/catalog_system/pub/products/search/{slug}/p"
        try:
            raw = fetcher(api_url)
            payload = json.loads(raw)
            if isinstance(payload, list):
                for entry in payload:
                    offer = extract_vtex_offer(product, entry)
                    if offer:
                        offers_by_url[offer.url] = offer
        except Exception as exc:
            LOGGER.warning("Erro ao consultar SKU WebContinental (%s): %s", slug, exc)

    for query in product.webcontinental_queries:
        encoded = urllib.parse.quote(query)
        api_url = f"https://www.webcontinental.com.br/api/catalog_system/pub/products/search?ft={encoded}"
        try:
            raw = fetcher(api_url)
            payload = json.loads(raw)
            if isinstance(payload, list):
                for entry in payload:
                    offer = extract_vtex_offer(product, entry)
                    if offer and (
                        offer.url not in offers_by_url
                        or offer.spot_price < offers_by_url[offer.url].spot_price
                    ):
                        offers_by_url[offer.url] = offer
        except Exception as exc:
            LOGGER.warning("Erro na busca VTEX WebContinental (%s): %s", query, exc)

    return sorted(offers_by_url.values(), key=lambda o: o.spot_price)


def parse_buscape_html_offers(product: ProductConfig, html: str, page_url: str) -> List[Offer]:
    """Extrai ofertas multi-lojas (WebContinental, Loja Online LG, Fast Shop, etc.) do JSON-LD do Buscapé."""
    offers: List[Offer] = []
    ld_blocks = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.S | re.I,
    )

    for block in ld_blocks:
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue

        graph = data.get("@graph") if isinstance(data, dict) else None
        nodes = graph if isinstance(graph, list) else [data]

        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "Product":
                continue

            canonical_name = str(node.get("name") or "")
            # A ficha principal do Buscapé precisa ser comprovadamente Quente/Frio
            if not any(
                normalize_text(kw) in normalize_text(canonical_name)
                for kw in product.required_cycle_keywords
            ):
                continue

            agg = node.get("offers")
            if not isinstance(agg, dict):
                continue

            raw_offers = agg.get("offers")
            if not isinstance(raw_offers, list):
                continue

            for raw_offer in raw_offers:
                if not isinstance(raw_offer, dict):
                    continue
                store_name = str(raw_offer.get("offeredBy") or "Loja Parceira").strip()
                offer_title = str(raw_offer.get("name") or canonical_name).strip()
                try:
                    price = round(float(raw_offer.get("price") or 0.0), 2)
                except (TypeError, ValueError):
                    continue

                offer_url = str(raw_offer.get("url") or page_url).strip()
                if not is_valid_offer_candidate(
                    product,
                    title=offer_title,
                    price=price,
                    extra_context=canonical_name,
                    require_cycle_in_item=False,
                ):
                    continue

                offers.append(
                    Offer(
                        product_id=product.id,
                        store=store_name,
                        title=offer_title,
                        spot_price=price,
                        installment_price=None,
                        url=offer_url,
                        source="buscape_multistore",
                        is_direct_seller=True,
                    )
                )

    return sorted(offers, key=lambda o: o.spot_price)


def collect_buscape_offers(
    product: ProductConfig,
    fetcher: Callable[[str], str] = http_get_text,
) -> List[Offer]:
    """Coleta ofertas multi-lojas a partir das páginas canônicas do produto no Buscapé."""
    collected: List[Offer] = []
    for url in product.buscape_urls:
        try:
            html = fetcher(url)
            collected.extend(parse_buscape_html_offers(product, html, url))
        except Exception as exc:
            LOGGER.warning("Erro ao consultar Buscapé (%s): %s", url, exc)
    return sorted(collected, key=lambda o: o.spot_price)


def collect_all_offers_for_product(
    product: ProductConfig,
    fetcher: Callable[[str], str] = http_get_text,
) -> List[Offer]:
    """Consolida e ordena as ofertas da WebContinental direta e do comparador multi-lojas."""
    wc_offers = collect_webcontinental_offers(product, fetcher=fetcher)
    bc_offers = collect_buscape_offers(product, fetcher=fetcher)

    all_offers: List[Offer] = list(wc_offers)
    has_direct_wc = len(wc_offers) > 0

    for offer in bc_offers:
        # Se já temos os links diretos exatos da WebContinental via API VTEX,
        # evitamos duplicar o card genérico da WebContinental vindo do Buscapé
        if has_direct_wc and "webcontinental" in normalize_text(offer.store):
            continue
        all_offers.append(offer)

    return sorted(all_offers, key=lambda o: o.spot_price)
