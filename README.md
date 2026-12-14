# SBDG – Acompanhamento de Ocorrências Policiais (RMBH)

Projeto Prático – CSI803 Banco de Dados Geográficos (UFOP / DECSI)

| Discente | Matrícula |
|---|---|
| Gabriel Soares Avelino | 22.1.8114 |
| Edson Paschoal Neto | 22.1.8003 |
| Gustavo Guimarães De Oliveira Dias | 22.2.8020 |
| Lucas Salgado Vieira | 22.2.8083 |

Sistema de Banco de Dados Geográfico para registrar, consultar e visualizar em mapa ocorrências policiais na Região Metropolitana de Belo Horizonte (34 municípios).

## O problema

Ocorrências policiais têm localização, e as perguntas sobre elas são espaciais: onde se concentram, qual unidade está mais próxima, que pontos ficam longe de qualquer unidade, quais bairros têm mais registros em um período. Em planilhas ou bancos sem suporte geográfico, essas perguntas não são respondidas diretamente. Este sistema registra as ocorrências, valida a localização de cada uma, atribui a unidade responsável e permite consultá-las e visualizá-las em mapa.

O modelo de dados, os sistemas de referência e as restrições de integridade espacial estão descritos em [`ARQUITETURA.md`](ARQUITETURA.md).

## Como rodar

Requisito: Docker com Docker Compose.

```bash
cp .env.example .env      # opcional: os valores padrão já funcionam
docker compose up --build
```

Acesse **http://localhost:8000**. A documentação interativa da API fica em http://localhost:8000/docs.

Na primeira subida, o banco cria o esquema (`db/init`) e a API executa a carga inicial (`backend/app/seed.py`): municípios, bairros, áreas policiais, unidades e ocorrências sintéticas. A carga leva alguns minutos e só acontece uma vez. Para recomeçar do zero:

```bash
docker compose down -v && docker compose up --build
```

A interface carrega as bibliotecas JavaScript de `frontend/vendor/`; só os tiles do mapa-base dependem de internet.

Se a porta 5432 ou a 8000 já estiver em uso (por exemplo, por um PostgreSQL instalado na máquina), ajuste `DB_PORT` ou `API_PORT` no `.env`.

Os scripts de `db/init` só rodam quando o volume do banco é criado. Depois de atualizar o repositório, recrie o banco com `docker compose down -v` para receber mudanças de esquema.

## Testes

Suíte pytest em `backend/tests`: triggers, constraints e views do banco, rotas da API e importação de CSV. Cada execução cria um banco descartável, aplica `db/init` e carrega um mini-mundo (`tests/mundo.sql`), sem usar a carga inicial.

```bash
cd backend
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest
```

Sem configuração, o pytest sobe `postgis/postgis:16-3.4` com testcontainers (exige Docker). Para usar um PostgreSQL + PostGIS já em execução, defina `TEST_DATABASE_URL` com um superusuário, por exemplo `postgresql://sbdg:sbdg@127.0.0.1:5432/postgres`.

## Stack

- **PostgreSQL 16 + PostGIS 3.4**: armazenamento em SIRGAS 2000 (EPSG:4674), cálculos métricos em SIRGAS 2000 / UTM 23S (EPSG:31983) ou `geography`
- **Python 3.12 + FastAPI + psycopg 3**: SQL espacial escrito à mão; o GeoJSON é montado no próprio banco
- **Leaflet** (markercluster, heat, draw) + Chart.js: interface web própria

## Funcionalidades

- Camadas: municípios, bairros, áreas policiais (batalhão > companhia > setor), unidades policiais e ocorrências (cluster, mapa de calor e coroplético por bairro)
- Filtros por tipo, status, período, faixa horária e município
- Consultas espaciais: raio (`ST_DWithin`), polígono desenhado (`ST_Within`), unidade mais próxima (KNN `<->`), ranking de bairros (`ST_Contains`), área de cobertura (`ST_Buffer` + `ST_Union`), ocorrências fora da cobertura e hotspots (`ST_ClusterDBSCAN`)
- Entrada de dados: cadastro por clique no mapa, edição de status e posição, importação de CSV
- Restrições de integridade espacial implementadas como triggers (`db/init/02_constraints_triggers.sql`). Exemplo: uma ocorrência ou unidade policial fora da RMBH é rejeitada, e a unidade responsável pela ocorrência é atribuída automaticamente.

## Estrutura

```
db/init/      esquema, triggers, views e tipos (executados pelo PostGIS na criação)
db/data/      GeoJSON de municípios, bairros de BH e unidades policiais (ver FONTES.md)
scripts/      baixar_dados.py, que regenera db/data a partir das fontes públicas
backend/      API FastAPI + carga inicial (seed.py)
frontend/     interface web (servida pela API em /); bibliotecas em frontend/vendor/
docs/API.md   contrato da API
```

## Dados

Os municípios vêm do IBGE, os bairros de Belo Horizonte da IDE-BHGeo/PBH e as unidades policiais do OpenStreetMap. Os bairros dos demais municípios, as áreas policiais e **todas as ocorrências são sintéticos**, porque dados reais de ocorrências georreferenciados ponto a ponto não são públicos. Detalhes em [`db/data/FONTES.md`](db/data/FONTES.md).
