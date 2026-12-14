-- =====================================================================
-- 02: restrições de integridade espacial (derivadas do modelo OMT-G)
--
-- R1  ocorrencia.geom deve estar dentro da RMBH (algum município)
-- R2  bairro contido no seu município
-- R3  bairros de um mesmo município não se sobrepõem (subdivisão planar)
-- R4  area_policial: hierarquia batalhao > companhia > setor e filha contida no pai
-- R5  ocorrência sem unidade recebe automaticamente a unidade responsável
--     (unidade da área policial que contém o ponto; senão a mais próxima – KNN)
-- R6  unidade_policial sem área recebe o setor que a contém
-- R7  unidade_policial deve estar dentro da RMBH (algum município)
--
-- Tolerâncias: os limites oficiais (IBGE x Prefeitura) não batem ao
-- centímetro, então "contido" aceita até 1% de área excedente e
-- "sobreposição" ignora interseções menores que 100 m².
-- =====================================================================

-- ---------------------------------------------------------------------
-- R1 + R5: ocorrência
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_ocorrencia_valida() RETURNS trigger AS $$
DECLARE
  v_unidade INT;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM municipio m WHERE ST_Intersects(m.geom, NEW.geom)) THEN
    RAISE EXCEPTION 'Ocorrência fora da área de atuação (RMBH): ponto %', ST_AsText(NEW.geom)
      USING ERRCODE = 'check_violation';
  END IF;

  -- Atribui unidade se não informada, ou se o ponto foi movido sem troca explícita de unidade
  IF NEW.unidade_id IS NULL
     OR (TG_OP = 'UPDATE'
         AND NOT ST_Equals(NEW.geom, OLD.geom)
         AND NEW.unidade_id IS NOT DISTINCT FROM OLD.unidade_id) THEN

    SELECT u.id INTO v_unidade
      FROM unidade_policial u
      JOIN area_policial a ON a.id = u.area_id
     WHERE ST_Intersects(a.geom, NEW.geom)
     ORDER BY CASE a.nivel WHEN 'setor' THEN 1 WHEN 'companhia' THEN 2 ELSE 3 END,
              u.geom <-> NEW.geom
     LIMIT 1;

    IF v_unidade IS NULL THEN
      SELECT u.id INTO v_unidade
        FROM unidade_policial u
       ORDER BY u.geom <-> NEW.geom
       LIMIT 1;
    END IF;

    NEW.unidade_id := v_unidade;
  END IF;

  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_ocorrencia_valida
BEFORE INSERT OR UPDATE OF geom, unidade_id ON ocorrencia
FOR EACH ROW EXECUTE FUNCTION fn_ocorrencia_valida();

-- ---------------------------------------------------------------------
-- R2 + R3: bairro
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_bairro_valida() RETURNS trigger AS $$
DECLARE
  v_mun geometry;
  v_excesso double precision;
BEGIN
  IF NOT ST_IsValid(NEW.geom) THEN
    RAISE EXCEPTION 'Geometria inválida para o bairro "%": %', NEW.nome, ST_IsValidReason(NEW.geom)
      USING ERRCODE = 'check_violation';
  END IF;

  SELECT geom INTO v_mun FROM municipio WHERE id = NEW.municipio_id;

  v_excesso := ST_Area(ST_Difference(NEW.geom, v_mun)::geography);
  IF v_excesso > 0.01 * ST_Area(NEW.geom::geography) THEN
    RAISE EXCEPTION 'Bairro "%" não está contido no município %', NEW.nome, NEW.municipio_id
      USING ERRCODE = 'check_violation';
  END IF;

  IF EXISTS (
    SELECT 1 FROM bairro b
     WHERE b.municipio_id = NEW.municipio_id
       AND b.id <> NEW.id
       AND b.geom && NEW.geom
       AND ST_Relate(b.geom, NEW.geom, '2********')
       AND ST_Area(ST_Intersection(b.geom, NEW.geom)::geography) > 100
  ) THEN
    RAISE EXCEPTION 'Bairro "%" sobrepõe outro bairro do mesmo município', NEW.nome
      USING ERRCODE = 'check_violation';
  END IF;

  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_bairro_valida
BEFORE INSERT OR UPDATE OF geom, municipio_id ON bairro
FOR EACH ROW EXECUTE FUNCTION fn_bairro_valida();

-- ---------------------------------------------------------------------
-- R4: área policial
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_area_policial_valida() RETURNS trigger AS $$
DECLARE
  v_pai area_policial%ROWTYPE;
BEGIN
  IF NEW.nivel = 'batalhao' THEN
    IF NEW.pai_id IS NOT NULL THEN
      RAISE EXCEPTION 'Batalhão não pode ter área pai' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;

  IF NEW.pai_id IS NULL THEN
    RAISE EXCEPTION 'Área de nível % exige área pai', NEW.nivel USING ERRCODE = 'check_violation';
  END IF;

  SELECT * INTO v_pai FROM area_policial WHERE id = NEW.pai_id;

  IF (NEW.nivel = 'companhia' AND v_pai.nivel <> 'batalhao')
     OR (NEW.nivel = 'setor' AND v_pai.nivel <> 'companhia') THEN
    RAISE EXCEPTION 'Hierarquia inválida: % não pode ser filha de %', NEW.nivel, v_pai.nivel
      USING ERRCODE = 'check_violation';
  END IF;

  IF ST_Area(ST_Difference(NEW.geom, v_pai.geom)::geography) > 0.01 * ST_Area(NEW.geom::geography) THEN
    RAISE EXCEPTION 'Área "%" não está contida na área pai "%"', NEW.nome, v_pai.nome
      USING ERRCODE = 'check_violation';
  END IF;

  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_area_policial_valida
BEFORE INSERT OR UPDATE OF geom, pai_id, nivel ON area_policial
FOR EACH ROW EXECUTE FUNCTION fn_area_policial_valida();

-- ---------------------------------------------------------------------
-- R6: unidade policial
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_unidade_area() RETURNS trigger AS $$
BEGIN
  IF NEW.area_id IS NULL THEN
    SELECT a.id INTO NEW.area_id
      FROM area_policial a
     WHERE a.nivel = 'setor' AND ST_Intersects(a.geom, NEW.geom)
     LIMIT 1;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_unidade_area
BEFORE INSERT OR UPDATE OF geom ON unidade_policial
FOR EACH ROW EXECUTE FUNCTION fn_unidade_area();

-- ---------------------------------------------------------------------
-- R7: unidade policial dentro da RMBH
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_unidade_valida() RETURNS trigger AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM municipio m WHERE ST_Intersects(m.geom, NEW.geom)) THEN
    RAISE EXCEPTION 'Unidade policial fora da área de atuação (RMBH): ponto %', ST_AsText(NEW.geom)
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_unidade_valida
BEFORE INSERT OR UPDATE OF geom ON unidade_policial
FOR EACH ROW EXECUTE FUNCTION fn_unidade_valida();
