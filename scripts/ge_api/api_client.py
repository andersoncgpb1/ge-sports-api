"""
Cliente completo para TODAS as competições do GE (catálogo automático + GEQL moderno + API clássica).
Compatível com kalil0321/reverse-api-engineer e com o tema WordPress blog-anderson-souza.
"""
from __future__ import annotations

import datetime as dt

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from concurrent.futures import ThreadPoolExecutor
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


@dataclass
class GeCompetitionResult:
    key: str
    name: str
    season: str
    url: str
    group: str = "Competições GE"
    sport: str = "football"
    phase: str = ""
    teams: List[Dict[str, Any]] = field(default_factory=list)
    matches: List[Dict[str, Any]] = field(default_factory=list)
    standings: List[Dict[str, Any]] = field(default_factory=list)
    captured_endpoints: List[str] = field(default_factory=list)


class GeSportsApiClient:
    """Cliente HTTP rápido (GEQL Persisted Query + API clássica do GE + catálogo completo)."""

    CATALOG_URL = "https://interativos.ge.globo.com/tabelas/"
    GEQL_URL = "https://geql.globo.com/graphql"
    GEQL_HASH = "9a107fa3e8c94f0c9c71256ddd18ed6cd8c8060c9fb42667269d7c5333ce0cea"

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
        retry = Retry(
            total=2,
            connect=2,
            read=2,
            backoff_factor=0.35,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET"]),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update(self.DEFAULT_HEADERS)

    @staticmethod
    def _slugify(value: str) -> str:
        s = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
        s = re.sub(r"[^a-z0-9]+", "-", s.lower().strip())
        return s.strip("-") or "item"

    @staticmethod
    def _sport_from_url(url: str) -> str:
        if "/volei/" in url:
            return "volleyball"
        if "/basquete/" in url:
            return "basketball"
        if "/futebol-americano/" in url:
            return "american-football"
        return "football"

    def discover_catalog(self, seed: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Descobre todas as tabelas públicas em interativos.ge.globo.com/tabelas/ e mescla com o catálogo base."""
        by_url: Dict[str, Dict[str, Any]] = {}
        used_keys = set()
        for item in seed:
            u = str(item.get("url") or "").strip()
            if not u.startswith("https://ge.globo.com/"):
                continue
            if not u.endswith("/"):
                u += "/"
            by_url[u] = dict(item, url=u)
            used_keys.add(item["key"])

        try:
            resp = self.session.get(self.CATALOG_URL, timeout=20)
            if resp.status_code == 200:
                html = resp.text
                links = re.findall(
                    r'<a\b[^>]*href=["\'](https?://(?:ge|globoesporte)\.globo\.com/[^"\'#?]+)["\'][^>]*>(.*?)</a>',
                    html,
                    re.I | re.S,
                )
                added = 0
                for raw_href, raw_label in links:
                    href = re.sub(r"^https?://globoesporte\.globo\.com/", "https://ge.globo.com/", raw_href, flags=re.I)
                    if not href.endswith("/"):
                        href += "/"
                    # Apenas URLs de competições/tabelas (evita notícias, vídeos, times, etc.)
                    if not re.search(r"^https://ge\.globo\.com/(?:[a-z]{2}/)?(?:futebol|basquete|volei|futebol-americano)/", href):
                        continue
                    if any(bad in href for bad in ("/noticia/", "/video/", "/times/", "/jogo/", "/agenda", "/ao-vivo", "/especial/")):
                        continue
                    if href in by_url:
                        continue
                    label = re.sub(r"<[^>]+>", " ", raw_label)
                    label = re.sub(r"\s+", " ", label).strip()
                    if not label or len(label) < 3 or len(label) > 80:
                        continue
                    key = self._slugify(label)
                    if key in used_keys:
                        key = f"{key}-{hashlib.md5(href.encode()).hexdigest()[:6]}"
                    used_keys.add(key)
                    m_yr = re.search(r"\b(20\d{2})\b", label)
                    by_url[href] = {
                        "key": key,
                        "name": label,
                        "season": m_yr.group(1) if m_yr else "2026",
                        "group": "Descobertas no GE",
                        "sport": self._sport_from_url(href),
                        "url": href,
                        "enabled": True,
                    }
                    added += 1
                print(f"[catalog] {len(by_url)} competições no total ({added} novas descobertas ao vivo no GE)")
        except Exception as exc:
            print(f"[catalog] Aviso ao ler {self.CATALOG_URL}: {exc} (usando catálogo base de {len(by_url)} competições)")

        return list(by_url.values())

    @staticmethod
    def _extract_embedded_json(script_text: str, var_name: str) -> Any:
        m = re.search(rf"\b(?:const|let|var)\s+{re.escape(var_name)}\s*=\s*([\[{{])", script_text)
        if not m:
            m = re.search(rf'"{re.escape(var_name)}"\s*:\s*([\[{{])', script_text)
        if not m:
            return None
        start = m.start(1)
        opener = script_text[start]
        closer = "]" if opener == "[" else "}"
        depth = 0
        in_str = False
        esc = False
        for i in range(start, min(len(script_text), start + 1_500_000)):
            ch = script_text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(script_text[start : i + 1])
                    except Exception:
                        return None
        return None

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
        if not isinstance(node, (dict, list)) or depth > 22:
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
                date_iso = self._format_br_datetime(raw_date, raw_hour)

                if schema == "legacy":
                    hs = node.get("placar_oficial_mandante")
                    as_ = node.get("placar_oficial_visitante")
                    hp = node.get("placar_penaltis_mandante")
                    ap = node.get("placar_penaltis_visitante")
                else:
                    sc = node.get("score") or node.get("scoreboard") or {}
                    if not isinstance(sc, dict):
                        sc = {}
                    hs = node.get("firstContestantScore", node.get("homeScore", sc.get("firstContestant", sc.get("home"))))
                    as_ = node.get("secondContestantScore", node.get("awayScore", sc.get("secondContestant", sc.get("away"))))
                    hp = node.get("firstContestantPenalties", node.get("homePenalties"))
                    ap = node.get("secondContestantPenalties", node.get("awayPenalties"))
                    if isinstance(hs, dict):
                        hs = hs.get("total", hs.get("value"))
                    if isinstance(as_, dict):
                        as_ = as_.get("total", as_.get("value"))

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

                raw_url = self._extract_match_url_from_node(node)

                key = (
                    f"ge-match-{mid}"
                    if str(mid).isdigit()
                    else "ge-match-"
                    + hashlib.md5(f"{home_team['source_id']}|{away_team['source_id']}|{round_label}".encode()).hexdigest()[:14]
                )
                has_score = hs is not None and as_ is not None and str(hs) != "" and str(as_) != ""
                status = self._detect_match_status(node, has_score, date_iso)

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

    BR_TZ = dt.timezone(dt.timedelta(hours=-3))

    @classmethod
    def _format_br_datetime(cls, raw_date: str, raw_hour: str = "") -> str:
        """Normalize GE date/time to dd-mm-aaaa HH:MM (or dd-mm-aaaa) in UTC-3."""
        ds = (raw_date or "").strip()
        hs = (raw_hour or "").strip()
        if not ds:
            return ""
        # Already dd-mm-aaaa...
        m_br = re.match(r"^(\d{2})-(\d{2})-(\d{4})(?:[ T](\d{2}:\d{2})(?::\d{2})?)?$", ds)
        if m_br:
            d, mo, y, hm = m_br.groups()
            hm = hm or (hs[:5] if len(hs) >= 5 else "")
            return f"{d}-{mo}-{y} {hm}".strip()
        # Combine YYYY-MM-DD + HH:MM
        if len(ds) == 10 and re.match(r"^\d{4}-\d{2}-\d{2}$", ds):
            y, mo, d = ds.split("-")
            hm = hs[:5] if len(hs) >= 5 else ""
            return f"{d}-{mo}-{y} {hm}".strip()
        # Full ISO timestamp (with or without Z / offset)
        try:
            iso = ds[:-1] + "+00:00" if ds.endswith("Z") else ds
            parsed = dt.datetime.fromisoformat(iso)
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(cls.BR_TZ)
            return parsed.strftime("%d-%m-%Y %H:%M")
        except Exception:
            pass
        # Fallback YYYY-MM-DD... prefix
        m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?", ds)
        if m_iso:
            y, mo, d, hm = m_iso.groups()
            hm = hm or (hs[:5] if len(hs) >= 5 else "")
            return f"{d}-{mo}-{y} {hm}".strip()
        return ds

    @classmethod
    def _parse_br_datetime(cls, value: str) -> Optional[dt.datetime]:
        ds = (value or "").strip()
        if not ds:
            return None
        m_br = re.match(r"^(\d{2})-(\d{2})-(\d{4})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?$", ds)
        if m_br:
            d, mo, y, hh, mm, ss = m_br.groups()
            return dt.datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0), int(ss or 0), tzinfo=cls.BR_TZ)
        try:
            iso = ds[:-1] + "+00:00" if ds.endswith("Z") else ds
            parsed = dt.datetime.fromisoformat(iso)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=cls.BR_TZ)
            return parsed.astimezone(cls.BR_TZ)
        except Exception:
            return None

    @classmethod
    def _detect_match_status(cls, node: Dict[str, Any], has_score: bool, date_iso: str) -> str:
        """Detect live, halftime, finished, postponed, cancelled or scheduled from GE payload + kickoff time."""
        tokens = []
        for k in ("status", "matchStatus", "situation", "situacao", "estado", "period", "periodo", "status_jogo", "phase_status"):
            v = node.get(k)
            if isinstance(v, str) and v.strip():
                tokens.append(v.strip().lower())
            elif isinstance(v, dict):
                for sk in ("id", "slug", "label", "name", "nome", "status"):
                    sv = v.get(sk)
                    if isinstance(sv, str) and sv.strip():
                        tokens.append(sv.strip().lower())
        for tk in ("transmissao", "transmission", "broadcast"):
            tv = node.get(tk)
            if isinstance(tv, dict):
                bs = tv.get("broadcast_status") or tv.get("status")
                if isinstance(bs, dict):
                    for sk in ("id", "label", "slug", "name"):
                        sv = bs.get(sk)
                        if isinstance(sv, str) and sv.strip():
                            tokens.append(sv.strip().lower())
                elif isinstance(bs, str) and bs.strip():
                    tokens.append(bs.strip().lower())
                if tv.get("em_andamento") is True or tv.get("live") is True:
                    tokens.append("em_andamento")

        joined = " | ".join(tokens)

        # Explicit booleans
        if node.get("cancelado") is True or node.get("cancelled") is True:
            return "cancelled"
        if node.get("adiado") is True or node.get("postponed") is True:
            return "postponed"
        if node.get("em_andamento") is True or node.get("isLive") is True or node.get("live") is True:
            if any(w in joined for w in ("intervalo", "halftime", "half_time", "half-time")):
                return "halftime"
            return "live"
        if node.get("encerrado") is True or node.get("finalizado") is True or node.get("finished") is True:
            return "finished"

        # Explicit status strings
        if any(w in joined for w in ("cancelad", "cancelled", "canceled", "w.o")):
            return "cancelled"
        if any(w in joined for w in ("adiad", "postponed", "suspens")):
            return "postponed"
        if any(w in joined for w in ("intervalo", "halftime", "half_time", "half-time", "break")):
            return "halftime"
        if any(w in joined for w in (
            "em_andamento", "em andamento", "in_progress", "in progress", "ao_vivo", "ao vivo",
            "live", "playing", "first_half", "second_half", "1º tempo", "2º tempo", "prorroga", "penaltis_em_andamento"
        )):
            return "live"
        if any(w in joined for w in ("encerrad", "finalizad", "finished", "ended", "full_time", "fulltime", "ft", "pos_jogo", "pos-jogo", "post_game", "after_match", "terminad")):
            return "finished"

        # Explicit false live flag when match already has a score -> finished!
        explicit_not_live = (
            node.get("em_andamento") is False
            or node.get("isLive") is False
            or node.get("live") is False
            or (isinstance(node.get("transmissao"), dict) and node["transmissao"].get("em_andamento") is False)
        )
        if has_score and explicit_not_live:
            return "finished"

        # Time-window inference in Brasília time (UTC-3) when GE omits explicit status string
        if date_iso:
            try:
                now_br = dt.datetime.now(cls.BR_TZ)
                parsed_dt = cls._parse_br_datetime(date_iso)
                if parsed_dt is None:
                    return "scheduled"
                diff_min = (now_br - parsed_dt).total_seconds() / 60.0
                if has_score:
                    # Started between 0 and 115 minutes ago with a live score and no "finished" flag -> live!
                    if -5 <= diff_min <= 115:
                        return "live"
                    return "finished"
                else:
                    # Kickoff already passed (0..110 min ago) and jogo_ja_comecou is True -> live
                    if node.get("jogo_ja_comecou") is True and 0 <= diff_min <= 110:
                        return "live"
                    return "scheduled"
            except Exception:
                pass

        return "finished" if has_score else "scheduled"


    @staticmethod
    def _extract_match_url_from_node(node: Dict[str, Any]) -> str:
        candidates: List[str] = []
        for k in ("transmissao", "transmission", "broadcast"):
            obj = node.get(k)
            if isinstance(obj, dict):
                for sk in ("url", "permalink", "canonicalUrl", "matchUrl"):
                    v = obj.get(sk)
                    if isinstance(v, str) and v.strip():
                        candidates.append(v.strip())
                sub = obj.get("broadcast")
                if isinstance(sub, dict) and isinstance(sub.get("url"), str):
                    candidates.append(sub["url"].strip())
            elif isinstance(obj, str) and obj.strip():
                candidates.append(obj.strip())
        for k in ("url_transmissao", "matchUrl", "permalink", "canonicalUrl", "editorialUrl", "url"):
            v = node.get(k)
            if isinstance(v, str) and v.strip():
                candidates.append(v.strip())
        for u in candidates:
            if u.startswith("//"):
                u = "https:" + u
            elif u.startswith("/"):
                u = "https://ge.globo.com" + u
            u = re.sub(r"^https?://globoesporte\.globo\.com/", "https://ge.globo.com/", u, flags=re.I)
            if re.match(r"^https://ge\.globo\.com/.+/jogo/\d{2}-\d{2}-\d{4}/[a-z0-9_-]+\.ghtml$", u, re.I):
                return u
        return ""

    @classmethod
    def _extract_html_match_urls(cls, html: str) -> List[tuple]:
        out: List[tuple] = []
        seen = set()
        for m in re.finditer(
            r'(?:https?:)?//(?:ge|globoesporte)\.globo\.com/([a-z0-9/_-]+/jogo/(\d{2}-\d{2}-\d{4})/([a-z0-9_-]+)\.ghtml)',
            html.replace("\\/", "/"),
            re.I,
        ):
            full = "https://ge.globo.com/" + m.group(1).lstrip("/")
            if full in seen:
                continue
            seen.add(full)
            out.append((m.group(2), m.group(3).lower(), full))
        return out

    @classmethod
    def _match_url_score(cls, slug_part: str, home_name: str, away_name: str) -> int:
        hs = cls._slugify(home_name)
        as_ = cls._slugify(away_name)
        if not hs or not as_:
            return 0
        # Exact pair match
        if slug_part == f"{hs}-{as_}" or slug_part == f"{as_}-{hs}":
            return 100
        # Token overlap
        h_toks = [t for t in hs.split("-") if len(t) >= 3 and t not in ("fc", "ec", "sc", "ac", "esporte", "clube", "futebol", "atletico")]
        a_toks = [t for t in as_.split("-") if len(t) >= 3 and t not in ("fc", "ec", "sc", "ac", "esporte", "clube", "futebol", "atletico")]
        if not h_toks:
            h_toks = [hs]
        if not a_toks:
            a_toks = [as_]
        h_hit = any(t in slug_part for t in h_toks)
        a_hit = any(t in slug_part for t in a_toks)
        if h_hit and a_hit:
            return 80
        return 0

    def _probe_canonical_match_url(self, comp_url: str, date_dmy: str, home_name: str, away_name: str) -> str:
        hs = self._slugify(home_name)
        as_ = self._slugify(away_name)
        if not hs or not as_ or not date_dmy:
            return ""
        base = comp_url.rstrip("/")
        # Candidate paths: <comp_base>/jogo/DD-MM-YYYY/home-away.ghtml and /futebol/jogo/...
        m_sport = re.match(r"^(https://ge\.globo\.com/(?:[a-z]{2}/)?(?:futebol|basquete|volei|futebol-americano))(?:/|$)", base)
        bases = [base]
        if m_sport and m_sport.group(1) not in bases:
            bases.append(m_sport.group(1))
        for b in bases:
            cand = f"{b}/jogo/{date_dmy}/{hs}-{as_}.ghtml"
            try:
                r = self.session.head(cand, timeout=4, allow_redirects=True)
                if r.status_code == 200 and "/jogo/" in str(r.url):
                    return str(r.url)
            except Exception:
                continue
        return ""

    def _enrich_live_match_from_page(self, item: Dict[str, Any], comp_url: str) -> None:
        m = item.get("match") or {}
        ht = item.get("home_team") or {}
        at = item.get("away_team") or {}
        date_str = str(m.get("date") or "")
        parsed_dt = self._parse_br_datetime(date_str)
        st = str(m.get("status") or "").lower()
        now_br = dt.datetime.now(self.BR_TZ)

        in_live_window = st in ("live", "halftime")
        if not in_live_window and parsed_dt is not None and st not in ("finished", "cancelled", "postponed"):
            diff_min = (now_br - parsed_dt).total_seconds() / 60.0
            if -15 <= diff_min <= 155:
                in_live_window = True
        if not in_live_window:
            return

        match_url = str(m.get("ge_match_url") or "").strip()
        if not match_url and parsed_dt is not None:
            match_url = self._probe_canonical_match_url(
                comp_url,
                parsed_dt.strftime("%d-%m-%Y"),
                str(ht.get("name") or ""),
                str(at.get("name") or ""),
            )
            if match_url:
                m["ge_match_url"] = match_url
        if not match_url:
            return

        try:
            resp = self.session.get(match_url, timeout=7)
            if resp.status_code != 200:
                return
            mhtml = resp.text
        except Exception:
            return

        # Extrair objeto de transmissão do GE (const transmissao / var transmissao / "transmission" / "scoreboard")
        tr = None
        for var_nm in ("transmissao", "transmission", "tr"):
            obj = self._extract_embedded_json(mhtml, var_nm)
            if isinstance(obj, dict) and (obj.get("match") or obj.get("period") or obj.get("scoreboard") or obj.get("broadcast_status")):
                tr = obj
                break
        if not isinstance(tr, dict):
            return

        tr_match = tr.get("match") if isinstance(tr.get("match"), dict) else {}
        sb = tr_match.get("scoreboard") if isinstance(tr_match.get("scoreboard"), dict) else (tr.get("scoreboard") if isinstance(tr.get("scoreboard"), dict) else {})
        hs = sb.get("home") if "home" in sb else sb.get("firstContestant")
        as_ = sb.get("away") if "away" in sb else sb.get("secondContestant")
        if isinstance(hs, dict):
            hs = hs.get("total", hs.get("value"))
        if isinstance(as_, dict):
            as_ = as_.get("total", as_.get("value"))

        if hs is not None and as_ is not None and str(hs).isdigit() and str(as_).isdigit():
            m["home_score"] = int(hs)
            m["away_score"] = int(as_)

        pen = sb.get("penalties") if isinstance(sb.get("penalties"), dict) else {}
        hp = pen.get("home") if "home" in pen else sb.get("homePenalties")
        ap = pen.get("away") if "away" in pen else sb.get("awayPenalties")
        if hp is not None and str(hp).isdigit():
            m["home_penalties"] = int(hp)
        if ap is not None and str(ap).isdigit():
            m["away_penalties"] = int(ap)

        period = tr.get("period")
        period_id = str(period.get("id") if isinstance(period, dict) else (period or "")).upper()
        period_label = str(period.get("label") if isinstance(period, dict) else "").strip()
        bstatus = tr.get("broadcast_status") or tr.get("status")
        b_id = str(bstatus.get("id") if isinstance(bstatus, dict) else (bstatus or "")).upper()

        if any(k in period_id or k in b_id for k in ("ENCERRAD", "POS_JOGO", "FIM", "FINALIZ", "FINISHED", "AFTER")):
            m["status"] = "finished"
        elif any(k in period_id or k in b_id for k in ("INTERVALO", "HALF_TIME", "HALFTIME")):
            m["status"] = "halftime"
        elif any(k in period_id or k in b_id for k in ("PRIMEIRO_TEMPO", "SEGUNDO_TEMPO", "PRORROG", "PENALTI", "EM_ANDAMENTO", "AO_VIVO", "LIVE", "IN_PROGRESS", "QUARTO", "SET")):
            m["status"] = "live"
        elif m.get("home_score") is not None and m.get("away_score") is not None and period_id not in ("PRE_JOGO", "AGENDADO"):
            m["status"] = "live"

        if period_label:
            m["period_label"] = period_label

    def _collect_modern_standings(self, st: Dict[str, Any], standings_out: List[Dict[str, Any]], season: str) -> None:
        cols = [
            {
                "slug": str(c.get("slug") or ""),
                "name": str(c.get("name") or ""),
                "shortname": str(c.get("shortname") or c.get("name") or ""),
                "order": int(c.get("order") or 0),
            }
            for c in (st.get("standingColumns") or [])
            if isinstance(c, dict)
        ]
        cols.sort(key=lambda c: c["order"])

        def walk(node: Any, cur_phase: str = "") -> None:
            if isinstance(node, list):
                for it in node:
                    walk(it, cur_phase)
                return
            if not isinstance(node, dict):
                return
            if isinstance(node.get("phase"), dict) and node["phase"].get("name"):
                cur_phase = str(node["phase"]["name"])
            ratings = node.get("ratings") or node.get("standings")
            if isinstance(ratings, list) and ratings and isinstance(ratings[0], dict) and ratings[0].get("contestant"):
                rows = []
                for r in ratings:
                    cd = (r.get("contestant") or {}).get("contestantData") or {}
                    tname = str(cd.get("popularName") or cd.get("name") or (r.get("contestant") or {}).get("label") or "").strip()
                    if not tname:
                        continue
                    vals = {
                        str(v.get("slug") or ""): v.get("value")
                        for v in (r.get("standingColumns") or [])
                        if isinstance(v, dict) and "value" in v
                    }
                    rows.append({"position": int(r.get("order") or 0), "team": tname, "values": vals})
                if rows:
                    standings_out.append({
                        "phase": cur_phase,
                        "season": season,
                        "name": str(node.get("name") or ""),
                        "columns": cols,
                        "rows": rows,
                    })
            for k, v in node.items():
                if k not in ("ratings", "standings", "matchesHistory") and isinstance(v, (dict, list)):
                    walk(v, cur_phase)

        walk(st.get("multisportStandings") or [])

    def fetch_competition(self, comp: Dict[str, Any], live_only: bool = False) -> GeCompetitionResult:
        url = comp["url"]
        resp = self.session.get(url, timeout=self.timeout)
        resp.raise_for_status()
        html = resp.text

        found: Dict[str, Dict[str, Any]] = {}
        teams: Dict[str, Dict[str, Any]] = {}
        standings: List[Dict[str, Any]] = []
        captured_endpoints: List[str] = []
        phase = ""
        season = str(comp.get("season") or "2026")

        modern_phase_slug = ""
        modern_tabela_id = ""
        # 1. Página moderna (<script id="tabela-context">) + GEQL Persisted Query
        m_ctx = re.search(r'<script\b[^>]*\bid=["\']tabela-context["\'][^>]*>(.*?)</script\s*>', html, re.I | re.S)
        if m_ctx:
            try:
                ctx = json.loads(m_ctx.group(1))
                st = ctx.get("getStandingData", {}).get("body", {}).get("standings", {})
                ed = st.get("championshipEdition", {})
                ed_slug = str(ed.get("slug") or "")
                m_yr = re.search(r"\b(20\d{2})\b", ed_slug)
                if m_yr:
                    season = m_yr.group(1)
                phase = str((ed.get("currentPhase") or {}).get("name") or "")
                modern_phase_slug = str((ed.get("currentPhase") or {}).get("slug") or "")
                for cand_id in (ed.get("id"), st.get("id"), ctx.get("tabelaId"), ctx.get("tabela_id")):
                    if isinstance(cand_id, str) and re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", cand_id, re.I):
                        modern_tabela_id = cand_id
                        break
                self._collect_modern_standings(st, standings, season)
                self._collect_matches_recursive(ctx, found, teams, phase=phase)
                if not live_only:
                    self._collect_rounds_via_geql(ctx, st, ed, found, teams, captured_endpoints, phase)
            except Exception as exc:
                print(f"[ge-modern] Erro em {comp['key']}: {exc}")

        # 2. Página clássica (<script> com listaJogos / classificacao / fase) + API REST clássica
        # Também roda como fallback se o modo moderno trouxe apenas 1 rodada (<= 15 jogos)
        if not m_ctx or len(found) <= 15:
            scripts_blob = "\n".join(re.findall(r"<script\b[^>]*>(.*?)</script\s*>", html, re.I | re.S))
            fase_obj = self._extract_embedded_json(scripts_blob, "fase")
            cls_obj = self._extract_embedded_json(scripts_blob, "classificacao")
            lista_obj = self._extract_embedded_json(scripts_blob, "listaJogos")
            if isinstance(fase_obj, dict) and fase_obj.get("nome") and not phase:
                phase = str(fase_obj["nome"])
            elif isinstance(cls_obj, dict) and isinstance(cls_obj.get("fase"), dict) and cls_obj["fase"].get("nome") and not phase:
                phase = str(cls_obj["fase"]["nome"])
            for cand_slug in (
                (fase_obj or {}).get("slug") if isinstance(fase_obj, dict) else "",
                ((cls_obj or {}).get("fase") or {}).get("slug") if isinstance(cls_obj, dict) else "",
            ):
                m_yr = re.search(r"\b(20\d{2})\b", str(cand_slug or ""))
                if m_yr:
                    season = m_yr.group(1)
                    break
            if lista_obj:
                self._collect_matches_recursive(lista_obj, found, teams, phase=phase)
            if cls_obj:
                self._collect_matches_recursive(cls_obj, found, teams, phase=phase)
                if isinstance(cls_obj, dict) and isinstance(cls_obj.get("classificacao"), list):
                    standings.append({"phase": phase, "season": season, "name": "", "rows": cls_obj["classificacao"]})

            clean_html = html.replace("\\/", "/")
            tabela_id = ""
            fase_slug = ""
            m_api = re.search(r"api\.globoesporte\.globo\.com/tabela/([a-zA-Z0-9-]+)/fase/([a-zA-Z0-9-]+)", clean_html)
            if m_api:
                tabela_id, fase_slug = m_api.group(1), m_api.group(2)
            else:
                m_uuid = re.search(
                    r'"(?:tabela_id|tabelaId|id_tabela|edicao_id)"\s*:\s*"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"',
                    clean_html,
                    re.I,
                )
                if m_uuid:
                    tabela_id = m_uuid.group(1)
                elif modern_tabela_id:
                    tabela_id = modern_tabela_id
                if isinstance(fase_obj, dict) and fase_obj.get("slug"):
                    fase_slug = str(fase_obj["slug"])
                elif isinstance(cls_obj, dict) and isinstance(cls_obj.get("fase"), dict) and cls_obj["fase"].get("slug"):
                    fase_slug = str(cls_obj["fase"]["slug"])
                elif modern_phase_slug:
                    fase_slug = modern_phase_slug

            if tabela_id and fase_slug:
                bulk_url = f"https://api.globoesporte.globo.com/tabela/{tabela_id}/fase/{fase_slug}/jogos/"
                try:
                    b_res = self.session.get(bulk_url, timeout=8)
                    if b_res.status_code == 200:
                        b_data = b_res.json()
                        if b_data:
                            captured_endpoints.append(bulk_url)
                            self._collect_matches_recursive(b_data, found, teams, phase=phase)
                except Exception:
                    pass
                if not live_only or not found:
                    def _fetch_rest_round(r_num: int):
                        r_url = f"https://api.globoesporte.globo.com/tabela/{tabela_id}/fase/{fase_slug}/rodada/{r_num}/jogos/"
                        try:
                            r_res = self.session.get(r_url, timeout=8)
                            if r_res.status_code == 200:
                                data = r_res.json()
                                if data:
                                    return (r_num, r_url, data)
                        except Exception:
                            pass
                        return (r_num, r_url, None)

                    with ThreadPoolExecutor(max_workers=6) as rpool:
                        for batch_start in range(1, 39, 6):
                            batch = list(range(batch_start, min(39, batch_start + 6)))
                            results = list(rpool.map(_fetch_rest_round, batch))
                            hits = 0
                            for r_num, r_url, data in results:
                                if data:
                                    hits += 1
                                    captured_endpoints.append(r_url)
                                    self._collect_matches_recursive(data, found, teams, phase=phase, round_label=f"{r_num}ª rodada")
                            if hits == 0 and batch_start > 1:
                                break

        # 3. Vincula URLs /jogo/DD-MM-YYYY/*.ghtml já presentes no HTML da competição (0 requisições extras)
        html_urls = self._extract_html_match_urls(html)
        if html_urls and found:
            for item in found.values():
                m = item.get("match") or {}
                if m.get("ge_match_url"):
                    continue
                d_only = str(m.get("date") or "")[:10]
                ht_name = str((item.get("home_team") or {}).get("name") or "")
                at_name = str((item.get("away_team") or {}).get("name") or "")
                best_u = ""
                best_sc = 0
                for u_date, u_slug, u_full in html_urls:
                    if d_only and u_date != d_only:
                        continue
                    sc = self._match_url_score(u_slug, ht_name, at_name)
                    if sc > best_sc:
                        best_sc = sc
                        best_u = u_full
                if best_u:
                    m["ge_match_url"] = best_u

        # 4. Para jogos na janela ativa de tempo real (-15m..+155m), consulta a página do jogo no GE
        # para obter placar, status real (live/halftime/finished), período e ge_match_url automático!
        if found:
            now_br = dt.datetime.now(self.BR_TZ)
            live_candidates = []
            for item in found.values():
                m = item.get("match") or {}
                st_cur = str(m.get("status") or "").lower()
                pdt = self._parse_br_datetime(str(m.get("date") or ""))
                if st_cur in ("live", "halftime"):
                    live_candidates.append(item)
                elif pdt is not None and st_cur not in ("finished", "cancelled", "postponed"):
                    diff_min = (now_br - pdt).total_seconds() / 60.0
                    if -15 <= diff_min <= 155:
                        live_candidates.append(item)
            if live_candidates:
                with ThreadPoolExecutor(max_workers=4) as lpool:
                    list(lpool.map(lambda it: self._enrich_live_match_from_page(it, url), live_candidates[:12]))

        return GeCompetitionResult(
            key=comp["key"],
            name=comp["name"],
            season=season,
            url=url,
            group=str(comp.get("group") or "Competições GE"),
            sport=str(comp.get("sport") or self._sport_from_url(url)),
            phase=phase,
            teams=list(teams.values()),
            matches=list(found.values()),
            standings=standings,
            captured_endpoints=sorted(set(captured_endpoints)),
        )

    def _collect_rounds_via_geql(
        self,
        ctx: Dict[str, Any],
        st: Dict[str, Any],
        ed: Dict[str, Any],
        found: Dict[str, Dict[str, Any]],
        teams: Dict[str, Dict[str, Any]],
        captured_endpoints: List[str],
        phase: str,
    ) -> None:
        ml_block = ctx.get("getMatchListData") or {}
        ml_vars = (ml_block.get("variables") or {}).get("multisportMatchesByPhaseFilter") or ml_block.get("variables") or {}
        st_vars = (ctx.get("getStandingData") or {}).get("variables") or {}
        ml_matches = (ml_block.get("body") or {}).get("matches") or []
        ml_m0 = ml_matches[0] if ml_matches and isinstance(ml_matches[0], dict) else {}
        ed_slug = str(ed.get("slug") or ml_vars.get("championshipEditionSlug") or st_vars.get("championshipEditionSlug") or "").strip()
        champ_slug = str((ed.get("championship") or {}).get("slug") or ml_vars.get("championshipSlug") or st_vars.get("championshipSlug") or "").strip()
        sport_slug = str((st.get("sport") or {}).get("slug") or ml_vars.get("sportSlug") or "futebol").strip()
        mod_slug = str((st.get("modality") or {}).get("slug") or ml_vars.get("modalitySlug") or ("futebol_de_campo" if sport_slug == "futebol" else sport_slug)).strip()
        cat_slug = str((st.get("category") or {}).get("slug") or ml_vars.get("categorySlug") or "profissional").strip()

        phase_slugs: List[str] = []
        for cand in [ml_m0.get("phaseSlug"), (ed.get("currentPhase") or {}).get("slug")] + [
            p.get("slug") for p in (ed.get("phases") or []) if isinstance(p, dict)
        ]:
            if cand and str(cand) not in phase_slugs:
                phase_slugs.append(str(cand))

        if not phase_slugs or not ed_slug or not champ_slug:
            return

        extensions = json.dumps(
            {
                "clientLibrary": {"name": "@apollo/client", "version": "4.3.6"},
                "persistedQuery": {"version": 1, "sha256Hash": self.GEQL_HASH},
            },
            separators=(",", ":"),
        )
        with ThreadPoolExecutor(max_workers=6) as gpool:
            for p_slug in phase_slugs:
                def _fetch_geql_round(r_num: int):
                    variables = json.dumps(
                        {
                            "multisportMatchesByPhaseFilter": {
                                "phaseSlug": p_slug,
                                "championshipSlug": champ_slug,
                                "championshipEditionSlug": ed_slug,
                                "sportSlug": sport_slug,
                                "modalitySlug": mod_slug,
                                "categorySlug": cat_slug,
                                "round": r_num,
                            }
                        },
                        separators=(",", ":"),
                    )
                    try:
                        r_res = self.session.get(
                            self.GEQL_URL,
                            params={
                                "operationName": "GetMultisportMatchesByPhase",
                                "variables": variables,
                                "extensions": extensions,
                            },
                            timeout=8,
                        )
                        if r_res.status_code != 200:
                            return (r_num, "", None, None)
                        jbody = r_res.json()
                        return (r_num, r_res.url, jbody.get("data"), jbody.get("errors"))
                    except Exception:
                        return (r_num, "", None, None)

                for batch_start in range(1, 39, 6):
                    batch = [r for r in range(batch_start, min(39, batch_start + 6)) if not (r == 1 and len(found) >= 4)]
                    if not batch:
                        continue
                    results = list(gpool.map(_fetch_geql_round, batch))
                    batch_added = 0
                    for r_num, r_url, data, errs in results:
                        if not data and r_num == 2 and errs:
                            print(f"[geql] {ed_slug} r={r_num} errors={str(errs)[:160]}")
                        before = len(found)
                        if data:
                            self._collect_matches_recursive(data, found, teams, phase=phase, round_label=f"{r_num}ª rodada")
                        if len(found) > before:
                            batch_added += 1
                            if r_url:
                                captured_endpoints.append(r_url)
                    if batch_added == 0 and batch_start > 1:
                        break
