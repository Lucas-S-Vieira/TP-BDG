# Fontes dos dados (SBDG – RMBH)

Dados gerados por `scripts/baixar_dados.py` em 2026-12-14. Coordenadas em lon/lat (SIRGAS 2000 / EPSG:4674; na prática equivalente a EPSG:4326).

## Municípios (`municipios_rmbh.geojson`)
- Fonte: IBGE, Malhas Municipais (API v3 de malhas, qualidade intermediária), 34 municípios da Região Metropolitana de Belo Horizonte.
- Nomes/códigos IBGE: API de Localidades (`/localidades/estados/MG/municipios`).
- Acesso: 2026-12-14. Licença: dados abertos do IBGE (uso livre com citação da fonte).

## Bairros de Belo Horizonte (`bairros_bh.geojson`)
- Fonte utilizada nesta carga: PBH / IDE-BHGeo, camada BAIRRO_OFICIAL (323 feições, via WFS).
- Fonte principal: camada BAIRRO_OFICIAL do IDE-BHGeo (Infraestrutura de Dados Espaciais de BH, PBH), via WFS em geoservicos.pbh.gov.br. Usadas todas as 323 feições (TIPO em properties: Bairro, Vila, Conjunto Habitacional, Seção Urbana etc.), que formam uma subdivisão de BH cobrindo ~98% da área. Licença: dados abertos da PBH.
- O portal CKAN dados.pbh.gov.br respondeu HTTP 502 durante a coleta, por isso não foi usado.
- Fallback (não usado nesta carga): OpenStreetMap (© colaboradores do OpenStreetMap, licença ODbL), via Overpass.
- Tratamento: validação de geometria (make_valid), simplificação leve (0,00002 grau, preserve_topology).

## Unidades policiais (`unidades_policiais.geojson`)
- Fonte: OpenStreetMap, `amenity=police` (nós, vias e relações; vias/relações usam o centroide `out center`) na caixa da RMBH.
- Servidor usado na coleta: Overpass mirror overpass.private.coffee (overpass-api.de banido para este IP; overpass.osm.ch sem dados). Pode ser refeito com `--so unidades`.
- Licença: © colaboradores do OpenStreetMap, ODbL.
- `osm_id`: id do nó; para vias = id + 10^12; para relações = id + 2*10^12 (evita colisão).
- `tipo` é classificado pelo nome (heurística): delegacia / batalhao / posto.

## Dados SINTÉTICOS (não são reais)
- Áreas policiais (batalhões, companhias e setores) são agrupamentos sintéticos de bairros (ST_ClusterKMeans), não divisões oficiais da Polícia Militar ou Civil.
- Bairros dos demais 33 municípios são células de Voronoi sintéticas.
- Unidades "Base Comunitária" são pontos sintéticos, criados onde não há unidade OSM.
- Ocorrências são inteiramente geradas por script (pontos aleatórios dentro das áreas, com pesos, horários e status plausíveis). Não representam fatos reais. Dados reais georreferenciados ponto a ponto normalmente não são públicos.
