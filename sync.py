"""
Orquestrador paralelo de sincronização de TODAS as competições do GE -> JSON estático (GitHub Pages).
Descobre competições automaticamente em interativos.ge.globo.com/tabelas/ + competitions.json
e publica:
  - docs/api/<key>.json   (dados completos da competição)
  - docs/api/index.json   (catálogo categorizado com totais e endpoints)
  - docs/api/today.json   (todos os jogos do dia no horário de Brasília)
  - docs/api/live.json    (jogos em tempo real no momento da coleta)
  - docs/api/status.json  (telemetria e saúde da API)
"""
from __future__ import annotations

import datetime as dt
import json
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from scripts.ge_api import GeSportsApiClient

ROOT = Path(__file__).resolve().parent
COMPETITIONS_FILE = ROOT / "competitions.json"
OUT_DIR = ROOT / "docs" / "api"
BRT = dt.timezone(dt.timedelta(hours=-3))


def _norm(text: str) -> str:
    nfd = unicodedata.normalize("NFD", str(text or ""))
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn").lower().strip()


def classify_category(comp: Dict[str, Any]) -> Tuple[str, str]:
    """Classifica cada competição em 7 categorias limpas para filtros rápidos."""
    sport = _norm(comp.get("sport", "football"))
    hay = _norm(f"{comp.get('key', '')} {comp.get('name', '')} {comp.get('group', '')}")

    if sport not in ("", "football", "futebol", "soccer"):
        return ("outros", "Outros Esportes")
    if any(k in hay for k in ("volei", "basquete", "nba", "nbb", "tenis", "f1", "formula", "ufc", "futsal", "handebol")):
        return ("outros", "Outros Esportes")
    if any(k in hay for k in ("feminino", "feminina", "sub-20", "sub-17", "sub-15", "sub20", "sub17", "copinha", "juniores", "junior", "base")):
        return ("base_feminino", "Base & Feminino")
    if any(k in hay for k in ("copa do mundo", "eliminatorias", "copa america", "eurocopa", "nations league", "selecao", "selecoes", "olimpiada", "pan-americano")):
        return ("selecoes", "Seleções")
    if any(k in hay for k in ("nordeste", "copa verde", "sul-minas", "regional", "regionais")):
        return ("regionais", "Regionais")
    if any(k in hay for k in (
        "estadual", "estaduais", "paraibano", "paulista", "carioca", "mineiro", "gaucho",
        "baiano", "pernambucano", "cearense", "paranaense", "catarinense", "goiano",
        "potiguar", "alagoano", "sergipano", "maranhense", "piauiense", "paraense",
        "amazonense", "capixaba", "brasiliense", "candango", "mato-grossense",
        "sul-mato-grossense", "tocantinense", "acreano", "rondoniense", "roraimense",
        "amapaense", "copa paulista", "copa rio", "copa fgf", "copa fmf", "copa alagoas"
    )):
        return ("estaduais", "Estaduais")
    if any(k in hay for k in (
        "brasileirao", "serie a", "serie b", "serie c", "serie d",
        "copa do brasil", "supercopa", "nacional", "nacionais"
    )) and not any(k in hay for k in ("italiano", "argentino", "espanhol", "ingles", "frances", "alemao", "portugues")):
        return ("nacionais", "Nacionais")
    if any(k in hay for k in (
        "libertadores", "sul-americana", "recopa", "champions", "europa league",
        "conference", "premier", "la liga", "bundesliga", "ligue 1", "serie a tim",
        "italiano", "espanhol", "ingles", "alemao", "frances", "portugues", "argentino",
        "mls", "saudita", "mundial de clubes", "intercontinental", "internacional"
    )):
        return ("internacionais", "Internacionais")
    return ("nacionais", "Nacionais")


def _extract_match_date_str(item: Dict[str, Any]) -> str:
    m = item.get("match") if isinstance(item.get("match"), dict) else item
    raw = str(m.get("date") or m.get("kickoff") or "").strip()
    return raw[:10] if len(raw) >= 10 else ""


def _is_match_live(item: Dict[str, Any]) -> bool:
    m = item.get("match") if isinstance(item.get("match"), dict) else item
    st = str(m.get("status") or "").lower().strip()
    return st in ("live", "in_play", "inprogress", "em_andamento")


def sync_one(comp: Dict[str, Any], now_iso: str, today_brt: str) -> Optional[Dict[str, Any]]:
    key = comp["key"]
    client = GeSportsApiClient(timeout=15)
    try:
        res = client.fetch_competition(comp)
        cat_slug, cat_label = classify_category({
            "key": key,
            "name": res.name,
            "group": res.group,
            "sport": res.sport,
        })
        comp_payload = {
            "name": f"{res.name} {res.season}".strip() if res.season not in res.name else res.name,
            "slug": f"{key}-{res.season}",
            "season": res.season,
            "group": res.group,
            "category": cat_slug,
            "category_label": cat_label,
            "sport": res.sport,
            "source_id": f"ge-api-{key}-{res.season}",
            "provider": "ge-github-api",
            "source_url": res.url,
        }
        today_hits: List[Dict[str, Any]] = []
        live_hits: List[Dict[str, Any]] = []
        for item in res.matches:
            item["competition"] = comp_payload
            if _is_match_live(item):
                live_hits.append(item)
                today_hits.append(item)
            elif _extract_match_date_str(item) == today_brt:
                today_hits.append(item)

        out_payload = {
            "api_version": "2.0",
            "generated_at": now_iso,
            "competition": comp_payload,
            "phase": res.phase,
            "counts": {
                "teams": len(res.teams),
                "matches": len(res.matches),
                "standings": len(res.standings),
                "live": len(live_hits),
                "today": len(today_hits),
            },
            "captured_endpoints": res.captured_endpoints[:10],
            "teams": res.teams,
            "matches": res.matches,
            "standings": res.standings,
        }
        out_file = OUT_DIR / f"{key}.json"
        out_file.write_text(json.dumps(out_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[sync] OK {key}: {len(res.matches)} jogos, {len(res.teams)} times, {len(res.standings)} tabela(s)")
        return {
            "index_row": {
                "key": key,
                "name": comp_payload["name"],
                "season": res.season,
                "group": res.group,
                "category": cat_slug,
                "category_label": cat_label,
                "sport": res.sport,
                "matches": len(res.matches),
                "teams": len(res.teams),
                "standings": len(res.standings),
                "live_matches": len(live_hits),
                "today_matches": len(today_hits),
                "endpoint": f"./{key}.json",
                "source_url": res.url,
                "updated_at": now_iso,
            },
            "today_matches": today_hits,
            "live_matches": live_hits,
        }
    except Exception as exc:
        print(f"[sync] ERRO em {key}: {exc}")
        return None


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seed: List[Dict[str, Any]] = json.loads(COMPETITIONS_FILE.read_text(encoding="utf-8"))
    now_utc = dt.datetime.now(dt.timezone.utc)
    now_iso = now_utc.isoformat()
    today_brt = now_utc.astimezone(BRT).strftime("%Y-%m-%d")

    discovery_client = GeSportsApiClient(timeout=15)
    all_comps = [c for c in discovery_client.discover_catalog(seed) if c.get("enabled", True)]
    print(f"[sync] Iniciando coleta paralela de {len(all_comps)} competições do GE...")

    index_items: List[Dict[str, Any]] = []
    all_today: List[Dict[str, Any]] = []
    all_live: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(sync_one, comp, now_iso, today_brt): comp["key"] for comp in all_comps}
        for fut in as_completed(futures):
            res = fut.result()
            if res:
                index_items.append(res["index_row"])
                all_today.extend(res["today_matches"])
                all_live.extend(res["live_matches"])

    index_items.sort(key=lambda x: (-x["live_matches"], -x["matches"], x["name"].lower()))
    all_today.sort(key=lambda m: (0 if _is_match_live(m) else 1, str((m.get("match") or {}).get("date") or "")))

    total_matches = sum(x["matches"] for x in index_items)
    total_teams = sum(x["teams"] for x in index_items)
    total_standings = sum(x["standings"] for x in index_items)

    cat_summary: Dict[str, int] = {}
    for item in index_items:
        cat_summary[item["category"]] = cat_summary.get(item["category"], 0) + 1

    endpoints_map = {
        "index": "./index.json",
        "today": "./today.json",
        "live": "./live.json",
        "status": "./status.json",
    }

    (OUT_DIR / "index.json").write_text(
        json.dumps(
            {
                "api_version": "2.0",
                "generated_at": now_iso,
                "date_brt": today_brt,
                "total_competitions": len(index_items),
                "total_matches": total_matches,
                "total_teams": total_teams,
                "total_standings": total_standings,
                "live_matches": len(all_live),
                "today_matches": len(all_today),
                "categories": cat_summary,
                "endpoints": endpoints_map,
                "competitions": index_items,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    (OUT_DIR / "today.json").write_text(
        json.dumps(
            {
                "api_version": "2.0",
                "generated_at": now_iso,
                "date_brt": today_brt,
                "total": len(all_today),
                "matches": all_today,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    (OUT_DIR / "live.json").write_text(
        json.dumps(
            {
                "api_version": "2.0",
                "generated_at": now_iso,
                "total": len(all_live),
                "matches": all_live,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    (OUT_DIR / "status.json").write_text(
        json.dumps(
            {
                "ok": True,
                "api_version": "2.0",
                "generated_at": now_iso,
                "date_brt": today_brt,
                "total_competitions": len(index_items),
                "total_matches": total_matches,
                "live_matches": len(all_live),
                "today_matches": len(all_today),
                "categories": cat_summary,
                "endpoints": endpoints_map,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        f"[sync] Concluído: {len(index_items)} competições, {total_matches} jogos "
        f"({len(all_today)} hoje, {len(all_live)} em tempo real) publicados em {OUT_DIR}"
    )


if __name__ == "__main__":
    main()
