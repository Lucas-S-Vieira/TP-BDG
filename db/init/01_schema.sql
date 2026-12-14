-- =====================================================================
-- SBDG – Acompanhamento de Ocorrências Policiais (RMBH)
-- 01: esquema
-- SRID de armazenamento: 4674 (SIRGAS 2000 geográfico)
-- Cálculos métricos: 31983 (SIRGAS 2000 / UTM 23S) ou geography
-- =====================================================================

CREATE EXTENSION IF NOT EXISTS postgis;

-- Subdivisão planar: municípios da RMBH
CREATE TABLE municipio (
  id        SERIAL PRIMARY KEY,
  cod_ibge  CHAR(7) UNIQUE NOT NULL,
  nome      TEXT NOT NULL,
  geom      geometry(MultiPolygon, 4674) NOT NULL
);

-- Subdivisão planar dentro do município
CREATE TABLE bairro (
  id            SERIAL PRIMARY KEY,
  nome          TEXT NOT NULL,
  municipio_id  INT NOT NULL REFERENCES municipio(id) ON DELETE CASCADE,
  sintetico     BOOLEAN NOT NULL DEFAULT FALSE,  -- TRUE = gerado (Voronoi), FALSE = oficial
  geom          geometry(MultiPolygon, 4674) NOT NULL
);

-- Subdivisão planar própria da polícia, hierárquica: batalhao > companhia > setor
CREATE TABLE area_policial (
  id      SERIAL PRIMARY KEY,
  nome    TEXT NOT NULL,
  nivel   TEXT NOT NULL CHECK (nivel IN ('batalhao', 'companhia', 'setor')),
  pai_id  INT REFERENCES area_policial(id) ON DELETE CASCADE,
  geom    geometry(MultiPolygon, 4674) NOT NULL
);

-- Unidades físicas (pontos)
CREATE TABLE unidade_policial (
  id       SERIAL PRIMARY KEY,
  nome     TEXT NOT NULL,
  tipo     TEXT NOT NULL CHECK (tipo IN ('delegacia', 'batalhao', 'posto')),
  area_id  INT REFERENCES area_policial(id) ON DELETE SET NULL,
  osm_id   BIGINT UNIQUE,
  geom     geometry(Point, 4674) NOT NULL
);

-- Classe convencional
CREATE TABLE tipo_ocorrencia (
  id         SERIAL PRIMARY KEY,
  nome       TEXT UNIQUE NOT NULL,
  gravidade  SMALLINT NOT NULL CHECK (gravidade BETWEEN 1 AND 5),
  cor        CHAR(7) NOT NULL DEFAULT '#888888'   -- cor de apresentação (legenda)
);

-- Classe central
CREATE TABLE ocorrencia (
  id          SERIAL PRIMARY KEY,
  tipo_id     INT NOT NULL REFERENCES tipo_ocorrencia(id),
  data_hora   TIMESTAMPTZ NOT NULL,
  status      TEXT NOT NULL DEFAULT 'aberta'
              CHECK (status IN ('aberta', 'em_atendimento', 'encerrada')),
  descricao   TEXT,
  unidade_id  INT REFERENCES unidade_policial(id) ON DELETE SET NULL,
  criado_em   TIMESTAMPTZ NOT NULL DEFAULT now(),
  geom        geometry(Point, 4674) NOT NULL
);

-- Índices espaciais e auxiliares
CREATE INDEX municipio_geom_idx        ON municipio        USING GIST (geom);
CREATE INDEX bairro_geom_idx           ON bairro           USING GIST (geom);
CREATE INDEX area_policial_geom_idx    ON area_policial    USING GIST (geom);
CREATE INDEX unidade_policial_geom_idx ON unidade_policial USING GIST (geom);
-- Índice funcional: ST_DWithin(u.geom::geography, ...) só usa índice se ele for sobre a expressão geography
CREATE INDEX unidade_policial_geog_idx ON unidade_policial USING GIST ((geom::geography));
CREATE INDEX ocorrencia_geom_idx       ON ocorrencia       USING GIST (geom);
CREATE INDEX ocorrencia_data_hora_idx  ON ocorrencia (data_hora);
CREATE INDEX ocorrencia_tipo_idx       ON ocorrencia (tipo_id);
CREATE INDEX bairro_municipio_idx      ON bairro (municipio_id);
CREATE INDEX area_policial_pai_idx     ON area_policial (pai_id);
