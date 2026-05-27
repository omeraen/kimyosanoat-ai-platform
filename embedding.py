import os
import re
from pathlib import Path
from typing import List, Dict, Tuple, Optional

import numpy as np
import google.generativeai as genai

import pickle
from pathlib import Path

# =========================
# Config
# =========================
EMBED_MODEL = "models/gemini-embedding-001"

# API KEY
genai.configure(api_key=os.getenv("GEMINI_API_KEY", "AIzaSyB-Hl0bAtrpLz_yzjav_ofU3x-xdVwHzUI"))


CACHE_PATH = Path("ddl_embeddings.pkl")

def save_cache(data):
    with open(CACHE_PATH, "wb") as f:
        pickle.dump(data, f)

def load_cache():
    if CACHE_PATH.exists():
        with open(CACHE_PATH, "rb") as f:
            return pickle.load(f)
    return None


# =========================
# Embeddings
# =========================
def embed(text: str) -> np.ndarray:
    """
    Google Gemini embedding (google.generativeai)
    """
    res = genai.embed_content(
        model=EMBED_MODEL,
        content=text
    )

    # SDK versiyaga qarab format farq qiladi
    emb = res.get("embedding")
    if isinstance(emb, dict) and "values" in emb:
        vec = emb["values"]
    else:
        vec = emb

    return np.array(vec, dtype="float32")


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)


# =========================
# DDL Parser
# =========================
CREATE_TABLE_RE = re.compile(r"^\s*create\s+table\s+([^\s(]+)", re.IGNORECASE)


def parse_create_table_blocks(ddl_text: str) -> List[Dict[str, str]]:
    """
    DDL ichidan har bir CREATE TABLE blokini ajratib oladi
    """
    lines = ddl_text.splitlines()

    tables: List[Dict[str, str]] = []
    current_name: Optional[str] = None
    current_lines: List[str] = []
    in_table = False

    for line in lines:
        m = CREATE_TABLE_RE.match(line)
        if m:
            if in_table and current_name:
                tables.append({
                    "table_name": current_name,
                    "ddl": "\n".join(current_lines).strip()
                })

            current_name = m.group(1)
            current_lines = [line.rstrip()]
            in_table = True
            continue

        if in_table:
            current_lines.append(line.rstrip())
            if line.strip().endswith(");"):
                tables.append({
                    "table_name": current_name or "unknown",
                    "ddl": "\n".join(current_lines).strip()
                })
                current_name = None
                current_lines = []
                in_table = False

    if in_table and current_name:
        tables.append({
            "table_name": current_name,
            "ddl": "\n".join(current_lines).strip()
        })

    return tables


def parse_ddl_file(path: str) -> List[Dict[str, str]]:
    ddl_text = Path(path).read_text(encoding="utf-8")
    return parse_create_table_blocks(ddl_text)


# =========================
# Index / Search
# =========================
class DDLTableIndex:
    """
    DDL fayldan table bloklarni parse qiladi,
    embedding qilib RAMda saqlaydi,
    savol bo‘yicha top-K table qaytaradi
    """

    def __init__(self, ddl_path: str):
        self.ddl_path = ddl_path
        self._tables: Optional[List[Dict[str, object]]] = None

    def build(self) -> None:
        # 1) Avval cache'ni o'qib ko'ramiz
        cached = load_cache()
        if cached:
            self._tables = cached
            return

        # 2) Cache bo'lmasa — embeddinglarni hisoblaymiz
        tables = parse_ddl_file(self.ddl_path)

        enriched: List[Dict[str, object]] = []
        for t in tables:
            ddl_block = t["ddl"]
            emb_text = f"TABLE {t['table_name']}\n{ddl_block}"

            enriched.append({
                "table_name": t["table_name"],
                "ddl": ddl_block,
                "_embedding": embed(emb_text),
            })

        # 3) RAMga qo'yamiz va cache'ga saqlaymiz
        self._tables = enriched
        save_cache(enriched)


    def ensure_built(self) -> None:
        if self._tables is None:
            self.build()

    def search(self, question: str, k: int = 10) -> List[Tuple[float, str, str]]:
        """
        return: [(score, table_name, ddl_block)]
        """
        self.ensure_built()
        assert self._tables is not None

        q_emb = embed(question)

        scored: List[Tuple[float, str, str]] = []
        for t in self._tables:
            score = cosine_similarity(q_emb, t["_embedding"])  # type: ignore
            scored.append((score, t["table_name"], t["ddl"]))  # type: ignore

        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[:k]

    def topk_schema_context(self, question: str, k: int = 10) -> str:
        results = self.search(question, k=k)
        return "\n\n\n".join([ddl for _, _, ddl in results])


def extract_tables(question, ddl_path, k):
    idx = DDLTableIndex(ddl_path)
    return idx.topk_schema_context(question=question, k=k)

