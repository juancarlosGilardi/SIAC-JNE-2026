"""Cliente hacia APIs del JNE (plataforma electoral)."""
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

log = logging.getLogger("siac.jne")

COOKIE_JAR_PATH = Path(
    os.getenv("SIAC_COOKIE_JAR", "/opt/siac-jne/storage/jne_cookies.json")
)
_cookie_lock = threading.Lock()


def _load_cookies() -> dict:
    try:
        if COOKIE_JAR_PATH.exists():
            return json.loads(COOKIE_JAR_PATH.read_text() or "{}")
    except Exception:
        log.warning("no se pudo leer cookies jar", exc_info=True)
    return {}


def _save_cookies(cookies: dict) -> None:
    with _cookie_lock:
        COOKIE_JAR_PATH.parent.mkdir(parents=True, exist_ok=True)
        COOKIE_JAR_PATH.write_text(json.dumps(cookies, ensure_ascii=False))

# Pool de servidores JNE (balanceo)
API_HOSTS = [f"apiplataformaelectoral{i}.jne.gob.pe" for i in range(1, 9)]
FILE_BASE = "https://plataformahistorico.jne.gob.pe"

ID_PROCESO = 124       # Elecciones 2026
ID_TIPO_EXP = 3        # ACTA ELECTORAL
ID_MATERIA = 16        # OBSERVADAS

# Identificador del tipo de elección presidencial.
# El campo `tipoEleccion` del JNE usa texto tipo "ELECCIONES PRESIDENCIALES".
# Filtramos por string; idTipoEleccion numérico lo descubrimos al correr sync.
PRESIDENCIAL_KEYWORDS = ("PRESIDENC",)

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 SIAC-JNE/1.0",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://plataformaelectoral.jne.gob.pe",
    "Referer": "https://plataformaelectoral.jne.gob.pe/",
    "Content-Type": "application/json;charset=UTF-8",
}


class JneClient:
    def __init__(self, timeout: int = 25):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self.session.verify = False  # certs JNE incompletos
        self._active_host: str | None = None
        # Cargar cookies persistidas (cookiesession1 tras captcha resuelto)
        for name, value in _load_cookies().items():
            self.session.cookies.set(name, value)

    def persist_cookies(self) -> None:
        """Serializar cookies actuales a disco."""
        _save_cookies({c.name: c.value for c in self.session.cookies})

    # -------------------- server pool --------------------
    def _detect_active_host(self) -> str:
        """Un host se considera vivo si RESPONDE (aunque sea 400/CAPTCHA).
        Lo único que excluimos son fallos de red/DNS.
        """
        last_err = None
        for host in API_HOSTS:
            url = f"https://{host}/api/v1/expediente/avanzada"
            try:
                r = self.session.post(
                    url,
                    json=self._search_payload(page=1, size=1),
                    timeout=8,
                )
                # Cualquier HTTP recibido = servidor vivo. CAPTCHA_REQUIRED etc.
                # se manejan aguas arriba.
                self._active_host = host
                return host
            except Exception as e:
                last_err = e
                continue
        raise RuntimeError(f"Ningún servidor JNE responde: {last_err}")

    @property
    def host(self) -> str:
        if not self._active_host:
            self._detect_active_host()
        return self._active_host  # type: ignore[return-value]

    # -------------------- search --------------------
    def _search_payload(self, page: int, size: int, ubigeo: str = "") -> dict[str, Any]:
        return {
            "idProcesoElectoral": ID_PROCESO,
            "idTipoExpediente": ID_TIPO_EXP,
            "idMateria": ID_MATERIA,
            "idJuradoElectoral": 0,
            "ubigeo": ubigeo,
            "numeroDNI": "",
            "asunto": "",
            "pageIndex": page,
            "pageSize": size,
        }

    def search(self, page: int = 1, size: int = 200, ubigeo: str = "") -> dict[str, Any]:
        url = f"https://{self.host}/api/v1/expediente/avanzada"
        for attempt in range(3):
            try:
                r = self.session.post(
                    url,
                    json=self._search_payload(page, size, ubigeo),
                    timeout=self.timeout,
                )
                if r.status_code == 200:
                    return r.json()
                log.warning("JNE search %s status=%s", url, r.status_code)
            except Exception as e:
                log.warning("JNE search error (attempt %s): %s", attempt + 1, e)
                # rotar host
                self._active_host = None
                time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"JNE search falló tras 3 intentos (page={page})")

    def search_all(self, size: int = 200, ubigeo: str = "", max_pages: int = 500):
        """Yields página a página toda la colección."""
        first = self.search(page=1, size=size, ubigeo=ubigeo)
        data = first.get("data") or {}
        items = data.get("items") or first.get("items") or []
        total = (
            data.get("totalRecords")
            or data.get("total")
            or first.get("totalRecords")
            or first.get("total")
            or len(items)
        )
        yield items, 1, total

        if total <= size:
            return
        pages = (total + size - 1) // size
        for page in range(2, min(pages, max_pages) + 1):
            resp = self.search(page=page, size=size, ubigeo=ubigeo)
            d = resp.get("data") or {}
            items = d.get("items") or resp.get("items") or []
            yield items, page, total

    # -------------------- detail --------------------
    def detail(self, cod_expediente_ext: str) -> dict[str, Any]:
        url = f"https://{self.host}/api/v1/expediente/detalle"
        for attempt in range(3):
            try:
                r = self.session.get(
                    url,
                    params={"CodExpedienteExt": cod_expediente_ext},
                    timeout=self.timeout,
                )
                if r.status_code == 200:
                    return r.json()
            except Exception as e:
                log.warning("JNE detail error (attempt %s): %s", attempt + 1, e)
                self._active_host = None
                time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"JNE detail falló para {cod_expediente_ext}")

    # -------------------- captcha --------------------
    def get_captcha_image(self) -> dict:
        """Pide al JNE un captcha nuevo: {token, imageBase64}.

        Persiste cookies después (el JNE setea cookiesession1 aquí).
        """
        url = f"https://{self.host}/api/v1/captcha/image"
        r = self.session.get(url, timeout=self.timeout)
        self.persist_cookies()
        if r.status_code != 200:
            raise RuntimeError(f"captcha image HTTP {r.status_code}")
        return r.json()

    def solve_captcha(self, token: str, answer: str) -> dict:
        """Envía la respuesta. Si el JNE dice ok=true, persiste las cookies
        de sesión para que los siguientes requests NO necesiten captcha.
        """
        url = f"https://{self.host}/api/v1/captcha/validate"
        payload = {"token": token, "answer": answer}
        r = self.session.post(url, json=payload, timeout=self.timeout)
        try:
            data = r.json()
        except Exception:
            data = {"ok": False, "raw": r.text[:200]}
        if data.get("ok"):
            self.persist_cookies()
        return data

    # -------------------- download --------------------
    def download_file(self, ruta_archivo: str) -> tuple[int, bytes]:
        url = ruta_archivo if ruta_archivo.startswith("http") else f"{FILE_BASE}{ruta_archivo}"
        r = self.session.get(url, timeout=60, stream=True)
        return r.status_code, r.content


def is_presidencial(tipo_eleccion: str | None) -> bool:
    if not tipo_eleccion:
        return False
    t = tipo_eleccion.upper()
    return any(k in t for k in PRESIDENCIAL_KEYWORDS)
