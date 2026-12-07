import streamlit as st
import sqlite3
import pandas as pd
import networkx as nx
from pyvis.network import Network
import re
import json
from pathlib import Path
import difflib
import textwrap
import chardet
import base64
import xml.etree.ElementTree as ET
import hashlib
import html
import subprocess
import tempfile
from io import BytesIO
import unicodedata
from collections import defaultdict

# Page config
st.set_page_config(page_title="CLD Explorer - XMILE, Polarity & Loops", layout="wide")


def require_local_configuration():
    """Reject accidental public hosting or disabled security settings."""
    if (st.get_option("server.address") not in ("127.0.0.1", "::1")
            or st.get_option("browser.gatherUsageStats")
            or not st.get_option("server.enableCORS")
            or not st.get_option("server.enableXsrfProtection")):
        st.error("Local execution only. Start from the repository folder using the README command. "
                 "Keep usage statistics disabled and CORS/XSRF protection enabled.")
        st.stop()


def get_db_path() -> Path:
    """One private temporary database per Streamlit session, including reruns."""
    if "_cld_db_dir" not in st.session_state:
        st.session_state["_cld_db_dir"] = tempfile.TemporaryDirectory(prefix="cld_explorer_")
    return Path(st.session_state["_cld_db_dir"].name) / "cld_database.db"


def invalidate_analysis():
    """Discard derived results after any change to the underlying database."""
    for key in ("merge_groups", "merge_threshold_used", "merge_search_params", "sub_html"):
        st.session_state.pop(key, None)


def init_db():
    conn = sqlite3.connect(get_db_path())
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS maps (
            map_id       TEXT PRIMARY KEY,
            stakeholder  TEXT,
            file_name    TEXT,
            meta_data    TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS variables (
            var_id        INTEGER PRIMARY KEY AUTOINCREMENT,
            name          TEXT,
            original_text TEXT,
            stakeholder   TEXT,
            map_id        TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS links (
            link_id        INTEGER PRIMARY KEY AUTOINCREMENT,
            source_var_id  INTEGER,
            target_var_id  INTEGER,
            polarity       TEXT,
            loop_type      TEXT,
            link_type      TEXT,
            annotation     TEXT,
            map_id         TEXT,
            FOREIGN KEY (source_var_id) REFERENCES variables(var_id),
            FOREIGN KEY (target_var_id) REFERENCES variables(var_id)
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS images (
            image_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            stakeholder TEXT,
            map_id      TEXT,
            file_name   TEXT,
            image       BLOB
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS canonical_variables (
            canonical_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name         TEXT UNIQUE
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS var_aliases (
            var_id       INTEGER UNIQUE,
            canonical_id INTEGER,
            FOREIGN KEY (var_id) REFERENCES variables(var_id),
            FOREIGN KEY (canonical_id) REFERENCES canonical_variables(canonical_id)
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS canonical_terms (
            term_id       INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_id  INTEGER,
            term_text     TEXT,
            term_norm     TEXT,
            source_var_id INTEGER,
            is_primary    INTEGER DEFAULT 0,
            FOREIGN KEY (canonical_id) REFERENCES canonical_variables(canonical_id),
            FOREIGN KEY (source_var_id) REFERENCES variables(var_id)
        )
    """)
    c.execute("""
        CREATE INDEX IF NOT EXISTS idx_canonical_terms_canon
        ON canonical_terms(canonical_id)
    """)
    c.execute("""
        CREATE INDEX IF NOT EXISTS idx_canonical_terms_norm
        ON canonical_terms(term_norm)
    """)
    conn.commit()
    conn.close()


def generate_map_id(stakeholder: str) -> str:
    conn = sqlite3.connect(get_db_path())
    c = conn.cursor()
    c.execute("SELECT map_id FROM maps WHERE stakeholder=?", (stakeholder,))
    ids = [r[0] for r in c.fetchall()]
    conn.close()
    max_num = 0
    for mid in ids:
        try:
            n = int(mid.split("-")[-1])
            max_num = max(max_num, n)
        except Exception:
            pass
    return f"{stakeholder}-{max_num+1}"


# -------------------------
# Normalisation & filtering
# -------------------------

SYSTEM_TERMS_EXACT = {
    "time", "time step", "time steps", "timestep", "dt", "saveper",
    "initial time", "final time", "current time", "start time", "stop time",
}
SYSTEM_TERMS_CONTAINS = [
    "frequency with which output is stored",
    "units",
    "dimensionless",
]

UNITS_TOKENS = {"units", "~", ":", "|", "dimensionless"}
GLOBAL_IGNORE = set()


def _decode_bytes(data: bytes) -> str:
    if isinstance(data, bytes):
        enc = chardet.detect(data).get("encoding") or "utf-8"
        try:
            return data.decode(enc, errors="replace")
        except Exception:
            return data.decode("utf-8", errors="replace")
    return str(data)


def _strip_matching_quotes(s: str) -> str:
    if not s:
        return s
    changed = True
    while changed and len(s) >= 2:
        changed = False
        if (s[0] == s[-1]) and s[0] in {"'", '"'}:
            s = s[1:-1]
            changed = True
    return s


def _strip_enclosing_parens(s: str) -> str:
    """Remove one level of enclosing parentheses only if both ends match. Keeps inner brackets intact."""
    if not s:
        return s
    while len(s) >= 2 and s[0] == "(" and s[-1] == ")":
        s = s[1:-1].strip()
    return s


def _normalise_var(name: str) -> str:
    s = (name or "").strip()
    s = html.unescape(s)
    s = _strip_matching_quotes(s)
    s = re.sub(r'^\s*A\s*FUNCTION\s*OF\s*\(?\s*', '', s, flags=re.I)
    s = s.replace("&amp;", "&")
    s = s.replace("_", " ").replace("-", " ")
    s = re.sub(r'\s+', ' ', s).strip()
    s = s.strip(" .:;")
    s = _strip_enclosing_parens(s)
    return s


def _slug(raw: str) -> str:
    if raw is None:
        return ""
    s = html.unescape(str(raw)).strip()
    s = _strip_matching_quotes(s)
    s = s.replace("&amp;", " and ").replace("-", " ").replace("_", " ")
    s = re.sub(r"[^0-9A-Za-z]+", "_", s.lower())
    s = re.sub(r"_+", "_", s).strip("_")
    return s


def _is_systemish(n_low: str) -> bool:
    if not n_low:
        return True
    if n_low in SYSTEM_TERMS_EXACT:
        return True
    for frag in SYSTEM_TERMS_CONTAINS:
        if frag in n_low:
            return True
    if len(n_low) <= 1 or re.fullmatch(r"[\W_]+", n_low):
        return True
    return False


def _is_usable_var(name: str) -> bool:
    n = _normalise_var(name).lower()
    if not n:
        return False
    if _is_systemish(n):
        return False
    if re.fullmatch(r"[0-9\.\-eE\(\)]+", n):
        return False
    return True


# -------------------------
# XMILE parsing
# -------------------------

def _tagname(el):
    return (el.tag.split('}')[-1] if '}' in el.tag else el.tag).lower()


def _text(el):
    return (el.text or "").strip() if el is not None else ""


def _attr(el, key):
    if el is None:
        return None
    return el.attrib.get(key)


def _as_positive(pol: str | None) -> str | None:
    if not pol:
        return None
    p = str(pol).strip().lower()
    if p in {"+", "plus", "positive", "pos", "same", "s"}:
        return "Positive"
    return None


def _as_negative(pol: str | None) -> str | None:
    if not pol:
        return None
    p = str(pol).strip().lower()
    if p in {"-", "minus", "negative", "neg", "opposite", "o"}:
        return "Negative"
    return None


def _norm_polarity(v: str | None) -> str | None:
    if not v:
        return None
    s = str(v).strip()
    # normalise some common unicode sign variants
    s = s.replace("＋", "+").replace("−", "-").replace("–", "-").replace("—", "-")
    return _as_positive(s) or _as_negative(s)


def parse_xmile_for_cld(xml_text: str) -> dict:
    try:
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", xml_text, flags=re.I):
            raise ValueError("XML DTD and entity declarations are not supported.")
        root = ET.fromstring(xml_text)
    except Exception as e:
        return {"variables": [], "links": [], "meta_data": {"error": f"XML parse error: {e}"}}

    var_names = {}
    uid_to_name = {}

    for el in root.iter():
        tag = _tagname(el)
        if tag in ("aux", "stock", "flow"):
            name = _attr(el, "name") or _text(el.find("./name")) or _text(el.find("./label"))
            name = _normalise_var(name)
            if name and _is_usable_var(name):
                slug = _slug(name)
                var_names[slug] = var_names.get(slug, name)
                uid = _attr(el, "uid") or _attr(el, "id")
                if uid:
                    uid_to_name[uid] = var_names[slug]

    shape_to_name = {}
    for view in root.iter():
        if _tagname(view) != "view":
            continue
        for shp in list(view):
            stg = _tagname(shp)
            if stg not in ("shape", "aux", "stock", "flow"):
                continue
            sid = _attr(shp, "id") or _attr(shp, "uid")
            ref_uid = _attr(shp, "uid") or _attr(shp, "ref") or _attr(shp, "entity") or _attr(shp, "var")
            name = None

            if ref_uid and ref_uid in uid_to_name:
                name = uid_to_name[ref_uid]

            if not name:
                lbl = (
                    _attr(shp, "label")
                    or _text(shp.find("./label"))
                    or _text(shp.find("./name"))
                    or _attr(shp, "name")
                )
                lbl_norm = _normalise_var(lbl)
                if lbl_norm and _is_usable_var(lbl_norm):
                    slug = _slug(lbl_norm)
                    if slug in var_names:
                        name = var_names[slug]
                    else:
                        var_names[slug] = lbl_norm
                        name = lbl_norm

            if sid and name:
                shape_to_name[sid] = name

    def read_label_texts(conn):
        texts = []
        for ch in conn.iter():
            if _tagname(ch) in ("label", "text", "documentation", "note"):
                t1 = _text(ch)
                t2 = _attr(ch, "text")
                if t1:
                    texts.append(t1)
                if t2:
                    texts.append(t2)
        return " ".join([t for t in texts if t]).strip()

    def read_connector_polarity(conn) -> str | None:
        for k in ("polarity", "cld_polarity", "sign", "sense", "val"):
            got = _norm_polarity(_attr(conn, k))
            if got:
                return got
        for ch in conn.iter():
            for k in ("polarity", "cld_polarity", "sign", "sense", "val"):
                got = _norm_polarity(_attr(ch, k))
                if got:
                    return got
        val = read_label_texts(conn)
        if val:
            got = _norm_polarity(val)
            if got:
                return got
            v = val.strip().upper()
            if v in {"S", "SAME"}:
                return "Positive"
            if v in {"O", "OPPOSITE"}:
                return "Negative"
        return None

    def connector_link_type(conn) -> str | None:
        t = (read_label_texts(conn) or "").lower()
        if "hypothesis" in t:
            return "Hypothesis"
        if "empirical" in t:
            return "Empirical"
        return None

    def resolve_endpoint_from_el(ep_el):
        if ep_el is None:
            return None
        for k in (
            "uid", "ref", "shape", "entity", "var",
            "id", "from", "to", "start", "end", "name", "label", "text"
        ):
            v = _attr(ep_el, k)
            if not v:
                continue
            if v in uid_to_name:
                return uid_to_name[v]
            if v in shape_to_name:
                return shape_to_name[v]
            vv = _normalise_var(v)
            slug = _slug(vv)
            if slug in var_names:
                return var_names[slug]
        t = _normalise_var(_text(ep_el))
        if t:
            slug = _slug(t)
            if slug in var_names:
                return var_names[slug]
        return None

    def resolve_endpoint_from_attr(conn, which):
        cand = _attr(conn, which)
        if not cand:
            return None
        if cand in uid_to_name:
            return uid_to_name[cand]
        if cand in shape_to_name:
            return shape_to_name[cand]
        vv = _normalise_var(cand)
        slug = _slug(vv)
        return var_names.get(slug)

    links = []

    for view in root.iter():
        if _tagname(view) != "view":
            continue

        candidates = []
        for node in list(view):
            tg = _tagname(node)
            if tg == "connector":
                candidates.append(node)
            elif tg == "connectors":
                candidates.extend([c for c in list(node) if _tagname(c) == "connector"])

        for conn in candidates:
            src = None
            tgt = None
            for ch in list(conn):
                tg = _tagname(ch)
                if tg == "from" and src is None:
                    src = resolve_endpoint_from_el(ch)
                elif tg == "to" and tgt is None:
                    tgt = resolve_endpoint_from_el(ch)

            if not src:
                src = (
                    resolve_endpoint_from_attr(conn, "from")
                    or resolve_endpoint_from_attr(conn, "src")
                    or resolve_endpoint_from_attr(conn, "start")
                )
            if not tgt:
                tgt = (
                    resolve_endpoint_from_attr(conn, "to")
                    or resolve_endpoint_from_attr(conn, "tgt")
                    or resolve_endpoint_from_attr(conn, "end")
                )

            if not (src and tgt):
                continue

            src = _normalise_var(src)
            tgt = _normalise_var(tgt)
            if not (_is_usable_var(src) and _is_usable_var(tgt)):
                continue

            pol = read_connector_polarity(conn)
            ltype = connector_link_type(conn)
            links.append((src, tgt, pol, None, ltype, None))

    if not links:
        for conn in root.iter():
            tg = _tagname(conn)
            if tg not in ("connector", "influence", "edge", "arrow"):
                continue
            src = None
            tgt = None
            for ch in list(conn):
                ct = _tagname(ch)
                if ct == "from" and src is None:
                    src = resolve_endpoint_from_el(ch)
                elif ct == "to" and tgt is None:
                    tgt = resolve_endpoint_from_el(ch)
            if not src:
                src = (
                    resolve_endpoint_from_attr(conn, "from")
                    or resolve_endpoint_from_attr(conn, "src")
                    or resolve_endpoint_from_attr(conn, "start")
                )
            if not tgt:
                tgt = (
                    resolve_endpoint_from_attr(conn, "to")
                    or resolve_endpoint_from_attr(conn, "tgt")
                    or resolve_endpoint_from_attr(conn, "end")
                )
            if src and tgt:
                src = _normalise_var(src)
                tgt = _normalise_var(tgt)
                if _is_usable_var(src) and _is_usable_var(tgt):
                    pol = _norm_polarity(
                        _attr(conn, "polarity") or _attr(conn, "sign") or _attr(conn, "sense") or ""
                    )
                    links.append((src, tgt, pol, None, None, None))

    variables = sorted(set(var_names.values()))
    meta = {"source": "xmile", "vars": len(variables), "links": len(links)}
    return {"variables": variables, "links": links, "meta_data": meta}


# -------------------------
# Canonical storage helpers
# -------------------------

def _get_or_create_canonical(conn, name: str) -> int:
    c = conn.cursor()
    c.execute(
        "SELECT canonical_id FROM canonical_variables WHERE LOWER(name)=LOWER(?)",
        (_normalise_var(name),),
    )
    row = c.fetchone()
    if row:
        return row[0]
    c.execute("INSERT INTO canonical_variables (name) VALUES (?)", (_normalise_var(name),))
    conn.commit()
    return c.lastrowid


def _alias_var_to_canonical(conn, var_id: int, canonical_id: int):
    c = conn.cursor()
    c.execute(
        "INSERT OR REPLACE INTO var_aliases (var_id, canonical_id) VALUES (?,?)",
        (var_id, canonical_id),
    )
    conn.commit()


def canonical_name_sql(var_tbl_alias: str, cv_tbl_alias: str, out_alias: str) -> str:
    return f"COALESCE({cv_tbl_alias}.name, {var_tbl_alias}.name) AS {out_alias}"


def join_canonical_clause(var_tbl_alias: str, va_alias: str, cv_alias: str) -> str:
    return (
        f" LEFT JOIN var_aliases {va_alias} ON {va_alias}.var_id = {var_tbl_alias}.var_id"
        f" LEFT JOIN canonical_variables {cv_alias} ON {cv_alias}.canonical_id = {va_alias}.canonical_id "
    )


def store_map_in_db(map_id, stakeholder, file_name, meta_data, variables, links):
    conn = sqlite3.connect(get_db_path())
    c = conn.cursor()
    c.execute(
        "INSERT OR REPLACE INTO maps (map_id, stakeholder, file_name, meta_data) VALUES (?,?,?,?)",
        (map_id, stakeholder, file_name, json.dumps(meta_data)),
    )
    name_to_id = {}
    for var in variables:
        v = _normalise_var(var)
        if not _is_usable_var(v):
            continue
        c.execute(
            "SELECT var_id FROM variables WHERE map_id=? AND LOWER(name)=LOWER(?)",
            (map_id, v),
        )
        row = c.fetchone()
        if row:
            vid = row[0]
        else:
            c.execute(
                "INSERT INTO variables (name, original_text, stakeholder, map_id) VALUES (?,?,?,?)",
                (v, var, stakeholder, map_id),
            )
            vid = c.lastrowid

        name_to_id[v.lower()] = vid
        canon_id = _get_or_create_canonical(conn, v)
        _alias_var_to_canonical(conn, vid, canon_id)

        # Keep the original label as canonical evidence for future merge searches
        is_primary = 0 if _canonical_has_primary(conn, canon_id) else 1
        _store_canonical_term(
            conn,
            canon_id,
            v,
            source_var_id=vid,
            is_primary=is_primary,
        )

    for src, tgt, pol, loop_t, link_t, annotation in links:
        s = _normalise_var(src)
        t = _normalise_var(tgt)
        if not (_is_usable_var(s) and _is_usable_var(t)):
            continue
        src_id = name_to_id.get(s.lower())
        tgt_id = name_to_id.get(t.lower())
        if src_id and tgt_id:
            pol_store = pol if pol in ("Positive", "Negative") else None
            c.execute(
                """INSERT INTO links
                    (source_var_id, target_var_id, polarity, loop_type, link_type, annotation, map_id)
                    VALUES (?,?,?,?,?,?,?)""",
                (src_id, tgt_id, pol_store, loop_t, link_t, annotation, map_id),
            )
    conn.commit()
    conn.close()


def clean_ignored_from_map(map_id):
    conn = sqlite3.connect(get_db_path())
    c = conn.cursor()
    c.execute("SELECT var_id, name FROM variables WHERE map_id=?", (map_id,))
    rows = c.fetchall()
    bad_ids = [vid for vid, nm in rows if not _is_usable_var(nm)]
    if bad_ids:
        for vid in bad_ids:
            c.execute("DELETE FROM links WHERE source_var_id=? OR target_var_id=?", (vid, vid))
            c.execute("DELETE FROM var_aliases WHERE var_id=?", (vid,))
            c.execute("DELETE FROM variables WHERE var_id=?", (vid,))
        conn.commit()
    conn.close()


def store_image_in_db(stakeholder: str, map_id: str, file_name: str, image_bytes: bytes):
    conn = sqlite3.connect(get_db_path())
    c = conn.cursor()
    c.execute(
        "INSERT INTO images (stakeholder, map_id, file_name, image) VALUES (?,?,?,?)",
        (stakeholder, map_id, file_name, image_bytes),
    )
    conn.commit()
    conn.close()


def get_first_image_for_map(map_id: str):
    conn = sqlite3.connect(get_db_path())
    c = conn.cursor()
    c.execute(
        "SELECT file_name, image FROM images WHERE map_id=? ORDER BY image_id LIMIT 1",
        (map_id,),
    )
    row = c.fetchone()
    conn.close()
    if row:
        return {"file_name": row[0], "image_b64": base64.b64encode(row[1]).decode("utf-8")}
    return None


def _canonical_has_primary(conn, canonical_id: int) -> bool:
    c = conn.cursor()
    c.execute(
        "SELECT 1 FROM canonical_terms WHERE canonical_id=? AND is_primary=1 LIMIT 1",
        (canonical_id,),
    )
    return c.fetchone() is not None


def _store_canonical_term(
    conn,
    canonical_id: int,
    term_text: str,
    source_var_id: int | None = None,
    is_primary: int = 0,
):
    txt = _normalise_var(term_text)
    if not txt:
        return
    norm = txt.lower()
    c = conn.cursor()

    if source_var_id is None:
        c.execute(
            """
            SELECT term_id, is_primary
            FROM canonical_terms
            WHERE canonical_id=? AND term_norm=? AND source_var_id IS NULL
            """,
            (canonical_id, norm),
        )
    else:
        c.execute(
            """
            SELECT term_id, is_primary
            FROM canonical_terms
            WHERE canonical_id=? AND term_norm=? AND source_var_id=?
            """,
            (canonical_id, norm, source_var_id),
        )

    row = c.fetchone()

    if is_primary:
        c.execute(
            "UPDATE canonical_terms SET is_primary=0 WHERE canonical_id=?",
            (canonical_id,),
        )

    if row:
        if is_primary:
            c.execute(
                "UPDATE canonical_terms SET is_primary=1 WHERE term_id=?",
                (row[0],),
            )
        return

    c.execute(
        """
        INSERT INTO canonical_terms (canonical_id, term_text, term_norm, source_var_id, is_primary)
        VALUES (?,?,?,?,?)
        """,
        (canonical_id, txt, norm, source_var_id, int(is_primary)),
    )


def get_canonical_terms(conn, canonical_id: int) -> list[str]:
    q = """
      SELECT term_text
      FROM canonical_terms
      WHERE canonical_id=?
      ORDER BY is_primary DESC, term_id ASC
    """
    df = pd.read_sql_query(q, conn, params=(canonical_id,))
    vals = []
    seen = set()
    for t in df["term_text"].tolist():
        n = _normalise_var(t)
        if n and n.lower() not in seen:
            seen.add(n.lower())
            vals.append(n)
    return vals


def get_canonical_primary_name(conn, canonical_id: int, fallback: str | None = None) -> str:
    c = conn.cursor()
    c.execute(
        """
        SELECT term_text
        FROM canonical_terms
        WHERE canonical_id=? AND is_primary=1
        ORDER BY term_id DESC
        LIMIT 1
        """,
        (canonical_id,),
    )
    row = c.fetchone()
    if row and row[0]:
        return _normalise_var(row[0])

    c.execute(
        "SELECT name FROM canonical_variables WHERE canonical_id=?",
        (canonical_id,),
    )
    row = c.fetchone()
    if row and row[0]:
        return _normalise_var(row[0])

    return _normalise_var(fallback or "")


def _get_var_display_name_from_conn(conn, var_id: int) -> str:
    q = """
      SELECT COALESCE(cv.name, v.name) AS name
      FROM variables v
      LEFT JOIN var_aliases va ON va.var_id = v.var_id
      LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
      WHERE v.var_id=?
      LIMIT 1
    """
    df = pd.read_sql_query(q, conn, params=(var_id,))
    if df.empty:
        return ""
    return _normalise_var(df.iloc[0]["name"])


def _get_neighbour_rows_from_conn(conn, var_id: int, direction: str = "in") -> list[tuple[str, str]]:
    if direction == "in":
        q = """
          SELECT
            COALESCE(cv.name, v.name) AS name,
            COALESCE(l.polarity,'None') AS polarity
          FROM links l
          JOIN variables v ON l.source_var_id = v.var_id
          LEFT JOIN var_aliases va ON va.var_id = v.var_id
          LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
          WHERE l.target_var_id=?
          ORDER BY name
        """
    else:
        q = """
          SELECT
            COALESCE(cv.name, v.name) AS name,
            COALESCE(l.polarity,'None') AS polarity
          FROM links l
          JOIN variables v ON l.target_var_id = v.var_id
          LEFT JOIN var_aliases va ON va.var_id = v.var_id
          LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
          WHERE l.source_var_id=?
          ORDER BY name
        """
    df = pd.read_sql_query(q, conn, params=(var_id,))
    rows = []
    for _, row in df.iterrows():
        nm = _normalise_var(row["name"])
        pol = row["polarity"]
        rows.append((nm, pol))
    return rows


def _pol_short(pol: str | None) -> str:
    if pol == "Positive":
        return "+"
    if pol == "Negative":
        return "-"
    return "?"


def build_context_text_from_conn(conn, var_id: int) -> str:
    nm = _get_var_display_name_from_conn(conn, var_id)
    if not nm:
        return ""

    incoming = _get_neighbour_rows_from_conn(conn, var_id, direction="in")
    outgoing = _get_neighbour_rows_from_conn(conn, var_id, direction="out")

    in_txt = ", ".join(
        f"{name}({_pol_short(pol)})" for name, pol in incoming[:12]
    )
    out_txt = ", ".join(
        f"{name}({_pol_short(pol)})" for name, pol in outgoing[:12]
    )

    parts = [f"name: {nm}"]
    if in_txt:
        parts.append(f"causes: {in_txt}")
    if out_txt:
        parts.append(f"effects: {out_txt}")
    return " | ".join(parts)


def _context_token_similarity(a: str, b: str) -> float:
    ta = _canon_tokens_for_similarity(a)
    tb = _canon_tokens_for_similarity(b)
    if not ta or not tb:
        return 0.0

    sa = set(ta)
    sb = set(tb)
    if not sa or not sb:
        return 0.0

    inter = sa & sb
    if not inter:
        return 0.0

    jac = len(inter) / max(len(sa | sb), 1)
    seq = difflib.SequenceMatcher(
        None,
        " ".join(sorted(sa)),
        " ".join(sorted(sb)),
    ).ratio()
    return max(jac, 0.6 * seq + 0.4 * jac)


def _best_name_similarity_pair(terms_a: list[str], terms_b: list[str]) -> tuple[float, str, str]:
    best = (0.0, "", "")
    for a in terms_a[:25]:
        for b in terms_b[:25]:
            sim = _name_similarity(a, b)
            if sim > best[0]:
                best = (sim, a, b)
    return best


# -------------------------
# Queries + visuals
# -------------------------

def links_summary_from_db(map_id) -> list:
    conn = sqlite3.connect(get_db_path())
    q = f"""
      SELECT
        {canonical_name_sql('s', 'cvs', 'source')},
        {canonical_name_sql('t', 'cvt', 'target')},
        l.polarity
      FROM links l
      JOIN variables s ON l.source_var_id = s.var_id
      {join_canonical_clause('s', 'vas', 'cvs')}
      JOIN variables t ON l.target_var_id = t.var_id
      {join_canonical_clause('t', 'vat', 'cvt')}
      WHERE l.map_id=?
    """
    df = pd.read_sql_query(q, conn, params=(map_id,))
    conn.close()

    def poltxt(p):
        return "+" if p == "Positive" else "-" if p == "Negative" else "?"

    return [f'"{row.source}" -> "{row.target}" (polarity={poltxt(row.polarity)})' for _, row in df.iterrows()]


def get_links_dataframe(map_id):
    conn = sqlite3.connect(get_db_path())
    q = f"""
      SELECT
        l.link_id,
        {canonical_name_sql('s', 'cvs', 'Source')},
        {canonical_name_sql('t', 'cvt', 'Target')},
        l.polarity,
        l.link_type,
        l.annotation,
        m.stakeholder AS Owner
      FROM links l
      JOIN variables s ON l.source_var_id = s.var_id
      {join_canonical_clause('s', 'vas', 'cvs')}
      JOIN variables t ON l.target_var_id = t.var_id
      {join_canonical_clause('t', 'vat', 'cvt')}
      JOIN maps m ON m.map_id = l.map_id
      WHERE l.map_id=?
      ORDER BY l.link_id
    """
    df = pd.read_sql_query(q, conn, params=(map_id,))
    all_maps_df = pd.read_sql_query("SELECT map_id FROM maps", conn)
    conn.close()

    if df.empty:
        df = pd.DataFrame(
            columns=["ID", "Source", "Target", "Polarity", "Type", "Notes", "Owner", "AllOwners"]
        )
        return df

    df.columns = ["ID", "Source", "Target", "Polarity", "Type", "Notes", "Owner"]
    df["Polarity"] = df["Polarity"].apply(lambda p: p if p in ("Positive", "Negative") else "None")

    all_map_ids = all_maps_df["map_id"].tolist()
    if all_map_ids:
        vec_df = get_owner_vectors_for_edges(all_map_ids)
        if not vec_df.empty:
            vec_dict = {}
            for _, row in vec_df.iterrows():
                key = (row["Source"], row["Target"])
                try:
                    vec = json.loads(row["VectorJSON"])
                except Exception:
                    vec = []
                vec_dict[key] = vec

            def owners_text(row):
                vec = vec_dict.get((row["Source"], row["Target"]), [])
                if not vec:
                    return ""
                per_owner = {}
                for item in vec:
                    ow = item.get("owner")
                    pol = item.get("polarity")
                    if not ow:
                        continue
                    per_owner.setdefault(ow, set())
                    if pol in ("Positive", "Negative"):
                        per_owner[ow].add(pol)
                parts = []
                for ow, signs in sorted(per_owner.items()):
                    if not signs:
                        parts.append(ow)
                    elif len(signs) == 1:
                        s = list(signs)[0]
                        parts.append(f"{ow}({'+' if s == 'Positive' else '-'})")
                    else:
                        parts.append(f"{ow}(+/-)")
                return ", ".join(parts)

            df["AllOwners"] = df.apply(owners_text, axis=1)
        else:
            df["AllOwners"] = ""
    else:
        df["AllOwners"] = ""

    return df


def update_links_dataframe(map_id, df):
    conn = sqlite3.connect(get_db_path())
    c = conn.cursor()
    try:
        for _, row in df.iterrows():
            if pd.isna(row["ID"]):
                continue  # Only existing links can be edited.
            pol = row["Polarity"]
            pol = pol if pol in ("Positive", "Negative") else None
            c.execute(
                "UPDATE links SET polarity=?, link_type=?, annotation=? WHERE link_id=? AND map_id=?",
                (pol, None if pd.isna(row["Type"]) else row["Type"],
                 None if pd.isna(row["Notes"]) else row["Notes"], int(row["ID"]), map_id),
            )
        conn.commit()
    finally:
        conn.close()


def get_all_variables_for_maps(map_ids):
    if not map_ids:
        return []
    conn = sqlite3.connect(get_db_path())
    placeholders = ",".join("?" for _ in map_ids)
    q = f"""
      SELECT v.var_id,
             COALESCE(cv.name, v.name) AS name,
             v.map_id,
             cv.canonical_id
      FROM variables v
      LEFT JOIN var_aliases va ON va.var_id = v.var_id
      LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
      WHERE v.map_id IN ({placeholders})
      ORDER BY name
    """
    rows = pd.read_sql_query(q, conn, params=map_ids).values.tolist()
    conn.close()
    return rows


def get_distinct_canonical_names(map_ids):
    if not map_ids:
        return []
    conn = sqlite3.connect(get_db_path())
    placeholders = ",".join("?" for _ in map_ids)
    q = f"""
      SELECT DISTINCT COALESCE(cv.name, v.name) AS name
      FROM variables v
      LEFT JOIN var_aliases va ON va.var_id = v.var_id
      LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
      WHERE v.map_id IN ({placeholders})
      ORDER BY name
    """
    names = pd.read_sql_query(q, conn, params=map_ids)["name"].tolist()
    conn.close()
    return names


def get_owner_vectors_for_edges(map_ids):
    if not map_ids:
        return pd.DataFrame(columns=["Source", "Target", "VectorJSON"])
    conn = sqlite3.connect(get_db_path())
    placeholders = ",".join("?" for _ in map_ids)
    q = f"""
      SELECT
        COALESCE(cvs.name, s.name) AS Source,
        COALESCE(cvt.name, t.name) AS Target,
        l.polarity,
        m.stakeholder AS Owner
      FROM links l
      JOIN variables s ON l.source_var_id = s.var_id
      LEFT JOIN var_aliases vas ON vas.var_id = s.var_id
      LEFT JOIN canonical_variables cvs ON cvs.canonical_id = vas.canonical_id
      JOIN variables t ON l.target_var_id = t.var_id
      LEFT JOIN var_aliases vat ON vat.var_id = t.var_id
      LEFT JOIN canonical_variables cvt ON cvt.canonical_id = vat.canonical_id
      JOIN maps m ON m.map_id = l.map_id
      WHERE l.map_id IN ({placeholders})
    """
    df = pd.read_sql_query(q, conn, params=map_ids)
    conn.close()
    if df.empty:
        return pd.DataFrame(columns=["Source", "Target", "VectorJSON"])
    df["Polarity"] = df["polarity"].apply(lambda p: p if p in ("Positive", "Negative") else "None")
    df = df.drop(columns=["polarity"])
    grouped = df.groupby(["Source", "Target"])
    rows = []
    for (s, t), g in grouped:
        vec = [{"owner": ow, "polarity": pol} for ow, pol in zip(g["Owner"], g["Polarity"])]
        rows.append({"Source": s, "Target": t, "VectorJSON": json.dumps(vec, ensure_ascii=False)})
    return pd.DataFrame(rows).sort_values(["Source", "Target"]).reset_index(drop=True)


def get_owner_vectors_for_nodes(map_ids):
    """Return dict: canonical variable name -> sorted list of stakeholders owning it."""
    if not map_ids:
        return {}
    conn = sqlite3.connect(get_db_path())
    placeholders = ",".join("?" for _ in map_ids)
    q = f"""
      SELECT
        COALESCE(cv.name, v.name) AS name,
        m.stakeholder AS owner
      FROM variables v
      LEFT JOIN var_aliases va ON va.var_id = v.var_id
      LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
      JOIN maps m ON m.map_id = v.map_id
      WHERE v.map_id IN ({placeholders})
    """
    df = pd.read_sql_query(q, conn, params=map_ids)
    conn.close()
    owners = {}
    for _, row in df.iterrows():
        nm = row["name"]
        ow = row["owner"]
        if not nm or not ow:
            continue
        owners.setdefault(nm, set()).add(ow)
    return {nm: sorted(list(ows)) for nm, ows in owners.items()}


def build_merge_candidates(map_ids, exclude_system=True):
    rows = get_all_variables_for_maps(map_ids)
    if exclude_system:
        rows = [r for r in rows if _is_usable_var(r[1])]

    buckets = {}
    for var_id, name, map_id, canonical_id in rows:
        if canonical_id is not None:
            key = f"canon::{canonical_id}::{map_id}"
        else:
            key = f"raw::{var_id}"

        if key not in buckets:
            buckets[key] = {
                "candidate_id": key,
                "map_id": map_id,
                "canonical_id": canonical_id,
                "member_var_ids": [],
                "member_names": [],
            }

        buckets[key]["member_var_ids"].append(int(var_id))
        buckets[key]["member_names"].append(_normalise_var(name))

    conn = sqlite3.connect(get_db_path())
    try:
        out = []
        for cand in buckets.values():
            canonical_id = cand["canonical_id"]
            member_pairs = sorted({int(vid): _normalise_var(name)
                                   for vid, name in zip(cand["member_var_ids"], cand["member_names"])}.items())
            member_var_ids = [vid for vid, _ in member_pairs]
            member_names = [name for _, name in member_pairs]
            unique_names = sorted(set(n for n in member_names if n))

            if canonical_id is not None:
                terms = get_canonical_terms(conn, int(canonical_id))
                if not terms:
                    terms = unique_names[:]
                else:
                    seen = {t.lower() for t in terms}
                    for n in unique_names:
                        if _normalise_var(n).lower() not in seen:
                            terms.append(_normalise_var(n))
                display_name = get_canonical_primary_name(
                    conn,
                    int(canonical_id),
                    fallback=(member_names[0] if member_names else ""),
                )
            else:
                terms = unique_names[:]
                display_name = member_names[0] if member_names else ""

            contexts = []
            for vid in member_var_ids:
                ctxt = build_context_text_from_conn(conn, int(vid))
                if ctxt:
                    contexts.append(ctxt)

            out.append(
                {
                    "candidate_id": cand["candidate_id"],
                    "map_id": cand["map_id"],
                    "canonical_id": canonical_id,
                    "display_name": display_name,
                    "terms": terms,
                    "contexts": contexts,
                    "member_var_ids": member_var_ids,
                    "member_names": member_names,
                }
            )
        return out
    finally:
        conn.close()


# -------------------------
# Diagrams + loops
# -------------------------

COLOUR_PALETTE = [
    "#1f77b4", "#d62728", "#2ca02c", "#9467bd",
    "#ff7f0e", "#17becf", "#bcbd22", "#e377c2"
]
SHARED_COLOUR = "#8c564b"  # variables owned by more than one actor


# High-res PNG/JPEG export done in the viewer's own browser (no server-side browser needed).
# Injected into the sub-diagram HTML: temporarily enlarges the vis.js canvas to ~2x the diagram's natural
# size (capped to stay within browser canvas limits), saves it, then restores the normal view.
# Triggered by the PNG/JPEG buttons that download_row() shows below the diagram.
HIRES_EXPORT_SNIPPET = """
<script>
function hiresExport(type) {
  if (!window.network) return;
  if (type === 'image/svg+xml') return svgExport();
  const pts = Object.values(network.getPositions());
  if (!pts.length) return;
  const xs = pts.map(p => p.x), ys = pts.map(p => p.y);
  const w = Math.max(2600, Math.max(...xs) - Math.min(...xs) + 500);
  const h = Math.max(1700, Math.max(...ys) - Math.min(...ys) + 500);
  const f = Math.min(2, 16000 / Math.max(w, h), Math.sqrt(1.5e8 / (w * h)));  // output pixels = w*f x h*f
  const dpr = window.devicePixelRatio || 1;
  network.setSize((w * f / dpr) + 'px', (h * f / dpr) + 'px');
  network.fit({animation: false, maxZoomLevel: 20});
  network.redraw();
  setTimeout(() => {
    const src = document.querySelector('#mynetwork canvas');
    const out = document.createElement('canvas');
    out.width = src.width; out.height = src.height;
    const ctx = out.getContext('2d');
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, out.width, out.height);
    ctx.drawImage(src, 0, 0);
    network.setSize('100%', '100%');
    network.fit({animation: false});
    out.toBlob(b => {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(b);
      a.download = '__FNAME__' + (type === 'image/png' ? '.png' : '.jpg');
      document.body.appendChild(a); a.click(); a.remove();
    }, type, 0.95);
  }, 300);
}
// Vector (SVG) version of the diagram, rebuilt from the positions currently on screen (incl. dragged nodes).
function svgExport() {
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const pos = network.getPositions();
  const nodes = network.body.data.nodes.get(), edges = network.body.data.edges.get();
  const byId = {}; nodes.forEach(n => byId[n.id] = n);
  const size = n => (n.size || 25), FONT = 14, LH = 17;
  const fillOf = n => typeof n.color === 'object' ? (n.color.background || '#97c2fc') : (n.color || '#97c2fc');
  const strokeOf = n => typeof n.color === 'object' && n.color.border ? n.color.border : 'rgba(0,0,0,0.35)';
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  nodes.forEach(n => {
    const p = pos[n.id], r = size(n), lines = String(n.label || '').split('\\n');
    const w = Math.max(...lines.map(l => l.length)) * FONT * 0.3;
    minX = Math.min(minX, p.x - Math.max(r, w)); maxX = Math.max(maxX, p.x + Math.max(r, w));
    minY = Math.min(minY, p.y - r); maxY = Math.max(maxY, p.y + r + 6 + lines.length * LH);
  });
  const M = 40; minX -= M; minY -= M; maxX += M; maxY += M;
  const out = [];
  out.push(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${minX} ${minY} ${maxX - minX} ${maxY - minY}" ` +
           `width="${maxX - minX}" height="${maxY - minY}" font-family="Arial, Helvetica, sans-serif">`);
  out.push('<defs><marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="15" markerHeight="15" ' +
           'markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#000"/></marker></defs>');
  out.push(`<rect x="${minX}" y="${minY}" width="${maxX - minX}" height="${maxY - minY}" fill="#fff"/>`);
  edges.forEach(e => {  // links first so nodes sit on top
    const a = pos[e.from], b = pos[e.to]; if (!a || !b) return;
    const dx = b.x - a.x, dy = b.y - a.y, dist = Math.hypot(dx, dy) || 1;
    let cx = (a.x + b.x) / 2, cy = (a.y + b.y) / 2;
    const sm = e.smooth;
    if (sm && sm.enabled && /curved(CW|CCW)/.test(sm.type || '')) {
      const k = (sm.type === 'curvedCW' ? 1 : -1) * (sm.roundness || 0.5) * 0.5;
      cx += -dy * k; cy += dx * k;
    }
    const ux = b.x - cx, uy = b.y - cy, ul = Math.hypot(ux, uy) || 1, r = size(byId[e.to]) + 2;
    const ex = b.x - ux / ul * r, ey = b.y - uy / ul * r;
    out.push(`<path d="M${a.x},${a.y} Q${cx},${cy} ${ex},${ey}" fill="none" stroke="#000" stroke-width="${e.width || 1}" marker-end="url(#arrow)"/>`);
    if (e.label) {
      const lx = 0.25 * a.x + 0.5 * cx + 0.25 * b.x, ly = 0.25 * a.y + 0.5 * cy + 0.25 * b.y;
      out.push(`<text x="${lx}" y="${ly}" font-size="${FONT}" text-anchor="middle" dominant-baseline="central" ` +
               `stroke="#fff" stroke-width="4" paint-order="stroke" fill="#000">${esc(e.label)}</text>`);
    }
  });
  nodes.forEach(n => {
    const p = pos[n.id], r = size(n);
    out.push(`<circle cx="${p.x}" cy="${p.y}" r="${r}" fill="${fillOf(n)}" stroke="${strokeOf(n)}" stroke-width="${n.borderWidth || 1}"/>`);
    const lines = String(n.label || '').split('\\n');
    out.push(`<text x="${p.x}" y="${p.y + r + 6}" font-size="${FONT}" fill="#343434" text-anchor="middle" dominant-baseline="hanging">` +
             lines.map((l, i) => `<tspan x="${p.x}" dy="${i ? LH : 0}">${esc(l)}</tspan>`).join('') + '</text>');
  });
  out.push('</svg>');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([out.join('\\n')], {type: 'image/svg+xml'}));
  a.download = '__FNAME__.svg';
  document.body.appendChild(a); a.click(); a.remove();
}
</script>
"""

# One look for every diagram's download buttons (interactive diagram and causes & consequences figure).
# A button either downloads bytes embedded in the page, or asks the interactive diagram (a sibling frame that
# shares the app's origin) to save itself at high resolution via hiresExport().
_DOWNLOAD_ROW_HTML = """
<style>
  body { margin: 0; font-family: "Source Sans Pro", "Source Sans 3", sans-serif; }
  button { font: inherit; font-size: 14px; color: rgb(49, 51, 63); background: #fff; cursor: pointer;
           border: 1px solid rgba(49, 51, 63, 0.2); border-radius: 0.5rem; padding: 0.25rem 0.75rem;
           min-height: 2.5rem; margin-right: 0.5rem; }
  button:hover { border-color: #ff4b4b; color: #ff4b4b; }
</style>
__BUTTONS__
<script>
function hires(type) {
  for (const f of window.parent.document.querySelectorAll('iframe')) {
    try { if (f.contentWindow.hiresExport) { f.contentWindow.hiresExport(type); return; } } catch (e) {}
  }
  alert('Generate the sub-diagram first.');
}
function save(b) {
  const bin = atob(b.dataset.b64), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([bytes], {type: b.dataset.mime}));
  a.download = b.dataset.file;
  document.body.appendChild(a); a.click(); a.remove();
}
</script>
"""


def download_row(buttons):
    """Render a row of identical-looking download buttons.
    buttons: list of (label, ("file", data, filename, mime)) or (label, ("hires", "image/png" | "image/jpeg"))."""
    parts = []
    for label, payload in buttons:
        if payload[0] == "file":
            _, data, fname, mime = payload
            if isinstance(data, str):
                data = data.encode("utf-8")
            b64 = base64.b64encode(data).decode("ascii")
            parts.append(f'<button data-b64="{b64}" data-mime="{mime}" data-file="{html.escape(fname)}" '
                         f'onclick="save(this)">{html.escape(label)}</button>')
        else:
            parts.append(f'<button onclick="hires(\'{payload[1]}\')">{html.escape(label)}</button>')
    st.components.v1.html(_DOWNLOAD_ROW_HTML.replace("__BUTTONS__", "\n".join(parts)), height=48)


def local_diagram_html(net, export_ui):
    """Keep the original PyVis diagram/export code, without remote page resources."""
    page = net.generate_html()
    page = re.sub(r'<script\b[^>]*\bsrc\s*=\s*["\'](?:https?:)?//[^"\']+["\'][^>]*>\s*</script\s*>',
                  '', page, flags=re.I)
    page = re.sub(r'<link\b[^>]*\bhref\s*=\s*["\'](?:https?:)?//[^"\']+["\'][^>]*>',
                  '', page, flags=re.I)
    # Network access is also blocked if a future template introduces other remote resources.
    policy = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
              "img-src data: blob:; font-src data:; connect-src 'none'; "
              "object-src 'none'; base-uri 'none'; form-action 'none'")
    meta = f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
    page, count = re.subn(r'<head\b[^>]*>', lambda m: m.group(0) + meta, page, count=1, flags=re.I)
    if count != 1:
        raise RuntimeError("Unable to apply local diagram security policy.")
    return page.replace("</body>", export_ui + "</body>", 1)


def _wrap(text: str, width: int = 25) -> str:
    return "\n".join(textwrap.wrap(text, width=width, break_long_words=True))


def _find_var_id_by_any(name: str, map_id: str):
    nm = _normalise_var(name)
    slug = _slug(nm)
    conn = sqlite3.connect(get_db_path())
    q = """
      SELECT v.var_id, COALESCE(cv.name, v.name) AS nm
      FROM variables v
      LEFT JOIN var_aliases va ON va.var_id = v.var_id
      LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
      WHERE v.map_id=?"""
    df = pd.read_sql_query(q, conn, params=(map_id,))
    conn.close()
    if df.empty:
        return None
    hit = df[df["nm"].str.lower() == nm.lower()]
    if not hit.empty:
        return int(hit.iloc[0]["var_id"])
    hit2 = df[df["nm"].str.lower().str.replace(r"[_\-]", " ", regex=True) == nm.lower()]
    if not hit2.empty:
        return int(hit2.iloc[0]["var_id"])

    def to_slug(s):
        return _slug(str(s))

    df["slug"] = df["nm"].apply(to_slug)
    hit3 = df[df["slug"] == slug]
    if not hit3.empty:
        return int(hit3.iloc[0]["var_id"])
    return None


def find_causes_of(name, map_id):
    tgt_id = _find_var_id_by_any(name, map_id)
    if not tgt_id:
        return []
    conn = sqlite3.connect(get_db_path())
    q = """
      SELECT COALESCE(cv.name, v.name) AS name, l.polarity, l.link_type, l.annotation
      FROM links l
      JOIN variables v ON l.source_var_id = v.var_id
      LEFT JOIN var_aliases va ON va.var_id = v.var_id
      LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
      WHERE l.target_var_id=? AND l.map_id=?
    """
    res = pd.read_sql_query(q, conn, params=(tgt_id, map_id)).values.tolist()
    conn.close()
    return res


def find_effects_of(name, map_id):
    src_id = _find_var_id_by_any(name, map_id)
    if not src_id:
        return []
    conn = sqlite3.connect(get_db_path())
    q = """
      SELECT COALESCE(cv.name, v.name) AS name, l.polarity, l.link_type, l.annotation
      FROM links l
      JOIN variables v ON l.target_var_id = v.var_id
      LEFT JOIN var_aliases va ON va.var_id = v.var_id
      LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
      WHERE l.source_var_id=? AND l.map_id=?
    """
    res = pd.read_sql_query(q, conn, params=(src_id, map_id)).values.tolist()
    conn.close()
    return res


def build_subdiagram(variable, map_ids, depth=1, full=False):
    """
    Build a subdiagram using the aggregated graph across selected maps.
    Nodes and edges carry owner vectors derived from merges.
    """
    G_full = build_graph_for_maps(map_ids)
    if not G_full.nodes:
        net = Network(height="650px", width="100%", directed=True, notebook=False, cdn_resources="in_line")
        net.add_node(
            "A",
            label=_wrap("No links found"),
            title="No data for selected maps",
            physics=False,
        )
        net.set_options("""
        {
          "edges": { "color": { "color": "black", "highlight": "black", "hover": "black" } },
          "nodes": { "borderWidth": 1 },
          "physics": { "enabled": false }
        }
        """)
        return net

    var_norm = _normalise_var(variable)
    start_node = None
    for n in G_full.nodes:
        if _normalise_var(n).lower() == var_norm.lower():
            start_node = n
            break
    if start_node is None:
        target_slug = _slug(var_norm)
        for n in G_full.nodes:
            if _slug(n) == target_slug:
                start_node = n
                break
    if start_node is None:
        net = Network(height="650px", width="100%", directed=True, notebook=False, cdn_resources="in_line")
        msg = f"{variable} not found in selected maps"
        net.add_node("A", label=_wrap(msg), title=html.escape(msg), physics=False)
        net.set_options("""
        {
          "edges": { "color": { "color": "black", "highlight": "black", "hover": "black" } },
          "nodes": { "borderWidth": 1 },
          "physics": { "enabled": false }
        }
        """)
        return net

    owners_by_node = get_owner_vectors_for_nodes(map_ids)

    all_owners = sorted({ow for owners in owners_by_node.values() for ow in owners})
    owner_colour = {
        ow: COLOUR_PALETTE[i % len(COLOUR_PALETTE)]
        for i, ow in enumerate(all_owners)
    }

    visited = set([start_node])
    queue = [(start_node, 0)]
    nodes_to_add = set()
    edges_to_add = set()
    if full:
        # Full maps: include every variable and link of the selected maps, not just the neighbourhood.
        nodes_to_add = set(G_full.nodes)
        edges_to_add = set(G_full.edges)
        queue = []

    while queue:
        node, dist = queue.pop(0)
        nodes_to_add.add(node)
        if dist >= depth:
            continue
        for neigh in list(G_full.successors(node)):
            edges_to_add.add((node, neigh))
            if neigh not in visited:
                visited.add(neigh)
                queue.append((neigh, dist + 1))
        for pred in list(G_full.predecessors(node)):
            edges_to_add.add((pred, node))
            if pred not in visited:
                visited.add(pred)
                queue.append((pred, dist + 1))

    deg_counts = {n: 0 for n in nodes_to_add}
    for a, b in edges_to_add:
        deg_counts[a] = deg_counts.get(a, 0) + 1
        deg_counts[b] = deg_counts.get(b, 0) + 1

    # Layout: compute node positions so the diagram is readable (vis.js physics is off).
    H = nx.Graph()
    H.add_nodes_from(nodes_to_add)
    H.add_edges_from(edges_to_add)
    # Kamada-Kawai per connected piece (it can't handle disconnected graphs), pieces placed side by side,
    # anchor's piece first. Each piece is scaled by sqrt(node count) so spacing stays even.
    pos, x_off = {}, 0.0
    for comp in sorted(nx.connected_components(H), key=lambda c: (start_node not in c, -len(c))):
        sub = H.subgraph(comp)
        p = nx.kamada_kawai_layout(sub) if len(sub) > 2 else nx.circular_layout(sub)
        r = 170 * max(1.0, len(sub) ** 0.5)
        for k, (x, y) in p.items():
            pos[k] = (x_off + r + x * r, y * r)
        x_off += 2 * r + 150
    ax, ay = pos[start_node]
    pos = {k: (x - ax, y - ay) for k, (x, y) in pos.items()}  # anchor at the origin

    net = Network(height="650px", width="100%", directed=True, notebook=False, cdn_resources="in_line")

    for n in sorted(nodes_to_add, key=lambda x: _normalise_var(x).lower()):
        owners = owners_by_node.get(n, [])
        owner_str = ", ".join(owners) if owners else "n/a"
        title = f"{n}\nOwners: {owner_str}"
        colour = None
        if len(owners) > 1:
            colour = SHARED_COLOUR
        elif owners:
            colour = owner_colour.get(owners[0])

        deg = deg_counts.get(n, 0)
        size = min(60, 18 + 2 * deg)
        is_anchor = n == start_node

        net.add_node(
            n,
            label=_wrap(n),
            title=html.escape(title + ("\n(anchor variable)" if is_anchor else "")),
            physics=False,
            color={"background": colour or "#888", "border": "#000"} if is_anchor else (colour or "#888"),
            size=max(size, 45) if is_anchor else size,
            borderWidth=6 if is_anchor else 1,
            x=pos[n][0],
            y=pos[n][1],
        )

    def pol_label(sign):
        if sign == "Positive":
            return "+"
        if sign == "Negative":
            return "-"
        if sign == "Mixed":
            return "+/-"
        return "?"

    edges_set = set(edges_to_add)

    def _edge_curve_and_label_align(src: str, tgt: str):
        if (tgt, src) not in edges_set:
            return None, None

        a, b = sorted([src, tgt], key=lambda x: _normalise_var(x).lower())
        if src == a and tgt == b:
            return {"enabled": True, "type": "curvedCW", "roundness": 0.5}, "top"
        return {"enabled": True, "type": "curvedCCW", "roundness": 0.5}, "bottom"

    for src, tgt in sorted(edges_to_add, key=lambda e: (_normalise_var(e[0]).lower(), _normalise_var(e[1]).lower())):
        data = G_full.get_edge_data(src, tgt, default={})
        sign = data.get("sign")
        owners_vec = data.get("owners", [])

        owner_entries = []
        for item in owners_vec:
            ow = item.get("owner", "?")
            pol = item.get("polarity")
            if pol == "Positive":
                pshort = "+"
            elif pol == "Negative":
                pshort = "-"
            elif pol == "Mixed":
                pshort = "+/-"
            else:
                pshort = "?"
            owner_entries.append(f"{ow}({pshort})")

        owner_entries = sorted(set(owner_entries))
        owner_str = ", ".join(owner_entries) if owner_entries else "n/a"
        edge_title = f"{src} -> {tgt}\nPolarity: {sign or 'None'}\nOwners: {owner_str}"

        smooth, align = _edge_curve_and_label_align(src, tgt)

        edge_kwargs = {
            "label": pol_label(sign),
            "title": html.escape(edge_title),
        }
        if smooth:
            edge_kwargs["smooth"] = smooth
            edge_kwargs["font"] = {"align": align}

        net.add_edge(
            src,
            tgt,
            arrows="to",
            arrowStrikethrough=False,
            smooth=edge_kwargs.get("smooth"),
            font=edge_kwargs.get("font", {}),
            title=edge_kwargs.get("title"),
            label=edge_kwargs.get("label"),
            width=2,
        )

    net.set_options("""
    {
      "edges": { "color": { "color": "black", "highlight": "black", "hover": "black" } },
      "nodes": { "borderWidth": 1 },
      "physics": { "enabled": false }
    }
    """)
    return net


def _html(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def generate_mermaid(map_id):
    conn = sqlite3.connect(get_db_path())
    q = """
      SELECT
        COALESCE(cvs.name, s.name) AS src,
        COALESCE(cvt.name, t.name) AS tgt,
        l.polarity
      FROM links l
      JOIN variables s ON l.source_var_id = s.var_id
      LEFT JOIN var_aliases vas ON vas.var_id = s.var_id
      LEFT JOIN canonical_variables cvs ON cvs.canonical_id = vas.canonical_id
      JOIN variables t ON l.target_var_id = t.var_id
      LEFT JOIN var_aliases vat ON vat.var_id = t.var_id
      LEFT JOIN canonical_variables cvt ON cvt.canonical_id = vat.canonical_id
      WHERE l.map_id=?
    """
    rows = pd.read_sql_query(q, conn, params=(map_id,)).values.tolist()
    conn.close()
    if not rows:
        return "\nmermaid\ngraph LR\n  A[No links found for this map]\n\n"

    def sanitize(name: str) -> str:
        base = re.sub(r'[^A-Za-z0-9_]', '_', (name or "").strip())[:40]
        if not base or not base[0].isalpha():
            base = f"v_{base}"
        digest = hashlib.md5(name.lower().encode("utf-8")).hexdigest()[:8]
        return f"{base}_{digest}"

    def poltxt(p):
        return "+" if p == "Positive" else "-" if p == "Negative" else "?"

    nodes = {var for row in rows for var in (row[0], row[1])}
    node_defs = [f'  {sanitize(name)}["{_html(name)}"]' for name in nodes]
    edges = [f"  {sanitize(src)} -->|{poltxt(pol)}| {sanitize(tgt)}" for src, tgt, pol in rows]
    return "\nmermaid\ngraph LR\n" + "\n".join(node_defs) + "\n" + "\n".join(edges) + "\n"


def build_graph_for_maps(map_ids) -> nx.DiGraph:
    G = nx.DiGraph()
    G.add_nodes_from(get_distinct_canonical_names(map_ids))
    df_vec = get_owner_vectors_for_edges(map_ids)
    for _, row in df_vec.iterrows():
        s, t = row["Source"], row["Target"]
        vec = json.loads(row["VectorJSON"])
        signs = {v["polarity"] for v in vec if v["polarity"] in ("Positive", "Negative")}
        if not signs:
            sign = None
        elif len(signs) == 1:
            sign = list(signs)[0]
        else:
            sign = "Mixed"
        G.add_edge(s, t, sign=sign, owners=vec)
    return G


def build_cause_consequence_figure(variable, map_ids, depth=1):
    """Static, print-ready figure of the anchor's causes (left) and consequences (right), with full labels,
    actor colours and link polarity. Shows depth * 2 + 1 columns: causes up to `depth` steps away on the left,
    the anchor in the middle, consequences up to `depth` steps away on the right.
    Returns {"svg","pdf","png"} bytes, or None if the variable isn't found."""
    import matplotlib
    from matplotlib.colors import to_rgb
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyBboxPatch
    from matplotlib.lines import Line2D

    depth = max(1, int(depth))
    G = build_graph_for_maps(map_ids)
    key = _normalise_var(variable).lower()
    anchor = next((n for n in G.nodes if _normalise_var(n).lower() == key), None)
    if anchor is None:
        anchor = next((n for n in G.nodes if _slug(n) == _slug(_normalise_var(variable))), None)
    if anchor is None:
        return None

    # Same actor colours as the interactive sub-diagram.
    owners_by_node = get_owner_vectors_for_nodes(map_ids)
    all_owners = sorted({ow for ows in owners_by_node.values() for ow in ows})
    owner_colour = {ow: COLOUR_PALETTE[i % len(COLOUR_PALETTE)] for i, ow in enumerate(all_owners)}

    def colour(n):
        ows = owners_by_node.get(n, [])
        if len(ows) > 1:
            return SHARED_COLOUR
        return owner_colour.get(ows[0], "#888") if ows else "#888"

    def tint(c, k=0.78):  # light version of a colour, for box fills
        r, g, b = to_rgb(c)
        return (r + (1 - r) * k, g + (1 - g) * k, b + (1 - b) * k)

    def sign(u, v):
        return {"Positive": "+", "Negative": "−", "Mixed": "±"}.get(G[u][v].get("sign"), "?")

    def by_actor(nodes):  # group by actor so colours cluster; shared variables last
        def k(n):
            ows = owners_by_node.get(n, [])
            return (len(ows) > 1, ows[0].lower() if ows else "~", _normalise_var(n).lower())
        return sorted(nodes, key=k)

    # Levels: left[k] = causes k steps from the anchor, right[k] = consequences k steps away (nearest level only).
    preds = set(G.predecessors(anchor)) - {anchor}
    succs = set(G.successors(anchor)) - {anchor}
    both = preds & succs  # two-way links with the anchor: bottom of the first causes column, double arrow
    left = {1: by_actor(preds - both) + by_actor(both)}
    right = {1: by_actor(succs - both)}
    seen_l, seen_r = set(left[1]) | {anchor}, set(right[1]) | both | {anchor}
    for k in range(2, depth + 1):
        left[k] = list({u for v in left[k - 1] for u in G.predecessors(v)} - seen_l)
        right[k] = list({w for v in right[k - 1] for w in G.successors(v)} - seen_r)
        seen_l |= set(left[k])
        seen_r |= set(right[k])

    # Geometry (inches). Every variable is a coloured box; boxes are wider when there are only 3 columns.
    LINE, GAP = 0.15, 0.07
    BOXW, WRAP_IN = (2.1, 34) if depth == 1 else (1.7, 28)
    ARROW, ANCHOR_W = 0.7, 1.1  # ARROW = gap between columns (room for right-angled arrows)
    cols = {}  # (side, level) -> dict(kind, x0, x1)  [x0/x1 = left/right edges]
    x = 0.1
    for k in range(depth, 0, -1):
        cols[("L", k)] = dict(kind="box", x0=x, x1=x + BOXW)
        x += BOXW + ARROW
    BX = (x, x + ANCHOR_W)
    x += ANCHOR_W + ARROW
    for k in range(1, depth + 1):
        cols[("R", k)] = dict(kind="box", x0=x, x1=x + BOXW)
        x += BOXW + ARROW
    W = x - ARROW + 0.1

    def lines(n, kind="box"):
        return textwrap.wrap(_normalise_var(n), WRAP_IN) or [""]

    def heights(nodes, kind):
        return [len(lines(n, kind)) * LINE + (0.08 if kind == "box" else 0) for n in nodes]

    # Order outer levels by the average position of the variables they link to (fewer crossing arrows),
    # then stack every column and centre it vertically.
    TOP, BOTTOM = 0.45, 0.6
    pos = {}

    def stack(nodes, kind):
        hs = heights(nodes, kind)
        total = sum(hs) + GAP * max(0, len(hs) - 1)
        ys, y = [], 0.0
        for h in hs:
            ys.append(y + h / 2)
            y += h + GAP
        return ys, total

    stacked = {}
    for k in range(1, depth + 1):
        for side, levels in (("L", left), ("R", right)):
            nodes = levels[k]
            if k > 1:
                prev = {n: pos[(side, k - 1, n)] for n in levels[k - 1]}
                nbrs = G.successors if side == "L" else G.predecessors
                def bary(n):
                    ys = [prev[v] for v in nbrs(n) if v in prev]
                    return (sum(ys) / len(ys) if ys else 0.0, _normalise_var(n).lower())
                nodes = sorted(nodes, key=bary)
                levels[k] = nodes
            ys, total = stack(nodes, cols[(side, k)]["kind"])
            stacked[(side, k)] = (ys, total)
            for n, y in zip(nodes, ys):
                pos[(side, k, n)] = y - total / 2  # provisional, centred on 0 (used for ordering only)
    body = max([t for _, t in stacked.values()] + [0.8])
    ycol = {}
    for (side, k), (ys, total) in stacked.items():
        ycol[(side, k)] = [TOP + (body - total) / 2 + y for y in ys]
    H = TOP + body + BOTTOM
    ypos = {(side, n): y for (side, k), ys in ycol.items()
            for n, y in zip(left[k] if side == "L" else right[k], ys)}

    ys_inner = ycol[("L", 1)] + ycol[("R", 1)] or [TOP + body / 2]
    btop, bbot = min(ys_inner) - 0.12, max(ys_inner) + 0.12
    if bbot - btop < 0.7:
        mid = (btop + bbot) / 2
        btop, bbot = mid - 0.35, mid + 0.35

    with matplotlib.rc_context({"svg.fonttype": "none", "pdf.fonttype": 42, "font.size": 7.5}):
        fig = Figure(figsize=(W, H))
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W)
        ax.set_ylim(H, 0)
        ax.axis("off")

        ax.add_patch(FancyBboxPatch((BX[0], btop), BX[1] - BX[0], bbot - btop,
                                    boxstyle="round,pad=0.02,rounding_size=0.08",
                                    fc=colour(anchor), ec="black", lw=1.5))
        anchor_label = textwrap.wrap(_normalise_var(anchor).replace("/", "/ "), 15, break_long_words=False)
        ax.text((BX[0] + BX[1]) / 2, (btop + bbot) / 2, "\n".join(anchor_label),
                ha="center", va="center", color="white", fontweight="bold", fontsize=8)

        def link(x0, y0, x1, y1, end_sign, start_sign=None, xm=None, color="#333"):
            """Arrow (x0,y0) -> (x1,y1) drawn with right angles (horizontal, vertical at x=xm, horizontal) when
            the ends are at different heights; polarity just above the line next to each arrowhead."""
            d = 1 if x1 > x0 else -1
            xs = x0
            if abs(y1 - y0) > 1e-6:
                xm = (x0 + x1) / 2 if xm is None else xm
                ax.plot([x0, xm, xm], [y0, y0, y1], color=color, lw=0.8, solid_joinstyle="miter",
                        solid_capstyle="butt")
                xs = xm  # the last horizontal leg carries the arrowhead
            ax.annotate("", xy=(x1, y1), xytext=(xs, y1),
                        arrowprops=dict(arrowstyle="<|-|>" if start_sign else "-|>", lw=0.8 if color != "#333" else 0.7,
                                        color=color, mutation_scale=12, shrinkA=0, shrinkB=0))
            ax.text(x1 - d * 0.16, y1 - 0.03, end_sign, ha="center", va="bottom", fontsize=7, fontweight="bold")
            if start_sign:
                ax.text(x0 + d * 0.16, y0 - 0.03, start_sign, ha="center", va="bottom", fontsize=7,
                        fontweight="bold")

        # Draw the variables.
        for (side, k), ys in ycol.items():
            c = cols[(side, k)]
            for n, y in zip(left[k] if side == "L" else right[k], ys):
                h = heights([n], "box")[0]
                ax.add_patch(FancyBboxPatch((c["x0"], y - h / 2), c["x1"] - c["x0"], h,
                                            boxstyle="round,pad=0,rounding_size=0.05",
                                            fc=tint(colour(n)), ec=colour(n), lw=1.2))
                ax.text((c["x0"] + c["x1"]) / 2, y, "\n".join(lines(n)), ha="center", va="center")

        # Draw the links between neighbouring columns.
        for n in left[1]:
            y = ypos[("L", n)]
            link(cols[("L", 1)]["x1"], y, BX[0], y, sign(n, anchor),
                 start_sign=sign(anchor, n) if n in both else None)
        for n in right[1]:
            y = ypos[("R", n)]
            link(BX[1], y, cols[("R", 1)]["x0"], y, sign(anchor, n))
        # Links between outer columns, drawn with right angles. To keep them readable:
        #  - links of different polarity never share a terminal: where a box has several polarities arriving
        #    (or leaving), each polarity attaches at its own point on the box edge;
        #  - each vertical lane carries one variable and one polarity only.
        order = {"+": 0, "−": 1, "±": 2, "?": 3}
        outer = []  # (side, level, source, target)
        for k in range(2, depth + 1):
            for u in left[k]:
                outer += [("L", k, u, v) for v in G.successors(u) if v in left[k - 1]]
            for w in right[k]:
                outer += [("R", k, v, w) for v in G.predecessors(w) if v in right[k - 1]]
        ends = {}  # (node, "out" | "in", side) -> polarities at that end
        for side, k, a, b2 in outer:
            ends.setdefault((a, "out", side), set()).add(sign(a, b2))
            ends.setdefault((b2, "in", side), set()).add(sign(a, b2))

        def terminal(node, end, side, s):
            ss = sorted(ends[(node, end, side)], key=lambda z: order.get(z, 9))
            return ypos[(side, node)] + (ss.index(s) - (len(ss) - 1) / 2) * 0.15

        lanes = {}  # (side, level) -> ordered lane keys (variable, polarity)
        for side, k, a, b2 in outer:
            lane_node = a if side == "L" else b2  # the outer variable owns the lane
            lanes.setdefault((side, k), set()).add((lane_node, sign(a, b2)))
        for key in lanes:
            lanes[key] = sorted(lanes[key], key=lambda t: (ypos[(key[0], t[0])], order.get(t[1], 9)))

        # Each lane is drawn in the colour of the outer variable that owns it, so a connection can be followed
        # by colour; where lines branch off / merge into a shared segment, a junction dot marks the connection
        # (lines that cross without a dot are not connected).
        attach = {}  # (side, level, lane_key) -> (xm, [y where horizontals meet the vertical])
        for side, k, a, b2 in outer:
            s = sign(a, b2)
            if side == "L":
                x0, x1, lane_key, owner = cols[("L", k)]["x1"], cols[("L", k - 1)]["x0"], (a, s), a
            else:
                x0, x1, lane_key, owner = cols[("R", k - 1)]["x1"], cols[("R", k)]["x0"], (b2, s), b2
            ks = lanes[(side, k)]
            xm = x0 + 0.12 + (ARROW - 0.42) * (ks.index(lane_key) / (len(ks) - 1) if len(ks) > 1 else 0.5)
            y0, y1 = terminal(a, "out", side, s), terminal(b2, "in", side, s)
            link(x0, y0, x1, y1, s, xm=xm, color=colour(owner))
            ys = attach.setdefault((side, k, lane_key), (xm, [], owner))[1]
            ys += [y0, y1]
        for (side, k, lane_key), (xm, ys, owner) in attach.items():
            lo, hi = min(ys), max(ys)
            for y in set(round(v, 4) for v in ys):
                branches = sum(1 for v in ys if abs(v - y) < 1e-4)
                interior = lo + 1e-4 < y < hi - 1e-4
                if (interior or branches > 1) and hi - lo > 1e-4:
                    ax.plot([xm], [y], marker="o", ms=3.2, color=colour(owner), zorder=5)

        # Column headings.
        def heading(side, k):
            base = "Causes" if side == "L" else "Consequences"
            if k == 1:
                return base
            ordinal = {2: "2nd", 3: "3rd"}.get(k, f"{k}th")
            return f"{ordinal}-order {base.lower()}"
        for (side, k), c in cols.items():
            ax.text((c["x0"] + c["x1"]) / 2, TOP - 0.2, heading(side, k), ha="center", va="center",
                    fontweight="bold", fontsize=9)

        # Legend: actors present in the figure, shared colour, link polarity.
        shown = [n for k in range(1, depth + 1) for n in left[k] + right[k]] + [anchor]
        actors_shown = sorted({ows[0] for n in shown for ows in [owners_by_node.get(n, [])] if len(ows) == 1},
                              key=str.lower)
        handles = [Line2D([], [], marker="s", ls="", mfc=tint(owner_colour[a]), mec=owner_colour[a], mew=1.2,
                          ms=8, label=a) for a in actors_shown]
        if any(len(owners_by_node.get(n, [])) > 1 for n in shown):
            handles.append(Line2D([], [], marker="s", ls="", mfc=tint(SHARED_COLOUR), mec=SHARED_COLOUR, mew=1.2,
                                  ms=8, label="Several actors"))
        handles.append(Line2D([], [], color="#333", lw=0, marker=r"$+/-$", ms=11,
                              label="link polarity (next to arrowhead)"))
        if both:
            handles.append(Line2D([], [], color="#333", lw=0, marker=r"$\leftrightarrow$", ms=10,
                                  label="two-way link"))
        ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.0), ncol=min(len(handles), 8),
                  frameon=False, fontsize=7, handletextpad=0.3, columnspacing=1.2)

        out = {}
        for fmt in ("svg", "pdf", "png", "jpg"):
            buf = BytesIO()
            fig.savefig(buf, format=fmt, dpi=600, bbox_inches="tight", facecolor="white",
                        **({"pil_kwargs": {"quality": 95}} if fmt == "jpg" else {}))
            out[fmt] = buf.getvalue()
    return out


def loops_json_for_maps(map_ids) -> dict:
    G = build_graph_for_maps(map_ids)
    cycles = list(nx.simple_cycles(G))
    out = []
    for cyc in cycles:
        n = len(cyc)
        edges = []
        neg_count = 0
        mixed = False
        unknown = False
        for i in range(n):
            a = cyc[i]
            b = cyc[(i + 1) % n]
            data = G.get_edge_data(a, b, default={})
            sign = data.get("sign")
            owners = data.get("owners", [])
            edges.append({"source": a, "target": b, "sign": sign, "owners": owners})
            if sign == "Negative":
                neg_count += 1
            elif sign == "Mixed":
                mixed = True
            elif sign is None:
                unknown = True
        if unknown:
            pol = "Unknown"
        elif mixed:
            pol = "Mixed"
        else:
            pol = "Reinforcing" if (neg_count % 2 == 0) else "Balancing"
        out.append({"nodes": cyc, "edges": edges, "polarity": pol})
    return {"loops": out}


# -------------------------
# Merging helpers (groups)
# -------------------------

_STOPWORDS = {
    "the", "of", "and", "to", "for", "in", "on", "by", "with", "from", "a", "an", "per",
    "at", "as", "into", "over", "under", "between", "across", "rate", "level", "number"
}

_SUBSCRIPT_MAP = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")

_PHRASE_NORMALISERS = [
    (r"\bcarbon\s+dioxide\b", "co2"),
    (r"\bco\s*₂\b", "co2"),
    (r"\bco\s*2\b", "co2"),
    (r"\bco2e\b", "co2e"),
    (r"\bgreenhouse\s+gases\b", "ghg"),
    (r"\bgreenhouse\s+gas\b", "ghg"),
    (r"\bghgs\b", "ghg"),
    (r"\benergy\s+consumption\b", "energy use"),
    (r"\bpower\s+consumption\b", "energy use"),
    (r"\belectricity\s+use\b", "energy use"),
    (r"\bev\b", "electric vehicle"),
    (r"\bevs\b", "electric vehicle"),

    # Housing/planning vocabulary to identify additional candidates
    (r"\bsocial housing scheme\b", "social housing regeneration"),
    (r"\bredevelopment\b", "redevelopment regeneration"),
    (r"\bnew build\b", "new construction"),
    (r"\brefurbishment\b", "refurbish"),
    (r"\breplacement\b", "replace"),
]

_SYNONYM_GROUPS = [
    {"health", "wellbeing", "well being"},
    {"retrofit", "retrofitting", "refurbish", "refurbishment", "renovation", "upgrade", "upgrading"},
    {"demolition", "demolish", "demolishing"},
    {"regeneration", "redevelopment", "renewal", "rebuilding"},
    {"social housing", "social homes", "social rented homes", "social housing regeneration"},
    {"demolition", "replacement", "clearance"},
]


def _canon_tokens_for_similarity(s: str) -> list[str]:
    s = _normalise_var(s)
    s = unicodedata.normalize("NFKC", s)
    s = s.translate(_SUBSCRIPT_MAP)
    s = s.lower()
    for pat, repl in _PHRASE_NORMALISERS:
        s = re.sub(pat, repl, s, flags=re.I)
    s = re.sub(r"[^a-z0-9\s]+", " ", s)
    toks = [t for t in re.split(r"\s+", s.strip()) if t]
    stemmed = []
    for t in toks:
        if t in _STOPWORDS:
            continue
        if len(t) > 4 and t.endswith("ing"):
            t = t[:-3]
        elif len(t) > 3 and t.endswith("ed"):
            t = t[:-2]
        elif len(t) > 3 and t.endswith("es"):
            t = t[:-2]
        elif len(t) > 2 and t.endswith("s"):
            t = t[:-1]
        stemmed.append(t)
    return stemmed


def _has_synonym_overlap(sa: set[str], sb: set[str]) -> bool:
    for group in _SYNONYM_GROUPS:
        if group & sa and group & sb:
            return True
    return False


def _name_similarity(a: str, b: str) -> float:
    """Token informed similarity that blocks unrelated pairs and boosts clear subsets and synonym-based pairs."""
    ta = _canon_tokens_for_similarity(a)
    tb = _canon_tokens_for_similarity(b)
    if not ta or not tb:
        return 0.0

    sa, sb = set(ta), set(tb)
    inter = sa & sb
    syn_match = _has_synonym_overlap(sa, sb)

    if not inter and not syn_match:
        return 0.0

    union_size = len(sa | sb) if (sa or sb) else 1
    if syn_match and not inter:
        jac = 1.0 / union_size
    else:
        jac = len(inter) / union_size

    a1 = " ".join(ta)
    b1 = " ".join(tb)
    seq = difflib.SequenceMatcher(None, a1, b1).ratio()

    a2 = " ".join(sorted(ta))
    b2 = " ".join(sorted(tb))
    seq_sorted = difflib.SequenceMatcher(None, a2, b2).ratio()

    combined = max(0.65 * seq + 0.35 * jac, 0.6 * seq_sorted + 0.4 * jac)

    if sa.issubset(sb) or sb.issubset(sa):
        combined = max(combined, 0.93)

    if syn_match:
        combined = max(combined, 0.93)

    return float(combined)


def _build_canonical_map(rows):
    """Return mapping canonical_id -> list of (var_id, map_id) for rows with a canonical id."""
    canon_map = {}
    for var_id, name, map_id, canon_id in rows:
        if canon_id is None:
            continue
        canon_map.setdefault(canon_id, []).append((var_id, map_id))
    return canon_map


def _score_candidate_pair(c1, c2):
    label_lex_sim = _name_similarity(c1["display_name"], c2["display_name"])
    alias_lex_sim, alias_a, alias_b = _best_name_similarity_pair(c1["terms"], c2["terms"])

    c1_ctx = " || ".join(c1["contexts"][:6])
    c2_ctx = " || ".join(c2["contexts"][:6])
    context_sim = _context_token_similarity(c1_ctx, c2_ctx)

    base_score = max(label_lex_sim, alias_lex_sim)

    # Context is only a support signal. It cannot create a match alone.
    score = base_score
    if base_score >= 0.58 and context_sim >= 0.18:
        boosted = 0.60 * base_score + 0.40 * context_sim + 0.16
        score = max(score, min(0.98, boosted))

    return {
        "score": float(score),
        "label_lex_sim": float(label_lex_sim),
        "alias_lex_sim": float(alias_lex_sim),
        "context_sim": float(context_sim),
        "best_alias_pair": [alias_a, alias_b],
    }


def find_merge_groups(map_ids, threshold=0.85, exclude_system=True, skip_already_canonical=True):
    candidates = build_merge_candidates(map_ids, exclude_system=exclude_system)

    if not candidates:
        return []

    # One representative per canonical_id + map_id is already enforced in build_merge_candidates().
    # The UI flag is kept for compatibility with v26 behaviour and layout.
    pair_records = []

    for i in range(len(candidates)):
        c1 = candidates[i]
        for j in range(i + 1, len(candidates)):
            c2 = candidates[j]

            if c1["map_id"] == c2["map_id"]:
                continue

            if c1["canonical_id"] is not None and c2["canonical_id"] is not None and c1["canonical_id"] == c2["canonical_id"]:
                continue

            evidence = _score_candidate_pair(c1, c2)
            if evidence["score"] >= threshold:
                pair_records.append(
                    {
                        "c1": c1,
                        "c2": c2,
                        "evidence": evidence,
                    }
                )

    uf_parent = {}

    def find(x):
        uf_parent.setdefault(x, x)
        if uf_parent[x] != x:
            uf_parent[x] = find(uf_parent[x])
        return uf_parent[x]

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            uf_parent[rb] = ra

    for rec in pair_records:
        union(rec["c1"]["candidate_id"], rec["c2"]["candidate_id"])

    grouped = defaultdict(lambda: {"members": {}, "evidence_pairs": []})

    for rec in pair_records:
        root = find(rec["c1"]["candidate_id"])
        for c in (rec["c1"], rec["c2"]):
            for vid, name in zip(c["member_var_ids"], c["member_names"]):
                grouped[root]["members"][int(vid)] = {
                    "var_id": int(vid),
                    "name": name,
                    "map_id": c["map_id"],
                }

        grouped[root]["evidence_pairs"].append(
            {
                "left_display_name": rec["c1"]["display_name"],
                "right_display_name": rec["c2"]["display_name"],
                "left_map": rec["c1"]["map_id"],
                "right_map": rec["c2"]["map_id"],
                **rec["evidence"],
            }
        )

    out = []
    for _, payload in grouped.items():
        members = sorted(
            payload["members"].values(),
            key=lambda x: (_normalise_var(x["name"]).lower(), x["map_id"]),
        )

        if len(members) < 2:
            continue

        names = [_normalise_var(m["name"]) for m in members]
        counts = pd.Series(names).value_counts()
        rep = counts.index[0]

        payload["evidence_pairs"] = sorted(
            payload["evidence_pairs"],
            key=lambda x: x["score"],
            reverse=True,
        )

        out.append(
            {
                "representative": rep,
                "members": members,
                "evidence_pairs": payload["evidence_pairs"],
            }
        )

    out = sorted(
        out,
        key=lambda g: max((e["score"] for e in g.get("evidence_pairs", [])), default=0.0),
        reverse=True,
    )
    return out


def confirm_merge_groups(groups):
    conn = sqlite3.connect(get_db_path())
    try:
        for grp in groups:
            rep_name = _normalise_var(grp["representative"])
            if not rep_name:
                continue

            canon_id = _get_or_create_canonical(conn, rep_name)

            # Representative label becomes the primary canonical label
            _store_canonical_term(
                conn,
                canon_id,
                rep_name,
                source_var_id=None,
                is_primary=1,
            )

            for mem in grp["members"]:
                vid = int(mem["var_id"])
                mem_name = _normalise_var(mem["name"])
                _alias_var_to_canonical(conn, vid, canon_id)
                _store_canonical_term(
                    conn,
                    canon_id,
                    mem_name,
                    source_var_id=vid,
                    is_primary=0,
                )

        conn.commit()
    finally:
        conn.close()


# -------------------------
# MDL to XMILE conversion
# -------------------------

def _have_node() -> bool:
    try:
        subprocess.run(["node", "-v"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=10)
        return True
    except Exception:
        return False


def _find_xmutil_dir() -> Path | None:
    here = Path(__file__).parent.resolve()
    candidates = [here, here / "out" / "Release"]
    for d in candidates:
        if (d / "xmutil.js").exists() and (d / "xmutil.wasm").exists():
            return d
    return None


def convert_mdl_to_xmile(mdl_text: str) -> str:
    conv_dir = _find_xmutil_dir()
    if not conv_dir:
        raise RuntimeError(
            "xmutil.js and xmutil.wasm not found. Place them next to this script or in ./out/Release"
        )
    if not _have_node():
        raise RuntimeError(
            "Node.js is required to convert MDL to XMILE. Install Node 18+ or upload XMILE directly."
        )

    wrapper_js = """
const fs = require('fs');
const path = require('path');
const createXMUtilModule = require('./xmutil.js');
let data = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => data += chunk);
process.stdin.on('end', () => {
  createXMUtilModule({ locateFile: (p) => path.join(__dirname, p) })
    .then(Module => {
      let out = '';
      try {
        out = Module.convertMdlToXmile(data) || '';
      } catch (err) {
        console.error('CONVERSION_THROW ' + (err && err.stack || err));
        process.exit(2);
      }
      process.stdout.write(out);
    })
    .catch(err => {
      console.error('CONVERSION_INIT ' + (err && err.stack || err));
      process.exit(1);
    });
});
"""
    run = subprocess.run(
        ["node", "-e", wrapper_js],
        cwd=str(conv_dir),
        input=mdl_text,
        text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    if run.returncode != 0:
        raise RuntimeError(f"MDL conversion failed. stderr: {run.stderr.strip()}")
    xmile = run.stdout
    if not xmile or "<xmile" not in xmile:
        raise RuntimeError("MDL conversion returned empty or non-XMILE output.")
    return xmile


# -------------------------
# Local logic checks
# -------------------------

def local_logic_checks(map_id: str) -> dict:
    conn = sqlite3.connect(get_db_path())
    q_vars = """
      SELECT DISTINCT COALESCE(cv.name, v.name) AS name
      FROM variables v
      LEFT JOIN var_aliases va ON va.var_id = v.var_id
      LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
      WHERE v.map_id=?
    """
    q_links = """
      SELECT COALESCE(cvs.name, s.name) AS src,
             COALESCE(cvt.name, t.name) AS tgt,
             COALESCE(l.polarity,'None') AS pol
      FROM links l
      JOIN variables s ON l.source_var_id = s.var_id
      LEFT JOIN var_aliases vas ON vas.var_id = s.var_id
      LEFT JOIN canonical_variables cvs ON cvs.canonical_id = vas.canonical_id
      JOIN variables t ON l.target_var_id = t.var_id
      LEFT JOIN var_aliases vat ON vat.var_id = t.var_id
      LEFT JOIN canonical_variables cvt ON cvt.canonical_id = vat.canonical_id
      WHERE l.map_id=?
    """
    vars_df = pd.read_sql_query(q_vars, conn, params=(map_id,))
    links_df = pd.read_sql_query(q_links, conn, params=(map_id,))
    conn.close()

    names = vars_df["name"].tolist()
    deg = {n: {"in": 0, "out": 0} for n in names}
    for _, row in links_df.iterrows():
        deg[row["src"]]["out"] += 1
        deg[row["tgt"]]["in"] += 1
    isolated = [n for n, d in deg.items() if d["in"] == 0 and d["out"] == 0]

    missing_pol = links_df[links_df["pol"] == "None"][["src", "tgt"]].values.tolist()

    G = nx.DiGraph()
    for _, r in links_df.iterrows():
        sign = r["pol"] if r["pol"] in ("Positive", "Negative") else None
        G.add_edge(r["src"], r["tgt"], sign=sign)
    loops = []
    for cyc in nx.simple_cycles(G):
        neg = 0
        unk = False
        for i in range(len(cyc)):
            a, b = cyc[i], cyc[(i + 1) % len(cyc)]
            s = G[a][b].get("sign")
            if s is None:
                unk = True
            elif s == "Negative":
                neg += 1
        if unk:
            typ = "Unknown"
        else:
            typ = "Reinforcing" if neg % 2 == 0 else "Balancing"
        loops.append({"cycle": cyc, "type": typ})
    return {
        "variables": len(names),
        "links": int(links_df.shape[0]),
        "isolated_variables": isolated,
        "links_missing_polarity": missing_pol,
        "loops": loops,
    }


# -------------------------
# UI
# -------------------------

def spreadsheet_safe_csv(df):
    """Prefix potentially executable spreadsheet formulas in exported text cells only."""
    def safe(value):
        if isinstance(value, str) and (value.startswith(("\t", "\r", "\n"))
                or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))):
            return "'" + value
        return value
    clean = df.apply(lambda col: col.map(safe))
    return clean.to_csv(index=False).encode("utf-8")


def main():
    require_local_configuration()
    st.title("Causal Loop Diagram (CLD) Explorer - XMILE, Polarity & Loops (v28.2 Local)")
    st.caption("Local research software. Model data stay on this computer during intended local use. "
               "Use at your own risk, with authorised data, backups and a secure computing environment; see README for limitations.")
    init_db()

    st.sidebar.header("Controls")
    st.sidebar.caption("Data are temporary. Download needed results before resetting or closing the app.")
    if st.sidebar.button("Reset database (this session only)"):
        directory = st.session_state.pop("_cld_db_dir")
        directory.cleanup()
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.rerun()

    st.sidebar.header("Upload")
    stake_codes_input = st.sidebar.text_area(
        "Stakeholder codes (one per line or comma separated)",
        height=100,
        help="e.g., ARC1, DEV3, GOV2",
    )
    uploaded_model_files = st.sidebar.file_uploader(
        ".xmile, .xml or .mdl files",
        type=["xmile", "xml", "mdl"],
        accept_multiple_files=True,
    )
    uploaded_img_files = st.sidebar.file_uploader(
        "Diagram images (PNG/JPG/PDF) optional, same order",
        type=["png", "jpg", "jpeg", "pdf"],
        accept_multiple_files=True,
    )

    conv_dir = _find_xmutil_dir()
    have_node = _have_node()
    if conv_dir and have_node:
        st.sidebar.info("MDL to XMILE conversion is available.")
    elif uploaded_model_files:
        st.sidebar.warning(
            "MDL files require xmutil.js/xmutil.wasm in this folder and Node.js installed."
        )

    if st.sidebar.button("Upload Batch"):
        codes = [c.strip() for c in re.split(r"[,\n]", stake_codes_input) if c.strip()]
        if not uploaded_model_files:
            st.sidebar.error("Add at least one XMILE/XML or MDL file.")
        elif len(codes) < len(uploaded_model_files):
            st.sidebar.error(f"Need {len(uploaded_model_files)} stakeholder codes. Got {len(codes)}.")
        else:
            parse_report = []
            for idx, mod_file in enumerate(uploaded_model_files):
                stakeholder = codes[idx]
                map_id = generate_map_id(stakeholder)
                raw = mod_file.getvalue()
                suffix = Path(mod_file.name).suffix.lower()

                try:
                    if suffix in (".xmile", ".xml"):
                        xml_text = _decode_bytes(raw)
                        parsed = parse_xmile_for_cld(xml_text)
                        used_format = "xmile"
                        if parsed.get("meta_data", {}).get("error"):
                            st.sidebar.error(
                                f"XMILE parse error for {mod_file.name}: {parsed['meta_data']['error']}"
                            )
                            continue
                    elif suffix == ".mdl":
                        mdl_text = _decode_bytes(raw)
                        try:
                            xmile_text = convert_mdl_to_xmile(mdl_text)
                        except Exception as conv_err:
                            st.sidebar.error(
                                f"MDL conversion failed for {mod_file.name}: {conv_err}"
                            )
                            continue
                        parsed = parse_xmile_for_cld(xmile_text)
                        used_format = "mdl_to_xmile"
                        if parsed.get("meta_data", {}).get("error"):
                            st.sidebar.error(
                                f"Parse error after conversion for {mod_file.name}: {parsed['meta_data']['error']}"
                            )
                            continue
                    else:
                        st.sidebar.error(f"Unsupported file type: {mod_file.name}")
                        continue
                except Exception as e:
                    st.sidebar.error(f"Error processing {mod_file.name}: {e}")
                    continue

                if not parsed["variables"]:
                    st.sidebar.error(f"No usable CLD variables found in {mod_file.name}.")
                    continue
                md = parsed.get("meta_data", {}) | {
                    "ingest_file": mod_file.name,
                    "ingest_format": used_format,
                }
                store_map_in_db(map_id, stakeholder, mod_file.name, md, parsed["variables"], parsed["links"])
                clean_ignored_from_map(map_id)

                if idx < len(uploaded_img_files):
                    imgf = uploaded_img_files[idx]
                    b = imgf.getvalue()
                    store_image_in_db(stakeholder, map_id, imgf.name, b)

                parse_report.append(
                    {
                        "map_id": map_id,
                        "stakeholder": stakeholder,
                        "file": mod_file.name,
                        "format": used_format,
                        "variables": len(parsed["variables"]),
                        "links": len(parsed["links"]),
                    }
                )

            if parse_report:
                st.success("Upload complete.")
                st.write("Parse summary")
                st.dataframe(pd.DataFrame(parse_report))
                invalidate_analysis()
            # Continue rendering from the updated database; retain batch messages on screen.

    conn = sqlite3.connect(get_db_path())
    try:
        df_maps = pd.read_sql_query(
            """
            SELECT m.map_id, m.stakeholder, m.file_name as model_file,
                   json_extract(m.meta_data,'$.ingest_format') as format,
                   json_extract(m.meta_data,'$.source') as parsed_from
            FROM maps m
            ORDER BY m.stakeholder, m.map_id
        """,
            conn,
        )
    except pd.io.sql.DatabaseError:
        df_maps = pd.DataFrame(columns=["map_id"])
    conn.close()

    if df_maps.empty:
        st.info("The database is empty. Upload an XMILE or MDL model to begin.")
        return

    st.markdown("### Maps in Database")
    st.dataframe(df_maps, use_container_width=True)
    st.markdown("---")
    map_ids_list = df_maps["map_id"].tolist()

    st.markdown("## Quick Inspect")
    insp_map = st.selectbox("Pick a map to preview parsed content:", options=map_ids_list, key="inspect_sel")
    if insp_map:
        conn = sqlite3.connect(get_db_path())
        vars_df = pd.read_sql_query(
            """
            SELECT DISTINCT COALESCE(cv.name, v.name) AS Variable
            FROM variables v
            LEFT JOIN var_aliases va ON va.var_id = v.var_id
            LEFT JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
            WHERE v.map_id=?
            ORDER BY Variable
        """,
            conn,
            params=(insp_map,),
        )
        links_df = pd.read_sql_query(
            """
            SELECT COALESCE(cvs.name, s.name) AS Source,
                   COALESCE(cvt.name, t.name) AS Target,
                   COALESCE(l.polarity,'None') AS Polarity
            FROM links l
            JOIN variables s ON l.source_var_id = s.var_id
            LEFT JOIN var_aliases vas ON vas.var_id = s.var_id
            LEFT JOIN canonical_variables cvs ON cvs.canonical_id = vas.canonical_id
            JOIN variables t ON l.target_var_id = t.var_id
            LEFT JOIN var_aliases vat ON vat.var_id = t.var_id
            LEFT JOIN canonical_variables cvt ON cvt.canonical_id = vat.canonical_id
            WHERE l.map_id=?
            LIMIT 300
        """,
            conn,
            params=(insp_map,),
        )
        conn.close()
        c1, c2 = st.columns(2)
        with c1:
            st.write(f"Variables parsed ({len(vars_df)} shown). Export below.")
            st.dataframe(vars_df, use_container_width=True, height=320)
            csv_vars = spreadsheet_safe_csv(vars_df)
            st.download_button(
                "Download variables CSV",
                data=csv_vars,
                file_name=f"{insp_map}_variables.csv",
                mime="text/csv",
            )
        with c2:
            st.write("First links parsed. Export below.")
            st.dataframe(links_df, use_container_width=True, height=320)
            csv_links = spreadsheet_safe_csv(links_df)
            st.download_button(
                "Download links CSV",
                data=csv_links,
                file_name=f"{insp_map}_links.csv",
                mime="text/csv",
            )

    st.markdown("## 1 · View and Edit Links")
    map_id_for_table = st.selectbox("Choose map:", options=map_ids_list, key="table_select")
    if map_id_for_table:
        df_links = get_links_dataframe(map_id_for_table)
        edited_df = st.data_editor(
            df_links,
            use_container_width=True,
            num_rows="fixed",
            disabled=["ID", "Source", "Target", "Owner", "AllOwners"],
            key=f"editor_{map_id_for_table}",
            column_config={
                "Polarity": st.column_config.SelectboxColumn(options=["Positive", "Negative", "None"])
            },
        )
        if st.button("Save Link Changes"):
            update_links_dataframe(map_id_for_table, edited_df)
            invalidate_analysis()
            st.success("Saved.")
            st.rerun()

    st.markdown("## 2 · Logical Checks")
    map_id_for_check = st.selectbox("Map for analysis:", options=map_ids_list, key="check_select")
    if st.button("Run local checks"):
        out = local_logic_checks(map_id_for_check)
        st.json(out)

    st.markdown("## 3 · Mermaid Export")
    st.caption("Exports Mermaid graph code for the chosen map.")
    map_id_for_mermaid = st.selectbox("Map ID:", options=map_ids_list, key="merm_select")
    if st.button("Show Mermaid Code"):
        code = generate_mermaid(map_id_for_mermaid)
        st.code(code, language="mermaid")
        st.download_button(
            "Download mermaid.txt",
            data=code.encode("utf-8"),
            file_name=f"{map_id_for_mermaid}_mermaid.txt",
            mime="text/plain",
        )

    st.markdown("## 4 · Merge Similar Variables Across Maps")
    st.caption(
        "Select at least two maps. The tool forms groups of near-duplicates so each variable appears once. "
        "Choose a representative per group, optionally deselect members that do not belong, or use Auto-merge in Conservative mode. "
        "Merging here also updates Part 1 (View and Edit Links) and all later analyses."
    )
    st.markdown(
        "<small>How it works: variable names are cleaned into tokens and compared using lexical similarity, "
        "including alias history from earlier merges. One-hop causal context is a supporting signal. "
        "Context never forces a merge on its own. Validation mode lowers the internal threshold by up to "
        "0.15 (without lowering it below 0.55, or raising a selected threshold below 0.55) to surface "
        "additional candidates for manual review.</small>",
        unsafe_allow_html=True,
    )
    selected_maps_for_merge = st.multiselect("Choose two or more maps:", map_ids_list)
    sim_threshold = st.slider("Similarity threshold", 0.00, 0.98, 0.80, 0.01)
    st.caption("Variables already sharing a canonical label are excluded from candidate pairs.")
    skip_done = True
    merge_mode = st.radio(
        "Suggestion mode",
        ["Conservative", "Validation"],
        index=0,
        horizontal=True,
    )
    merge_search_params = (tuple(selected_maps_for_merge), sim_threshold, skip_done, merge_mode)
    if st.session_state.get("merge_search_params") != merge_search_params:
        st.session_state.pop("merge_groups", None)
    if st.button("Find merge groups") and len(selected_maps_for_merge) >= 2:
        eff_threshold = sim_threshold
        if merge_mode == "Validation":
            eff_threshold = min(sim_threshold, max(0.55, sim_threshold - 0.15))

        groups = find_merge_groups(
            selected_maps_for_merge,
            eff_threshold,
            exclude_system=True,
            skip_already_canonical=skip_done,
        )
        st.session_state["merge_groups"] = groups
        st.session_state["merge_search_params"] = merge_search_params
        st.session_state["merge_widget_revision"] = st.session_state.get("merge_widget_revision", 0) + 1
        st.session_state["merge_threshold_used"] = eff_threshold

        if groups:
            st.success(f"Found {len(groups)} merge groups at threshold = {eff_threshold:.2f}")
        else:
            st.info(
                f"No groups found at {eff_threshold:.2f}. "
                "Try reducing the threshold by about 0.05."
            )

    if "merge_groups" in st.session_state and st.session_state["merge_groups"]:
        groups = st.session_state["merge_groups"]
        revision = st.session_state["merge_widget_revision"]
        edited = []
        for idx, grp in enumerate(groups, start=1):
            st.markdown(f"**Group {idx}**")
            members = [{"label": f"{m['name']} [{m['map_id']}]", **m} for m in grp["members"]]
            names_for_ui = [m["label"] for m in members]
            chosen = st.multiselect(
                "Members to merge",
                options=names_for_ui,
                default=names_for_ui,
                key=f"mem_{revision}_{idx}",
            )

            rep_choices = sorted({m["name"] for m in grp["members"]}, key=str.lower)
            default_rep_index = (
                rep_choices.index(grp["representative"])
                if grp["representative"] in rep_choices
                else 0
            )
            rep_base = st.selectbox(
                "Representative (pick an existing name)",
                options=rep_choices,
                index=default_rep_index,
                key=f"rep_{revision}_{idx}",
            )
            rep_custom = st.text_input(
                "Representative label (you can also type a new merged name)",
                value=rep_base,
                key=f"rep_custom_{revision}_{idx}",
            )
            rep_final = rep_custom.strip() or rep_base

            chosen_members = [
                {"var_id": m["var_id"], "name": m["name"], "map_id": m["map_id"]}
                for m in members
                if m["label"] in chosen
            ]
            st.table(pd.DataFrame(chosen_members))

            ev_pairs = grp.get("evidence_pairs", [])
            if ev_pairs:
                with st.expander("Why this group was suggested", expanded=False):
                    ev_df = pd.DataFrame(ev_pairs)
                    if not ev_df.empty:
                        show_cols = [
                            "left_map", "left_display_name",
                            "right_map", "right_display_name",
                            "score",
                            "label_lex_sim",
                            "alias_lex_sim",
                            "context_sim",
                            "best_alias_pair",
                        ]
                        show_cols = [c for c in show_cols if c in ev_df.columns]
                        st.dataframe(ev_df[show_cols], use_container_width=True)

            edited.append({"representative": rep_final, "members": chosen_members})

        col1, col2 = st.columns([1, 1])
        with col1:
            if st.button("Confirm selected merges"):
                confirm_merge_groups(edited)
                st.success(f"Merged {len([e for e in edited if e['members']])} groups.")
                invalidate_analysis()
                st.rerun()
        with col2:
            if st.button("Auto-merge using suggested representatives", disabled=(merge_mode == "Validation")):
                confirm_merge_groups(groups)
                st.success(f"Merged {len(groups)} groups.")
                invalidate_analysis()
                st.rerun()

    st.markdown("### Merged variables")
    st.caption(
        "Anchor variables that combine two or more variables (merged, or the same name used in several CLDs), "
        "and the variables that make them up."
    )
    conn = sqlite3.connect(get_db_path())
    # Every uploaded variable starts as its own one-member anchor, so only show anchors with 2+ members.
    df_merged = pd.read_sql_query(
        """
        SELECT cv.name AS anchor_variable, v.name AS merged_variable,
               v.map_id, m.stakeholder AS actor
        FROM var_aliases va
        JOIN canonical_variables cv ON cv.canonical_id = va.canonical_id
        JOIN variables v ON v.var_id = va.var_id
        LEFT JOIN maps m ON m.map_id = v.map_id
        WHERE va.canonical_id IN (
            SELECT canonical_id FROM var_aliases GROUP BY canonical_id HAVING COUNT(*) > 1
        )
        ORDER BY cv.name COLLATE NOCASE, v.map_id, v.name COLLATE NOCASE
        """,
        conn,
    )
    conn.close()
    if df_merged.empty:
        st.info("No variables have been merged yet. Merge variables above, or upload CLDs that share variable names.")
    else:
        # One row per composite anchor (which actor variables it is made of), biggest first.
        df_summary = (
            df_merged.assign(merged_variable=df_merged["merged_variable"] + " (" + df_merged["actor"].fillna("?") + ")")
            .groupby("anchor_variable", sort=False)
            .agg(
                n_variables=("merged_variable", "size"),
                n_actors=("actor", "nunique"),
                actors=("actor", lambda s: ", ".join(sorted(set(s.dropna()), key=str.lower))),
                merged_variables=("merged_variable", "; ".join),
            )
            .reset_index()
        )
        df_summary = df_summary.sort_values(
            ["n_variables", "anchor_variable"], ascending=[False, True],
            key=lambda c: c.str.lower() if c.dtype == object else c,
        )
        counts = {r.anchor_variable: (r.n_variables, r.n_actors) for r in df_summary.itertuples()}
        pick = st.selectbox(
            "Choose an anchor variable to see the variables it combines:",
            ["All anchors"] + df_summary["anchor_variable"].tolist(),
            format_func=lambda a: a if a == "All anchors" else f"{a}  ({counts[a][0]} variables, {counts[a][1]} actors)",
            key="merged_anchor_pick",
        )
        def fit_rows(n):  # table height that shows every row, so it doesn't scroll inside its own box
            return 38 + 35 * n + 3

        if pick == "All anchors":
            # st.table (static) wraps long text, unlike st.dataframe; anchor name as the row label.
            st.table(
                df_summary.drop(columns="n_actors").rename(columns={
                    "anchor_variable": "Anchor variable", "n_variables": "Variables",
                    "actors": "Actors", "merged_variables": "Combines (actor)",
                }).set_index("Anchor variable")
            )
        else:
            df_pick = df_merged[df_merged["anchor_variable"] == pick]
            st.dataframe(
                df_pick[["merged_variable", "map_id", "actor"]]
                .rename(columns={"merged_variable": "Original variable", "map_id": "CLD", "actor": "Actor"}),
                use_container_width=True, hide_index=True,
                height=fit_rows(len(df_pick)),
            )
        st.download_button(
            "Download all merged variables (CSV)",
            data=spreadsheet_safe_csv(df_merged.rename(columns={
                "anchor_variable": "Anchor variable", "merged_variable": "Original variable",
                "map_id": "CLD", "actor": "Actor",
            })),
            file_name="merged_variables.csv",
            mime="text/csv",
            key="dl_merged_csv",
        )

    st.markdown("### Reset merges")
    maps_for_reset = st.multiselect("Maps to clear aliases from:", map_ids_list, key="reset_maps")
    if st.button("Clear merges for selected maps") and maps_for_reset:
        conn = sqlite3.connect(get_db_path())
        c = conn.cursor()
        placeholders = ",".join("?" for _ in maps_for_reset)
        c.execute(
            f"""
            DELETE FROM var_aliases
            WHERE var_id IN (SELECT var_id FROM variables WHERE map_id IN ({placeholders}))
            """,
            maps_for_reset,
        )
        conn.commit()
        conn.close()
        st.success("Cleared merges for the chosen maps.")
        invalidate_analysis()
        st.rerun()

    st.markdown("## 5 · Sub-diagrams")
    st.caption("Pick one or more maps, choose a central variable, set depth, then generate.")
    maps_for_sub = st.multiselect("Maps to include:", map_ids_list, key="sub_maps")
    if maps_for_sub:
        all_vars = get_distinct_canonical_names(maps_for_sub)
        target_var = st.selectbox("Central variable:", options=all_vars)
        depth = st.slider("Depth", 1, 5, 1, key="depth_slider")
        full_maps = st.checkbox(
            "Show full maps (all variables and links of the selected maps; disconnected components may remain; ignores depth)",
            key="sub_full",
        )
        sub_params = (tuple(maps_for_sub), target_var, depth, full_maps)
        if st.button("Generate Sub-diagram"):
            net = build_subdiagram(target_var.strip(), maps_for_sub, depth, full=full_maps)
            # Feedback loops (across the selected maps) that pass through the central/aggregated variable.
            anchor_key = _normalise_var(target_var).lower()
            anchor_loops = [
                lp for lp in loops_json_for_maps(maps_for_sub)["loops"]
                if any(_normalise_var(n).lower() == anchor_key for n in lp["nodes"])
            ]
            export_ui = HIRES_EXPORT_SNIPPET.replace("__FNAME__", f"{_slug(target_var)}_subdiagram")
            sub_html = local_diagram_html(net, export_ui)
            cc_figure = build_cause_consequence_figure(target_var.strip(), maps_for_sub, depth=depth)
            st.session_state["sub_html"] = (sub_params, sub_html, anchor_loops, cc_figure)
        # Keep the generated diagram across reruns so the export buttons below keep working.
        if st.session_state.get("sub_html", (None,))[0] == sub_params:
            html_str = st.session_state["sub_html"][1]
            anchor_loops = st.session_state["sub_html"][2]
            if anchor_loops:
                counts = pd.Series([lp["polarity"] for lp in anchor_loops]).value_counts()
                summary = ", ".join(f"{v} {k.lower()}" for k, v in counts.items())
                st.success(f"**{target_var}** is part of {len(anchor_loops)} feedback loop(s): {summary}.")
                st.caption("Loops are computed across selected maps, not just the displayed depth. "
                           "A loop may combine links from different actors; check link ownership against the source CLDs.")
                with st.expander("Show loops"):
                    for lp in anchor_loops:
                        ns = lp["nodes"]
                        i = next(j for j, n in enumerate(ns) if _normalise_var(n).lower() == _normalise_var(target_var).lower())
                        ns = ns[i:] + ns[:i]  # start the loop at the central variable
                        path = " → ".join(ns + [ns[0]])
                        st.markdown(f"- **{lp['polarity']}** ({len(lp['nodes'])} variables): {path}")
            else:
                st.info(f"**{target_var}** is not part of any feedback loop in the selected maps.")
            st.components.v1.html(html_str, height=650, scrolling=True)
            download_row([
                ("Download PNG (high-res)", ("hires", "image/png")),
                ("Download JPEG (high-res)", ("hires", "image/jpeg")),
                ("Download SVG", ("hires", "image/svg+xml")),
                ("Download HTML", ("file", html_str, f"{_slug(target_var)}_subdiagram.html", "text/html")),
            ])
            cc_figure = st.session_state["sub_html"][3]
            if cc_figure:
                with st.expander("Causes & consequences figure", expanded=True):
                    st.caption(
                        "Causes (left) and consequences (right) of the anchor variable, up to the chosen depth "
                        "(depth × 2 + 1 columns), with full labels, "
                        "actor colours and link polarity. SVG and PDF are vector files: sharp at any size and editable."
                    )
                    st.image(cc_figure["png"], use_container_width=True)
                    base = f"{_slug(target_var)}_causes_consequences"
                    download_row([
                        ("Download PNG (high-res)", ("file", cc_figure["png"], f"{base}.png", "image/png")),
                        ("Download JPEG (high-res)", ("file", cc_figure["jpg"], f"{base}.jpg", "image/jpeg")),
                        ("Download SVG", ("file", cc_figure["svg"], f"{base}.svg", "image/svg+xml")),
                        ("Download PDF", ("file", cc_figure["pdf"], f"{base}.pdf", "application/pdf")),
                    ])
    else:
        st.info("Select at least one map to enable sub-diagrams.")

    st.markdown("## 6 · Owner to Polarity Vectors")
    st.caption("Shows, for each edge, which stakeholder asserted which sign.")
    maps_for_vec = st.multiselect("Maps to aggregate:", map_ids_list, key="vec_maps")
    if maps_for_vec:
        df_vec = get_owner_vectors_for_edges(maps_for_vec)
        if df_vec.empty:
            st.info("No edges to aggregate.")
        else:
            st.dataframe(df_vec, use_container_width=True)

    st.caption(
        "Upload (.xmile/.xml or .mdl) -> Convert locally -> Parse -> Clean -> Merge -> Explore -> Loops"
    )


if __name__ == "__main__":
    main()
