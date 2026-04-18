-- SIAC JNE 2026 — schema
-- Base de datos: siac_jne_2026
-- Usuario aplicación: siac_app

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

-- ============================================================
-- expedientes: actas PRESIDENCIALES (filtradas al sincronizar)
-- ============================================================
CREATE TABLE IF NOT EXISTS expedientes (
  id_expediente       INT            NOT NULL,
  cod_expediente_ext  VARCHAR(64)    NOT NULL,
  cod_expediente      VARCHAR(64)    NULL,
  jurado_electoral    VARCHAR(120)   NULL,
  departamento        VARCHAR(100)   NULL,
  provincia           VARCHAR(100)   NULL,
  distrito            VARCHAR(100)   NULL,
  ubigeo              VARCHAR(10)    NULL,
  tipo_eleccion       VARCHAR(120)   NULL,
  id_tipo_eleccion    INT            NULL,
  estado_exped        VARCHAR(120)   NULL,
  estado_norm         VARCHAR(40)    NOT NULL DEFAULT 'SIN_PROCESAR',
  asunto              TEXT           NULL,
  fe_registro         DATETIME       NULL,
  raw_json            JSON           NULL,
  synced_at           TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id_expediente),
  UNIQUE KEY uq_cod_ext (cod_expediente_ext),
  KEY idx_ubigeo (departamento, provincia, distrito),
  KEY idx_estado (estado_norm),
  KEY idx_jee (jurado_electoral),
  KEY idx_tipo_el (id_tipo_eleccion)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================
-- archivos: cache de PDFs/imágenes descargados del JNE
-- Clave única: cod_documento  (si existe, no redescargar)
-- ============================================================
CREATE TABLE IF NOT EXISTS archivos (
  id                  BIGINT         NOT NULL AUTO_INCREMENT,
  cod_documento       VARCHAR(128)   NOT NULL,
  id_expediente       INT            NOT NULL,
  tipo_documento      VARCHAR(80)    NULL,
  ruta_archivo_remota VARCHAR(500)   NOT NULL,
  url_completa        VARCHAR(700)   NULL,
  formato             VARCHAR(20)    NULL,
  peso_mb             DECIMAL(8,3)   NULL,
  detalle             TEXT           NULL,
  sha256              CHAR(64)       NULL,
  ruta_local          VARCHAR(500)   NULL,
  bytes               BIGINT         NULL,
  http_status         SMALLINT       NULL,
  descargado_at       TIMESTAMP      NULL,
  intentos            INT            NOT NULL DEFAULT 0,
  ultimo_error        VARCHAR(500)   NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_cod_doc (cod_documento),
  KEY idx_exp (id_expediente),
  KEY idx_sha (sha256),
  CONSTRAINT fk_arch_exp FOREIGN KEY (id_expediente)
    REFERENCES expedientes (id_expediente) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================
-- observaciones: tipo de error detectado por expediente
-- Un análisis por expediente (se sobrescribe al reanalizar)
-- ============================================================
CREATE TABLE IF NOT EXISTS observaciones (
  id_expediente        INT           NOT NULL,
  cod_expediente_ext   VARCHAR(64)   NULL,
  tipo_observacion     VARCHAR(50)   NOT NULL DEFAULT 'no_determinado',
  descripcion          TEXT          NULL,
  seccion_afectada     VARCHAR(30)   NULL,
  gravedad             VARCHAR(15)   NULL,
  resolucion_probable  VARCHAR(40)   NULL,
  firmas_presentes     TINYINT       NULL,
  datos_completos      TINYINT(1)    NULL,
  observaciones        TEXT          NULL,
  confianza            TINYINT       NULL,
  metodo               VARCHAR(20)   NOT NULL DEFAULT 'reglas',  -- reglas | ia | mixto
  modelo               VARCHAR(100)  NULL,
  tokens_input         INT           NULL,
  tokens_output        INT           NULL,
  raw_json             JSON          NULL,
  analizado_at         TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id_expediente),
  KEY idx_tipo (tipo_observacion),
  KEY idx_gravedad (gravedad),
  CONSTRAINT fk_obs_exp FOREIGN KEY (id_expediente)
    REFERENCES expedientes (id_expediente) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================
-- sync_logs: historial de sincronizaciones JNE
-- ============================================================
CREATE TABLE IF NOT EXISTS sync_logs (
  id                   BIGINT        NOT NULL AUTO_INCREMENT,
  tipo                 VARCHAR(30)   NOT NULL,
  started_at           TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished_at          TIMESTAMP     NULL,
  total_api            INT           NULL,
  nuevos               INT           NULL,
  actualizados         INT           NULL,
  filtros_json         JSON          NULL,
  detalle              TEXT          NULL,
  status               VARCHAR(20)   NOT NULL DEFAULT 'running',
  PRIMARY KEY (id),
  KEY idx_started (started_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================
-- metadata: pares clave-valor (última actualización, versión, etc.)
-- ============================================================
CREATE TABLE IF NOT EXISTS metadata (
  clave               VARCHAR(64)    NOT NULL,
  valor               TEXT           NULL,
  actualizado_at      TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (clave)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT IGNORE INTO metadata (clave, valor) VALUES
  ('schema_version', '1'),
  ('app', 'siac-jne'),
  ('ultima_actualizacion', NULL);

SET FOREIGN_KEY_CHECKS = 1;
