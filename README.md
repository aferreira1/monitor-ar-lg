# Monitor Automático na Nuvem — Ar-Condicionado LG Dual Inverter Quente e Frio (220V)

Agente Python 100% autônomo que roda gratuitamente na nuvem via **GitHub Actions** (**4 vezes ao dia**, mesmo com seu computador desligado), monitorando:

1. **Suíte (12,76 m²):** LG Dual Inverter AI Voice **9.000 BTUs Quente e Frio 220V** (`S3-W09AA31E` / `S3-W09AA31G`)
   - **Bom Preço (dispara alerta):** `<= R$ 2.250,00`
   - **Super Oferta (mínima histórica):** `<= R$ 2.100,00`
2. **Sala + Cozinha Aberta (~25,7 m²):** LG Dual Inverter AI Voice **18.000 BTUs Quente e Frio 220V** (`S3-W18KL31C` / `S3-W18KL31A`)
   - **Bom Preço (dispara alerta):** `<= R$ 3.599,00`
   - **Super Oferta (mínima histórica):** `<= R$ 3.380,00`

### Proteções Inteligentes Incluídas
- **Varredura Multi-Lojas:** Consulta a API direta da **WebContinental** (preço exato no Pix + parcelado + estoque próprio vs. marketplace) e o comparador do **Buscapé** (**Loja Oficial LG**, Fast Shop, Amazon, Americanas, etc.).
- **Filtro Anti-Pegadinha:** Bloqueia automaticamente versões **Só Frio** (`S3-Q09...`, `S3-Q18...`), aparelhos **127V/110V** e acessórios baratos (suportes, controles, defletores).
- **Anti-Spam + Histórico CSV:** Grava `data/price_history.csv` e `data/latest_state.json` a cada execução. Só envia novo e-mail quando o preço entra na meta pela primeira vez, vira Super Oferta ou cai pelo menos mais **R$ 30,00**.

---

## Como Ativar na Nuvem em 3 Minutos (Sem Precisar Instalar Nada)

### Passo 1 — Criar o Repositório no GitHub e Subir os Arquivos
1. Acesse [github.com/new](https://github.com/new) (faça login ou crie sua conta gratuita).
2. Em **Repository name**, digite `monitor-ar-lg`, marque **Private** (Privado) ou **Public** e clique em **Create repository**.
3. Na tela seguinte, clique no link azul **"uploading an existing file"**.
4. Abra a pasta deste projeto no seu Windows:
   `C:\Users\Anderson Ferreira\.gemini\antigravity\scratch\monitor-ar-lg`
5. Pressione **`Ctrl + A`** para selecionar todas as pastas e arquivos (`.github`, `config`, `data`, `src`, `tests`, `.gitignore`, `README.md`) e **arraste tudo** para a área de upload do GitHub no navegador.
6. Aguarde a barra de upload carregar e clique no botão verde **Commit changes**.
   - *Nota:* Caso o navegador ignore pastas iniciadas com ponto (`.github`) no arraste, clique em **Add file → Create new file**, digite `.github/workflows/monitor_precos.yml` no campo de nome e cole o conteúdo do arquivo `monitor_precos.yml`.
   - *Custo:* 100% gratuito (consome ~120 min/mês; o plano gratuito do GitHub oferece 2.000 min/mês para repositórios privados e minutos ilimitados para públicos).

---

### Passo 2 — Gerar uma Senha de App de E-mail (1 minuto)
> **Importante sobre Hotmail/Outlook:** A Microsoft desativou o envio SMTP por senha simples em contas `@hotmail.com`/`@outlook.com` pessoais. O jeito mais simples e confiável é usar **qualquer conta Gmail** como remetente do robô e colocar o seu **Hotmail (ou Gmail)** como destinatário em `ALERT_TO_EMAIL`!

1. Em uma conta Google/Gmail, ative a verificação em duas etapas e acesse: [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
2. Crie uma senha com o nome `Monitor Ar LG`.
3. O Google mostrará um código de **16 letras** (ex.: `abcd efgh ijkl mnop`). Copie esse código.

---

### Passo 3 — Cadastrar os 3 Segredos no GitHub e Testar o E-mail
1. No seu repositório do GitHub, clique em **Settings** (topo) → no menu esquerdo clique em **Secrets and variables** → **Actions**.
2. Clique no botão verde **New repository secret** para criar estes 3 segredos:
   - **`SMTP_USER`**: o endereço Gmail que enviará o alerta (ex.: `seugmail@gmail.com`)
   - **`SMTP_PASSWORD`**: a **Senha de App de 16 letras** gerada no Passo 2
   - **`ALERT_TO_EMAIL`**: o seu e-mail principal onde você quer **receber** os alertas (pode ser seu `@hotmail.com`, `@gmail.com`, ou mais de um separados por vírgula!)
3. Agora clique na aba **Actions** (no topo do repositório):
   - No menu esquerdo, clique em **Monitor Precos Ar LG Dual Inverter**.
   - Clique no botão **Run workflow** (à direita) → deixe marcada a opção *"Enviar e-mail de teste agora"* → clique no botão verde **Run workflow**.

Em cerca de **20 segundos**, você receberá na sua caixa de entrada o e-mail de confirmação com os preços reais de hoje! A partir daí, pode esquecer: ele vai rodar sozinho **todos os dias às 08:15, 12:45, 17:15 e 21:45** e te avisar assim que surgir uma promoção.

---

## Como Ajustar as Metas de Preço (Opcional)
Se quiser mudar os valores de disparo de alerta no futuro, basta abrir o arquivo `config/products.json` direto no site do GitHub, clicar no ícone de lápis (Edit) e alterar `"good_price"` ou `"super_deal"`.
