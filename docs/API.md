# Contrato da API

Base: `http://localhost:8000`. O frontend é servido em `/` (arquivos de `frontend/`).
Todas as geometrias saem em **EPSG:4326** (`ST_Transform(geom, 4326)`), como GeoJSON.
Erros: HTTP 4xx/5xx com corpo `{"detail": "mensagem em português"}`.
Erros de trigger (`check_violation`, SQLSTATE 23514) → **HTTP 422** com a mensagem do `RAISE`.

### Validação (HTTP 422)

Todo erro de validação devolve **422** com `{"detail": "mensagem em português"}`; vários campos inválidos viram uma só mensagem separada por `; ` (ex.: `"lat: deve ser menor ou igual a 90; lon: campo obrigatório"`). Regras:

- `lat`, `lon`, `metros`, `eps` e demais números precisam ser **finitos** (`nan`/`inf` são rejeitados); `lat` ∈ [-90, 90] e `lon` ∈ [-180, 180]. `bbox` exige 4 números finitos com mínimo ≤ máximo.
- Parâmetro de path inválido (ex.: `GET /api/ocorrencias/abc`) → `"id: deve ser um número inteiro"`. Id inexistente → 404.
- Violação de chave estrangeira (ex.: `tipo_id` inexistente) → `"Referência inexistente (tipo_id): ..."`.
- Violação de regra espacial (trigger) → mensagem do `RAISE`, por exemplo ponto fora da RMBH.

Datas: ISO 8601 (`2026-05-01` ou `2026-05-01T14:30:00-03:00`). Fuso do sistema: `America/Sao_Paulo`.

## Camadas

| Método | Rota | Parâmetros | Resposta |
|---|---|---|---|
| GET | `/api/camadas/municipios` | — | FeatureCollection; properties: `id, cod_ibge, nome, area_km2, total_ocorrencias` |
| GET | `/api/camadas/bairros` | `municipio_id?` | FeatureCollection; properties: `id, nome, municipio_id, municipio, sintetico, area_km2, total, por_km2` (de `vw_bairro_estatistica`) |
| GET | `/api/camadas/areas` | `nivel?` (`batalhao`\|`companhia`\|`setor`) | FeatureCollection; properties: `id, nome, nivel, pai_id, pai_nome` |
| GET | `/api/camadas/unidades` | — | FeatureCollection; properties: `id, nome, tipo, area_id, area_nome` |

Polígonos simplificados na saída com `ST_SimplifyPreserveTopology(geom, 0.0001)`.

## Ocorrências

Filtros comuns (todos opcionais) — chamados **FILTROS** abaixo:
`tipo` (id; pode repetir: `?tipo=1&tipo=3`), `status` (pode repetir), `de` (data/hora inicial), `ate` (data/hora final),
`hora_de`, `hora_ate` (inteiros 0–23, faixa horária; se `hora_de > hora_ate` a faixa cruza meia-noite),
`municipio_id`, `bbox` (`minLon,minLat,maxLon,maxLat` em 4326).

| Método | Rota | Corpo/Parâmetros | Resposta |
|---|---|---|---|
| GET | `/api/ocorrencias` | FILTROS + `limite` (padrão 10000) | FeatureCollection de pontos; properties: `id, tipo_id, tipo, gravidade, cor, data_hora, status, descricao, unidade_id, unidade, bairro, municipio, setor` |
| GET | `/api/ocorrencias/{id}` | — | Feature única (mesmas properties); 404 se não existir |
| POST | `/api/ocorrencias` | JSON `{tipo_id, data_hora?, descricao?, status?, lat, lon}` | 201 + Feature criada (já com unidade atribuída pelo trigger). Ponto fora da RMBH → 422 |
| PATCH | `/api/ocorrencias/{id}` | JSON `{status?, descricao?, tipo_id?, lat?, lon?}` (lat e lon juntos) | Feature atualizada |
| DELETE | `/api/ocorrencias/{id}` | — | 204 |
| POST | `/api/ocorrencias/importar` | multipart, campo `arquivo` (CSV com cabeçalho `lat,lon,tipo,data_hora[,descricao][,status]`; `tipo` = id **ou** nome) | `{"inseridas": n, "rejeitadas": [{"linha": 3, "motivo": "..."}]}` — cada linha num SAVEPOINT; linhas rejeitadas pelo trigger não abortam as demais. Detalhes abaixo |

**Formato do CSV** (UTF-8, com ou sem BOM): o cabeçalho pode vir em qualquer ordem e caixa; o separador (`,` ou `;`) é detectado pelo cabeçalho. Com `;` (Excel pt-BR), `lat`/`lon` aceitam vírgula decimal (`-19,92`). Linhas em branco são ignoradas; linha com número de colunas diferente do cabeçalho é rejeitada (textos com o separador devem ir entre aspas). `data_hora` sem fuso é interpretada em `America/Sao_Paulo`; vazia vale "agora"; `status` vazio vale `aberta`. Arquivo vazio, sem as colunas obrigatórias ou fora de UTF-8 → 422 para o arquivo todo.

Ponto de entrada convertido assim: `ST_SetSRID(ST_MakePoint(lon, lat), 4326)` → `ST_Transform(..., 4674)`.

## Consultas espaciais

| Método | Rota | Parâmetros | PostGIS | Resposta |
|---|---|---|---|---|
| GET | `/api/consultas/raio` | `lat, lon, metros` + FILTROS | `ST_DWithin(geography)` | FeatureCollection de ocorrências; properties extra: `distancia_m` |
| POST | `/api/consultas/poligono` | JSON `{"geometry": <GeoJSON Polygon ou MultiPolygon 4326>, ...FILTROS como chaves opcionais}`. Anéis abertos são fechados e geometrias inválidas (auto-interseção) são reparadas com `ST_MakeValid`; tipo diferente de Polygon/MultiPolygon, coordenadas fora de faixa/não numéricas, anel com menos de 3 posições ou polígono sem área → 422 | `ST_Within` | FeatureCollection de ocorrências + `"resumo": {"total": n, "area_km2": x, "por_tipo": [{"tipo","cor","total"}]}` no topo |
| GET | `/api/consultas/unidade-proxima` | `ocorrencia_id` **ou** `lat`+`lon` | KNN `<->` + `ST_Distance(geography)` | FeatureCollection com 2 features: a unidade (`properties.papel = "unidade"`, `distancia_m`) e uma LineString ligando ocorrência→unidade (`papel = "ligacao"`) |
| GET | `/api/consultas/ranking-bairros` | FILTROS + `limite` (padrão 20) | `ST_Contains` + `GROUP BY` | JSON lista `[{bairro_id, bairro, municipio, total, area_km2, por_km2}]` ordenada por `total` desc |
| GET | `/api/consultas/coropletico` | FILTROS + `municipio_id?` | `ST_Contains` + `GROUP BY` | FeatureCollection de bairros com `total, por_km2` calculados **com** os filtros |
| GET | `/api/consultas/cobertura` | `metros` (padrão 2000) | `ST_Buffer` em 31983 + `ST_Union` | FeatureCollection com 1 feature (MultiPolygon da cobertura); properties: `area_km2, metros, pct_area_rmbh` |
| GET | `/api/consultas/fora-cobertura` | `metros` (padrão 2000) + FILTROS | `NOT EXISTS ... ST_DWithin` (usa o índice GiST funcional `unidade_policial_geog_idx`) | FeatureCollection de ocorrências fora do raio de qualquer unidade + `"resumo": {"total", "pct"}` |
| GET | `/api/consultas/hotspots` | `eps` (metros, padrão 300), `minpts` (padrão 15) + FILTROS | `ST_ClusterDBSCAN` em 31983 | FeatureCollection de polígonos (`ST_ConvexHull` de cada cluster, transformado para 4326); properties: `cluster_id, total, tipo_predominante` |

## Estatísticas / apoio

| Método | Rota | Resposta |
|---|---|---|
| GET | `/api/tipos` | `[{id, nome, gravidade, cor}]` |
| GET | `/api/municipios` | `[{id, nome}]` ordenado por nome (para selects) |
| GET | `/api/estatisticas/resumo` | FILTROS → `{"total", "por_status": {aberta, em_atendimento, encerrada}, "por_tipo": [{tipo, cor, total}], "por_hora": [24 inteiros], "por_municipio": [{municipio, total}] (top 10)}` |
| GET | `/api/health` | `{"status": "ok", "ocorrencias": n}` |

## Padrão SQL para FeatureCollection

```sql
SELECT json_build_object(
  'type', 'FeatureCollection',
  'features', COALESCE(json_agg(json_build_object(
     'type', 'Feature',
     'geometry', ST_AsGeoJSON(ST_Transform(t.geom, 4326), 6)::json,
     'properties', to_jsonb(t) - 'geom'
  )), '[]'::json)
) FROM (...) t;
```
