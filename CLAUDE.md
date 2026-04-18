# SIAC — Actas Observadas JNE 2026

## VPS
- IP: `161.132.4.59` | Usuario: `root`
- Web: `/var/www/html/` → `http://161.132.4.59/SIAC_Dashboard_JNE_2026.html`
- Conectar: `ssh root@161.132.4.59`
- Subir archivo: `scp SIAC_Dashboard_JNE_2026.html root@161.132.4.59:/var/www/html/`

## Archivo principal
`SIAC_Dashboard_JNE_2026.html` — single-file app (~90KB), sin dependencias locales.

## API JNE
```
POST https://apiplataformaelectoral{1-8}.jne.gob.pe/api/v1/expediente/avanzada
GET  https://apiplataformaelectoral{1-8}.jne.gob.pe/api/v1/expediente/detalle?CodExpedienteExt=EG.2026XXXXXX
```
- Servidor varía del 1 al 8 (balanceo de carga — probar secuencialmente)
- CORS abierto — funciona desde cualquier origen

**Body búsqueda:**
```json
{ "idProcesoElectoral":124, "idTipoExpediente":3, "idMateria":16,
  "idJuradoElectoral":0, "idOrganizacionPolitica":0,
  "ubigeo":"", "numeroDNI":"", "asunto":"", "pageIndex":1, "pageSize":200 }
```

## Documentos (imágenes/PDFs)
```
Base: https://plataformahistorico.jne.gob.pe
Acta Ploma:      /Tmp/ActasDigitalizadas/EG.2026/{JEE}/P/{uuid}.jpg
Acta Celeste:    /Tmp/ActasDigitalizadas/EG.2026/{JEE}/C/{uuid}.jpg
Oficio ODPE:     /Tmp/ActasElectorales/Oficios/{id}.pdf
Pronunciamiento: /Tmp/Proyectos/{id}.pdf
```
D001=Cargo · D002=Oficio ODPE · D003=Tipo Error · D004=Ploma Anv · D005=Ploma Rev · D006=Celeste Anv · D007=Celeste Rev

## Base de datos (IndexedDB `SIAC_JNE_2026` v3)
Stores: `expedientes`, `docs`, `analyses`, `snapshots`, `logs`, `config`

## Análisis IA (Anthropic)
- Modelo: `claude-sonnet-4-20250514`
- Header: `'anthropic-dangerous-direct-browser-access': 'true'`
- Clasifica según Res. 180-2025-JNE: sin_firmas · ilegibilidad · sin_datos · incompleta · error_aritmético · voto_impugnado · solicitud_nulidad

## Datos actuales (18/04/2026)
Total: **15,721** | Procesadas: 14,045 (90.79%) | Sin procesar: 1,425 | Pronunciamientos: 1,528 | Recuento: 106

## Pendiente
- [ ] Subir HTML al VPS y verificar en `http://161.132.4.59/SIAC_Dashboard_JNE_2026.html`
- [ ] Configurar API Key Anthropic en Configuración del dashboard
- [ ] Activar auto-sync cada 30 min
- [ ] Implementar análisis IA masivo en cola
