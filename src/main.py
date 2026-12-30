import argparse
import json
import logging
import sys
from pathlib import Path
from typing import List

from src.collectors import collect_all_offers_for_product
from src.evaluator import evaluate_product, load_state, save_state_and_history
from src.models import EvaluationResult, ProductConfig
from src.notifier import build_email_content, format_brl, send_alert_email

BASE_DIR = Path(__file__).resolve().parent.parent


def load_config(config_path: Path) -> tuple[float, List[ProductConfig]]:
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    min_drop = float(raw.get("min_further_drop_for_realert") or 30.0)
    products = [ProductConfig(**entry) for entry in raw.get("products", [])]
    return min_drop, products


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Agente de monitoramento de preços LG Dual Inverter Quente e Frio (220V)"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=BASE_DIR / "config" / "products.json",
        help="Caminho do arquivo JSON de configuração dos modelos e metas",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        default=BASE_DIR / "data" / "latest_state.json",
        help="Arquivo JSON para controle anti-spam de alertas",
    )
    parser.add_argument(
        "--history-csv",
        type=Path,
        default=BASE_DIR / "data" / "price_history.csv",
        help="Arquivo CSV com o histórico acumulado das coletas",
    )
    parser.add_argument(
        "--force-email",
        action="store_true",
        help="Força o envio de um e-mail de teste com o panorama atual mesmo acima da meta",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa coleta e avaliação sem enviar e-mail SMTP nem gravar estado",
    )
    parser.add_argument(
        "--save-preview",
        type=Path,
        default=None,
        help="Salva uma prévia do e-mail HTML gerado no caminho informado",
    )
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("monitor_ar.main")
    args = parse_args()

    min_drop, products = load_config(args.config)
    previous_state = load_state(args.state_file)

    results: List[EvaluationResult] = []
    for prod in products:
        logger.info("Coletando ofertas para: %s (%s)...", prod.label, prod.room)
        offers = collect_all_offers_for_product(prod)
        ev = evaluate_product(
            prod,
            offers=offers,
            previous_state=previous_state,
            min_further_drop=min_drop,
        )
        results.append(ev)

        if ev.best_overall:
            wc_txt = (
                format_brl(ev.best_webcontinental.spot_price)
                if ev.best_webcontinental
                else "sem estoque"
            )
            logger.info(
                "[%s] Status=%s | Menor Geral=%s (%s) | WebContinental=%s | Ofertas=%d",
                prod.id,
                ev.status,
                format_brl(ev.best_overall.spot_price),
                ev.best_overall.store,
                wc_txt,
                len(ev.all_offers),
            )
        else:
            logger.warning("[%s] Nenhuma oferta válida encontrada!", prod.id)

    any_alert = any(r.should_alert for r in results)
    should_send = args.force_email or any_alert

    subject, text_body, html_body = build_email_content(
        results,
        is_test_run=args.force_email,
    )

    if args.save_preview:
        args.save_preview.parent.mkdir(parents=True, exist_ok=True)
        args.save_preview.write_text(html_body, encoding="utf-8")
        logger.info("Prévia HTML salva em: %s", args.save_preview)

    email_sent = False
    if should_send and not args.dry_run:
        send_alert_email(subject=subject, text_body=text_body, html_body=html_body)
        email_sent = True
    elif should_send and args.dry_run:
        logger.info("Modo --dry-run ativo: envio de e-mail suprimido (Assunto: %s)", subject)
    else:
        logger.info(
            "Preços atuais ainda acima das metas configuradas (nenhum e-mail disparado para evitar spam)."
        )

    if not args.dry_run:
        save_state_and_history(
            results=results,
            previous_state=previous_state,
            state_path=args.state_file,
            history_csv_path=args.history_csv,
            email_sent=email_sent,
        )

    if all(r.best_overall is None for r in results):
        logger.error("Falha: nenhuma oferta pôde ser coletada em nenhuma das fontes.")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
