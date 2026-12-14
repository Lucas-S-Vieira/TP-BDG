# SBDG – Acompanhamento de Ocorrências Policiais

Projeto Prático – CSI803 Banco de Dados Geográficos (UFOP / DECSI)

| Discente | Matrícula |
|---|---|
| Gabriel Soares Avelino | 22.1.8114 |
| Edson Paschoal Neto | 22.1.8003 |
| Gustavo Guimarães De Oliveira Dias | 22.2.8020 |
| Lucas Salgado Vieira | 22.2.8083 |

> Documento de arquitetura para orientar a implementação (Claude Code).
> **Fonte de verdade do modelo:** os diagramas OMT-G (classes, transformação e apresentação) do Problema 3. Onde este documento e os diagramas divergirem, os diagramas vencem; ajuste nomes de tabelas/colunas para bater com eles.

---

## 1. Requisitos da especificação (checklist)

- [ ] Problema definido e resolvido por um SBDG
- [ ] SGBD com extensão espacial → **PostgreSQL + PostGIS**
- [ ] **Interface própria** (proibido CLI e proibido usar a interface do SGBD, ex.: pgAdmin)
- [ ] **Exibição de mapas obrigatória**
- [ ] Entrada/tratamento de dados (opcional, mas vamos ter)
- [ ] Entrega: código-fonte + arquivos de configuração no GitHub, link ao final do PDF
- [ ] Apresentação/vídeo de **até 10 min** (problema + demonstração)

---

## 2. Stack

| Camada | Tecnologia | Motivo |
|---|---|---|
| Banco | PostgreSQL 16 + PostGIS 3.4 (imagem `postgis/postgis`) | Extensão espacial madura, funções do conteúdo da disciplina |
| Backend | Python 3.12 + **FastAPI** + `psycopg` (v3) + SQL explícito | Consultas espaciais ficam visíveis no código (bom para a apresentação) |
| Frontend | HTML + JS (vanilla ou Vite) + **Leaflet** | Mapa web leve |
| Plugins Leaflet | `leaflet.markercluster`, `leaflet.heat`, `leaflet-draw` | Agrupamento, mapa de calor, desenho de áreas |
| Infra | **Docker Compose** | Professor sobe tudo com um comando |

Decisão: SQL escrito à mão (sem ORM/GeoAlchemy) para deixar `ST_*` explícitos. Pode trocar por SQLAlchemy Core se preferirem.

---

## 3. Visão geral

```
┌──────────────┐  HTTP/JSON (GeoJSON)  ┌──────────────┐   SQL espacial   ┌──────────────────┐
│  Frontend    │ ────────────────────▶ │   FastAPI    │ ───────────────▶ │ PostgreSQL +     │
│  Leaflet     │ ◀──────────────────── │  /api/...    │ ◀─────────────── │ PostGIS          │
└──────────────┘                       └──────────────┘                  └──────────────────┘
        ▲  servido como estático pelo próprio FastAPI (ou nginx)
```

- Backend devolve **GeoJSON FeatureCollection** montado no banco (`ST_AsGeoJSON` + `json_build_object`), evitando serialização geométrica em Python.
- Frontend só renderiza e envia filtros/entrada de dados.

---

## 4. Sistemas de referência (SRID)

- **Armazenamento:** `SRID 4674` (SIRGAS 2000, geográfico), padrão oficial brasileiro / IBGE.
- **Cálculos métricos** (buffer, distância, área): transformar para **`31983`** (SIRGAS 2000 / UTM 23S, cobre a RMBH) ou usar `geography`.
- **Saída para o Leaflet:** `ST_Transform(geom, 4326)`.

Justificativa para citar na apresentação: graus não servem para medir distância; UTM 23S é a zona da região metropolitana de BH.

---

## 5. Modelo de dados (alinhar com o OMT-G)

Esboço provável a partir do Problema 3. **Conferir com o diagrama de classes.**

| Tabela | Geometria | Observação OMT-G |
|---|---|---|
| `municipio` | MultiPolygon | Subdivisão planar da região metropolitana |
| `bairro` | MultiPolygon | Subdivisão planar dentro do município |
| `area_policial` (batalhão/companhia/setor) | MultiPolygon | Subdivisão planar própria, independente dos bairros |
| `unidade_policial` (delegacia, batalhão, posto) | Point | |
| `via` / logradouro (opcional) | MultiLineString | Rede/arco, se estiver no modelo |
| `ocorrencia` | Point | Classe central: tipo, data/hora, status, descrição |
| `tipo_ocorrencia` | — (convencional) | Furto, roubo, homicídio, etc. |
| `viatura` (opcional) | Point | Posição atual |

DDL de referência:

```sql
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE municipio (
  id SERIAL PRIMARY KEY,
  cod_ibge CHAR(7) UNIQUE NOT NULL,
  nome TEXT NOT NULL,
  geom geometry(MultiPolygon, 4674) NOT NULL
);

CREATE TABLE bairro (
  id SERIAL PRIMARY KEY,
  nome TEXT NOT NULL,
  municipio_id INT NOT NULL REFERENCES municipio(id),
  geom geometry(MultiPolygon, 4674) NOT NULL
);

CREATE TABLE area_policial (
  id SERIAL PRIMARY KEY,
  nome TEXT NOT NULL,
  nivel TEXT NOT NULL,            -- batalhao | companhia | setor
  pai_id INT REFERENCES area_policial(id),
  geom geometry(MultiPolygon, 4674) NOT NULL
);

CREATE TABLE unidade_policial (
  id SERIAL PRIMARY KEY,
  nome TEXT NOT NULL,
  tipo TEXT NOT NULL,             -- delegacia | batalhao | posto
  area_id INT REFERENCES area_policial(id),
  geom geometry(Point, 4674) NOT NULL
);

CREATE TABLE tipo_ocorrencia (
  id SERIAL PRIMARY KEY,
  nome TEXT UNIQUE NOT NULL,
  gravidade SMALLINT NOT NULL CHECK (gravidade BETWEEN 1 AND 5)
);

CREATE TABLE ocorrencia (
  id SERIAL PRIMARY KEY,
  tipo_id INT NOT NULL REFERENCES tipo_ocorrencia(id),
  data_hora TIMESTAMPTZ NOT NULL,
  status TEXT NOT NULL DEFAULT 'aberta',  -- aberta | em_atendimento | encerrada
  descricao TEXT,
  unidade_id INT REFERENCES unidade_policial(id),
  geom geometry(Point, 4674) NOT NULL
);

-- Índices espaciais
CREATE INDEX ON municipio        USING GIST (geom);
CREATE INDEX ON bairro           USING GIST (geom);
CREATE INDEX ON area_policial    USING GIST (geom);
CREATE INDEX ON unidade_policial USING GIST (geom);
-- funcional: permite ST_DWithin(geom::geography, ...) usar índice (consulta fora-cobertura)
CREATE INDEX ON unidade_policial USING GIST ((geom::geography));
CREATE INDEX ON ocorrencia       USING GIST (geom);
CREATE INDEX ON ocorrencia (data_hora);
```

### Restrições de integridade espacial (vindas do OMT-G)

Implementar como **triggers** e mostrar na apresentação (é onde o modelo vira banco):

1. `ocorrencia.geom` deve estar **dentro** de algum `municipio` da região (`ST_Within`); senão, rejeita.
2. Bairros de um município **não se sobrepõem** (`ST_Overlaps`/`ST_Relate` com `'2********'`) e estão contidos no município.
3. `area_policial` filha contida na área pai.
4. Ao inserir ocorrência sem `unidade_id`, o trigger **atribui automaticamente** a unidade responsável pela área que contém o ponto (ou a mais próxima via KNN).
5. `unidade_policial.geom` deve estar **dentro** de algum `municipio` da região (R7), como a ocorrência.

Bairro/área da ocorrência **não são colunas**: são derivados por relacionamento espacial (`ST_Contains`) em views, o que evita inconsistência.

```sql
CREATE VIEW vw_ocorrencia_detalhe AS
SELECT o.*, t.nome AS tipo, b.nome AS bairro, m.nome AS municipio, a.nome AS area
FROM ocorrencia o
JOIN tipo_ocorrencia t ON t.id = o.tipo_id
LEFT JOIN bairro b        ON ST_Contains(b.geom, o.geom)
LEFT JOIN municipio m     ON ST_Contains(m.geom, o.geom)
LEFT JOIN area_policial a ON a.nivel = 'setor' AND ST_Contains(a.geom, o.geom);
```

---

## 6. Dados

| Camada | Fonte | Observação |
|---|---|---|
| Municípios | Malha municipal IBGE (shapefile, SIRGAS 2000) | Filtrar municípios da RM escolhida |
| Bairros | Prefeitura/IDE local (ex.: BHMap/IDE-BHGeo para BH) ou OSM (`admin_level=10`) | Conferir disponibilidade; senão gerar grade/Voronoi didático |
| Unidades policiais | OpenStreetMap (`amenity=police`) via Overpass ou export | |
| Áreas policiais | Provavelmente **sintéticas** (ex.: agrupar bairros com `ST_Union`) | Declarar como sintéticas |
| Ocorrências | **Sintéticas** geradas por script (pontos aleatórios dentro dos bairros, com pesos e horários plausíveis) | Dados reais georreferenciados ponto a ponto normalmente não são públicos; deixar isso explícito no PDF |

Carga: `shp2pgsql`/`ogr2ogr` dentro de um script `scripts/load_data.sh`, mais `scripts/gerar_ocorrencias.py` (usar `ST_GeneratePoints` no banco ou `shapely` em Python).

Se reaproveitarem a base de MG do trabalho anterior de coleta, os municípios já podem estar prontos.

---

## 7. Funcionalidades (o que aparece na tela)

### Mapa (obrigatório)
- Camadas liga/desliga: municípios, bairros, áreas policiais, unidades, ocorrências
- Ocorrências com **cluster** e cor por tipo/gravidade; popup com detalhes
- **Mapa de calor** de ocorrências
- **Coroplético** de ocorrências por bairro (contagem ou taxa por km²)
- Legenda (vem do diagrama de apresentação do OMT-G)

### Filtros
- Tipo, status, intervalo de datas, faixa horária, município

### Consultas espaciais (cada uma = uma função PostGIS para demonstrar)
| Consulta | Interação | PostGIS |
|---|---|---|
| Ocorrências num raio | Clica no mapa + escolhe raio | `ST_DWithin` (geography) |
| Ocorrências numa área desenhada | Desenha polígono (leaflet-draw) | `ST_Within` / `ST_Intersects` |
| Unidade mais próxima de uma ocorrência | Botão no popup | KNN `ORDER BY geom <-> p LIMIT 1` + `ST_Distance` |
| Ranking de bairros | Painel lateral | `ST_Contains` + `GROUP BY` |
| Área de cobertura das unidades | Toggle | `ST_Buffer` (em 31983) |
| Ocorrências fora da cobertura | Toggle | `ST_Difference` / `NOT ST_DWithin` |
| Hotspots | Toggle | `ST_ClusterDBSCAN` |

### Entrada/tratamento de dados
- **Registrar ocorrência clicando no mapa** (formulário → `POST`), trigger valida e atribui unidade
- Editar status / mover ponto
- Importar CSV (lat, lon, tipo, data) com validação espacial

---

## 8. API (FastAPI)

```
GET  /api/camadas/municipios                 → FeatureCollection
GET  /api/camadas/bairros?municipio_id=
GET  /api/camadas/areas?nivel=
GET  /api/camadas/unidades
GET  /api/ocorrencias?tipo=&status=&de=&ate=&bbox=
GET  /api/ocorrencias/{id}
POST /api/ocorrencias                        {tipo_id, data_hora, descricao, lat, lon}
PATCH /api/ocorrencias/{id}                  {status?, lat?, lon?}
POST /api/ocorrencias/importar               (CSV multipart)

GET  /api/consultas/raio?lat=&lon=&metros=
POST /api/consultas/poligono                 {GeoJSON geometry}
GET  /api/consultas/unidade-proxima?ocorrencia_id=
GET  /api/consultas/ranking-bairros?de=&ate=&tipo=
GET  /api/consultas/cobertura?metros=
GET  /api/consultas/hotspots?eps=&minpts=
GET  /api/estatisticas/resumo
GET  /api/tipos
```

Padrão de query para GeoJSON:

```sql
SELECT json_build_object(
  'type', 'FeatureCollection',
  'features', COALESCE(json_agg(json_build_object(
     'type', 'Feature',
     'geometry', ST_AsGeoJSON(ST_Transform(geom, 4326))::json,
     'properties', to_jsonb(t) - 'geom'
  )), '[]'::json)
) FROM (...) t;
```

Para polígonos pesados, simplificar na saída: `ST_SimplifyPreserveTopology` conforme zoom, ou filtrar por `bbox` com `ST_MakeEnvelope` + `&&`.

---

## 9. Estrutura do repositório

```
sbdg-ocorrencias/
├── docker-compose.yml
├── .env.example
├── README.md                    # como rodar, prints, link do vídeo
├── db/
│   ├── init/
│   │   ├── 01_schema.sql
│   │   ├── 02_constraints_triggers.sql
│   │   ├── 03_views.sql
│   │   └── 04_seed_tipos.sql
│   └── data/                    # shapefiles/GeoJSON brutos (ou instrução de download)
├── scripts/
│   ├── load_data.sh             # ogr2ogr/shp2pgsql
│   └── gerar_ocorrencias.py
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app/
│       ├── main.py              # FastAPI + static files
│       ├── db.py                # pool psycopg
│       ├── schemas.py           # Pydantic
│       ├── routers/
│       │   ├── camadas.py
│       │   ├── ocorrencias.py
│       │   ├── consultas.py
│       │   └── estatisticas.py
│       └── sql/                 # queries .sql carregadas por nome
├── frontend/
│   ├── index.html
│   ├── css/style.css
│   └── js/
│       ├── main.js
│       ├── api.js
│       ├── layers.js
│       ├── filters.js
│       ├── queries.js
│       └── forms.js
└── docs/
    ├── omtg/                    # diagramas exportados
    └── prints/
```

`docker-compose.yml`: serviços `db` (postgis, volume, `db/init` montado em `/docker-entrypoint-initdb.d`) e `api` (depende de `db` com healthcheck `pg_isready`). Frontend servido pelo FastAPI em `/`.

---

## 10. Fases de implementação

1. **Infra + schema:** compose, DDL, índices, seed de tipos. Testar com `docker compose up`.
2. **Carga de dados:** municípios, bairros, unidades; gerar áreas e ocorrências sintéticas.
3. **Triggers e views** das restrições OMT-G (testar inserção inválida sendo rejeitada).
4. **API de camadas + mapa base** com todas as camadas e legenda. ← já atende o mínimo obrigatório
5. **Filtros, cluster, heatmap, coroplético.**
6. **Consultas espaciais** (raio, polígono, KNN, cobertura, hotspots).
7. **Entrada de dados:** cadastro por clique, edição, import CSV.
8. **Acabamento:** README com prints, tratamento de erros, painel de estatísticas.

---

## 11. Roteiro sugerido do vídeo (≤ 10 min)

| Tempo | Conteúdo |
|---|---|
| 0:00–1:30 | Problema: acompanhamento de ocorrências na região metropolitana |
| 1:30–3:00 | Modelo OMT-G → tabelas, SRIDs, restrições espaciais (triggers) |
| 3:00–4:00 | Arquitetura e stack |
| 4:00–8:30 | Demo: camadas, filtros, heatmap, coroplético, raio, polígono, unidade mais próxima, cadastro por clique (e um cadastro rejeitado fora da região) |
| 8:30–10:00 | Limitações (dados sintéticos) e conclusão |

---

## 12. Pendências do grupo

- [x] Região metropolitana: **RMBH** (34 municípios)
- [x] OMT-G: não há diagramas; o modelo da seção 5 é a referência
- [x] Fonte dos bairros: oficiais para BH (ver `db/data/FONTES.md`); sintéticos (Voronoi) nos demais municípios
- [x] Entrega: repositório no GitHub (submissão no Moodle feita pelo grupo)
- [ ] Apresentação: a cargo do grupo
- [ ] Prazo de entrega
