"""
Orquestrador paralelo de sincronização de TODAS as competições do GE -> JSON estático (GitHub Pages).
Descobre competições automaticamente em interativos.ge.globo.com/tabelas/ + competitions.json
e publica docs/api/<key>.json + docs/api/index.json.
"""
from __future__ import annotations

import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

from scripts.ge_api import GeSportsApiClient

ROOT = Path(__file__).resolve().parent
COMPETITIONS_FILE = ROOT / "competitions.json"
OUT_DIR = ROOT / "docs" / "api"


def sync_one(comp: Dict[str, Any], now_iso: str) -> Optional[Dict[str, Any]]:
    key = comp["key"]
    client = GeSportsApiClient(timeout=15)
    try:
        res = client.fetch_competition(comp)
        comp_payload = {
            "name": f"{res.name} {res.season}".strip() if res.season not in res.name else res.name,
            "slug": f"{key}-{res.season}",
            "season": res.season,
            "group": res.group,
            "sport": res.sport,
            "source_id": f"ge-api-{key}-{res.season}",
            "provider": "ge-github-api",
            "source_url": res.url,
        }
        for item in res.matches:
            item["competition"] = comp_payload

        out_payload = {
            "generated_at": now_iso,
            "competition": comp_payload,
            "phase": res.phase,
            "counts": {
                "teams": len(res.teams),
                "matches": len(res.matches),
                "standings": len(res.standings),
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
            "key": key,
            "name": comp_payload["name"],
            "season": res.season,
            "group": res.group,
            "sport": res.sport,
            "matches": len(res.matches),
            "teams": len(res.teams),
            "standings": len(res.standings),
            "endpoint": f"./{key}.json",
            "source_url": res.url,
            "updated_at": now_iso,
        }
    except Exception as exc:
        print(f"[sync] ERRO em {key}: {exc}")
        return None


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seed: List[Dict[str, Any]] = json.loads(COMPETITIONS_FILE.read_text(encoding="utf-8"))
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

    discovery_client = GeSportsApiClient(timeout=15)
    all_comps = [c for c in discovery_client.discover_catalog(seed) if c.get("enabled", True)]
    print(f"[sync] Iniciando coleta paralela de {len(all_comps)} competições do GE...")

    index_items: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(sync_one, comp, now_iso): comp["key"] for comp in all_comps}
        for fut in as_completed(futures):
            row = fut.result()
            if row:
                index_items.append(row)

    index_items.sort(key=lambda x: (-x["matches"], x["name"].lower()))
    total_matches = sum(x["matches"] for x in index_items)
    index_file = OUT_DIR / "index.json"
    index_file.write_text(
        json.dumps(
            {
                "generated_at": now_iso,
                "total_competitions": len(index_items),
                "total_matches": total_matches,
                "competitions": index_items,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"[sync] Concluído: {len(index_items)} competições e {total_matches} jogos publicados em {OUT_DIR}")


if __name__ == "__main__":
    main()
