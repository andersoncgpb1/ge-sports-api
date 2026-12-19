# GE Sports API v2.0 (Portal Moderno + GitHub Pages)

Estrutura pronta para transformar tabelas, rodadas e jogos do GE em uma **API JSON moderna** hospedada gratuitamente no **GitHub** (GitHub Actions + GitHub Pages), com portal interativo para explorar classificações, jogos do dia e copiar endpoints em 1 clique.

## 1. Endpoints gerados automaticamente (`docs/api/`)

- `api/index.json` — Catálogo completo categorizado (Estaduais, Nacionais, Regionais, Base & Feminino, Internacionais, Seleções e Outros Esportes) com totais e horários.
- `api/today.json` — Todos os jogos do dia (horário de Brasília), ordenados com partidas **Em tempo real** primeiro.
- `api/live.json` — Feed ultraleve contendo apenas jogos **Em tempo real** no momento da coleta.
- `api/status.json` — Telemetria e status operacional da API.
- `api/<campeonato>.json` — Dados completos de cada competição (`teams`, `matches` e `standings`), ex.: `api/paraibano.json`, `api/brasileirao-serie-a.json`, `api/copa-do-brasil.json`.

## 2. Como atualizar no GitHub

1. Substitua os arquivos do seu repositório pelo conteúdo deste pacote no ramo `main`.
2. Em **Settings → Pages → Build and deployment**, mantenha **Source: Deploy from a branch**, **Branch: `main`** e pasta **`/docs`**.
3. Vá em **Actions → Sync GE Sports API → Run workflow** para gerar imediatamente os novos feeds (`index.json`, `today.json`, `live.json` e `status.json`).

## 3. Adicionar mais campeonatos

Edite `competitions.json` adicionando um bloco com `key`, `name`, `season` e `url` do GE. A categorização no portal e nos feeds v2 é feita automaticamente.
