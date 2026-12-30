import html
import logging
import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import List, Tuple

from src.models import EvaluationResult, Offer

LOGGER = logging.getLogger("monitor_ar.notifier")


def format_brl(value: float) -> str:
    """Formata float no padrão monetário brasileiro (R$ 3.899,00)."""
    formatted = f"{value:,.2f}"
    return "R$ " + formatted.replace(",", "X").replace(".", ",").replace("X", ".")


def infer_smtp_server(smtp_user: str) -> Tuple[str, int]:
    """Detecta automaticamente o servidor SMTP pelo domínio do remetente."""
    domain = (smtp_user.split("@")[-1] if "@" in smtp_user else "").lower().strip()
    if domain in ("gmail.com", "googlemail.com"):
        return ("smtp.gmail.com", 587)
    if domain in ("hotmail.com", "outlook.com", "live.com", "msn.com", "hotmail.com.br", "outlook.com.br"):
        return ("smtp-mail.outlook.com", 587)
    if "yahoo." in domain:
        return ("smtp.mail.yahoo.com", 587)
    return ("smtp.gmail.com", 587)


def _badge_html(status: str) -> str:
    styles = {
        "SUPER_OFERTA": ("#065f46", "#d1fae5", "SUPER OFERTA (Mínima Histórica!)"),
        "BOM_PRECO": ("#1e40af", "#dbeafe", "BOM PREÇO (Dentro da Meta!)"),
        "ACIMA_DA_META": ("#92400e", "#fef3c7", "Monitorando (Acima da Meta)"),
        "SEM_ESTOQUE": ("#991b1b", "#fee2e2", "Sem Estoque no Momento"),
    }
    fg, bg, text = styles.get(status, ("#374151", "#f3f4f6", status))
    return (
        f'<span style="display:inline-block;padding:4px 10px;border-radius:999px;'
        f'font-size:12px;font-weight:700;color:{fg};background:{bg};">{html.escape(text)}</span>'
    )


def build_email_content(
    results: List[EvaluationResult],
    is_test_run: bool = False,
) -> Tuple[str, str, str]:
    """Gera assunto, corpo texto puro e corpo HTML responsivo para o e-mail."""
    brt = timezone(timedelta(hours=-3))
    now_str = datetime.now(brt).strftime("%d/%m/%Y às %H:%M (Brasília)")

    triggered = [r for r in results if r.should_alert]
    has_super = any(r.status == "SUPER_OFERTA" for r in results)

    if has_super:
        subject_prefix = "🔥 SUPER OFERTA Ar LG Dual Inverter"
    elif triggered:
        subject_prefix = "✅ BOM PREÇO Atingido — Ar LG Dual Inverter"
    elif is_test_run:
        subject_prefix = "🧪 [Teste Ativo] Monitor de Preços Ar LG Dual Inverter"
    else:
        subject_prefix = "📊 Resumo de Preços — Ar LG Dual Inverter"

    summary_parts = []
    for r in results:
        if r.best_overall:
            summary_parts.append(
                f"{r.product.btus // 1000}k: {format_brl(r.best_overall.spot_price)}"
            )
    subject = f"{subject_prefix} ({' | '.join(summary_parts)})"

    # Combo total
    total_best = sum(r.best_overall.spot_price for r in results if r.best_overall)
    total_wc = sum(
        r.best_webcontinental.spot_price for r in results if r.best_webcontinental
    )
    has_full_wc = all(r.best_webcontinental is not None for r in results)

    # Plain-text fallback
    text_lines = [
        f"Monitor Automático — Ar-Condicionado LG Dual Inverter Quente e Frio (220V)",
        f"Atualizado em: {now_str}",
        "",
    ]
    for r in results:
        text_lines.append(f"=== {r.product.room} — {r.product.label} ===")
        text_lines.append(f"Status: {r.status}")
        text_lines.append(
            f"Metas: Bom Preço <= {format_brl(r.product.good_price)} | Super Oferta <= {format_brl(r.product.super_deal)}"
        )
        if r.best_overall:
            text_lines.append(
                f"Menor Preço Geral Hoje: {format_brl(r.best_overall.spot_price)} ({r.best_overall.store})"
            )
            text_lines.append(f"Link: {r.best_overall.url}")
        if r.best_webcontinental:
            text_lines.append(
                f"Menor na WebContinental: {format_brl(r.best_webcontinental.spot_price)} ({r.best_webcontinental.store})"
            )
            text_lines.append(f"Link WebContinental: {r.best_webcontinental.url}")
        text_lines.append("")

    if total_best > 0:
        text_lines.append(f"Combo (2 aparelhos pelo menor preço geral): {format_brl(total_best)}")
    if has_full_wc:
        text_lines.append(f"Combo (2 aparelhos direto na WebContinental): {format_brl(total_wc)}")

    # HTML Email
    cards_html = []
    for r in results:
        best = r.best_overall
        wc = r.best_webcontinental
        lg = r.best_lg_store

        best_block = "<p style='color:#991b1b;'>Nenhuma oferta em estoque encontrada nesta verificação.</p>"
        if best:
            savings_vs_good = r.product.good_price - best.spot_price
            diff_note = (
                f"<span style='color:#047857;font-weight:600;'>({format_brl(abs(savings_vs_good))} abaixo da meta de Bom Preço!)</span>"
                if savings_vs_good >= 0
                else f"<span style='color:#b45309;'>(faltam {format_brl(abs(savings_vs_good))} para atingir a meta de Bom Preço)</span>"
            )
            best_block = f"""
            <div style="margin:12px 0;padding:12px 14px;background:#f8fafc;border-left:4px solid #2563eb;border-radius:6px;">
              <div style="font-size:12px;color:#475569;text-transform:uppercase;font-weight:600;">Menor Preço Hoje (Pix / À Vista)</div>
              <div style="font-size:24px;font-weight:800;color:#0f172a;margin:4px 0;">
                {format_brl(best.spot_price)}
                <span style="font-size:14px;font-weight:600;color:#334155;">em {html.escape(best.store)}</span>
              </div>
              <div style="font-size:13px;margin-bottom:10px;">{diff_note}</div>
              <a href="{html.escape(best.url)}" style="display:inline-block;padding:9px 16px;background:#2563eb;color:#ffffff;text-decoration:none;border-radius:6px;font-size:13px;font-weight:700;">Abrir Oferta Mais Barata &rarr;</a>
            </div>
            """

        wc_row = ""
        if wc:
            card_info = (
                f" (ou {format_brl(wc.installment_price)} parcelado)"
                if wc.installment_price
                else ""
            )
            wc_row = f"""
            <tr>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-weight:600;">⭐ {html.escape(wc.store)}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-weight:700;color:#0f172a;">{format_brl(wc.spot_price)}<span style="font-size:11px;color:#64748b;font-weight:400;">{html.escape(card_info)}</span></td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;text-align:right;"><a href="{html.escape(wc.url)}" style="color:#2563eb;text-decoration:none;font-weight:600;">Ver na WebContinental</a></td>
            </tr>
            """

        lg_row = ""
        if lg:
            lg_row = f"""
            <tr>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;">🏢 {html.escape(lg.store)}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-weight:700;">{format_brl(lg.spot_price)}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;text-align:right;"><a href="{html.escape(lg.url)}" style="color:#2563eb;text-decoration:none;">Ver oferta</a></td>
            </tr>
            """

        other_rows = []
        shown_urls = {
            o.url for o in (wc, lg) if isinstance(o, Offer)
        }
        for extra in r.all_offers[:5]:
            if extra.url in shown_urls:
                continue
            shown_urls.add(extra.url)
            other_rows.append(
                f"""
                <tr>
                  <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;">{html.escape(extra.store)}</td>
                  <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;">{format_brl(extra.spot_price)}</td>
                  <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;text-align:right;"><a href="{html.escape(extra.url)}" style="color:#2563eb;text-decoration:none;">Ver oferta</a></td>
                </tr>
                """
            )

        cards_html.append(
            f"""
            <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:18px;margin-bottom:18px;">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
                <div>
                  <div style="font-size:12px;font-weight:700;color:#64748b;text-transform:uppercase;">{html.escape(r.product.room)}</div>
                  <div style="font-size:17px;font-weight:800;color:#0f172a;">{html.escape(r.product.label)}</div>
                </div>
                <div>{_badge_html(r.status)}</div>
              </div>
              <div style="font-size:12px;color:#64748b;margin-top:6px;">
                Meta <b>Bom Preço</b>: &le; {format_brl(r.product.good_price)} &nbsp;|&nbsp;
                Meta <b>Super Oferta</b>: &le; {format_brl(r.product.super_deal)}
              </div>
              {best_block}
              <table style="width:100%;border-collapse:collapse;font-size:13px;margin-top:10px;">
                <thead>
                  <tr style="background:#f1f5f9;text-align:left;color:#475569;">
                    <th style="padding:7px 8px;">Loja Verificada</th>
                    <th style="padding:7px 8px;">Preço Pix</th>
                    <th style="padding:7px 8px;text-align:right;">Ação</th>
                  </tr>
                </thead>
                <tbody>
                  {wc_row}
                  {lg_row}
                  {''.join(other_rows)}
                </tbody>
              </table>
            </div>
            """
        )

    combo_html = ""
    if total_best > 0:
        wc_combo_line = (
            f"<div style='margin-top:4px;font-size:14px;color:#334155;'>Comprando os 2 direto na <b>WebContinental</b>: <b>{format_brl(total_wc)}</b></div>"
            if has_full_wc
            else ""
        )
        combo_html = f"""
        <div style="background:#eff6ff;border:1px solid #bfdbfe;border-radius:10px;padding:16px;margin-bottom:16px;">
          <div style="font-size:13px;font-weight:700;color:#1e40af;text-transform:uppercase;">Resumo do Combo (Sala 18.000 + Suíte 9.000 BTUs)</div>
          <div style="font-size:20px;font-weight:800;color:#0f172a;margin-top:4px;">Menor combinação hoje: {format_brl(total_best)}</div>
          {wc_combo_line}
        </div>
        """

    intro_banner = (
        "<div style='background:#fef3c7;border:1px solid #fde68a;color:#92400e;padding:12px 14px;border-radius:8px;margin-bottom:16px;font-size:13px;'>"
        "<b>E-mail de Teste Confirmado!</b> Seu robô na nuvem do GitHub está configurado corretamente. "
        "No dia a dia, ele rodará sozinho em segundo plano e <b>só enviará novos e-mails quando um dos aparelhos cair na faixa de Bom Preço ou Super Oferta</b>."
        "</div>"
        if is_test_run and not triggered
        else ""
    )

    html_body = f"""<!DOCTYPE html>
<html lang="pt-BR">
<body style="margin:0;padding:16px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#0f172a;">
  <div style="max-width:660px;margin:0 auto;">
    <div style="margin-bottom:14px;">
      <h2 style="margin:0;font-size:20px;color:#0f172a;">Monitor de Preços — LG Dual Inverter Quente e Frio (220V)</h2>
      <div style="font-size:12px;color:#64748b;margin-top:4px;">Verificação automática em {html.escape(now_str)}</div>
    </div>
    {intro_banner}
    {combo_html}
    {''.join(cards_html)}
    <div style="font-size:11px;color:#64748b;text-align:center;margin-top:14px;">
      Monitoramento 100% online via GitHub Actions • Filtro ativo para Ciclo Quente/Frio 220V (ignora versões Só Frio e 127V)
    </div>
  </div>
</body>
</html>"""

    return subject, "\n".join(text_lines), html_body


def send_alert_email(subject: str, text_body: str, html_body: str) -> None:
    """Envia e-mail via SMTP TLS/SSL lendo credenciais exclusivamente de variáveis de ambiente."""
    smtp_user = (os.environ.get("SMTP_USER") or "").strip()
    smtp_password = (os.environ.get("SMTP_PASSWORD") or "").strip()
    to_raw = (os.environ.get("ALERT_TO_EMAIL") or smtp_user).strip()

    if not smtp_user or not smtp_password or not to_raw:
        raise RuntimeError(
            "Variáveis SMTP_USER, SMTP_PASSWORD e ALERT_TO_EMAIL são obrigatórias para envio de e-mail."
        )

    default_host, default_port = infer_smtp_server(smtp_user)
    smtp_host = (os.environ.get("SMTP_HOST") or default_host).strip()
    smtp_port = int((os.environ.get("SMTP_PORT") or str(default_port)).strip())

    recipients = [addr.strip() for addr in to_raw.split(",") if addr.strip()]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"Monitor Ar LG <{smtp_user}>"
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    context = ssl.create_default_context()
    if smtp_port == 465:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=25, context=context) as server:
            server.login(smtp_user, smtp_password)
            server.sendmail(smtp_user, recipients, msg.as_string())
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=25) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(smtp_user, smtp_password)
            server.sendmail(smtp_user, recipients, msg.as_string())

    LOGGER.info(
        "E-mail enviado com sucesso via %s:%d para %d destinatário(s).",
        smtp_host,
        smtp_port,
        len(recipients),
    )
