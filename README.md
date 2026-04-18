# SIAC JNE 2026 — Manual de continuidad

Este documento contiene todo lo necesario para retomar el trabajo desde otra
laptop. Léelo completo antes de tocar nada en el VPS.

---

## 1. Qué es este proyecto

**SIAC** (Sistema Integral de Actas observadas) — dashboard para monitoreo de
actas electorales observadas por el JNE en las Elecciones Generales 2026 del
Perú. El HTML original ([SIAC_Dashboard_JNE_2026.html](SIAC_Dashboard_JNE_2026.html))
corría 100 % en el browser usando IndexedDB. En esta iteración se agregó:

- **Backend FastAPI** en un VPS con MySQL para cachear datos entre sesiones
- **Persistencia real** de expedientes, PDFs descargados y análisis IA
- **Análisis por reglas + Claude Sonnet 4.6** como fallback
- **Filtro automático a solo presidenciales**
- **Proxy del JNE** para resolver CORS y captcha interactivo

---

## 2. Estado actual

### URL pública del dashboard
**<https://siac.161-132-4-59.sslip.io/>**
Cert Let's Encrypt válido hasta 2026-07-17 (renovación automática vía certbot).

### API pública (mismo host)
| Endpoint | Método | Uso |
|---|---|---|
| `/api/health` | GET | Check de vida + última sync |
| `/api/jne/ping` | GET | Ping al JNE (backend) |
| `/api/jne/search` | POST | Proxy del JNE `/expediente/avanzada` |
| `/api/jne/detail?CodExpedienteExt=` | GET | Proxy del detalle |
| `/api/captcha/image` | GET | Pide captcha al JNE (token + imagen base64) |
| `/api/captcha/solve` | POST `{token, answer}` | Valida el captcha; persiste cookie |
| `/api/expedientes/bulk` | POST | Browser envía items crudos → filtra presidenciales → upsert |
| `/api/expedientes/{id}/documentos/bulk` | POST | Registra metadatos de documentos |
| `/api/expedientes/{id}/sync-detalle` | POST | Pide detalle al JNE desde backend |
| `/api/expedientes/{id}/descargar` | POST | Descarga todos los PDFs del expediente |
| `/api/expedientes/{id}/analizar` | POST | Reglas → IA fallback |
| `/api/archivos/{cod_documento}/descargar` | POST | Descarga un solo archivo |
| `/api/archivos/{cod_documento}` | GET | Sirve el PDF cacheado |
| `/api/expedientes` | GET `?dept=&prov=&distrito=&estado=&tipo_observacion=` | Lista con filtros |
| `/api/expedientes/{id}` | GET | Detalle con docs + observación |
| `/api/observaciones/resumen` | GET `?dept=&prov=&distrito=` | Conteo por tipo |

### Funciona
- Sincronización del JNE en 4 etapas visibles (widget flotante + tarjeta de reconciliación)
- Captcha interactivo vía modal (el token/cookie persiste en `/opt/siac-jne/storage/jne_cookies.json`)
- Filtrado automático a presidenciales
- Análisis por reglas (7 patrones regex)
- Análisis IA con Claude Sonnet 4.6 (configurada la API key)
- Descarga y cache de PDFs con dedupe por sha256

### No probado end-to-end todavía
- Resolver un captcha real (lo hace el usuario desde el browser)
- Sync real con datos de producción + persistencia en MySQL
- Análisis IA contra un acta real con imágenes

---

## 3. Credenciales y accesos

### VPS
```
Host: 161.132.4.59  (Debian 12 · 8 cores · 30 GB RAM · 630 GB disco)
User: root
Password: !tqviP(0hbWQ          ← la original, ya NO se necesita (hay clave SSH)
```

### Clave SSH (para conectar desde la otra laptop)
La clave privada/pública local está en:
```
C:\Users\Usuario\.ssh\id_ed25519
C:\Users\Usuario\.ssh\id_ed25519.pub
```

**Copia AMBOS archivos a la otra laptop** en la misma ruta (`%USERPROFILE%\.ssh\`).
La pública ya está autorizada en `/root/.ssh/authorized_keys` del VPS, así que
no hay que reinstalarla.

Comando de conexión:
```bash
ssh -i ~/.ssh/id_ed25519 root@161.132.4.59
```

### Base de datos MySQL (MariaDB 10.11)
```
Servidor: localhost (dentro del VPS)
Base:     siac_jne_2026
Usuario:  siac_app
Password: SiacJne2026!ba7858f61653
```
(mismo valor que `/opt/siac-jne/.db_pass` y `/opt/siac-jne/.env` en el VPS).
También existe usuario con host `%` por si se quisiera conectar remoto, pero
MariaDB está escuchando en `0.0.0.0:3306` sin UFW — si lo usas remoto, abre
solo para IPs específicas.

### Anthropic API key
Configura en el dashboard → **Configuración** → Campo "API Key de Anthropic"
Obtén tu clave en https://console.anthropic.com

---

## 4. Arquitectura rápida

Para el detalle completo del pipeline, ver **[SIAC_Pipeline_Procesamiento.docx](SIAC_Pipeline_Procesamiento.docx)**
(documento Word con tablas, diagramas y consultas SQL de ejemplo).

Resumen:

```
┌─────────┐   ┌────────┐   ┌──────────┐   ┌───────────┐   ┌──────────┐   ┌─────────┐
│ 1.AUTH  │ → │ 2.SYNC │ → │ 3.FILTRA │ → │ 4.DETALLE │ → │ 5.CACHE  │ → │ 6.CLASI │
│ captcha │   │ bulk   │   │ presid.  │   │ documentos│   │ PDFs+hash│   │ regla/IA│
└─────────┘   └────────┘   └──────────┘   └───────────┘   └──────────┘   └─────────┘
```

- **Browser** hace las llamadas al JNE vía proxy del backend (evita CORS). Si hay
  captcha, lo resuelve el usuario en un modal.
- **Backend** filtra solo presidenciales, persiste en MySQL, descarga PDFs con
  dedupe por sha256, y ejecuta reglas + IA para clasificar tipo de error.

---

## 5. Estructura de archivos

### Local (`C:\Users\Usuario\SIAC\`)
```
SIAC/
├── README.md                          ← este archivo
├── SIAC_Pipeline_Procesamiento.docx   ← doc técnica detallada
├── SIAC_Dashboard_JNE_2026.html       ← HTML original (NO tocar, referencia)
├── INICIAR_SIAC.bat                   ← launcher antiguo
├── .claude/
│   └── settings.local.json            ← config Claude Code del proyecto
├── .ssh_askpass.sh                    ← helper SSH (ya no se usa)
└── deploy/
    ├── backend/
    │   ├── main.py                    ← FastAPI endpoints (550+ líneas)
    │   ├── db.py                      ← pool MySQL
    │   ├── jne_client.py              ← cliente JNE (auth, search, detail, captcha)
    │   ├── downloader.py              ← cache PDFs con sha256
    │   ├── analyzer.py                ← reglas regex + Claude IA
    │   └── requirements.txt
    ├── frontend/
    │   └── index.html                 ← HTML adaptado al backend (con widget, recon, captcha modal)
    ├── sql/
    │   └── schema.sql                 ← 5 tablas MySQL
    ├── systemd/
    │   └── siac-jne.service           ← unit para uvicorn
    ├── nginx/
    │   └── siac-jne                   ← config nginx (no se usa; el real está en personeros)
    └── docx/
        └── gen.js                     ← script node que generó el .docx
```

### VPS (`/opt/siac-jne/`)
```
/opt/siac-jne/
├── backend/
│   ├── main.py                        ← producción (sync con deploy/backend/)
│   ├── db.py
│   ├── jne_client.py
│   ├── downloader.py
│   ├── analyzer.py
│   └── requirements.txt
├── frontend/
│   └── index.html                     ← HTML servido por nginx
├── storage/
│   ├── jne_cookies.json               ← cookie de sesión tras captcha resuelto
│   └── {ab}/{cd}/{sha}.pdf            ← PDFs descargados, carpeta por prefijo hash
├── venv/                              ← Python virtualenv
├── .env                               ← DB pass, Anthropic key, modelo Claude
└── .db_pass                           ← solo la pass de la BD
```

### nginx en el VPS
```
/etc/nginx/
├── conf.d/
│   └── siac-upstream.conf             ← upstream siac_jne_backend → 127.0.0.1:5004
├── sites-enabled/
│   ├── onpe-electoral                 ← otra app del usuario (NO tocar)
│   ├── personeros                     ← otra app + incluye /siac/ en HTTPS de fallback
│   └── siac-jne                       ← site independiente con cert propio
└── backups/                           ← respaldos de configs antes de cambios
```

### systemd en el VPS
```
/etc/systemd/system/siac-jne.service   ← uvicorn en 127.0.0.1:5004 · 4 workers · User=root
```

---

## 6. Base de datos — 5 tablas

```sql
expedientes        -- actas presidenciales (PK id_expediente)
  └── archivos     -- PDFs por documento (UNIQUE cod_documento; sha256 dedupe)
  └── observaciones -- tipo de error + método (reglas|ia|mixto)
sync_logs          -- historial de sincronizaciones
metadata           -- pares clave/valor (ultima_actualizacion, schema_version)
```

Schema completo en [deploy/sql/schema.sql](deploy/sql/schema.sql).

### Consulta típica (reporte Miraflores)
```sql
SELECT e.cod_expediente_ext, e.estado_norm,
       o.tipo_observacion, o.gravedad, o.confianza
  FROM expedientes e
  LEFT JOIN observaciones o ON o.id_expediente = e.id_expediente
 WHERE e.departamento='LIMA' AND e.provincia='LIMA' AND e.distrito='MIRAFLORES';
```

---

## 7. Comandos frecuentes

### Entrar al VPS
```bash
ssh -i ~/.ssh/id_ed25519 root@161.132.4.59
```

### Ver estado del servicio
```bash
systemctl status siac-jne
journalctl -u siac-jne -f                    # logs en vivo
```

### Reiniciar backend (tras cambiar .py)
```bash
systemctl restart siac-jne
```

### Recargar nginx (tras cambiar sites-enabled)
```bash
nginx -t && systemctl reload nginx
```

### Desplegar código desde local
```bash
# backend
scp -i ~/.ssh/id_ed25519 deploy/backend/*.py root@161.132.4.59:/opt/siac-jne/backend/
ssh -i ~/.ssh/id_ed25519 root@161.132.4.59 "systemctl restart siac-jne"

# frontend
scp -i ~/.ssh/id_ed25519 deploy/frontend/index.html root@161.132.4.59:/opt/siac-jne/frontend/
```

### Consultas a la DB desde el VPS
```bash
mysql siac_jne_2026                          # como root (sin password)
mysql -u siac_app -p$(cat /opt/siac-jne/.db_pass) siac_jne_2026   # como app
```

### Smoke tests (desde el VPS)
```bash
curl -s http://127.0.0.1:5004/api/health
curl -sk https://siac.161-132-4-59.sslip.io/api/health
```

---

## 8. Cómo funciona el workflow del usuario (resumen)

1. Usuario abre <https://siac.161-132-4-59.sslip.io/> en Chrome/Edge.
2. Pulsa **Sync**. Aparece widget arriba-derecha con 4 etapas:
   - Consulta total del JNE
   - Descarga paginada
   - Contraste (total oficial vs descargado, conteo por tipo)
   - Persistencia (IndexedDB + MySQL presidenciales)
3. Si el JNE pide captcha, aparece modal con imagen → usuario resuelve → widget
   continúa automáticamente.
4. Al final sale **tarjeta de reconciliación** con 4 KPIs (JNE oficial,
   descargado, desfase, presidenciales) + tabla por tipo de elección.
5. Usuario abre un expediente en el modal → los documentos se registran en el
   backend automáticamente.
6. Pulsa **⬇ Descargar en servidor** → backend descarga PDFs (cache: no redescarga).
7. Pulsa **🔍 Analizar** → reglas → fallback a Claude IA si confianza < 70 %.

---

## 9. Decisiones importantes del diseño

### ¿Por qué browser habla con JNE (no backend directo)?
El API del JNE exige **captcha de imagen** que solo un humano puede resolver.
La opción **C** (browser-driven) permite al usuario resolver el captcha de
forma nativa. El backend solo reenvía requests (proxy CORS) y persiste los
datos que el browser descarga.

### ¿Por qué sslip.io?
Let's Encrypt no emite certificados para direcciones IP. `sslip.io` es un
servicio gratuito que resuelve `<prefijo>.161-132-4-59.sslip.io` → `161.132.4.59`.
Cuando se consiga un dominio propio, cambiar es `certbot --nginx -d <dominio>`.

### ¿Por qué sha256 para archivos?
Dos `cod_documento` distintos pueden tener el mismo contenido → el hash
detecta duplicados y no guardamos el mismo PDF dos veces.

### ¿Por qué reglas + IA (opción c)?
- Reglas: rápidas, gratuitas, suficientes cuando el asunto JNE tiene palabras
  clave claras (`"error aritmético"`, `"sin firma"`, etc).
- IA: para los casos en que las reglas no alcanzan (confianza < 70 %).
  La IA recibe hasta 4 PDFs/imágenes del acta y responde JSON estructurado.

---

## 10. Pendientes conocidos (próximos pasos)

1. **Testear con datos reales** — validar el sync completo con captcha real
   desde el browser del usuario. Verificar que `cookiesession1` realmente
   autentica la sesión para evitar captchas posteriores.
2. **Widget de progreso en descargar/analizar** — ya existe para sync; falta
   cablearlo a los botones de descarga y análisis (actualmente muestran
   estado simple al lado del botón).
3. **Descarga iterativa** — el endpoint `/api/archivos/{cod}/descargar` existe
   pero el frontend todavía llama al batch `/expedientes/{id}/descargar`. Para
   progreso por archivo, el frontend debería iterar los docs llamando el
   endpoint individual.
4. **Dominio propio con SSL** — cuando se consiga (ej. `siac.controlactas.com`),
   reemplazar cert con `certbot --nginx -d <dominio>`.
5. **Mantenimiento de cache** — los PDFs de `/opt/siac-jne/storage/` crecen.
   Definir política de retención (cron que borre > N días si no se usa).
6. **Limpieza de MariaDB en 0.0.0.0** — bind actual es `0.0.0.0:3306` (expuesto
   al mundo). Cambiar a `127.0.0.1:3306` en `/etc/mysql/mariadb.conf.d/50-server.cnf`
   a menos que haya razón para mantenerlo público.
7. **UFW firewall** — no está activo. Considerar habilitar solo 22/80/443.
8. **Backup MySQL** — no hay cron de backup. Definir `mysqldump` nocturno.

---

## 11. Migración a otra laptop — checklist

1. **Copia la carpeta completa** `C:\Users\Usuario\SIAC\` a la otra laptop.
2. **Copia las claves SSH**:
   - `C:\Users\Usuario\.ssh\id_ed25519`
   - `C:\Users\Usuario\.ssh\id_ed25519.pub`
   → colócalas en `%USERPROFILE%\.ssh\` en la nueva máquina (mismos nombres).
3. **Verifica permisos de la clave** (Windows OpenSSH a veces se queja):
   ```powershell
   icacls "$env:USERPROFILE\.ssh\id_ed25519" /inheritance:r /grant:r "${env:USERNAME}:(R)"
   ```
4. **Prueba la conexión**:
   ```bash
   ssh -i ~/.ssh/id_ed25519 root@161.132.4.59 "hostname && systemctl is-active siac-jne"
   ```
   Debe responder `sv-Hc7NTs5Dz9wCbtkAFr6R.cloud.elastika.pe` y `active`.
5. **Abre el dashboard** en el browser: <https://siac.161-132-4-59.sslip.io/>
6. **Opcional** — copia `.claude/settings.local.json` si quieres conservar la
   misma configuración de permisos de Claude Code.

---

## 12. Troubleshooting — problemas encontrados en esta sesión

### "CAPTCHA_REQUIRED"
Esperado. El JNE lo exige siempre que la cookie de sesión caduca. El dashboard
lo maneja automáticamente con un modal.

### "Failed to fetch" en HTTPS
Era CORS porque el JNE no envía `Access-Control-Allow-Origin` consistente y el
browser tenía antes file:// permitida. **Resuelto**: todas las llamadas JNE
pasan por `/api/jne/*` del backend (same-origin).

### nginx "conflicting server name ... ignored"
Había múltiples sites con `server_name 161.132.4.59`. **Resuelto** moviendo
backups fuera de `sites-enabled/` y centralizando en un sitio independiente
`/etc/nginx/sites-enabled/siac-jne` con su propio cert.

### `settings.local.json` se reescribía solo
Claude Code gestiona ese archivo y lo sobrescribe cuando aprueban nuevos
permisos. **Resuelto** moviendo `defaultMode: bypassPermissions` al user-level
`~/.claude/settings.json` (no al project-local).

### DNS fail `apiplataformaelectoral1.jne.gob.pe`
Solo el host 1 no resuelve. **Resuelto**: el cliente rota entre los 8 y los 2-8
sí responden (incluso con 400 CAPTCHA_REQUIRED).

### `detectActiveServer` descartaba hosts vivos
Al aceptar solo `status_code == 200`, los hosts que retornaban 400
CAPTCHA_REQUIRED se descartaban. **Resuelto**: cualquier respuesta HTTP se
considera "vivo".

---

## 13. Contactos / Referencias rápidas

- JNE Plataforma Electoral: <https://plataformaelectoral.jne.gob.pe/>
- JNE Histórico (archivos): <https://plataformahistorico.jne.gob.pe/>
- Anthropic Console: <https://console.anthropic.com/>
- Let's Encrypt renovación automática (ya configurada): `certbot renew --dry-run`

---

**Última actualización:** 2026-04-18 — Despliegue inicial completo, sync en
etapas y tarjeta de reconciliación desplegados. Pendiente test con captcha real.
