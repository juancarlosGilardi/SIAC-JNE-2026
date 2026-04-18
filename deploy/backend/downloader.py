"""Descarga de archivos JNE con cache en disco + registro en tabla archivos."""
import hashlib
import logging
import os
from pathlib import Path
from typing import Optional

from db import execute_query, execute_write
from jne_client import JneClient, FILE_BASE

log = logging.getLogger("siac.downloader")

STORAGE_DIR = Path(os.getenv("SIAC_STORAGE", "/opt/siac-jne/storage"))
STORAGE_DIR.mkdir(parents=True, exist_ok=True)


def _path_for_hash(sha: str, fmt: str = "pdf") -> Path:
    sub = STORAGE_DIR / sha[:2] / sha[2:4]
    sub.mkdir(parents=True, exist_ok=True)
    ext = (fmt or "bin").lower().lstrip(".")
    return sub / f"{sha}.{ext}"


def get_cached(cod_documento: str) -> Optional[dict]:
    rows = execute_query(
        "SELECT * FROM archivos WHERE cod_documento=%s", (cod_documento,)
    )
    return rows[0] if rows else None


def register_doc_metadata(doc: dict, id_expediente: int) -> None:
    """Inserta metadatos del documento SIN descargar todavía."""
    execute_write(
        """
        INSERT INTO archivos
          (cod_documento, id_expediente, tipo_documento, ruta_archivo_remota,
           url_completa, formato, peso_mb, detalle)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
           id_expediente=VALUES(id_expediente),
           tipo_documento=VALUES(tipo_documento),
           ruta_archivo_remota=VALUES(ruta_archivo_remota),
           url_completa=VALUES(url_completa),
           formato=VALUES(formato),
           peso_mb=VALUES(peso_mb),
           detalle=VALUES(detalle)
        """,
        (
            doc.get("codDocumento") or doc.get("cod_documento"),
            id_expediente,
            doc.get("tipoActuado") or doc.get("tipoDocumento") or doc.get("tipo"),
            doc.get("rutaArchivo") or "",
            doc.get("urlCompleta") or (FILE_BASE + (doc.get("rutaArchivo") or "")),
            doc.get("formato"),
            float(doc.get("peso") or 0) or None,
            doc.get("detalle"),
        ),
    )


def ensure_downloaded(cod_documento: str, client: JneClient) -> dict:
    """Si ya está descargado y el archivo existe, no redescarga.
    Devuelve dict con estado y la fila actualizada.
    """
    row = get_cached(cod_documento)
    if not row:
        raise ValueError(f"Documento {cod_documento} no registrado")

    # Ya descargado y archivo presente en disco
    if row.get("sha256") and row.get("ruta_local"):
        p = Path(row["ruta_local"])
        if p.exists() and p.stat().st_size > 0:
            return {"status": "cached", "row": row}

    url = row["url_completa"] or (FILE_BASE + (row["ruta_archivo_remota"] or ""))
    try:
        status, content = client.download_file(row["ruta_archivo_remota"])
    except Exception as e:
        execute_write(
            "UPDATE archivos SET intentos=intentos+1, ultimo_error=%s WHERE id=%s",
            (str(e)[:450], row["id"]),
        )
        raise

    if status != 200 or not content:
        execute_write(
            "UPDATE archivos SET intentos=intentos+1, http_status=%s, ultimo_error=%s WHERE id=%s",
            (status, f"HTTP {status}", row["id"]),
        )
        return {"status": "error", "http_status": status, "row": row}

    sha = hashlib.sha256(content).hexdigest()
    fmt = (row.get("formato") or _guess_fmt(content)).lower()
    path = _path_for_hash(sha, fmt)
    path.write_bytes(content)

    execute_write(
        """UPDATE archivos
              SET sha256=%s, ruta_local=%s, bytes=%s, http_status=%s,
                  descargado_at=NOW(), intentos=intentos+1, ultimo_error=NULL
            WHERE id=%s""",
        (sha, str(path), len(content), status, row["id"]),
    )
    row = get_cached(cod_documento)
    return {"status": "downloaded", "row": row}


def _guess_fmt(content: bytes) -> str:
    if content[:5] == b"%PDF-":
        return "pdf"
    if content[:3] == b"\xff\xd8\xff":
        return "jpg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return "bin"
