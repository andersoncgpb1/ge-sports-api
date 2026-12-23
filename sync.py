"""
Orquestrador paralelo otimizado (v7) de TODAS as competições do GE -> JSON estático (GitHub Pages).
- Rodadas coletadas em paralelo (api_client.py) + modo --live-only focado na rodada ativa com merge inteligente.
- Hash de conteúdo (SHA-256) por competição e por feed: só grava arquivos quando dados reais mudam (zero commits vazios).
- JSON minificado para reduzir tamanho em ~35-45% e acelerar leitura pelo WordPress e vMix.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from scripts.ge_api import GeSportsApiClient

ROOT = Path(__file__).resolve().parent
COMPETITIONS_FILE = ROOT / "competitions.json"
OUT_DIR = ROOT / "docs" / "api"
VMIX_DIR = OUT_DIR / "vmix"
BR_TZ = dt.timezone(dt.timedelta(hours=-3))


def format_date_br(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    m_br = re.match(r"^(\d{2})-(\d{2})-(\d{4})(?:[ T](\d{2}:\d{2})(?::\d{2})?)?$", s)
    if m_br:
        d, mo, y, hm = m_br.groups()
        return f"{d}-{mo}-{y} {hm}".strip() if hm else f"{d}-{mo}-{y}"
    try:
        iso = s[:-1] + "+00:00" if s.endswith("Z") else s
        parsed = dt.datetime.fromisoformat(iso)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(BR_TZ)
        return parsed.strftime("%d-%m-%Y %H:%M") if ("T" in s or " " in s) else parsed.strftime("%d-%m-%Y")
    except Exception:
        pass
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?", s)
    if m_iso:
        y, mo, d, hm = m_iso.groups()
        return f"{d}-{mo}-{y} {hm}".strip() if hm else f"{d}-{mo}-{y}"
    return s


def date_sort_key(raw: str) -> str:
    s = format_date_br(raw)
    m = re.match(r"^(\d{2})-(\d{2})-(\d{4})(?: (\d{2}:\d{2}))?", s)
    if m:
        d, mo, y, hm = m.groups()
        return f"{y}-{mo}-{d} {hm or '00:00'}"
    return s


def compute_content_hash(payload: Any) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def read_existing_json(path: Path) -> Optional[Any]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_json_if_changed(path: Path, payload: Any, content_hash: str) -> Tuple[bool, str]:
    """Escreve JSON minificado somente se content_hash mudou. Retorna (escreveu?, timestamp_efetivo)."""
    existing = read_existing_json(path)
    if isinstance(existing, dict) and existing.get("content_hash") == content_hash:
        return (False, str(existing.get("generated_at") or ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    ts = str(payload.get("generated_at") or "") if isinstance(payload, dict) else ""
    return (True, ts)


def write_list_json_if_changed(path: Path, rows: List[Dict[str, Any]], ignore_keys: Tuple[str, ...] = ("atualizado_em",)) -> bool:
    existing = read_existing_json(path)
    def strip_keys(items: Any) -> Any:
        if not isinstance(items, list):
            return items
        out = []
        for it in items:
            if isinstance(it, dict):
                out.append({k: v for k, v in it.items() if k not in ignore_keys})
            else:
                out.append(it)
        return out

    if isinstance(existing, list) and compute_content_hash(strip_keys(existing)) == compute_content_hash(strip_keys(rows)):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return True


def build_vmix_standings_rows(comp_payload: Dict[str, Any], teams: List[Dict[str, Any]], standings: List[Dict[str, Any]], now_iso: str) -> List[Dict[str, Any]]:
    team_by_name: Dict[str, Dict[str, Any]] = {}
    for t in teams:
        nm = str(t.get("name") or "").strip().lower()
        if nm:
            team_by_name[nm] = t
    rows_out: List[Dict[str, Any]] = []
    for st in standings:
        phase = str(st.get("phase") or "Classificação")
        group = str(st.get("name") or "") or "Geral"
        for idx, r in enumerate(st.get("rows") or [], start=1):
            tname = str(r.get("nome_popular") or r.get("team") or "").strip()
            if not tname:
                continue
            vals = r.get("values") if isinstance(r.get("values"), dict) else {}
            def pick(*keys: str, default: Any = 0) -> Any:
                for k in keys:
                    if k in vals and vals[k] not in (None, ""):
                        return vals[k]
                    if k in r and r[k] not in (None, ""):
                        return r[k]
                return default
            tinfo = team_by_name.get(tname.lower(), {})
            sigla = str(tinfo.get("abbreviation") or tinfo.get("short_name") or "").upper()
            if not sigla:
                sigla = "".join(ch for ch in tname if ch.isalnum())[:3].upper()
            pts = pick("pontos", "points", "pts", "p", default=0)
            j = pick("jogos", "played", "matchesPlayed", "j", default=0)
            v = pick("vitorias", "wins", "v", default=0)
            e = pick("empates", "draws", "e", default=0)
            d = pick("derrotas", "losses", "d", default=0)
            gp = pick("gols_pro", "goals_for", "goalsFor", "gp", "pontos_pro", "pp", default=0)
            gc = pick("gols_contra", "goals_against", "goalsAgainst", "gc", "pontos_contra", "pc", default=0)
            sg = pick("saldo_gols", "goal_difference", "goalDifference", "sg", "saldo_pontos", "sp", default=0)
            apr = pick("aproveitamento", "percentual", "pct", default="")
            if apr == "" and isinstance(j, (int, float)) and j > 0 and isinstance(pts, (int, float)):
                apr = round((float(pts) / (float(j) * 3.0)) * 100.0, 1)
            rows_out.append({
                "posicao": int(pick("ordem", "position", default=idx) or idx),
                "time": tname,
                "sigla": sigla,
                "escudo": str(tinfo.get("crest_url") or r.get("escudo") or ""),
                "pontos": pts,
                "jogos": j,
                "vitorias": v,
                "empates": e,
                "derrotas": d,
                "gols_pro": gp,
                "gols_contra": gc,
                "saldo_gols": sg,
                "aproveitamento": str(apr) if apr != "" else "0",
                "grupo": group,
                "fase": phase,
                "campeonato": str(comp_payload.get("name") or ""),
                "temporada": str(comp_payload.get("season") or ""),
                "atualizado_em": now_iso,
            })
    return rows_out


def build_vmix_live_rows(live_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows_out: List[Dict[str, Any]] = []
    for item in live_items:
        comp = item.get("competition") or {}
        ht = item.get("home_team") or {}
        at = item.get("away_team") or {}
        m = item.get("match") or {}
        hs = "" if m.get("home_score") is None else str(m.get("home_score"))
        as_ = "" if m.get("away_score") is None else str(m.get("away_score"))
        rows_out.append({
            "campeonato": str(comp.get("name") or ""),
            "rodada": str(m.get("round") or ""),
            "status": str(m.get("status") or ""),
            "data": format_date_br(str(m.get("date") or ""))[:10],
            "hora": format_date_br(str(m.get("date") or ""))[11:16],
            "data_hora": format_date_br(str(m.get("date") or "")),
            "estadio": str(m.get("venue") or ""),
            "mandante": str(ht.get("name") or ""),
            "mandante_sigla": str(ht.get("abbreviation") or "").upper(),
            "mandante_escudo": str(ht.get("crest_url") or ""),
            "gols_mandante": hs,
            "visitante": str(at.get("name") or ""),
            "visitante_sigla": str(at.get("abbreviation") or "").upper(),
            "visitante_escudo": str(at.get("crest_url") or ""),
            "gols_visitante": as_,
            "placar": f"{hs} x {as_}" if hs != "" and as_ != "" else "x",
        })
    return rows_out


def _merge_live_matches(existing_matches: List[Dict[str, Any]], fresh_matches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Preserva todas as rodadas anteriores no modo --live-only e atualiza os jogos retornados na rodada ativa."""
    by_sid: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for row in existing_matches:
        sid = str((row.get("match") or {}).get("source_id") or "")
        if sid:
            by_sid[sid] = row
            order.append(sid)
    for row in fresh_matches:
        sid = str((row.get("match") or {}).get("source_id") or "")
        if not sid:
            continue
        if sid not in by_sid:
            order.append(sid)
        by_sid[sid] = row
    return [by_sid[sid] for sid in order if sid in by_sid]


def sync_one(comp: Dict[str, Any], now_iso: str, today_ymd: str, live_only: bool = False) -> Optional[Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]]:
    key = comp["key"]
    client = GeSportsApiClient(timeout=15)
    try:
        res = client.fetch_competition(comp, live_only=live_only)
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

        out_file = OUT_DIR / f"{key}.json"
        existing = read_existing_json(out_file) if live_only else None

        matches_list = res.matches
        teams_list = res.teams
        standings_list = res.standings

        if live_only and isinstance(existing, dict):
            prev_matches = existing.get("matches") if isinstance(existing.get("matches"), list) else []
            if len(prev_matches) > len(matches_list):
                matches_list = _merge_live_matches(prev_matches, matches_list)
            prev_teams = existing.get("teams") if isinstance(existing.get("teams"), list) else []
            if len(prev_teams) > len(teams_list):
                tmap = {str(t.get("source_id") or t.get("name")): t for t in prev_teams if isinstance(t, dict)}
                for t in teams_list:
                    if isinstance(t, dict):
                        tmap[str(t.get("source_id") or t.get("name"))] = t
                teams_list = list(tmap.values())
            if not standings_list and isinstance(existing.get("standings"), list):
                standings_list = existing["standings"]

        live_rows: List[Dict[str, Any]] = []
        today_rows: List[Dict[str, Any]] = []
        for item in matches_list:
            item["competition"] = comp_payload
            m = item.get("match") or {}
            st = str(m.get("status") or "").lower()
            mdate = format_date_br(str(m.get("date") or ""))
            m["date"] = mdate
            if st in ("live", "halftime"):
                live_rows.append(item)
            if mdate.startswith(today_ymd) or st in ("live", "halftime"):
                today_rows.append(item)

        core_data = {
            "competition": comp_payload,
            "phase": res.phase,
            "teams": teams_list,
            "matches": matches_list,
            "standings": standings_list,
        }
        c_hash = compute_content_hash(core_data)

        out_payload = {
            "generated_at": now_iso,
            "content_hash": c_hash,
            "timezone": "UTC-3",
            "competition": comp_payload,
            "phase": res.phase,
            "counts": {
                "teams": len(teams_list),
                "matches": len(matches_list),
                "standings": len(standings_list),
                "live": len(live_rows),
            },
            "captured_endpoints": res.captured_endpoints[:10],
            "teams": teams_list,
            "matches": matches_list,
            "standings": standings_list,
        }
        changed, eff_ts = write_json_if_changed(out_file, out_payload, c_hash)
        vmix_rows = build_vmix_standings_rows(comp_payload, teams_list, standings_list, eff_ts or now_iso)
        if vmix_rows:
            write_list_json_if_changed(VMIX_DIR / f"tabela-{key}.json", vmix_rows)

        tag = "ATUALIZADO" if changed else "SEM MUDANÇA"
        print(f"[sync] {tag} {key} ({c_hash[:8]}): {len(matches_list)} jogos ({len(live_rows)} em tempo real), {len(teams_list)} times, {len(standings_list)} tabela(s)")
        meta = {
            "key": key,
            "name": comp_payload["name"],
            "season": res.season,
            "group": res.group,
            "sport": res.sport,
            "matches": len(matches_list),
            "live": len(live_rows),
            "teams": len(teams_list),
            "standings": len(standings_list),
            "content_hash": c_hash,
            "endpoint": f"./{key}.json",
            "source_url": res.url,
            "updated_at": eff_ts or now_iso,
        }
        return (meta, live_rows, today_rows)
    except Exception as exc:
        print(f"[sync] ERRO em {key}: {exc}")
        return None


def main() -> None:
    live_only = "--live-only" in sys.argv
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seed: List[Dict[str, Any]] = json.loads(COMPETITIONS_FILE.read_text(encoding="utf-8"))
    now_br = dt.datetime.now(BR_TZ)
    now_iso = now_br.strftime("%d-%m-%Y %H:%M:%S")
    today_ymd = now_br.strftime("%d-%m-%Y")

    existing_index_by_key: Dict[str, Dict[str, Any]] = {}
    existing_idx_file = OUT_DIR / "index.json"
    if live_only and existing_idx_file.exists():
        try:
            old_idx = json.loads(existing_idx_file.read_text(encoding="utf-8"))
            for it in old_idx.get("competitions") or []:
                if isinstance(it, dict) and it.get("key"):
                    existing_index_by_key[str(it["key"])] = it
        except Exception:
            existing_index_by_key = {}

    if live_only and existing_index_by_key:
        active_keys = set()
        for k, it in existing_index_by_key.items():
            if int(it.get("live") or 0) > 0:
                active_keys.add(k)
        today_file = OUT_DIR / "today.json"
        if today_file.exists():
            try:
                td = json.loads(today_file.read_text(encoding="utf-8"))
                for row in td.get("matches") or []:
                    comp_obj = row.get("competition") or {}
                    src_id = str(comp_obj.get("source_id") or "")
                    for k in existing_index_by_key:
                        if src_id.startswith(f"ge-api-{k}-"):
                            active_keys.add(k)
            except Exception:
                pass
        if not active_keys:
            print("[sync:live] Nenhum jogo em tempo real ou hoje para atualizar.")
            return
        all_comps = []
        seed_by_key = {str(c.get("key") or ""): c for c in seed}
        for k in sorted(active_keys):
            if k in seed_by_key:
                all_comps.append(seed_by_key[k])
            elif k in existing_index_by_key:
                it = existing_index_by_key[k]
                all_comps.append({
                    "key": k,
                    "name": it.get("name") or k,
                    "season": it.get("season") or "2026",
                    "group": it.get("group") or "",
                    "sport": it.get("sport") or "football",
                    "url": it.get("source_url") or "",
                    "enabled": True,
                })
        print(f"[sync:live] Atualizando rapidamente {len(all_comps)} competições ativas (rodada atual)...")
    else:
        discovery_client = GeSportsApiClient(timeout=15)
        all_comps = [c for c in discovery_client.discover_catalog(seed) if c.get("enabled", True)]
        print(f"[sync] Iniciando coleta paralela de {len(all_comps)} competições do GE...")

    index_items: List[Dict[str, Any]] = []
    all_live: List[Dict[str, Any]] = []
    all_today: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(sync_one, comp, now_iso, today_ymd, live_only): comp["key"] for comp in all_comps}
        for fut in as_completed(futures):
            try:
                result = fut.result(timeout=90)
            except Exception as exc:
                print(f"[sync] TIMEOUT/ERRO em {futures.get(fut)}: {exc}")
                result = None
            if result:
                meta, live_rows, today_rows = result
                index_items.append(meta)
                all_live.extend(live_rows)
                all_today.extend(today_rows)

    if live_only and existing_index_by_key:
        updated_keys = {str(it["key"]) for it in index_items}
        for k, old_it in existing_index_by_key.items():
            if k not in updated_keys:
                index_items.append(old_it)

    all_live.sort(key=lambda x: date_sort_key(str((x.get("match") or {}).get("date") or "")))
    all_today.sort(key=lambda x: (
        0 if str((x.get("match") or {}).get("status") or "") in ("live", "halftime") else 1,
        date_sort_key(str((x.get("match") or {}).get("date") or "")),
    ))

    live_hash = compute_content_hash(all_live)
    write_json_if_changed(
        OUT_DIR / "live.json",
        {"generated_at": now_iso, "content_hash": live_hash, "timezone": "UTC-3", "total": len(all_live), "matches": all_live},
        live_hash,
    )

    today_hash = compute_content_hash({"date": today_ymd, "matches": all_today})
    write_json_if_changed(
        OUT_DIR / "today.json",
        {"generated_at": now_iso, "content_hash": today_hash, "timezone": "UTC-3", "date": today_ymd, "total": len(all_today), "matches": all_today},
        today_hash,
    )

    index_items.sort(key=lambda x: (-x["live"], -x["matches"], x["name"].lower()))
    total_matches = sum(x["matches"] for x in index_items)
    idx_core = [
        {k: v for k, v in it.items() if k != "updated_at"}
        for it in index_items
    ]
    idx_hash = compute_content_hash({"live_hash": live_hash, "today_hash": today_hash, "competitions": idx_core})
    write_json_if_changed(
        OUT_DIR / "index.json",
        {
            "generated_at": now_iso,
            "content_hash": idx_hash,
            "timezone": "UTC-3",
            "total_competitions": len(index_items),
            "total_matches": total_matches,
            "live_matches": len(all_live),
            "today_matches": len(all_today),
            "live_hash": live_hash,
            "today_hash": today_hash,
            "live_endpoint": "./live.json",
            "today_endpoint": "./today.json",
            "competitions": index_items,
        },
        idx_hash,
    )

    VMIX_DIR.mkdir(parents=True, exist_ok=True)
    vmix_index = [
        {
            "key": it["key"],
            "campeonato": it["name"],
            "temporada": it["season"],
            "tabelas": it["standings"],
            "tabela_json": f"https://andersoncgpb1.github.io/ge-sports-api/api/vmix/tabela-{it['key']}.json",
        }
        for it in index_items if it.get("standings", 0) > 0
    ]
    write_list_json_if_changed(VMIX_DIR / "index.json", vmix_index, ignore_keys=())
    write_list_json_if_changed(VMIX_DIR / "live.json", build_vmix_live_rows(all_live), ignore_keys=())
    print(f"[sync] Concluído: {len(index_items)} competições, {total_matches} jogos, {len(all_live)} em tempo real, {len(all_today)} hoje.")


if __name__ == "__main__":
    main()
