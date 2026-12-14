-- Mini-mundo de teste (graus, SIRGAS 2000 / 4674). Não usa o seed.
--
--  lat -19.9 +----------+----------+----------+
--            |  B1 | B2 |    B3    |
--            |SET1|SET2|  SET3    |   M1 = [-44.00,-43.90]   M2 = [-43.90,-43.80]
--  lat -20.0 +----------+----------+----------+
--          -44.0   -43.95 -43.90       -43.80
--  B1 = [-44.00,-43.95] B2 = [-43.95,-43.90] (M1)    B3 = M2
--  BAT1 = M1; CIA1 = [-44.00,-43.95]; CIA2 = [-43.95,-43.90]
--  SET1 = [-44.00,-43.975]; SET2 = [-43.975,-43.95] (filhos da CIA1); SET3 = CIA2
INSERT INTO municipio (cod_ibge, nome, geom) VALUES
  ('0000001', 'M1', ST_Multi(ST_MakeEnvelope(-44.00, -20.0, -43.90, -19.9, 4674))),
  ('0000002', 'M2', ST_Multi(ST_MakeEnvelope(-43.90, -20.0, -43.80, -19.9, 4674)));

INSERT INTO bairro (nome, municipio_id, geom)
SELECT n, (SELECT id FROM municipio WHERE nome = m), ST_Multi(ST_MakeEnvelope(x1, -20.0, x2, -19.9, 4674))
  FROM (VALUES ('B1', 'M1', -44.00, -43.95), ('B2', 'M1', -43.95, -43.90), ('B3', 'M2', -43.90, -43.80)) v(n, m, x1, x2);

INSERT INTO area_policial (nome, nivel, pai_id, geom) VALUES
  ('BAT1', 'batalhao', NULL, ST_Multi(ST_MakeEnvelope(-44.00, -20.0, -43.90, -19.9, 4674)));
INSERT INTO area_policial (nome, nivel, pai_id, geom)
SELECT n, 'companhia', (SELECT id FROM area_policial WHERE nome = 'BAT1'), ST_Multi(ST_MakeEnvelope(x1, -20.0, x2, -19.9, 4674))
  FROM (VALUES ('CIA1', -44.00, -43.95), ('CIA2', -43.95, -43.90)) v(n, x1, x2);
INSERT INTO area_policial (nome, nivel, pai_id, geom)
SELECT n, 'setor', (SELECT id FROM area_policial WHERE nome = c), ST_Multi(ST_MakeEnvelope(x1, -20.0, x2, -19.9, 4674))
  FROM (VALUES ('SET1', 'CIA1', -44.00, -43.975), ('SET2', 'CIA1', -43.975, -43.95), ('SET3', 'CIA2', -43.95, -43.90)) v(n, c, x1, x2);

INSERT INTO unidade_policial (nome, tipo, geom) VALUES
  ('U1', 'delegacia', ST_SetSRID(ST_MakePoint(-43.99, -19.95), 4674)),    -- em SET1
  ('U2', 'posto',     ST_SetSRID(ST_MakePoint(-43.925, -19.95), 4674)),   -- em SET3
  ('U3', 'posto',     ST_SetSRID(ST_MakePoint(-43.85, -19.95), 4674));    -- em M2, sem área policial
