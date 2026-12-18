"""
Cliente tipado para dados esportivos do GE.

Estrutura preparada para receber os endpoints capturados pelo
kalil0321/reverse-api-engineer (HAR -> cliente Python tipado),
já incluindo suporte pronto para:
  1. Endpoints clássicos (`api.globoesporte.globo.com/tabela/...`)
  2. Páginas modernas (`<script id="tabela-context">`)
  3. Coleta completa de rodadas via Playwright (fallback automático enquanto
     o endpoint moderno do BFF/GEQL é plugado via reverse-api-engineer).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import requests


@dataclass
class GeCompetitionResult:
    key: str
    name: str
    season: str
    url: str
    sport: str = "football"
    phase: str = ""
    teams: List[Dict[str, Any]] = field(default_factory=list)
    matches: List[Dict[str, Any]] = field(default_factory=list)
    standings: List[Dict[str, Any]] = field(default_factory=list)
    captured_endpoints: List[str] = field(default_factory=list)


class GeSportsApiClient:
    """Cliente HTTP + fallback Playwright compatível com saída do reverse-api-engineer."""

    DEFAULT_HEADERS = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8",
        "Origin": "https://ge.globo.com",
        "Referer": "https://ge.globo.com/",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
    }

    def __init__(self, timeout: int = 15) -> None:
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(self.DEFAULT_HEADERS)

    # ------------------------------------------------------------------
    # Helpers de normalização no padrão do tema WordPress blog-anderson-souza
    # ------------------------------------------------------------------
    @staticmethod
    def _slugify(value: str) -> str:
        s = re.sub(r"[^a-z0-9]+", "-", value.lower().strip())
        return s.strip("-") or "item"

    @staticmethod
    def _normalize_team(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, dict):
            return None
        d = raw.get("contestantData") if isinstance(raw.get("contestantData"), dict) else raw
        name = str(
            d.get("popularName")
            or d.get("nome_popular")
            or d.get("name")
            or d.get("nome")
            or raw.get("label")
            or ""
        ).strip()
        if not name:
            return None
        tid = d.get("id") or d.get("equipe_id") or raw.get("id") or ""
        abbr = str(d.get("acronym") or d.get("sigla") or d.get("abbreviation") or name[:3]).upper()
        crest = ""
        for ck in ("escudo", "shield", "badge", "crest", "logo", "image"):
            val = d.get(ck)
            if isinstance(val, str) and val.startswith("http"):
                crest = val
                break
            if isinstance(val, dict):
                for sk in ("svg", "png", "url", "src", "medium", "small"):
                    sv = val.get(sk)
                    if isinstance(sv, str) and sv.startswith("http"):
                        crest = sv
                        break
                if crest:
                    break
        sid = f"ge-team-{tid}" if str(tid).isdigit() else "ge-team-" + hashlib.md5(name.lower().encode()).hexdigest()[:12]
        suffix = str(tid) if str(tid).isdigit() else hashlib.md5(name.lower().encode()).hexdigest()[:8]
        return {
            "source_id": sid,
            "slug": f"{GeSportsApiClient._slugify(name)}-{suffix}",
            "name": name,
            "short_name": abbr or name,
            "abbreviation": abbr[:4],
            "crest_url": crest,
        }

    def _collect_matches_recursive(
        self,
        node: Any,
        found: Dict[str, Dict[str, Any]],
        teams: Dict[str, Dict[str, Any]],
        phase: str = "",
        round_label: str = "",
        depth: int = 0,
    ) -> None:
        if not isinstance(node, (dict, list)) or depth > 20:
            return
        if isinstance(node, list):
            for item in node:
                self._collect_matches_recursive(item, found, teams, phase, round_label, depth + 1)
            return

        if isinstance(node.get("phase"), dict) and node["phase"].get("name"):
            phase = str(node["phase"]["name"])
        elif isinstance(node.get("fase"), dict) and node["fase"].get("nome"):
            phase = str(node["fase"]["nome"])

        if isinstance(node.get("round"), dict) and node["round"].get("name"):
            round_label = str(node["round"]["name"])
        elif isinstance(node.get("round"), (int, str)) and str(node["round"]).strip():
            r_val = str(node["round"]).strip()
            round_label = f"{r_val}ª rodada" if r_val.isdigit() else r_val
        elif isinstance(node.get("rodada"), (int, str)) and str(node["rodada"]).strip():
            r_val = str(node["rodada"]).strip()
            round_label = f"{r_val}ª rodada" if r_val.isdigit() else r_val

        home_raw = away_raw = None
        schema = ""
        if isinstance(node.get("equipes"), dict) and node["equipes"].get("mandante") and node["equipes"].get("visitante"):
            home_raw = node["equipes"]["mandante"]
            away_raw = node["equipes"]["visitante"]
            schema = "legacy"
        elif node.get("firstContestant") and node.get("secondContestant"):
            home_raw = node["firstContestant"]
            away_raw = node["secondContestant"]
            schema = "modern"
        elif node.get("homeContestant") and node.get("awayContestant"):
            home_raw = node["homeContestant"]
            away_raw = node["awayContestant"]
            schema = "modern"
        elif node.get("homeTeam") and node.get("awayTeam"):
            home_raw = node["homeTeam"]
            away_raw = node["awayTeam"]
            schema = "modern"

        if schema:
            home_team = self._normalize_team(home_raw)
            away_team = self._normalize_team(away_raw)
            if home_team and away_team:
                teams[home_team["source_id"]] = home_team
                teams[away_team["source_id"]] = away_team
                mid = node.get("id") or node.get("matchId") or node.get("jogo_id") or ""
                raw_date = str(node.get("startDate") or node.get("matchDate") or node.get("date") or node.get("data_realizacao") or "").strip()
                raw_hour = str(node.get("startHour") or node.get("matchHour") or node.get("hora_realizacao") or "").strip()
                date_iso = f"{raw_date}T{raw_hour}" if (len(raw_date) == 10 and raw_hour) else raw_date

                if schema == "legacy":
                    hs = node.get("placar_oficial_mandante")
                    as_ = node.get("placar_oficial_visitante")
                    hp = node.get("placar_penaltis_mandante")
                    ap = node.get("placar_penaltis_visitante")
                else:
                    sc = node.get("score") or node.get("scoreboard") or {}
                    hs = node.get("firstContestantScore", node.get("homeScore", sc.get("firstContestant", sc.get("home"))))
                    as_ = node.get("secondContestantScore", node.get("awayScore", sc.get("secondContestant", sc.get("away"))))
                    hp = node.get("firstContestantPenalties", node.get("homePenalties"))
                    ap = node.get("secondContestantPenalties", node.get("awayPenalties"))

                venue = ""
                for vk in ("location", "venue", "stadium", "sede"):
                    vv = node.get(vk)
                    if isinstance(vv, dict):
                        venue = str(vv.get("popularName") or vv.get("nome_popular") or vv.get("name") or vv.get("nome") or "")
                        if venue:
                            break
                    elif isinstance(vv, str) and vv.strip():
                        venue = vv.strip()
                        break

                raw_url = ""
                if isinstance(node.get("transmissao"), dict):
                    raw_url = str(node["transmissao"].get("url") or "")
                elif isinstance(node.get("transmission"), dict):
                    raw_url = str(node["transmission"].get("url") or "")
                if raw_url.startswith("/"):
                    raw_url = "https://ge.globo.com" + raw_url

                key = (
                    f"ge-match-{mid}"
                    if str(mid).isdigit()
                    else "ge-match-"
                    + hashlib.md5(f"{home_team['source_id']}|{away_team['source_id']}|{round_label}".encode()).hexdigest()[:14]
                )
                has_score = hs is not None and as_ is not None and str(hs) != "" and str(as_) != ""
                status = "finished" if has_score else "scheduled"

                found[key] = {
                    "home_team": home_team,
                    "away_team": away_team,
                    "match": {
                        "source_id": key,
                        "date": date_iso,
                        "status": status,
                        "venue": venue,
                        "phase": phase,
                        "round": round_label,
                        "home_score": int(hs) if has_score else None,
                        "away_score": int(as_) if has_score else None,
                        "home_penalties": int(hp) if (hp is not None and str(hp).isdigit()) else None,
                        "away_penalties": int(ap) if (ap is not None and str(ap).isdigit()) else None,
                        "ge_match_url": raw_url,
                    },
                }
                return

        for k, v in node.items():
            if k == "matchesHistory":
                continue
            if isinstance(v, (dict, list)):
                self._collect_matches_recursive(v, found, teams, phase, round_label, depth + 1)

    # ------------------------------------------------------------------
    # Coleta híbrida: HTML/API direta + Playwright interceptando respostas JSON
    # ------------------------------------------------------------------
    def fetch_competition(self, comp: Dict[str, Any], use_browser_rounds: bool = True) -> GeCompetitionResult:
        url = comp["url"]
        resp = self.session.get(url, timeout=self.timeout)
        resp.raise_for_status()
        html = resp.text

        found: Dict[str, Dict[str, Any]] = {}
        teams: Dict[str, Dict[str, Any]] = {}
        standings: List[Dict[str, Any]] = []
        captured_endpoints: List[str] = []
        phase = ""

        # 1. Tenta extrair <script id="tabela-context"> (páginas modernas)
        m_ctx = re.search(r'<script\b[^>]*\bid=["\']tabela-context["\'][^>]*>(.*?)</script\s*>', html, re.I | re.S)
        if m_ctx:
            try:
                ctx = json.loads(m_ctx.group(1))
                ed = ctx.get("getStandingData", {}).get("body", {}).get("standings", {}).get("championshipEdition", {})
                phase = str(ed.get("currentPhase", {}).get("name") or "")
                self._collect_matches_recursive(ctx, found, teams, phase=phase)
            except Exception:
                pass

        # 2. Tenta API clássica (/tabela/{id}/fase/{slug}/rodada/{n}/jogos/)
        clean_html = html.replace("\\/", "/")
        m_api = re.search(r"api\.globoesporte\.globo\.com/tabela/([a-zA-Z0-9-]+)/fase/([a-zA-Z0-9-]+)", clean_html)
        if m_api:
            tabela_id, fase_slug = m_api.group(1), m_api.group(2)
            misses = 0
            for r in range(1, 39):
                r_url = f"https://api.globoesporte.globo.com/tabela/{tabela_id}/fase/{fase_slug}/rodada/{r}/jogos/"
                r_res = self.session.get(r_url, timeout=10)
                if r_res.status_code == 200:
                    try:
                        data = r_res.json()
                        if data:
                            misses = 0
                            captured_endpoints.append(r_url)
                            self._collect_matches_recursive(data, found, teams, phase=phase, round_label=f"{r}ª rodada")
                            continue
                    except Exception:
                        pass
                misses += 1
                if misses >= 2 and r >= 2:
                    break

        # 3. Se ainda faltam rodadas (ex.: página moderna do GE que carrega rodadas 2..9 via JS),
        #    usa Playwright para clicar na seta "Próxima rodada" e interceptar o JSON real da rede!
        if use_browser_rounds and len(found) < 20:
            self._collect_rounds_via_playwright(url, found, teams, captured_endpoints, phase)

        return GeCompetitionResult(
            key=comp["key"],
            name=comp["name"],
            season=str(comp["season"]),
            url=url,
            sport=comp.get("sport", "football"),
            phase=phase,
            teams=list(teams.values()),
            matches=list(found.values()),
            standings=standings,
            captured_endpoints=sorted(set(captured_endpoints)),
        )

    def _collect_rounds_via_playwright(
        self,
        url: str,
        found: Dict[str, Dict[str, Any]],
        teams: Dict[str, Dict[str, Any]],
        captured_endpoints: List[str],
        phase: str,
    ) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(locale="pt-BR")
            page = context.new_page()

            def on_response(response) -> None:
                r_url = response.url
                if response.status != 200:
                    return
                ctype = response.headers.get("content-type", "")
                if "json" not in ctype:
                    return
                if not any(tok in r_url.lower() for tok in ("globo.com", "geql", "tabela", "match", "rodada", "jogos")):
                    return
                try:
                    payload = response.json()
                except Exception:
                    return
                before = len(found)
                self._collect_matches_recursive(payload, found, teams, phase=phase)
                if len(found) > before:
                    captured_endpoints.append(r_url)

            page.on("response", on_response)
            page.goto(url, wait_until="networkidle", timeout=45000)

            # Avança até 15 rodadas clicando no botão de próxima rodada da tabela do GE
            next_selectors = [
                'button[aria-label*="próxima" i]',
                'button[aria-label*="proxima" i]',
                'button[aria-label*="avançar" i]',
                '.lista-jogos__navegacao--seta-direita',
                '[data-testid*="next" i]',
            ]
            for _ in range(15):
                clicked = False
                for sel in next_selectors:
                    loc = page.locator(sel).first
                    if loc.count() > 0 and loc.is_visible() and loc.is_enabled():
                        try:
                            loc.click(timeout=3000)
                            page.wait_for_timeout(1200)
                            clicked = True
                            break
                        except Exception:
                            pass
                if not clicked:
                    break

            browser.close()
