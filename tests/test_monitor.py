import json
import tempfile
import unittest
from pathlib import Path

from src.collectors import (
    extract_vtex_offer,
    is_valid_offer_candidate,
    parse_buscape_html_offers,
)
from src.evaluator import evaluate_product, save_state_and_history
from src.models import Offer, ProductConfig
from src.notifier import build_email_content, format_brl, infer_smtp_server


def make_sample_product() -> ProductConfig:
    return ProductConfig(
        id="sala_18000_qf",
        room="Sala + Cozinha Aberta (~25,7 m²)",
        label="LG Dual Inverter AI Voice 18.000 BTUs Quente e Frio 220V",
        btus=18000,
        good_price=3599.00,
        super_deal=3380.00,
        min_valid_price=2100.00,
        max_valid_price=7500.00,
        required_any_keywords=["18000", "18.000"],
        required_cycle_keywords=["quente"],
        forbidden_keywords=[
            "so frio",
            "só frio",
            "somente frio",
            "s3-q18",
            "s3nq18",
            "suporte",
            "127v",
            "110v",
        ],
    )


class MonitorUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.product = make_sample_product()

    def test_rejects_cold_only_and_127v_and_accessories(self) -> None:
        # Modelo Só Frio (S3-Q18) deve ser bloqueado mesmo com preço tentador
        self.assertFalse(
            is_valid_offer_candidate(
                self.product,
                title="Ar Condicionado Split LG Dual Inverter 18000 BTUs Só Frio 220V S3-Q18KL31A",
                price=2799.00,
            )
        )
        # Código S3-Q18 sem escrever "só frio" também deve ser bloqueado
        self.assertFalse(
            is_valid_offer_candidate(
                self.product,
                title="Ar Condicionado LG Dual Inverter 18000 BTUs Quente S3-Q18KL31A",
                price=2899.00,
            )
        )
        # Acessório barato abaixo do piso mínimo
        self.assertFalse(
            is_valid_offer_candidate(
                self.product,
                title="Suporte Ar Condicionado LG 18000 Quente e Frio",
                price=129.90,
            )
        )
        # Voltagem 127V bloqueada
        self.assertFalse(
            is_valid_offer_candidate(
                self.product,
                title="Ar Condicionado LG Dual Inverter 18000 BTUs Quente e Frio 127V",
                price=3100.00,
            )
        )
        # Modelo válido Quente e Frio 220V aprovado
        self.assertTrue(
            is_valid_offer_candidate(
                self.product,
                title="Ar Condicionado LG DUAL Inverter AI Voice 18000 BTUs Quente e Frio 220V S3-W18KL31C",
                price=3499.00,
            )
        )

    def test_extracts_pix_spot_price_from_vtex_payload(self) -> None:
        vtex_item = {
            "productName": "Ar Condicionado LG DUAL Inverter AI Voice 18000 BTUs Quente e Frio 220V S3-W18KL31C",
            "link": "https://www.webcontinental.com.br/ar-condicionado-lg-18000-010101001j91824221/p",
            "items": [
                {
                    "name": "220V",
                    "sellers": [
                        {
                            "sellerId": "1",
                            "commertialOffer": {
                                "AvailableQuantity": 15,
                                "Price": 4164.84,
                                "Installments": [
                                    {"PaymentSystemName": "Visa", "NumberOfInstallments": 1, "Value": 4164.84},
                                    {"PaymentSystemName": "Pix", "NumberOfInstallments": 1, "Value": 3899.00},
                                ],
                            },
                        }
                    ],
                }
            ],
        }
        offer = extract_vtex_offer(self.product, vtex_item)
        self.assertIsNotNone(offer)
        assert offer is not None
        self.assertEqual(offer.spot_price, 3899.00)
        self.assertEqual(offer.installment_price, 4164.84)
        self.assertEqual(offer.store, "WebContinental (Estoque Próprio)")

    def test_parses_buscape_multistore_json_ld(self) -> None:
        ld_payload = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "Product",
                    "name": "Ar-Condicionado Split LG Dual Inverter Voice 18000 BTUs Quente/Frio S3-W18KL31C",
                    "offers": {
                        "@type": "AggregateOffer",
                        "offers": [
                            {
                                "@type": "Offer",
                                "offeredBy": "Loja Online LG",
                                "name": "LG Ar-Condicionado Dual Inverter AI Voice 18.000 BTU Quente/Frio 220V",
                                "price": 3520.00,
                                "url": "https://www.buscape.com.br/lead-lg",
                            },
                            {
                                "@type": "Offer",
                                "offeredBy": "Loja Suspeita",
                                "name": "LG Dual Inverter 18000 Só Frio S3-Q18",
                                "price": 2500.00,
                                "url": "https://www.buscape.com.br/lead-frio",
                            },
                        ],
                    },
                }
            ],
        }
        fake_html = f'<html><head><script type="application/ld+json">{json.dumps(ld_payload)}</script></head></html>'
        offers = parse_buscape_html_offers(self.product, fake_html, "https://www.buscape.com.br/p")
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].store, "Loja Online LG")
        self.assertEqual(offers[0].spot_price, 3520.00)

    def test_deduplication_and_further_drop_realert(self) -> None:
        offer_good = Offer(
            product_id=self.product.id,
            store="WebContinental (Estoque Próprio)",
            title="LG Dual Inverter 18000 BTUs Quente e Frio 220V",
            spot_price=3550.00,
            installment_price=3790.00,
            url="https://www.webcontinental.com.br/p",
            source="webcontinental_vtex",
        )
        # 1ª vez atingindo Bom Preço -> deve alertar
        ev1 = evaluate_product(self.product, [offer_good], previous_state={"products": {}})
        self.assertEqual(ev1.status, "BOM_PRECO")
        self.assertTrue(ev1.should_alert)

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            csv_path = Path(tmp) / "history.csv"
            state_after_1 = save_state_and_history(
                [ev1], {"products": {}}, state_path, csv_path, email_sent=True
            )

            # 2ª coleta com mesmo preço (R$ 3.550) -> NÃO deve reenviar spam
            ev2 = evaluate_product(self.product, [offer_good], previous_state=state_after_1)
            self.assertFalse(ev2.should_alert)

            # 3ª coleta caindo mais R$ 40 (R$ 3.510) -> DEVE alertar nova queda
            offer_lower = Offer(
                product_id=self.product.id,
                store="WebContinental (Estoque Próprio)",
                title="LG Dual Inverter 18000 BTUs Quente e Frio 220V",
                spot_price=3510.00,
                installment_price=3750.00,
                url="https://www.webcontinental.com.br/p",
                source="webcontinental_vtex",
            )
            ev3 = evaluate_product(self.product, [offer_lower], previous_state=state_after_1)
            self.assertTrue(ev3.should_alert)

    def test_formatting_and_smtp_inference(self) -> None:
        self.assertEqual(format_brl(3899.0), "R$ 3.899,00")
        self.assertEqual(infer_smtp_server("usuario@gmail.com"), ("smtp.gmail.com", 587))
        self.assertEqual(
            infer_smtp_server("anderson_fsilva@hotmail.com"),
            ("smtp-mail.outlook.com", 587),
        )
        ev = evaluate_product(self.product, [], previous_state={"products": {}})
        subj, txt, html_out = build_email_content([ev], is_test_run=True)
        self.assertIn("Teste Ativo", subj)
        self.assertIn("18.000 BTUs", html_out)
        self.assertIn("Sala", txt)


if __name__ == "__main__":
    unittest.main()
