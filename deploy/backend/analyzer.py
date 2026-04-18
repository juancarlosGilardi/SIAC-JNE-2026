"""Detección de tipo de error en actas presidenciales.

Estrategia (c): reglas determinísticas primero, Claude API como fallback.
- Reglas: heurísticas sobre metadatos del expediente (asunto, estado, tipos de
  documentos presentes).  Rápido y gratis.
- IA: si las reglas no logran clasificar con confianza, se envían las imágenes
  del acta (ploma/celeste) al modelo `claude-sonnet-4-6` para decidir.

Tipos catalogados (Res. 180-2025-JNE):
  acta_sin_firmas, acta_con_ilegibilidad, acta_sin_datos, acta_incompleta,
  acta_con_error_aritmetico, acta_con_voto_impugnado,
  acta_con_solicitud_de_nulidad, acta_normal, no_determinado
"""
import base64
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

from db import execute_write

log = logging.getLogger("siac.analyzer")

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
MIN_CONFIANZA_REGLAS = int(os.getenv("MIN_CONFIANZA_REGLAS", "70"))

TIPOS_VALIDOS = {
    "acta_sin_firmas",
    "acta_con_ilegibilidad",
    "acta_sin_datos",
    "acta_incompleta",
    "acta_con_error_aritmetico",
    "acta_con_voto_impugnado",
    "acta_con_solicitud_de_nulidad",
    "acta_normal",
    "no_determinado",
}

# ---- Reglas: patrones en texto (asunto, detalle doc) ----
REGLAS = [
    (r"sin\s+firma|falt[ae]n?\s+firma|no\s+firmad", "acta_sin_firmas", "grave"),
    (r"ileg[ií]ble|no\s+se\s+puede\s+leer|borroso", "acta_con_ilegibilidad", "moderada"),
    (r"error\s+aritm[eé]tico|totales?\s+no\s+coinciden|suma\s+incorrect", "acta_con_error_aritmetico", "grave"),
    (r"voto\s+impugnad|impugnaci[oó]n", "acta_con_voto_impugnado", "moderada"),
    (r"nulidad|solicit.*nul", "acta_con_solicitud_de_nulidad", "grave"),
    (r"incompleta|falt[ae]n?\s+datos|datos?\s+incompleto", "acta_incompleta", "moderada"),
    (r"sin\s+datos|falt.*casiller", "acta_sin_datos", "grave"),
]


def _text_rules(texto: str) -> Optional[tuple[str, str, int]]:
    """Devuelve (tipo, gravedad, confianza%) si matchea alguna regla."""
    if not texto:
        return None
    t = texto.lower()
    matches = []
    for pattern, tipo, gravedad in REGLAS:
        if re.search(pattern, t, re.IGNORECASE):
            matches.append((tipo, gravedad))
    if not matches:
        return None
    if len(matches) > 1:
        # múltiples observaciones detectadas → mantener la más grave
        matches.sort(key=lambda x: {"grave": 0, "moderada": 1, "leve": 2}.get(x[1], 3))
        return (matches[0][0], matches[0][1], 60)  # confianza menor por concurrencia
    tipo, gravedad = matches[0]
    return (tipo, gravedad, 75)


def analizar_por_reglas(exp: dict, docs: list[dict]) -> dict:
    """Combina asunto del expediente + tipos de documento + detalles."""
    base_text = " | ".join(
        filter(
            None,
            [
                exp.get("asunto"),
                exp.get("estado_exped"),
                *[d.get("detalle") or "" for d in docs],
                *[d.get("tipo_documento") or "" for d in docs],
            ],
        )
    )

    match = _text_rules(base_text)
    tipo_docs = {(d.get("tipo_documento") or "").lower() for d in docs}
    tiene_acta_escaneada = any("ploma" in t or "celeste" in t for t in tipo_docs)

    if match:
        tipo, gravedad, conf = match
        return {
            "tipo_observacion": tipo,
            "gravedad": gravedad,
            "descripcion": f"Detectado por reglas sobre metadatos: {tipo}",
            "seccion_afectada": _seccion_de_tipo(tipo),
            "resolucion_probable": _resolucion_de_tipo(tipo),
            "firmas_presentes": None,
            "datos_completos": None,
            "observaciones": base_text[:500],
            "confianza": conf,
            "metodo": "reglas",
            "necesita_ia": conf < MIN_CONFIANZA_REGLAS,
            "tiene_acta_escaneada": tiene_acta_escaneada,
        }

    # No hubo match: devolver esqueleto con bajo confianza, marcar para IA si hay acta
    return {
        "tipo_observacion": "no_determinado",
        "gravedad": None,
        "descripcion": "Sin match por reglas; requiere análisis visual.",
        "seccion_afectada": "ninguna",
        "resolucion_probable": None,
        "firmas_presentes": None,
        "datos_completos": None,
        "observaciones": base_text[:500],
        "confianza": 0,
        "metodo": "reglas",
        "necesita_ia": tiene_acta_escaneada,
        "tiene_acta_escaneada": tiene_acta_escaneada,
    }


def _seccion_de_tipo(tipo: str) -> str:
    mapa = {
        "acta_sin_firmas": "instalacion",
        "acta_con_error_aritmetico": "escrutinio",
        "acta_con_voto_impugnado": "sufragio",
        "acta_con_solicitud_de_nulidad": "multiple",
        "acta_con_ilegibilidad": "multiple",
        "acta_sin_datos": "instalacion",
        "acta_incompleta": "multiple",
    }
    return mapa.get(tipo, "ninguna")


def _resolucion_de_tipo(tipo: str) -> str:
    mapa = {
        "acta_sin_firmas": "necesita_recuento",
        "acta_con_error_aritmetico": "valida_con_cotejo",
        "acta_con_voto_impugnado": "valida_con_cotejo",
        "acta_con_solicitud_de_nulidad": "probable_nulidad",
        "acta_con_ilegibilidad": "necesita_recuento",
        "acta_sin_datos": "necesita_recuento",
        "acta_incompleta": "valida_con_cotejo",
        "acta_normal": "valida_sin_observacion",
    }
    return mapa.get(tipo, "valida_con_cotejo")


# =======================================================================
# IA (Claude API) — fallback
# =======================================================================
PROMPT_IA = (
    "Eres un analista electoral especializado en actas del JNE Perú. "
    "Recibirás imágenes de actas PRESIDENCIALES. Responde SOLO con JSON válido, "
    "sin markdown, siguiendo este esquema exacto:\n"
    "{\n"
    '  "TIPO_OBSERVACION": "acta_sin_firmas|acta_con_ilegibilidad|acta_sin_datos|'
    'acta_incompleta|acta_con_error_aritmetico|acta_con_voto_impugnado|'
    'acta_con_solicitud_de_nulidad|acta_normal|no_determinado",\n'
    '  "DESCRIPCION": "máximo 3 oraciones",\n'
    '  "SECCION_AFECTADA": "instalacion|sufragio|escrutinio|multiple|ninguna",\n'
    '  "GRAVEDAD": "leve|moderada|grave",\n'
    '  "RESOLUCION_PROBABLE": "valida_con_cotejo|necesita_recuento|probable_nulidad|valida_sin_observacion",\n'
    '  "FIRMAS_PRESENTES": 0-3,\n'
    '  "DATOS_COMPLETOS": true|false,\n'
    '  "OBSERVACIONES": "texto libre",\n'
    '  "CONFIANZA": 0-100\n'
    "}"
)


def _load_local_image(path: str) -> Optional[tuple[str, str]]:
    """Devuelve (media_type, base64) o None."""
    p = Path(path)
    if not p.exists():
        return None
    ext = p.suffix.lower().lstrip(".")
    media = {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp",
    }.get(ext)
    if not media:
        return None
    data = base64.standard_b64encode(p.read_bytes()).decode("ascii")
    return media, data


def analizar_con_ia(exp: dict, archivos_locales: list[str]) -> dict:
    """Envía imágenes al modelo; retorna dict con el mismo shape que reglas."""
    if not archivos_locales:
        return {
            "tipo_observacion": "no_determinado",
            "descripcion": "Sin imágenes disponibles para IA.",
            "confianza": 0,
            "metodo": "ia",
            "modelo": CLAUDE_MODEL,
        }

    try:
        from anthropic import Anthropic
    except ImportError:
        return {
            "tipo_observacion": "no_determinado",
            "descripcion": "Librería anthropic no instalada.",
            "confianza": 0,
            "metodo": "ia",
            "modelo": CLAUDE_MODEL,
        }

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return {
            "tipo_observacion": "no_determinado",
            "descripcion": "ANTHROPIC_API_KEY no configurada.",
            "confianza": 0,
            "metodo": "ia",
            "modelo": CLAUDE_MODEL,
        }

    client = Anthropic(api_key=api_key)

    content_blocks: list[dict[str, Any]] = []
    # max 4 imágenes
    for path in archivos_locales[:4]:
        img = _load_local_image(path)
        if not img:
            continue
        media, data = img
        if media == "application/pdf":
            content_blocks.append(
                {
                    "type": "document",
                    "source": {"type": "base64", "media_type": media, "data": data},
                }
            )
        else:
            content_blocks.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": media, "data": data},
                }
            )

    if not content_blocks:
        return {
            "tipo_observacion": "no_determinado",
            "descripcion": "Sin archivos procesables.",
            "confianza": 0,
            "metodo": "ia",
            "modelo": CLAUDE_MODEL,
        }

    contexto = (
        f"Expediente: {exp.get('cod_expediente_ext','')}  "
        f"Distrito: {exp.get('distrito','')}  "
        f"Asunto JNE: {exp.get('asunto') or 'n/d'}"
    )
    content_blocks.append({"type": "text", "text": contexto})

    try:
        msg = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=1024,
            system=PROMPT_IA,
            messages=[{"role": "user", "content": content_blocks}],
        )
    except Exception as e:
        log.exception("Claude API error")
        return {
            "tipo_observacion": "no_determinado",
            "descripcion": f"Error IA: {e}"[:300],
            "confianza": 0,
            "metodo": "ia",
            "modelo": CLAUDE_MODEL,
        }

    raw = "".join(
        b.text for b in msg.content if getattr(b, "type", "") == "text"
    ).strip()
    json_str = _extract_json(raw)
    try:
        data = json.loads(json_str) if json_str else {}
    except Exception:
        data = {}

    tipo = (data.get("TIPO_OBSERVACION") or "no_determinado").lower()
    if tipo not in TIPOS_VALIDOS:
        tipo = "no_determinado"

    return {
        "tipo_observacion": tipo,
        "descripcion": data.get("DESCRIPCION"),
        "seccion_afectada": (data.get("SECCION_AFECTADA") or "").lower() or None,
        "gravedad": (data.get("GRAVEDAD") or "").lower() or None,
        "resolucion_probable": (data.get("RESOLUCION_PROBABLE") or "").lower() or None,
        "firmas_presentes": data.get("FIRMAS_PRESENTES"),
        "datos_completos": 1 if data.get("DATOS_COMPLETOS") else 0,
        "observaciones": data.get("OBSERVACIONES"),
        "confianza": int(data.get("CONFIANZA") or 0),
        "metodo": "ia",
        "modelo": CLAUDE_MODEL,
        "tokens_input": getattr(msg.usage, "input_tokens", None),
        "tokens_output": getattr(msg.usage, "output_tokens", None),
        "raw_json": data,
    }


def _extract_json(text: str) -> str:
    """Claude a veces envuelve en ```json ... ```; extraer el primer bloque {}."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    return m.group(0) if m else text


# =======================================================================
# Orquestación: reglas → IA → persistencia
# =======================================================================
def analizar_y_guardar(exp: dict, docs: list[dict], archivos_locales: list[str]) -> dict:
    resultado = analizar_por_reglas(exp, docs)

    if resultado.get("necesita_ia") and archivos_locales:
        ia = analizar_con_ia(exp, archivos_locales)
        # Mezclar: IA gana si tiene confianza mayor
        if ia.get("confianza", 0) >= resultado.get("confianza", 0):
            ia["metodo"] = "mixto" if resultado.get("confianza", 0) > 0 else "ia"
            ia.setdefault("observaciones", resultado.get("observaciones"))
            resultado = ia

    _persistir(exp, resultado)
    return resultado


def _persistir(exp: dict, r: dict) -> None:
    execute_write(
        """
        INSERT INTO observaciones
          (id_expediente, cod_expediente_ext, tipo_observacion, descripcion,
           seccion_afectada, gravedad, resolucion_probable, firmas_presentes,
           datos_completos, observaciones, confianza, metodo, modelo,
           tokens_input, tokens_output, raw_json)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
           tipo_observacion=VALUES(tipo_observacion),
           descripcion=VALUES(descripcion),
           seccion_afectada=VALUES(seccion_afectada),
           gravedad=VALUES(gravedad),
           resolucion_probable=VALUES(resolucion_probable),
           firmas_presentes=VALUES(firmas_presentes),
           datos_completos=VALUES(datos_completos),
           observaciones=VALUES(observaciones),
           confianza=VALUES(confianza),
           metodo=VALUES(metodo),
           modelo=VALUES(modelo),
           tokens_input=VALUES(tokens_input),
           tokens_output=VALUES(tokens_output),
           raw_json=VALUES(raw_json)
        """,
        (
            exp["id_expediente"],
            exp.get("cod_expediente_ext"),
            r.get("tipo_observacion") or "no_determinado",
            r.get("descripcion"),
            r.get("seccion_afectada"),
            r.get("gravedad"),
            r.get("resolucion_probable"),
            r.get("firmas_presentes"),
            r.get("datos_completos"),
            r.get("observaciones"),
            r.get("confianza") or 0,
            r.get("metodo") or "reglas",
            r.get("modelo"),
            r.get("tokens_input"),
            r.get("tokens_output"),
            json.dumps(r.get("raw_json") or r, default=str, ensure_ascii=False),
        ),
    )
