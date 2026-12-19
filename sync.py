"""
Orquestrador paralelo de sincronização de TODAS as competições do GE -> JSON estático (GitHub Pages).
Descobre competições automaticamente em interativos.ge.globo.com/tabelas/ + competitions.json
e publica docs/api/<key>.json, docs/api/live.json, docs/api/today.json e docs/api/index.json.
"""
from __future__ import annotations

import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from scripts.ge_api import GeSportsApiClient

ROOT = Path(__file__).resolve().parent
COMPETITIONS_FILE = ROOT / "competitions.json"
OUT_DIR = ROOT / "docs" / "api"
BR_TZ = dt.timezone(dt.timedelta(hours=-3))


def sync_one(comp: Dict[str, Any], now_iso: str, today_ymd: str) -> Optional[Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]]:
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
        live_rows: List[Dict[str, Any]] = []
        today_rows: List[Dict[str, Any]] = []
        for item in res.matches:
            item["competition"] = comp_payload
            m = item.get("match") or {}
            st = str(m.get("status") or "").lower()
            mdate = str(m.get("date") or "")
            if st in ("live", "halftime"):
                live_rows.append(item)
            if mdate.startswith(today_ymd) or st in ("live", "halftime"):
                today_rows.append(item)

        out_payload = {
            "generated_at": now_iso,
            "competition": comp_payload,
            "phase": res.phase,
            "counts": {
                "teams": len(res.teams),
                "matches": len(res.matches),
                "standings": len(res.standings),
                "live": len(live_rows),
            },
            "captured_endpoints": res.captured_endpoints[:10],
            "teams": res.teams,
            "matches": res.matches,
            "standings": res.standings,
        }
        out_file = OUT_DIR / f"{key}.json"
        out_file.write_text(json.dumps(out_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[sync] OK {key}: {len(res.matches)} jogos ({len(live_rows)} ao vivo), {len(res.teams)} times, {len(res.standings)} tabela(s)")
        meta = {
            "key": key,
            "name": comp_payload["name"],
            "season": res.season,
            "group": res.group,
            "sport": res.sport,
            "matches": len(res.matches),
            "live": len(live_rows),
            "teams": len(res.teams),
            "standings": len(res.standings),
            "endpoint": f"./{key}.json",
            "source_url": res.url,
            "updated_at": now_iso,
        }
        return (meta, live_rows, today_rows)
    except Exception as exc:
        print(f"[sync] ERRO em {key}: {exc}")
        return None


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seed: List[Dict[str, Any]] = json.loads(COMPETITIONS_FILE.read_text(encoding="utf-8"))
    now_utc = dt.datetime.now(dt.timezone.utc)
    now_iso = now_utc.isoformat()
    today_ymd = now_utc.astimezone(BR_TZ).strftime("%Y-%m-%d")

    discovery_client = GeSportsApiClient(timeout=15)
    all_comps = [c for c in discovery_client.discover_catalog(seed) if c.get("enabled", True)]
    print(f"[sync] Iniciando coleta paralela de {len(all_comps)} competições do GE...")

    index_items: List[Dict[str, Any]] = []
    all_live: List[Dict[str, Any]] = []
    all_today: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(sync_one, comp, now_iso, today_ymd): comp["key"] for comp in all_comps}
        for fut in as_completed(futures):
            result = fut.result()
            if result:
                meta, live_rows, today_rows = result
                index_items.append(meta)
                all_live.extend(live_rows)
                all_today.extend(today_rows)

    all_live.sort(key=lambda x: str((x.get("match") or {}).get("date") or ""))
    all_today.sort(key=lambda x: (
        0 if str((x.get("match") or {}).get("status") or "") in ("live", "halftime") else 1,
        str((x.get("match") or {}).get("date") or ""),
    ))

    (OUT_DIR / "live.json").write_text(
        json.dumps({"generated_at": now_iso, "total": len(all_live), "matches": all_live}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (OUT_DIR / "today.json").write_text(
        json.dumps({"generated_at": now_iso, "date": today_ymd, "total": len(all_today), "matches": all_today}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    index_items.sort(key=lambda x: (-x["live"], -x["matches"], x["name"].lower()))
    total_matches = sum(x["matches"] for x in index_items)
    (OUT_DIR / "index.json").write_text(
        json.dumps(
            {
                "generated_at": now_iso,
                "total_competitions": len(index_items),
                "total_matches": total_matches,
                "live_matches": len(all_live),
                "today_matches": len(all_today),
                "live_endpoint": "./live.json",
                "today_endpoint": "./today.json",
                "competitions": index_items,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"[sync] Concluído: {len(index_items)} competições, {total_matches} jogos, {len(all_live)} em tempo real, {len(all_today)} hoje.")


if __name__ == "__main__":
    main()
