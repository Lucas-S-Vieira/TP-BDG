// Aba Consultas: funções espaciais do PostGIS exibidas no mapa.
import { api, filtrosQuery, filtrosBody } from './api.js';
import { state, armClick, disarmClick } from './state.js';
import * as layers from './layers.js';
import { esc, fmtNum, fmtData, fmtDistancia, toast, showError, seguro } from './ui.js';

const $ = (id) => document.getElementById(id);
let mapa = null;
const grupos = {};
let raioCentro = null;

const CORES = {
  raio: '#d81b60',
  poligono: '#00acc1',
  unidade: '#2e7d32',
  cobertura: '#66bb6a',
  fora: '#d32f2f',
  hotspot: '#ef6c00',
};

export function initQueries(map) {
  mapa = map;
  for (const nome of ['raio', 'poligono', 'unidade', 'cobertura', 'fora', 'hotspot']) {
    grupos[nome] = L.featureGroup().addTo(map);
  }

  state.hooks.unidadeProxima = seguro((id) => unidadeProxima(id));

  // Raio
  $('btn-raio').addEventListener('click', () =>
    armClick(seguro((ll) => executarRaio(ll)), 'Clique no mapa para definir o centro do raio'));
  $('raio-metros').addEventListener('change', seguro(() => {
    if (raioCentro) return executarRaio(raioCentro);
    return undefined;
  }));

  // Polígono / retângulo (leaflet-draw)
  const opcoesDesenho = () => ({
    showArea: false,
    allowIntersection: false,
    shapeOptions: { color: CORES.poligono, weight: 2, fillOpacity: 0.15 },
  });
  $('btn-poligono').addEventListener('click', () => new L.Draw.Polygon(map, opcoesDesenho()).enable());
  $('btn-retangulo').addEventListener('click', () => new L.Draw.Rectangle(map, opcoesDesenho()).enable());
  map.on(L.Draw.Event.CREATED, seguro((e) => onDesenhado(e)));
  map.on(L.Draw.Event.DRAWSTART, () => map.getContainer().classList.add('modo-desenho'));
  map.on(L.Draw.Event.DRAWSTOP, () => map.getContainer().classList.remove('modo-desenho'));

  // Cobertura / fora da cobertura / hotspots
  $('btn-cobertura').addEventListener('click', seguro(() => executarCobertura()));
  $('btn-fora').addEventListener('click', seguro(() => executarForaCobertura()));
  $('btn-hotspots').addEventListener('click', seguro(() => executarHotspots()));

  // Ranking: clique na linha dá zoom no bairro
  $('ranking-tabela').addEventListener('click', (e) => {
    const tr = e.target.closest('tr[data-id]');
    if (tr) zoomBairro(Number(tr.dataset.id)).catch(showError);
  });

  $('btn-limpar-consultas').addEventListener('click', limparResultados);
}

function destacar(features, grupo, cor) {
  features.forEach((f) => {
    if (!f.geometry) return;
    const [lon, lat] = f.geometry.coordinates;
    const p = f.properties;
    const temDistancia = p.distancia_m !== null && p.distancia_m !== undefined;
    L.circleMarker([lat, lon], {
      radius: 7,
      color: cor,
      fillColor: cor,
      fillOpacity: 0.85,
      weight: 2,
    })
      .bindPopup(
        `<b>${esc(p.tipo)}</b> #${esc(p.id)}<br>${esc(fmtData(p.data_hora))}` +
        (temDistancia ? `<br>Distância: ${esc(fmtDistancia(p.distancia_m))}` : ''),
      )
      .addTo(grupo);
  });
}

function listaOcorrencias(features, limite = 30) {
  const itens = features.slice(0, limite).map((f) => {
    const p = f.properties;
    const temDistancia = p.distancia_m !== null && p.distancia_m !== undefined;
    const dist = temDistancia ? ` — ${esc(fmtDistancia(p.distancia_m))}` : '';
    return `<li>${esc(p.tipo)} — ${esc(fmtData(p.data_hora))}${dist}</li>`;
  });
  const mais = features.length > limite ? `<li>… e mais ${features.length - limite}</li>` : '';
  return `<ol class="lista-res">${itens.join('')}${mais}</ol>`;
}

// ------------------------------------------------------------------ raio
async function executarRaio(ll) {
  raioCentro = ll;
  const metros = Number($('raio-metros').value) || 1000;
  const fc = await api.get('/api/consultas/raio', filtrosQuery({ lat: ll.lat, lon: ll.lng, metros }));
  const g = grupos.raio;
  g.clearLayers();
  L.circle(ll, {
    pane: 'poligonos',
    radius: metros,
    color: CORES.raio,
    weight: 2,
    fillOpacity: 0.05,
    dashArray: '6 4',
  }).addTo(g);
  destacar(fc.features, g, CORES.raio);
  $('raio-resultado').innerHTML =
    `<p><b>${fc.features.length}</b> ocorrência(s) a até ${fmtNum(metros, 0)} m do ponto.</p>` +
    listaOcorrencias(fc.features);
}

// ------------------------------------------------------------------ polígono
async function onDesenhado(e) {
  if (e.layerType !== 'polygon' && e.layerType !== 'rectangle') return;
  const geometry = e.layer.toGeoJSON().geometry;
  const fc = await api.post('/api/consultas/poligono', { geometry, ...filtrosBody() });

  const g = grupos.poligono;
  g.clearLayers();
  L.geoJSON({ type: 'Feature', geometry, properties: {} }, {
    pane: 'poligonos',
    style: { color: CORES.poligono, weight: 2, fillOpacity: 0.12 },
  }).addTo(g);
  destacar(fc.features, g, CORES.poligono);

  const r = fc.resumo;
  $('poli-resultado').innerHTML =
    `<p><b>${fmtNum(r.total, 0)}</b> ocorrência(s) dentro da área de <b>${fmtNum(r.area_km2)} km²</b>.</p>` +
    `<ul class="lista-res">${r.por_tipo
      .map((t) => `<li><span class="bolinha" style="background:${esc(t.cor)}"></span> ${esc(t.tipo)}: ${fmtNum(t.total, 0)}</li>`)
      .join('')}</ul>`;
}

// ------------------------------------------------------------------ unidade mais próxima
async function unidadeProxima(ocorrenciaId) {
  const fc = await api.get('/api/consultas/unidade-proxima', { ocorrencia_id: ocorrenciaId });
  const g = grupos.unidade;
  g.clearLayers();

  const unidade = fc.features.find((f) => f.properties.papel === 'unidade');
  const ligacao = fc.features.find((f) => f.properties.papel === 'ligacao');

  if (ligacao) {
    L.geoJSON(ligacao, {
      pane: 'poligonos',
      style: { color: CORES.unidade, weight: 3, dashArray: '8 6' },
    }).addTo(g);
  }
  if (unidade) {
    const [lon, lat] = unidade.geometry.coordinates;
    const p = unidade.properties;
    L.circleMarker([lat, lon], {
      radius: 11,
      color: '#1b5e20',
      fillColor: '#66bb6a',
      fillOpacity: 1,
      weight: 3,
    })
      .bindPopup(`<b>${esc(p.nome)}</b><br>Tipo: ${esc(p.tipo)}<br>Distância: ${esc(fmtDistancia(p.distancia_m))}`)
      .addTo(g)
      .openPopup();
    mapa.fitBounds(g.getBounds(), { padding: [60, 60], maxZoom: 15 });
    $('unidade-resultado').innerHTML =
      `Unidade mais próxima da ocorrência #${esc(ocorrenciaId)}: <b>${esc(p.nome)}</b> (${esc(p.tipo)}), ` +
      `a <b>${esc(fmtDistancia(p.distancia_m))}</b>.`;
  } else {
    $('unidade-resultado').innerHTML = 'Nenhuma unidade encontrada.';
  }
}

// ------------------------------------------------------------------ ranking de bairros
export async function carregarRanking() {
  const lista = await api.get('/api/consultas/ranking-bairros', filtrosQuery({ limite: 20 }));
  const corpo = $('ranking-tabela').querySelector('tbody');
  corpo.innerHTML = lista.length
    ? lista.map((b, i) =>
      `<tr data-id="${esc(b.bairro_id)}" title="Clique para ver o bairro no mapa">` +
      `<td>${i + 1}</td><td>${esc(b.bairro)}</td><td>${esc(b.municipio)}</td>` +
      `<td class="num">${fmtNum(b.total, 0)}</td><td class="num">${fmtNum(b.por_km2)}</td></tr>`).join('')
    : '<tr><td colspan="5">Sem dados para os filtros atuais.</td></tr>';
}

async function zoomBairro(id) {
  await layers.ensureBairros();
  const layer = layers.bairroLayer(id);
  if (!layer) {
    toast('Bairro não encontrado na camada.', 'erro');
    return;
  }
  // Liga a camada de bairros para que o zoom mostre o bairro.
  const chk = $('chk-bairros');
  if (!chk.checked) {
    chk.checked = true;
    chk.dispatchEvent(new Event('change'));
  }
  mapa.fitBounds(layer.getBounds(), { maxZoom: 14 });
  layer.setStyle({ color: CORES.raio, weight: 3 });
  setTimeout(() => layer.setStyle({ color: '#78909c', weight: 0.8 }), 2500);
  if (mapa.hasLayer(layer)) layer.openPopup();
}

// ------------------------------------------------------------------ cobertura
async function executarCobertura() {
  const metros = Number($('cob-metros').value) || 2000;
  const fc = await api.get('/api/consultas/cobertura', { metros });
  const g = grupos.cobertura;
  g.clearLayers();
  const f = fc.features[0];
  if (!f) {
    $('cob-resultado').innerHTML = 'Sem resultado.';
    return;
  }
  L.geoJSON(f, {
    pane: 'poligonos',
    style: { color: '#2e7d32', weight: 1, fillColor: CORES.cobertura, fillOpacity: 0.3 },
  }).addTo(g);
  const p = f.properties;
  $('cob-resultado').innerHTML =
    `Cobertura com raio de ${fmtNum(metros, 0)} m em torno das unidades: ` +
    `<b>${fmtNum(p.pct_area_rmbh)}%</b> da área da RMBH (${fmtNum(p.area_km2)} km²).`;
}

async function executarForaCobertura() {
  const metros = Number($('cob-metros').value) || 2000;
  const fc = await api.get('/api/consultas/fora-cobertura', filtrosQuery({ metros }));
  const g = grupos.fora;
  g.clearLayers();
  destacar(fc.features, g, CORES.fora);
  const r = fc.resumo;
  $('fora-resultado').innerHTML =
    `<p><b>${fmtNum(r.total, 0)}</b> ocorrência(s) fora do raio de ${fmtNum(metros, 0)} m de qualquer unidade ` +
    `(<b>${fmtNum(r.pct)}%</b> do total filtrado).</p>`;
}

// ------------------------------------------------------------------ hotspots
async function executarHotspots() {
  const eps = Number($('hot-eps').value) || 300;
  const minpts = Number($('hot-minpts').value) || 15;
  const fc = await api.get('/api/consultas/hotspots', filtrosQuery({ eps, minpts }));
  const g = grupos.hotspot;
  g.clearLayers();
  const validos = fc.features.filter((f) => f.geometry);
  L.geoJSON({ type: 'FeatureCollection', features: validos }, {
    pane: 'poligonos',
    style: { color: CORES.hotspot, weight: 2, fillColor: '#ffa726', fillOpacity: 0.35 },
    pointToLayer: (f, ll) => L.circleMarker(ll, {
      radius: 8, color: CORES.hotspot, fillColor: '#ffa726', fillOpacity: 0.6,
    }),
    onEachFeature: (f, l) => {
      const p = f.properties;
      l.bindPopup(
        `<b>Hotspot #${esc(p.cluster_id)}</b><br>Ocorrências: ${fmtNum(p.total, 0)}` +
        `<br>Tipo predominante: ${esc(p.tipo_predominante || '—')}`,
      );
    },
  }).addTo(g);
  $('hot-resultado').innerHTML =
    `<b>${validos.length}</b> aglomerado(s) (eps ${fmtNum(eps, 0)} m, mínimo ${fmtNum(minpts, 0)} pontos).`;
}

// ------------------------------------------------------------------ limpeza
function limparResultados() {
  Object.values(grupos).forEach((g) => g.clearLayers());
  raioCentro = null;
  disarmClick();
  ['raio-resultado', 'poli-resultado', 'unidade-resultado', 'cob-resultado', 'fora-resultado', 'hot-resultado']
    .forEach((id) => { $(id).innerHTML = ''; });
}
