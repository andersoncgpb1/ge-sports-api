# GE Sports API (Reverse API Engineer + GitHub Pages)

Estrutura pronta para transformar tabelas e rodadas do GE em uma API JSON própria hospedada no **GitHub** (GitHub Actions + GitHub Pages), usando o projeto [`kalil0321/reverse-api-engineer`](https://github.com/kalil0321/reverse-api-engineer) para capturar e atualizar os endpoints reais do site.

## 1. Como subir no GitHub (2 minutos)

1. Crie um repositório no GitHub (ex.: `ge-sports-api`).
2. Suba todos os arquivos desta pasta para o ramo `main`.
3. No GitHub, vá em **Settings → Pages → Build and deployment**:
   - **Source**: `Deploy from a branch`
   - **Branch**: `main` e pasta `/docs` → **Save**.
4. Vá na aba **Actions → Sync GE Sports API → Run workflow** para rodar a primeira sincronização.

Seus endpoints públicos ficarão em:
- `https://<seu-usuario>.github.io/ge-sports-api/api/index.json`
- `https://<seu-usuario>.github.io/ge-sports-api/api/paraibano.json`
- `https://<seu-usuario>.github.io/ge-sports-api/api/copa-do-brasil.json`

## 2. Como usar o `reverse-api-engineer` para capturar os endpoints diretos (sem precisar de Playwright no cron)

No seu computador (Python 3.11+):

```bash
pip install "reverse-api-engineer[manual]"
playwright install chromium
```

Rode o atalho incluído no repositório:

- **Linux / macOS:**
  ```bash
  ./scripts/capture_ge_rae.sh https://ge.globo.com/pb/futebol/campeonato-paraibano/
  ```
- **Windows (PowerShell):**
  ```powershell
  .\scripts\capture_ge_rae.ps1 -TargetUrl "https://ge.globo.com/pb/futebol/campeonato-paraibano/"
  ```

Quando o navegador abrir:
1. Clique nas setas das rodadas (`2ª`, `3ª`, `4ª`...) para registrar o tráfego HAR real.
2. Feche o navegador — o `reverse-api-engineer` analisa o arquivo HAR e gera o cliente tipado com os endpoints exatos.
3. Depois de confirmar o endpoint no cliente gerado, basta desativar `use_browser_rounds=False` no `sync.py` para o GitHub Actions rodar em poucos segundos via HTTP puro.

## 3. Adicionar mais campeonatos

Edite `competitions.json` adicionando um bloco com `key`, `name`, `season` e `url` do GE.
