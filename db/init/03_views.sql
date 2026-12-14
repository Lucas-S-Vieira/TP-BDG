-- =====================================================================
-- 03: views
-- Bairro, município e setor da ocorrência NÃO são colunas: são derivados
-- por relacionamento espacial, evitando inconsistência.
-- =====================================================================

CREATE OR REPLACE VIEW vw_ocorrencia_detalhe AS
SELECT o.id,
       o.tipo_id,
       t.nome       AS tipo,
       t.gravidade,
       t.cor,
       o.data_hora,
       o.status,
       o.descricao,
       o.unidade_id,
       u.nome       AS unidade,
       b.id         AS bairro_id,
       b.nome       AS bairro,
       m.id         AS municipio_id,
       m.nome       AS municipio,
       s.id         AS setor_id,
       s.nome       AS setor,
       o.geom
  FROM ocorrencia o
  JOIN tipo_ocorrencia t ON t.id = o.tipo_id
  LEFT JOIN unidade_policial u ON u.id = o.unidade_id
  LEFT JOIN LATERAL (SELECT id, nome FROM municipio x
                      WHERE ST_Intersects(x.geom, o.geom) LIMIT 1) m ON TRUE
  LEFT JOIN LATERAL (SELECT id, nome FROM bairro x
                      WHERE ST_Intersects(x.geom, o.geom) LIMIT 1) b ON TRUE
  LEFT JOIN LATERAL (SELECT id, nome FROM area_policial x
                      WHERE x.nivel = 'setor' AND ST_Intersects(x.geom, o.geom) LIMIT 1) s ON TRUE;

-- Contagem total de ocorrências e densidade por bairro (sem filtros)
CREATE OR REPLACE VIEW vw_bairro_estatistica AS
SELECT b.id,
       b.nome,
       b.municipio_id,
       m.nome AS municipio,
       ROUND((ST_Area(b.geom::geography) / 1e6)::numeric, 3) AS area_km2,
       COUNT(o.id) AS total,
       ROUND((COUNT(o.id) / NULLIF(ST_Area(b.geom::geography) / 1e6, 0))::numeric, 2) AS por_km2,
       b.geom
  FROM bairro b
  JOIN municipio m ON m.id = b.municipio_id
  LEFT JOIN ocorrencia o ON ST_Contains(b.geom, o.geom)
 GROUP BY b.id, m.nome;
