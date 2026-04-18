"""SIAC JNE 2026 — backend FastAPI."""
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, BackgroundTasks, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from db import execute_query, execute_write, get_meta, set_meta
from jne_client import JneClient, FILE_BASE, is_presidencial
from downloader import register_doc_metadata, ensure_downloaded
from analyzer import analizar_y_guardar

# -------------------------------------------------------------------
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("siac")

app = FastAPI(title="SIAC JNE 2026 API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# -------------------------------------------------------------------
# utilidades
# -------------------------------------------------------------------
def _normalize_estado(raw: Optional[str]) -> str:
    if not raw:
        return "SIN_PROCESAR"
    s = raw.upper()
    if "PRONUNCIAMIENTO" in s:
        return "EN_PRONUNCIAMIENTO"
    if "RECUENTO" in s:
        return "RECUENTO"
    if "RESUELTO" in s or "PROCESADO" in s:
        return "PENDIENTE"
    return "SIN_PROCESAR"


def _row_to_json(rows):
    """Asegurar serialización de Decimals / datetimes / JSON strings."""
    def conv(v):
        if isinstance(v, (datetime,)):
            return v.isoformat()
        if isinstance(v, (bytes, bytearray)):
            return v.decode("utf-8", errors="replace")
        return v
    out = []
    for r in rows:
        out.append({k: conv(v) for k, v in r.items()})
    return out


# -------------------------------------------------------------------
# salud
# -------------------------------------------------------------------
# -------------------------------------------------------------------
# Proxy JNE (evita CORS + maneja captcha)
# -------------------------------------------------------------------
@app.post("/api/jne/search")
def jne_search(body: dict = Body(...)):
    """Proxy del POST /api/v1/expediente/avanzada del JNE.
    Si el JNE devuelve CAPTCHA_REQUIRED, el frontend abre un modal.
    """
    client = JneClient()
    try:
        r = client.session.post(
            f"https://{client.host}/api/v1/expediente/avanzada",
            json=body, timeout=client.timeout,
        )
        client.persist_cookies()
        try:
            return JSONResponse(status_code=r.status_code, content=r.json())
        except Exception:
            return JSONResponse(
                status_code=r.status_code,
                content={"raw": r.text[:2000]},
            )
    except Exception as e:
        log.exception("jne_search proxy")
        return JSONResponse(status_code=502, content={"error": str(e)})


@app.get("/api/jne/detail")
def jne_detail(CodExpedienteExt: str):
    client = JneClient()
    try:
        r = client.session.get(
            f"https://{client.host}/api/v1/expediente/detalle",
            params={"CodExpedienteExt": CodExpedienteExt},
            timeout=client.timeout,
        )
        client.persist_cookies()
        try:
            return JSONResponse(status_code=r.status_code, content=r.json())
        except Exception:
            return JSONResponse(
                status_code=r.status_code,
                content={"raw": r.text[:2000]},
            )
    except Exception as e:
        log.exception("jne_detail proxy")
        return JSONResponse(status_code=502, content={"error": str(e)})


@app.get("/api/jne/ping")
def jne_ping():
    client = JneClient()
    try:
        r = client.session.get(
            "https://plataformaelectoral.jne.gob.pe/", timeout=8
        )
        return {"ok": r.status_code == 200, "status": r.status_code}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# -------------------------------------------------------------------
# CAPTCHA: el browser muestra imagen → usuario la resuelve → validate.
# El backend persiste la cookie de sesión para que los siguientes
# requests al JNE NO vuelvan a pedir captcha (hasta que caduque).
# -------------------------------------------------------------------
@app.get("/api/captcha/image")
def captcha_image():
    client = JneClient()
    try:
        data = client.get_captcha_image()
        return {"ok": True, **data}
    except Exception as e:
        log.exception("captcha_image")
        return JSONResponse(status_code=502, content={"ok": False, "error": str(e)})


class CaptchaSolvePayload(BaseModel):
    token: str
    answer: str


@app.post("/api/captcha/solve")
def captcha_solve(payload: CaptchaSolvePayload):
    client = JneClient()
    try:
        data = client.solve_captcha(payload.token, payload.answer)
        return {"ok": bool(data.get("ok")), "jne": data}
    except Exception as e:
        log.exception("captcha_solve")
        return JSONResponse(status_code=502, content={"ok": False, "error": str(e)})


@app.get("/api/health")
def health():
    try:
        rows = execute_query("SELECT 1 AS ok")
        db_ok = bool(rows and rows[0]["ok"] == 1)
    except Exception as e:
        db_ok = False
        log.exception("health DB fail")
        return {"ok": False, "db": False, "error": str(e)}
    return {
        "ok": True,
        "db": db_ok,
        "ultima_actualizacion": get_meta("ultima_actualizacion"),
    }


# -------------------------------------------------------------------
# Sincronización desde JNE
# -------------------------------------------------------------------
def _upsert_expedientes(items: list[dict]) -> tuple[int, int]:
    """Inserta/actualiza solo los presidenciales. Retorna (nuevos, actualizados)."""
    nuevos = 0
    actualizados = 0
    for it in items:
        tipo_el = it.get("tipoEleccion") or it.get("descripcionTipoEleccion")
        if not is_presidencial(tipo_el):
            continue
        id_exp = it.get("idExpediente") or it.get("idexpediente")
        if not id_exp:
            continue
        estado = it.get("estadoExped") or it.get("estado")
        existing = execute_query(
            "SELECT id_expediente FROM expedientes WHERE id_expediente=%s",
            (id_exp,),
        )
        execute_write(
            """
            INSERT INTO expedientes
              (id_expediente, cod_expediente_ext, cod_expediente, jurado_electoral,
               departamento, provincia, distrito, ubigeo, tipo_eleccion,
               id_tipo_eleccion, estado_exped, estado_norm, asunto, fe_registro, raw_json)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
               cod_expediente_ext=VALUES(cod_expediente_ext),
               cod_expediente=VALUES(cod_expediente),
               jurado_electoral=VALUES(jurado_electoral),
               departamento=VALUES(departamento),
               provincia=VALUES(provincia),
               distrito=VALUES(distrito),
               ubigeo=VALUES(ubigeo),
               tipo_eleccion=VALUES(tipo_eleccion),
               id_tipo_eleccion=VALUES(id_tipo_eleccion),
               estado_exped=VALUES(estado_exped),
               estado_norm=VALUES(estado_norm),
               asunto=VALUES(asunto),
               fe_registro=VALUES(fe_registro),
               raw_json=VALUES(raw_json)
            """,
            (
                id_exp,
                it.get("codExpedienteExt") or it.get("codexpext") or "",
                it.get("codExpediente"),
                it.get("juradoElectoral") or it.get("descripcionJee"),
                (it.get("departamento") or "").upper() or None,
                (it.get("provincia") or "").upper() or None,
                (it.get("distrito") or "").upper() or None,
                it.get("ubigeo"),
                tipo_el,
                it.get("idTipoEleccion"),
                estado,
                _normalize_estado(estado),
                it.get("asunto"),
                _parse_dt(it.get("feRegistro") or it.get("fechaRegistro")),
                json.dumps(it, ensure_ascii=False, default=str),
            ),
        )
        if existing:
            actualizados += 1
        else:
            nuevos += 1
    return nuevos, actualizados


def _parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    except Exception:
        return None


@app.post("/api/sync")
def sync(
    ubigeo: str = Query("", description="Ubigeo JNE opcional, ej 150122 para Miraflores"),
    page_size: int = Query(200, ge=10, le=500),
    max_pages: int = Query(500, ge=1, le=5000),
):
    """Sincroniza expedientes desde JNE (solo presidenciales).

    - `ubigeo` vacío → trae todo; filtramos presidenciales al persistir.
    - Para prueba Lima/Lima/Miraflores usa ubigeo `150122` (si lo conoces),
      o pasa vacío y filtra desde la BD por departamento/provincia/distrito.
    """
    log_id = execute_write(
        "INSERT INTO sync_logs (tipo, filtros_json) VALUES (%s,%s)",
        ("incremental", json.dumps({"ubigeo": ubigeo, "page_size": page_size})),
    )
    client = JneClient()
    total_api = 0
    nuevos = 0
    actualizados = 0
    try:
        for items, page, total in client.search_all(
            size=page_size, ubigeo=ubigeo, max_pages=max_pages
        ):
            total_api = total
            n, u = _upsert_expedientes(items)
            nuevos += n
            actualizados += u
            log.info("sync page=%s items=%s total=%s nuevos=%s act=%s",
                     page, len(items), total, nuevos, actualizados)

        set_meta("ultima_actualizacion", datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"))
        execute_write(
            """UPDATE sync_logs
                  SET finished_at=NOW(), total_api=%s, nuevos=%s,
                      actualizados=%s, status='ok'
                WHERE id=%s""",
            (total_api, nuevos, actualizados, log_id),
        )
        return {
            "ok": True,
            "total_api": total_api,
            "presidenciales_nuevos": nuevos,
            "presidenciales_actualizados": actualizados,
            "sync_log_id": log_id,
        }
    except Exception as e:
        log.exception("sync error")
        execute_write(
            "UPDATE sync_logs SET finished_at=NOW(), status='error', detalle=%s WHERE id=%s",
            (str(e)[:1000], log_id),
        )
        raise HTTPException(status_code=500, detail=str(e))


# -------------------------------------------------------------------
# Bulk desde el frontend (modo C: el browser resuelve captcha JNE y nos
# pasa los items crudos tal como los devuelve la API del JNE)
# -------------------------------------------------------------------
class BulkExpedientesPayload(BaseModel):
    items: list[dict]
    filtros: dict | None = None


@app.post("/api/expedientes/bulk")
def bulk_expedientes(payload: BulkExpedientesPayload):
    """Recibe lista de expedientes crudos del JNE (tal cual los devuelve su API).
    Filtra presidenciales, hace upsert en MySQL. Devuelve resumen.
    """
    log_id = execute_write(
        "INSERT INTO sync_logs (tipo, filtros_json, total_api) VALUES (%s,%s,%s)",
        ("bulk_frontend", json.dumps(payload.filtros or {}), len(payload.items)),
    )
    try:
        nuevos, actualizados = _upsert_expedientes(payload.items)
        set_meta(
            "ultima_actualizacion",
            datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
        )
        execute_write(
            """UPDATE sync_logs
                  SET finished_at=NOW(), nuevos=%s, actualizados=%s, status='ok'
                WHERE id=%s""",
            (nuevos, actualizados, log_id),
        )
        return {
            "ok": True,
            "recibidos": len(payload.items),
            "presidenciales_nuevos": nuevos,
            "presidenciales_actualizados": actualizados,
            "sync_log_id": log_id,
        }
    except Exception as e:
        log.exception("bulk_expedientes error")
        execute_write(
            "UPDATE sync_logs SET finished_at=NOW(), status='error', detalle=%s WHERE id=%s",
            (str(e)[:1000], log_id),
        )
        raise HTTPException(500, str(e))


class BulkDocsPayload(BaseModel):
    documentos: list[dict]


@app.post("/api/expedientes/{id_expediente}/documentos/bulk")
def bulk_documentos(id_expediente: int, payload: BulkDocsPayload):
    """Registra metadatos de documentos (codDocumento, rutaArchivo, tipo...)
    tal como los entrega el endpoint /detalle del JNE.
    """
    rows = execute_query(
        "SELECT id_expediente FROM expedientes WHERE id_expediente=%s",
        (id_expediente,),
    )
    if not rows:
        raise HTTPException(404, "Expediente no existe — sincronízalo primero")
    registrados = 0
    for d in payload.documentos:
        if not d.get("rutaArchivo") and not d.get("ruta_archivo"):
            continue
        # normalizar nombres camelCase → dict común
        d.setdefault("rutaArchivo", d.get("ruta_archivo"))
        register_doc_metadata(d, id_expediente)
        registrados += 1
    return {"ok": True, "documentos_registrados": registrados}


# -------------------------------------------------------------------
# Listado / filtros
# -------------------------------------------------------------------
@app.get("/api/expedientes")
def listar_expedientes(
    dept: Optional[str] = None,
    prov: Optional[str] = None,
    distrito: Optional[str] = None,
    estado: Optional[str] = None,
    tipo_observacion: Optional[str] = None,
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
):
    where = []
    params: list = []
    if dept:
        where.append("e.departamento = %s")
        params.append(dept.upper())
    if prov:
        where.append("e.provincia = %s")
        params.append(prov.upper())
    if distrito:
        where.append("e.distrito = %s")
        params.append(distrito.upper())
    if estado:
        where.append("e.estado_norm = %s")
        params.append(estado.upper())
    if tipo_observacion:
        where.append("o.tipo_observacion = %s")
        params.append(tipo_observacion.lower())

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    rows = execute_query(
        f"""
        SELECT e.*, o.tipo_observacion, o.gravedad, o.confianza, o.metodo,
               o.analizado_at
          FROM expedientes e
          LEFT JOIN observaciones o ON o.id_expediente = e.id_expediente
          {where_sql}
         ORDER BY e.fe_registro DESC, e.id_expediente DESC
         LIMIT %s OFFSET %s
        """,
        (*params, limit, offset),
    )
    total = execute_query(
        f"SELECT COUNT(*) AS n FROM expedientes e "
        f"LEFT JOIN observaciones o ON o.id_expediente=e.id_expediente {where_sql}",
        tuple(params),
    )[0]["n"]
    return {"total": total, "count": len(rows), "items": _row_to_json(rows)}


@app.get("/api/expedientes/{id_expediente}")
def get_expediente(id_expediente: int):
    rows = execute_query(
        "SELECT * FROM expedientes WHERE id_expediente=%s", (id_expediente,)
    )
    if not rows:
        raise HTTPException(404, "Expediente no encontrado")
    exp = _row_to_json(rows)[0]
    docs = _row_to_json(
        execute_query(
            "SELECT * FROM archivos WHERE id_expediente=%s ORDER BY tipo_documento",
            (id_expediente,),
        )
    )
    obs = execute_query(
        "SELECT * FROM observaciones WHERE id_expediente=%s", (id_expediente,)
    )
    exp["documentos"] = docs
    exp["observacion"] = _row_to_json(obs)[0] if obs else None
    return exp


# -------------------------------------------------------------------
# Detalle desde JNE (fetch + registrar docs)
# -------------------------------------------------------------------
@app.post("/api/expedientes/{id_expediente}/sync-detalle")
def sync_detalle(id_expediente: int):
    rows = execute_query(
        "SELECT cod_expediente_ext FROM expedientes WHERE id_expediente=%s",
        (id_expediente,),
    )
    if not rows:
        raise HTTPException(404, "Expediente no existe localmente")
    cod_ext = rows[0]["cod_expediente_ext"]

    client = JneClient()
    data = client.detail(cod_ext)
    # `data` puede venir con shape distinto por versión API:
    docs = (
        data.get("data", {}).get("documentos")
        or data.get("documentos")
        or data.get("data", {}).get("expedienteDocumentos")
        or data.get("expedienteDocumentos")
        or []
    )
    registrados = 0
    for d in docs:
        if not d.get("rutaArchivo"):
            continue
        register_doc_metadata(d, id_expediente)
        registrados += 1
    return {"ok": True, "documentos_registrados": registrados}


# -------------------------------------------------------------------
# Descarga (con cache)
# -------------------------------------------------------------------
@app.post("/api/expedientes/{id_expediente}/descargar")
def descargar(id_expediente: int):
    docs = execute_query(
        "SELECT cod_documento FROM archivos WHERE id_expediente=%s", (id_expediente,)
    )
    if not docs:
        # auto: si no hay docs registrados, intentar fetch detalle primero
        sync_detalle(id_expediente)
        docs = execute_query(
            "SELECT cod_documento FROM archivos WHERE id_expediente=%s",
            (id_expediente,),
        )
    client = JneClient()
    resultados = []
    for d in docs:
        try:
            r = ensure_downloaded(d["cod_documento"], client)
            resultados.append({"cod_documento": d["cod_documento"], **r, "row": None})
        except Exception as e:
            resultados.append(
                {"cod_documento": d["cod_documento"], "status": "error", "error": str(e)}
            )
    return {
        "id_expediente": id_expediente,
        "total": len(resultados),
        "cached": sum(1 for r in resultados if r["status"] == "cached"),
        "downloaded": sum(1 for r in resultados if r["status"] == "downloaded"),
        "errors": sum(1 for r in resultados if r["status"] == "error"),
        "detalle": resultados,
    }


# -------------------------------------------------------------------
# Descarga individual de un archivo (para iterar con progreso)
# -------------------------------------------------------------------
@app.post("/api/archivos/{cod_documento}/descargar")
def descargar_archivo(cod_documento: str):
    from downloader import ensure_downloaded, get_cached
    cached = get_cached(cod_documento)
    if not cached:
        raise HTTPException(404, "Archivo no registrado (primero sincroniza detalle)")
    client = JneClient()
    try:
        r = ensure_downloaded(cod_documento, client)
        row = r.get("row") or cached
        return {
            "ok": True,
            "cod_documento": cod_documento,
            "status": r["status"],
            "tipo_documento": row.get("tipo_documento"),
            "bytes": row.get("bytes"),
            "ruta_local": row.get("ruta_local"),
        }
    except Exception as e:
        log.exception("descargar_archivo")
        return {"ok": False, "cod_documento": cod_documento, "error": str(e)}


# -------------------------------------------------------------------
# Análisis (reglas + IA fallback)
# -------------------------------------------------------------------
@app.post("/api/expedientes/{id_expediente}/analizar")
def analizar(id_expediente: int, forzar_ia: bool = Query(False)):
    exp_rows = execute_query(
        "SELECT * FROM expedientes WHERE id_expediente=%s", (id_expediente,)
    )
    if not exp_rows:
        raise HTTPException(404, "Expediente no existe")
    exp = _row_to_json(exp_rows)[0]

    # Asegurar docs descargados para tener archivos locales
    descargar(id_expediente)
    docs = _row_to_json(
        execute_query("SELECT * FROM archivos WHERE id_expediente=%s", (id_expediente,))
    )

    archivos_locales = [
        d["ruta_local"]
        for d in docs
        if d.get("ruta_local")
        and (d.get("tipo_documento") or "").lower().find("ploma") >= 0
        or (d.get("tipo_documento") or "").lower().find("celeste") >= 0
    ]
    # fallback: si no hay ploma/celeste identificadas, usar cualquier PDF/imagen
    if not archivos_locales:
        archivos_locales = [d["ruta_local"] for d in docs if d.get("ruta_local")]

    if forzar_ia:
        from analyzer import analizar_con_ia, _persistir  # noqa
        res = analizar_con_ia(exp, archivos_locales)
        _persistir(exp, res)
        return {"id_expediente": id_expediente, "resultado": res}

    res = analizar_y_guardar(exp, docs, archivos_locales)
    return {"id_expediente": id_expediente, "resultado": res}


# -------------------------------------------------------------------
# Observaciones agregadas
# -------------------------------------------------------------------
@app.get("/api/observaciones/resumen")
def resumen_observaciones(
    dept: Optional[str] = None,
    prov: Optional[str] = None,
    distrito: Optional[str] = None,
):
    where = []
    params: list = []
    if dept:
        where.append("e.departamento = %s"); params.append(dept.upper())
    if prov:
        where.append("e.provincia = %s"); params.append(prov.upper())
    if distrito:
        where.append("e.distrito = %s"); params.append(distrito.upper())
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    rows = execute_query(
        f"""
        SELECT COALESCE(o.tipo_observacion,'sin_analisis') AS tipo,
               COUNT(*) AS total
          FROM expedientes e
          LEFT JOIN observaciones o ON o.id_expediente=e.id_expediente
          {where_sql}
         GROUP BY tipo
         ORDER BY total DESC
        """,
        tuple(params),
    )
    return {"items": rows}


# -------------------------------------------------------------------
# Servir archivo cacheado
# -------------------------------------------------------------------
@app.get("/api/archivos/{cod_documento}")
def servir_archivo(cod_documento: str):
    rows = execute_query(
        "SELECT ruta_local, formato FROM archivos WHERE cod_documento=%s",
        (cod_documento,),
    )
    if not rows or not rows[0]["ruta_local"]:
        raise HTTPException(404, "Archivo no cacheado todavía")
    path = Path(rows[0]["ruta_local"])
    if not path.exists():
        raise HTTPException(410, "Archivo local desaparecido")
    media = {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
    }.get((rows[0]["formato"] or "").lower(), "application/octet-stream")
    return FileResponse(path, media_type=media, filename=path.name)
