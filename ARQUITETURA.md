# SBDG – Acompanhamento de Ocorrências Policiais

Projeto Prático – CSI803 Banco de Dados Geográficos (UFOP / DECSI)

| Discente | Matrícula |
|---|---|
| Gabriel Soares Avelino | 22.1.8114 |
| Edson Paschoal Neto | 22.1.8003 |
| Gustavo Guimarães De Oliveira Dias | 22.2.8020 |
| Lucas Salgado Vieira | 22.2.8083 |

---

## 1. Problema

Ocorrências policiais têm localização, e as perguntas sobre elas são espaciais: onde se concentram, qual unidade está mais próxima, que pontos ficam longe de qualquer unidade, quais bairros têm mais registros em um período. Em planilhas ou bancos sem suporte geográfico, essas perguntas não são respondidas diretamente. O sistema registra ocorrências na Região Metropolitana de Belo Horizonte (34 municípios), valida a localização de cada uma, atribui a unidade responsável e permite consultá-las e visualizá-las em mapa.

---

## 2. Stack

| Camada | Tecnologia | Motivo |
|---|---|---|
| Banco | PostgreSQL 16 + PostGIS 3.4 (imagem `postgis/postgis`) | Extensão espacial madura, funções do conteúdo da disciplina |
| Backend | Python 3.12 + FastAPI + psycopg 3 + SQL explícito | Consultas espaciais ficam visíveis no código |
| Frontend | HTML + JavaScript + Leaflet + Chart.js | Interface web própria |
| Plugins Leaflet | markercluster, heat, draw | Agrupamento, mapa de calor, desenho de áreas |
| Infra | Docker Compose | Sobe tudo com um comando |

O SQL é escrito à mão (sem ORM), para deixar as funções `ST_*` explícitas.

---

## 3. Visão geral

```
┌──────────────┐  HTTP/JSON (GeoJSON)  ┌──────────────┐   SQL espacial   ┌──────────────────┐
│  Frontend    │ ────────────────────▶ │   FastAPI    │ ───────────────▶ │ PostgreSQL +     │
│  Leaflet     │ ◀──────────────────── │  /api/...    │ ◀─────────────── │ PostGIS          │
└──────────────┘                       └──────────────┘                  └──────────────────┘
        ▲  servido como estático pelo próprio FastAPI
```

- O backend devolve GeoJSON `FeatureCollection` montado no banco (`ST_AsGeoJSON` + `json_build_object`).
- O frontend só renderiza e envia filtros e dados de entrada.

---

## 4. Sistemas de referência (SRID)

- **Armazenamento:** `4674` (SIRGAS 2000, geográfico), padrão oficial brasileiro (IBGE).
- **Cálculos métricos** (buffer, distância, área): `31983` (SIRGAS 2000 / UTM 23S, zona da RMBH) ou `geography`, porque graus não servem para medir distância.
- **Saída para o Leaflet:** `ST_Transform(geom, 4326)`.

---

## 5. Modelo de dados

| Tabela | Geometria | Papel |
|---|---|---|
| `municipio` | MultiPolygon | Subdivisão da região metropolitana |
| `bairro` | MultiPolygon | Subdivisão planar dentro do município |
| `area_policial` | MultiPolygon | Hierarquia batalhão > companhia > setor, independente dos limites de bairro |
| `unidade_policial` | Point | Delegacia, batalhão ou posto |
| `tipo_ocorrencia` | — | Tipo, gravidade e cor de apresentação |
| `ocorrencia` | Point | Classe central: tipo, data/hora, status, descrição, unidade responsável |

O DDL completo, com índices GiST, está em [`db/init/01_schema.sql`](db/init/01_schema.sql). `unidade_policial` tem também um índice funcional em `geom::geography`, usado pela consulta de ocorrências fora da cobertura.

Bairro, município e setor da ocorrência **não são colunas**: são derivados por relacionamento espacial nas views (`db/init/03_views.sql`), o que evita inconsistência.

### Restrições de integridade espacial

Implementadas como triggers em [`db/init/02_constraints_triggers.sql`](db/init/02_constraints_triggers.sql):

| Regra | Descrição |
|---|---|
| R1 | A ocorrência deve estar dentro de algum município da RMBH |
| R2 | O bairro deve estar contido no seu município |
| R3 | Bairros de um mesmo município não se sobrepõem |
| R4 | Hierarquia batalhão > companhia > setor, com a área filha contida na área pai |
| R5 | Ocorrência sem unidade recebe a da área policial que contém o ponto; na falta, a mais próxima (KNN) |
| R6 | Unidade sem área recebe o setor que a contém |
| R7 | A unidade policial deve estar dentro de algum município da RMBH |

Os limites do IBGE e da Prefeitura não coincidem exatamente, então "contido" aceita até 1% de área excedente e "sobreposição" ignora interseções menores que 100 m².

---

## 6. Dados

| Camada | Origem |
|---|---|
| Municípios | IBGE, malhas municipais |
| Bairros de Belo Horizonte | IDE-BHGeo / PBH |
| Bairros dos outros 33 municípios | **Sintéticos** (células de Voronoi) |
| Unidades policiais | OpenStreetMap (`amenity=police`), mais bases comunitárias **sintéticas** onde não há unidade |
| Áreas policiais | **Sintéticas** (agrupamentos de bairros) |
| Ocorrências | **Sintéticas**, geradas por script |

Os arquivos estão em `db/data/` (detalhes e licenças em [`db/data/FONTES.md`](db/data/FONTES.md)). A carga é feita por `backend/app/seed.py` na primeira subida.

---

## 7. Funcionalidades

- **Mapa:** camadas de municípios, bairros, áreas policiais, unidades e ocorrências; cluster, mapa de calor, coroplético por bairro (contagem ou densidade) e legenda.
- **Filtros:** tipo, status, período, faixa horária e município.
- **Entrada de dados:** cadastro por clique no mapa, edição de status e posição, exclusão e importação de CSV.

| Consulta | Interação | PostGIS |
|---|---|---|
| Ocorrências num raio | Clique no mapa e raio | `ST_DWithin` (geography) |
| Ocorrências numa área | Polígono desenhado | `ST_Within` |
| Unidade mais próxima | Botão no popup | KNN `<->` + `ST_Distance` |
| Ranking de bairros | Painel lateral | `ST_Contains` + `GROUP BY` |
| Área de cobertura | Botão | `ST_Buffer` + `ST_Union` |
| Fora da cobertura | Botão | `NOT EXISTS` + `ST_DWithin` |
| Hotspots | Botão | `ST_ClusterDBSCAN` |

O contrato das rotas está em [`docs/API.md`](docs/API.md).

---

## 8. Estrutura do repositório

```
├── docker-compose.yml
├── .env.example
├── README.md
├── db/
│   ├── init/            # esquema, triggers, views e tipos de ocorrência
│   └── data/            # GeoJSON de origem
├── scripts/
│   └── baixar_dados.py  # regenera db/data a partir das fontes públicas
├── backend/
│   ├── Dockerfile
│   ├── app/             # FastAPI, rotas e carga inicial (seed.py)
│   └── tests/           # pytest
├── frontend/            # index.html, css/, js/, vendor/
└── docs/
    ├── API.md
    └── prints/
```

`docker-compose.yml` define os serviços `db` (PostGIS, com `db/init` montado em `/docker-entrypoint-initdb.d`) e `api`, que espera o healthcheck do banco e serve o frontend em `/`.

---

## 9. Roteiro sugerido do vídeo (≤ 10 min)

| Tempo | Conteúdo |
|---|---|
| 0:00–1:30 | Problema: acompanhamento de ocorrências na região metropolitana |
| 1:30–3:00 | Modelo de dados, SRIDs e restrições espaciais (triggers) |
| 3:00–4:00 | Arquitetura e stack |
| 4:00–8:30 | Demonstração: camadas, filtros, mapa de calor, coroplético, raio, polígono, unidade mais próxima, cadastro por clique (e um cadastro rejeitado fora da região) |
| 8:30–10:00 | Limitações (dados sintéticos) e conclusão |
