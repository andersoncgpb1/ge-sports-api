"""
Orquestrador de sincronização do GE -> JSON estático (GitHub Pages / Raw).
Gera um arquivo por competição em docs/api/<key>.json + docs/api/index.json
no formato aceito diretamente pelo tema WordPress blog-anderson-souza.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List

from scripts.ge_api import GeSportsApiClient

ROOT = Path(__file__).resolve().parent
COMPETITIONS_FILE = ROOT / "competitions.json"
OUT_DIR = ROOT / "docs" / "api"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    competitions: List[Dict[str, Any]] = json.loads(COMPETITIONS_FILE.read_text(encoding="utf-8"))
    client = GeSportsApiClient()
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

    index_items: List[Dict[str, Any]] = []
    for comp in competitions:
        if not comp.get("enabled", True):
            continue
        key = comp["key"]
        print(f"[sync] Coletando {key} ({comp['url']})...")
        try:
            res = client.fetch_competition(comp, use_browser_rounds=True)
            comp_payload = {
                "name": f"{res.name} {res.season}".strip(),
                "slug": f"{key}-{res.season}",
                "season": res.season,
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
                },
                "captured_endpoints": res.captured_endpoints,
                "teams": res.teams,
                "matches": res.matches,
                "standings": res.standings,
            }
            out_file = OUT_DIR / f"{key}.json"
            out_file.write_text(json.dumps(out_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"[sync] OK {key}: {len(res.matches)} jogos, {len(res.teams)} times")
            index_items.append({
                "key": key,
                "name": comp_payload["name"],
                "season": res.season,
                "matches": len(res.matches),
                "teams": len(res.teams),
                "endpoint": f"./{key}.json",
                "updated_at": now_iso,
            })
        except Exception as exc:
            print(f"[sync] ERRO em {key}: {exc}")

    index_file = OUT_DIR / "index.json"
    index_file.write_text(
        json.dumps({"generated_at": now_iso, "competitions": index_items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[sync] Concluído: {len(index_items)} competição(ões) publicadas em {OUT_DIR}")


if __name__ == "__main__":
    main()
