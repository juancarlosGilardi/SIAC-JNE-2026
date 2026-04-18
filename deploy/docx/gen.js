const fs = require('fs');
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
  AlignmentType, PageOrientation, LevelFormat, HeadingLevel,
  BorderStyle, WidthType, ShadingType, PageBreak, TabStopType, TabStopPosition,
} = require('docx');

// ---------- helpers ----------
const GRAY_SHADE = { fill: 'F3F4F6', type: ShadingType.CLEAR, color: 'auto' };
const HEADER_SHADE = { fill: 'E0E7FF', type: ShadingType.CLEAR, color: 'auto' };
const BORDER = { style: BorderStyle.SINGLE, size: 6, color: '9CA3AF' };
const BORDERS = { top: BORDER, bottom: BORDER, left: BORDER, right: BORDER };

function p(text, opts = {}) {
  return new Paragraph({
    spacing: { before: 80, after: 80, line: 300 },
    ...opts,
    children: Array.isArray(text) ? text : [new TextRun({ text, ...(opts.run || {}) })],
  });
}

function h1(text) {
  return new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun({ text, bold: true })] });
}
function h2(text) {
  return new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun({ text, bold: true })] });
}
function h3(text) {
  return new Paragraph({ heading: HeadingLevel.HEADING_3, children: [new TextRun({ text, bold: true })] });
}

function code(text) {
  // Bloque de código: párrafo con fondo gris, fuente monoespaciada
  const lines = text.split('\n');
  return lines.map((line, i) => new Paragraph({
    spacing: { before: i === 0 ? 120 : 0, after: i === lines.length - 1 ? 120 : 0, line: 260 },
    shading: GRAY_SHADE,
    border: {
      top: i === 0 ? { style: BorderStyle.SINGLE, size: 4, color: 'D1D5DB' } : undefined,
      bottom: i === lines.length - 1 ? { style: BorderStyle.SINGLE, size: 4, color: 'D1D5DB' } : undefined,
      left: { style: BorderStyle.SINGLE, size: 4, color: 'D1D5DB' },
      right: { style: BorderStyle.SINGLE, size: 4, color: 'D1D5DB' },
    },
    indent: { left: 120, right: 120 },
    children: [new TextRun({ text: line || ' ', font: 'Consolas', size: 20 })],
  }));
}

function inline(runs) {
  return new Paragraph({
    spacing: { before: 80, after: 80, line: 300 },
    children: runs.map(r => new TextRun(r)),
  });
}

function mono(text) { return { text, font: 'Consolas', size: 22 }; }

function bullet(text) {
  return new Paragraph({
    numbering: { reference: 'bullets', level: 0 },
    spacing: { before: 40, after: 40 },
    children: Array.isArray(text) ? text : [new TextRun({ text })],
  });
}

function cell(content, opts = {}) {
  const paras = Array.isArray(content) ? content : [content];
  const processed = paras.map(c =>
    typeof c === 'string' ? new Paragraph({ children: [new TextRun({ text: c, size: 20 })], spacing: { before: 40, after: 40 } })
    : c
  );
  return new TableCell({
    borders: BORDERS,
    width: { size: opts.width, type: WidthType.DXA },
    shading: opts.header ? HEADER_SHADE : undefined,
    margins: { top: 100, bottom: 100, left: 140, right: 140 },
    children: processed,
  });
}

function tableFromRows(widths, headerRow, dataRows) {
  const totalWidth = widths.reduce((a, b) => a + b, 0);
  return new Table({
    width: { size: totalWidth, type: WidthType.DXA },
    columnWidths: widths,
    rows: [
      new TableRow({
        tableHeader: true,
        children: headerRow.map((h, i) =>
          cell(new Paragraph({ children: [new TextRun({ text: h, bold: true, size: 20 })] }),
               { width: widths[i], header: true })
        ),
      }),
      ...dataRows.map(r =>
        new TableRow({ children: r.map((c, i) => cell(c, { width: widths[i] })) })
      ),
    ],
  });
}

// ---------- Contenido ----------
const CONTENT_WIDTH = 9360; // US Letter con 1" margen

// Portada
const portada = [
  new Paragraph({
    spacing: { before: 2400, after: 300 },
    alignment: AlignmentType.CENTER,
    children: [new TextRun({ text: 'SIAC JNE 2026', bold: true, size: 64, color: '1F2937' })],
  }),
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { after: 300 },
    children: [new TextRun({ text: 'Secuencia de procesamiento y cruces de datos', size: 36, color: '4B5563' })],
  }),
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { after: 120 },
    children: [new TextRun({ text: 'Documento técnico', italics: true, size: 24, color: '6B7280' })],
  }),
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 1600 },
    children: [new TextRun({ text: 'Abril 2026', size: 24, color: '6B7280' })],
  }),
  new Paragraph({ children: [new PageBreak()] }),
];

// Sección 1
const sec1 = [
  h1('1. Fuentes de datos externas'),
  p('El sistema consume cuatro orígenes distintos, tres de ellos expuestos por el JNE y uno de Anthropic para el análisis por IA.'),
  tableFromRows(
    [2800, 3600, 2960],
    ['Origen', 'URL', 'Uso'],
    [
      ['JNE API (8 hosts rotatorios)', new Paragraph({ children: [new TextRun(mono('apiplataformaelectoral[1-8].jne.gob.pe'))] }), 'Listar expedientes y traer detalle con sus documentos'],
      ['JNE histórico', new Paragraph({ children: [new TextRun(mono('plataformahistorico.jne.gob.pe'))] }), 'Descargar los PDFs de las actas (rutas relativas)'],
      ['JNE captcha', new Paragraph({ children: [new TextRun(mono('/api/v1/captcha/{image,validate}'))] }), 'Validación de sesión (una vez; se persiste cookie)'],
      ['Anthropic API', new Paragraph({ children: [new TextRun(mono('api.anthropic.com/v1/messages'))] }), 'Análisis IA cuando las reglas no bastan'],
    ]
  ),
];

// Sección 2
const sec2 = [
  h1('2. Pipeline de 6 fases'),
  p('El flujo completo consta de seis fases encadenadas. Cada fase puede ejecutarse de forma independiente y es idempotente:'),
  ...code(
    '┌─────────┐   ┌────────┐   ┌──────────┐   ┌───────────┐   ┌──────────┐   ┌─────────┐\n' +
    '│ 1.AUTH  │ → │ 2.SYNC │ → │ 3.FILTRA │ → │ 4.DETALLE │ → │ 5.CACHE  │ → │ 6.CLASI │\n' +
    '│ captcha │   │ bulk   │   │ presid.  │   │ documentos│   │ PDFs+hash│   │ regla/IA│\n' +
    '└─────────┘   └────────┘   └──────────┘   └───────────┘   └──────────┘   └─────────┘'
  ),

  h2('Fase 1 · AUTH (captcha)'),
  p('El browser pide GET /api/captcha/image. El JNE devuelve {token, imageBase64}. Se muestra un modal con la imagen; el usuario responde y se envía POST /api/captcha/solve con {token, answer}. Cuando el JNE responde ok:true, el backend persiste la cookie cookiesession1 en /opt/siac-jne/storage/jne_cookies.json.'),
  p('Desde ese momento, todo request del backend al JNE reutiliza esa cookie hasta que el JNE la invalide. Cuando eso ocurre, el modal reaparece automáticamente sin intervención adicional.'),

  h2('Fase 2 · SYNC (listado de expedientes)'),
  p('El browser recorre páginas 1..N de POST /api/jne/search (proxy backend → JNE /expediente/avanzada) con los siguientes parámetros:'),
  bullet([new TextRun(mono('idProcesoElectoral=124')), new TextRun('  (Elecciones 2026)')]),
  bullet([new TextRun(mono('idTipoExpediente=3')), new TextRun('   (ACTA ELECTORAL)')]),
  bullet([new TextRun(mono('idMateria=16')), new TextRun('        (OBSERVADAS)')]),
  p('Por cada página recibida, el browser hace POST /siac-api/expedientes/bulk al backend con los ítems crudos devueltos por el JNE.'),

  h2('Fase 3 · FILTRA (solo presidenciales)'),
  p('El backend en la función _upsert_expedientes() descarta todo lo que no sea presidencial:'),
  ...code('if not is_presidencial(item.get("tipoEleccion")):\n    continue'),
  p('is_presidencial busca la subcadena "PRESIDENC" en el campo tipoEleccion. El resto hace upsert en la tabla expedientes usando id_expediente como PK (idempotente: si vuelves a sincronizar, no duplica).'),

  h2('Fase 4 · DETALLE (documentos por expediente)'),
  p('Cuando se abre un expediente en el modal del dashboard:'),
  bullet('GET /api/jne/detail?CodExpedienteExt=... (proxy → JNE)'),
  bullet('Los documentos (acta ploma, acta celeste, oficios ODPE, pronunciamientos) llegan al browser.'),
  bullet('POST /siac-api/expedientes/{id}/documentos/bulk: el backend hace upsert en tabla archivos con cod_documento UNIQUE (segunda vez no duplica).'),

  h2('Fase 5 · CACHE de PDFs'),
  p('Al pulsar "⬇ Descargar en servidor":'),
  bullet('El backend itera sobre archivos WHERE id_expediente=?'),
  bullet('Para cada cod_documento, ensure_downloaded() mira si ya hay sha256 + ruta_local y el archivo existe en disco. Si sí, devuelve cached.'),
  bullet('Si no, descarga desde plataformahistorico.jne.gob.pe/<rutaArchivo>, calcula sha256, guarda en /opt/siac-jne/storage/{sha[:2]}/{sha[2:4]}/{sha}.pdf, actualiza la fila.'),
  bullet('Deduplicación real: si dos cod_documento distintos devuelven el mismo contenido, comparten el mismo archivo físico (mismo hash).'),

  h2('Fase 6 · CLASIFICACIÓN (tipo de error)'),
  p('Al pulsar "🔍 Analizar" se ejecutan cuatro pasos:'),
  h3('Paso 1: Reglas determinísticas'),
  p('analizar_por_reglas(exp, docs) concatena exp.asunto + estado + doc.detalle + doc.tipo y pasa por 7 expresiones regulares:'),
  tableFromRows(
    [4200, 3400, 1760],
    ['Patrón', 'Tipo detectado', 'Gravedad'],
    [
      [new Paragraph({ children: [new TextRun(mono('/sin firma|no firmad/'))] }), 'acta_sin_firmas', 'grave'],
      [new Paragraph({ children: [new TextRun(mono('/error aritmetico|suma incorrect/'))] }), 'acta_con_error_aritmetico', 'grave'],
      [new Paragraph({ children: [new TextRun(mono('/ilegible|borroso/'))] }), 'acta_con_ilegibilidad', 'moderada'],
      [new Paragraph({ children: [new TextRun(mono('/voto impugnad/'))] }), 'acta_con_voto_impugnado', 'moderada'],
      [new Paragraph({ children: [new TextRun(mono('/nulidad|solicit.*nul/'))] }), 'acta_con_solicitud_de_nulidad', 'grave'],
      [new Paragraph({ children: [new TextRun(mono('/incompleta|datos incompleto/'))] }), 'acta_incompleta', 'moderada'],
      [new Paragraph({ children: [new TextRun(mono('/sin datos|falt.*casiller/'))] }), 'acta_sin_datos', 'grave'],
    ]
  ),
  h3('Paso 2: Evaluación de confianza'),
  p('Si la confianza de las reglas es ≥ 70, se persiste directo en la tabla observaciones.'),
  h3('Paso 3: Fallback a IA'),
  p('Si no, analizar_con_ia() envía hasta 4 imágenes o PDFs locales a Claude Sonnet 4.6 con un prompt estructurado que fuerza JSON estricto con campos: TIPO_OBSERVACION, DESCRIPCION, SECCION_AFECTADA, GRAVEDAD, RESOLUCION_PROBABLE, FIRMAS_PRESENTES, DATOS_COMPLETOS, OBSERVACIONES, CONFIANZA.'),
  h3('Paso 4: Merge de resultados'),
  p('Si la IA tiene más confianza que las reglas, gana la IA. El registro final guarda metodo = reglas | ia | mixto.'),
];

// Sección 3
const sec3 = [
  h1('3. Cruces de tablas (relaciones)'),
  p('El modelo relacional se basa en tres tablas principales (expedientes, archivos, observaciones) y una IndexedDB local en el navegador. Las claves cruzadas son:'),
  tableFromRows(
    [3200, 3000, 3160],
    ['Cruce', 'Cómo se hace', 'Para qué sirve'],
    [
      [new Paragraph({ children: [new TextRun(mono('expedientes.id_expediente ↔ archivos.id_expediente'))] }), 'FK con ON DELETE CASCADE', 'Borrar expediente borra sus PDFs en BD (no del disco; eso lo haría un job aparte)'],
      [new Paragraph({ children: [new TextRun(mono('expedientes.id_expediente ↔ observaciones.id_expediente'))] }), 'FK 1:1 con ON DELETE CASCADE', 'Garantiza que una observación siempre apunta a un expediente vivo'],
      [new Paragraph({ children: [new TextRun(mono('cod_expediente_ext (browser) ↔ id_expediente (backend)'))] }), 'dbGetAll en IndexedDB por índice codExpedienteExt', 'El modal solo tiene el código externo del JNE; se resuelve localmente para llamar endpoints /expedientes/{id}/*'],
      [new Paragraph({ children: [new TextRun(mono('cod_documento (JNE) ↔ sha256 (contenido)'))] }), 'Tabla archivos', 'Dedupe de descargas: mismo contenido = 1 solo archivo físico'],
      [new Paragraph({ children: [new TextRun(mono('archivos.ruta_local → analyzer.py'))] }), 'Lee del disco cuando llama IA', 'Claude recibe el PDF en base64'],
    ]
  ),
  h2('Ejemplo: consulta de reporte Miraflores'),
  ...code(
    'SELECT e.cod_expediente_ext, e.estado_norm,\n' +
    '       o.tipo_observacion, o.gravedad, o.confianza\n' +
    '  FROM expedientes e\n' +
    '  LEFT JOIN observaciones o ON o.id_expediente = e.id_expediente\n' +
    " WHERE e.departamento='LIMA'\n" +
    "   AND e.provincia='LIMA'\n" +
    "   AND e.distrito='MIRAFLORES';"
  ),
];

// Sección 4
const sec4 = [
  h1('4. Idempotencia y efectos laterales'),
  p('Todas las operaciones se diseñaron para ser repetibles sin estragos. La siguiente tabla resume el comportamiento:'),
  tableFromRows(
    [2600, 1400, 5360],
    ['Operación', 'Repetible', 'Efecto lateral'],
    [
      ['Sync bulk', 'Sí', 'ON DUPLICATE KEY UPDATE actualiza raw_json y synced_at; no duplica'],
      ['Descarga PDF', 'Sí', 'Si ya hay sha256 y archivo en disco, devuelve cached sin tocar red'],
      ['Analizar', 'Sí', 'ON DUPLICATE KEY UPDATE en observaciones sobreescribe; si hay IA, nueva llamada consume tokens'],
      ['Sincronizar detalle', 'Sí', 'Reemplaza metadatos de documentos; no borra archivos descargados'],
    ]
  ),
];

// Sección 5
const sec5 = [
  h1('5. Persistencia fuera de la base de datos'),
  p('Además de MySQL, el sistema guarda estado en el filesystem del VPS:'),
  bullet([new TextRun({ text: 'PDFs: ', bold: true }), new TextRun(mono('/opt/siac-jne/storage/{ab}/{cd}/{sha}.pdf'))]),
  bullet([new TextRun({ text: 'Cookies JNE: ', bold: true }), new TextRun(mono('/opt/siac-jne/storage/jne_cookies.json'))]),
  bullet([new TextRun({ text: 'Logs uvicorn: ', bold: true }), new TextRun(mono('journalctl -u siac-jne'))]),
  bullet([new TextRun({ text: 'Secretos: ', bold: true }), new TextRun(mono('/opt/siac-jne/.env')), new TextRun(' (DB pass, Anthropic API key)')]),
];

// Sección 6
const sec6 = [
  h1('6. Arquitectura de despliegue'),
  p('El sistema corre en un único VPS Debian 12 y reutiliza la misma infraestructura MariaDB + nginx que apps previas del usuario:'),
  bullet([new TextRun({ text: 'VPS: ', bold: true }), new TextRun('Debian 12, 8 cores, 30 GB RAM, IP '), new TextRun(mono('161.132.4.59'))]),
  bullet([new TextRun({ text: 'Base de datos: ', bold: true }), new TextRun('MariaDB 10.11, base '), new TextRun(mono('siac_jne_2026')), new TextRun(', usuario '), new TextRun(mono('siac_app'))]),
  bullet([new TextRun({ text: 'Backend: ', bold: true }), new TextRun('FastAPI en '), new TextRun(mono('/opt/siac-jne/backend')), new TextRun(', uvicorn en '), new TextRun(mono('127.0.0.1:5004')), new TextRun(', 4 workers, systemd unit '), new TextRun(mono('siac-jne.service'))]),
  bullet([new TextRun({ text: 'Frontend: ', bold: true }), new TextRun(mono('/opt/siac-jne/frontend/index.html'))]),
  bullet([new TextRun({ text: 'Nginx: ', bold: true }), new TextRun(mono('sites-enabled/siac-jne')), new TextRun(' con cert Let\'s Encrypt para '), new TextRun(mono('siac.161-132-4-59.sslip.io')), new TextRun(', válido hasta 2026-07-17')]),
  bullet([new TextRun({ text: 'URL pública: ', bold: true }), new TextRun(mono('https://siac.161-132-4-59.sslip.io'))]),
];

// ---------- Document ----------
const doc = new Document({
  creator: 'Claude — SIAC JNE 2026',
  title: 'SIAC JNE 2026 — Pipeline de Procesamiento',
  styles: {
    default: { document: { run: { font: 'Arial', size: 22 } } },
    paragraphStyles: [
      {
        id: 'Heading1', name: 'Heading 1', basedOn: 'Normal', next: 'Normal', quickFormat: true,
        run: { size: 36, bold: true, font: 'Arial', color: '1F2937' },
        paragraph: { spacing: { before: 480, after: 240 }, outlineLevel: 0 },
      },
      {
        id: 'Heading2', name: 'Heading 2', basedOn: 'Normal', next: 'Normal', quickFormat: true,
        run: { size: 28, bold: true, font: 'Arial', color: '374151' },
        paragraph: { spacing: { before: 320, after: 160 }, outlineLevel: 1 },
      },
      {
        id: 'Heading3', name: 'Heading 3', basedOn: 'Normal', next: 'Normal', quickFormat: true,
        run: { size: 24, bold: true, font: 'Arial', color: '4B5563' },
        paragraph: { spacing: { before: 240, after: 120 }, outlineLevel: 2 },
      },
    ],
  },
  numbering: {
    config: [
      {
        reference: 'bullets',
        levels: [{
          level: 0, format: LevelFormat.BULLET, text: '•', alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 720, hanging: 360 } } },
        }],
      },
    ],
  },
  sections: [
    {
      properties: {
        page: {
          size: { width: 12240, height: 15840 },
          margin: { top: 1440, right: 1440, bottom: 1440, left: 1440 },
        },
      },
      children: [
        ...portada,
        ...sec1,
        ...sec2,
        ...sec3,
        ...sec4,
        ...sec5,
        ...sec6,
      ],
    },
  ],
});

Packer.toBuffer(doc).then(buf => {
  fs.writeFileSync(process.argv[2] || 'out.docx', buf);
  console.log('OK', buf.length, 'bytes');
});
