// Camadas temáticas do mapa: municípios, bairros, áreas, unidades, ocorrências,
// mapa de calor, coroplético e legenda.
import { api, filtrosQuery } from './api.js';
import { state, armClick } from './state.js';
import { esc, fmtNum, fmtData, STATUS_LABEL, toast, seguro, setContador } from './ui.js';

const COR_NIVEL = { batalhao: '#1565c0', companhia: '#2e7d32', setor: '#8e24aa' };
const PESO_NIVEL = { batalhao: 2.8, companhia: 2, setor: 1.2 };
const RAIO_UNIDADE = { batalhao: 9, delegacia: 7, posto: 5 };
// Escala sequencial de 6 classes (laranja).
const RAMPA = ['#fff5eb', '#fdd0a2', '#fdae6b', '#fd8d3c', '#e6550d', '#a63603'];

let mapa = null;
const grupos = {};
let heat = null;
let bairrosCarregados = false;
let municipiosCarregados = false;
let unidadesCarregadas = false;
const bairroPorId = new Map();
// Configuração da classificação atual do coroplético (usada pelo estilo).
let coroCfg = { campo: 'total', cortes: [], min: 0, max: 0 };

const $ = (id) => document.getElementById(id);

function alternar(grupo, ligado) {
  if (ligado) grupo.addTo(mapa);
  else mapa.removeLayer(grupo);
}

export function initLayers(map) {
  mapa = map;
  // Polígonos ficam num pane abaixo do overlayPane (onde estão os pontos),
  // para que preenchimentos não bloqueiem cliques nas ocorrências.
  map.createPane('poligonos');
  map.getPane('poligonos').style.zIndex = 350;

  grupos.municipios = L.geoJSON(null, { pane: 'poligonos',
    style: () => ({ color: '#1a237e', weight: 2.2, fill: false }),
    onEachFeature: (f, l) => l.bindTooltip(esc(f.properties.nome), { sticky: true }),
  });

  grupos.bairros = L.geoJSON(null, { pane: 'poligonos',
    style: (f) => ({
      color: '#78909c',
      weight: 0.8,
      fillColor: '#90a4ae',
      fillOpacity: 0.05,
      dashArray: f.properties.sintetico ? '4 3' : null,
    }),
    onEachFeature: (f, l) => {
      const p = f.properties;
      bairroPorId.set(Number(p.id), l);
      l.bindPopup(
        `<b>${esc(p.nome)}</b><br>Município: ${esc(p.municipio)}` +
        `<br>Ocorrências: ${fmtNum(p.total, 0)}<br>Por km²: ${fmtNum(p.por_km2)}` +
        (p.sintetico ? '<br><i>Bairro sintético</i>' : ''),
      );
    },
  });

  grupos.areas = L.geoJSON(null, { pane: 'poligonos',
    style: (f) => {
      const nivel = f.properties.nivel;
      return {
        color: COR_NIVEL[nivel] ?? '#555',
        weight: PESO_NIVEL[nivel] ?? 1.5,
        fillColor: COR_NIVEL[nivel] ?? '#555',
        fillOpacity: 0.08,
        dashArray: nivel === 'setor' ? '2 4' : null,
      };
    },
    onEachFeature: (f, l) => {
      const p = f.properties;
      l.bindPopup(
        `<b>${esc(p.nome)}</b><br>Nível: ${esc(p.nivel)}` +
        `<br>Pertence a: ${esc(p.pai_nome || '—')}`,
      );
    },
  });

  grupos.unidades = L.geoJSON(null, {
    pointToLayer: (f, ll) => L.circleMarker(ll, {
      radius: RAIO_UNIDADE[f.properties.tipo] ?? 6,
      color: '#0d1b4c',
      fillColor: '#1a3a8a',
      fillOpacity: 0.95,
      weight: 1.5,
    }),
    onEachFeature: (f, l) => {
      const p = f.properties;
      l.bindPopup(
        `<b>${esc(p.nome)}</b><br>Tipo: ${esc(p.tipo)}<br>Área: ${esc(p.area_nome || '—')}`,
      );
    },
  });

  grupos.coropletico = L.geoJSON(null, { pane: 'poligonos',
    style: (f) => {
      const v = Number(f.properties[coroCfg.campo]) || 0;
      return {
        fillColor: corDaClasse(classeDe(v)),
        fillOpacity: 0.75,
        color: '#555',
        weight: 0.6,
      };
    },
    onEachFeature: (f, l) => {
      const p = f.properties;
      l.bindPopup(
        `<b>${esc(p.nome)}</b><br>Total: ${fmtNum(p.total, 0)}` +
        `<br>Por km²: ${fmtNum(p.por_km2)}`,
      );
    },
  });

  grupos.ocorrencias = L.markerClusterGroup({ chunkedLoading: true, maxClusterRadius: 50 });
}

// ---------------------------------------------------------------- camadas fixas

export async function carregarMunicipios() {
  if (municipiosCarregados) return;
  const fc = await api.get('/api/camadas/municipios');
  grupos.municipios.addData(fc);
  municipiosCarregados = true;
}

export async function ensureBairros() {
  if (!bairrosCarregados) {
    const fc = await api.get('/api/camadas/bairros');
    grupos.bairros.addData(fc);
    bairrosCarregados = true;
  }
  return grupos.bairros;
}

export function bairroLayer(id) {
  return bairroPorId.get(Number(id));
}

async function carregarAreas() {
  const nivel = $('sel-nivel-area').value;
  const fc = await api.get('/api/camadas/areas', { nivel });
  grupos.areas.clearLayers();
  grupos.areas.addData(fc);
}

async function carregarUnidades() {
  if (unidadesCarregadas) return;
  const fc = await api.get('/api/camadas/unidades');
  grupos.unidades.addData(fc);
  unidadesCarregadas = true;
}

// ---------------------------------------------------------------- ocorrências

function popupOcorrencia(p) {
  const el = document.createElement('div');
  el.className = 'popup-ocorrencia';
  const opcoesStatus = Object.entries(STATUS_LABEL)
    .map(([v, rotulo]) => `<option value="${v}"${v === p.status ? ' selected' : ''}>${rotulo}</option>`)
    .join('');
  el.innerHTML = `
    <h4>${esc(p.tipo)} <small>#${esc(p.id)}</small></h4>
    <dl>
      <dt>Data</dt><dd>${esc(fmtData(p.data_hora))}</dd>
      <dt>Status</dt><dd>${esc(STATUS_LABEL[p.status] || p.status)}</dd>
      <dt>Bairro</dt><dd>${esc(p.bairro || '—')}</dd>
      <dt>Município</dt><dd>${esc(p.municipio || '—')}</dd>
      <dt>Setor</dt><dd>${esc(p.setor || '—')}</dd>
      <dt>Unidade</dt><dd>${esc(p.unidade || '—')}</dd>
      <dt>Gravidade</dt><dd>${esc(p.gravidade)}</dd>
    </dl>
    ${p.descricao ? `<p class="desc">${esc(p.descricao)}</p>` : ''}
    <div class="acoes">
      <button type="button" class="btn btn-sm" data-act="prox">Unidade mais próxima</button>
      <div class="linha">
        <select data-role="status" aria-label="Novo status">${opcoesStatus}</select>
        <button type="button" class="btn btn-sm" data-act="status">Alterar status</button>
      </div>
      <button type="button" class="btn btn-sm" data-act="mover">Mover ponto</button>
      <button type="button" class="btn btn-sm btn-perigo" data-act="excluir">Excluir</button>
    </div>`;

  el.querySelector('[data-act="prox"]').addEventListener('click', () => {
    state.hooks.unidadeProxima?.(p.id);
  });

  el.querySelector('[data-act="status"]').addEventListener('click', seguro(async () => {
    const novo = el.querySelector('[data-role="status"]').value;
    await api.patch(`/api/ocorrencias/${p.id}`, { status: novo });
    toast(`Status da ocorrência #${p.id} alterado.`, 'ok');
    await state.hooks.dataChanged?.();
  }));

  el.querySelector('[data-act="mover"]').addEventListener('click', () => {
    mapa.closePopup();
    armClick(
      seguro(async (ll) => {
        await api.patch(`/api/ocorrencias/${p.id}`, { lat: ll.lat, lon: ll.lng });
        toast(`Ocorrência #${p.id} movida.`, 'ok');
        await state.hooks.dataChanged?.();
      }),
      `Clique no mapa para a nova posição da ocorrência #${p.id}`,
    );
  });

  el.querySelector('[data-act="excluir"]').addEventListener('click', seguro(async () => {
    if (!window.confirm(`Excluir a ocorrência #${p.id}?`)) return;
    await api.del(`/api/ocorrencias/${p.id}`);
    toast(`Ocorrência #${p.id} excluída.`, 'ok');
    await state.hooks.dataChanged?.();
  }));

  return el;
}

function criarMarcadorOcorrencia(f) {
  const p = f.properties;
  const [lon, lat] = f.geometry.coordinates;
  const gravidade = Math.min(5, Math.max(1, Number(p.gravidade) || 1));
  const raio = 4 + (gravidade - 1) * 1.25; // 4..9
  const marcador = L.circleMarker([lat, lon], {
    radius: raio,
    fillColor: p.cor,
    color: '#ffffff',
    weight: 1,
    fillOpacity: 0.9,
  });
  marcador.bindPopup(() => popupOcorrencia(p));
  return marcador;
}

// Recarrega ocorrências com os filtros atuais. Retorna a quantidade exibida.
export async function recarregarOcorrencias() {
  const fc = await api.get('/api/ocorrencias', filtrosQuery({ limite: 10000 }));
  state.ocorrencias = fc.features;
  grupos.ocorrencias.clearLayers();
  grupos.ocorrencias.addLayers(fc.features.map(criarMarcadorOcorrencia));
  setContador(fc.features.length);
  atualizarHeat();
  return fc.features.length;
}

export function atualizarHeat() {
  if (heat) {
    mapa.removeLayer(heat);
    heat = null;
  }
  if (!$('chk-heatmap').checked) return;
  const pontos = state.ocorrencias.map((f) => {
    const [lon, lat] = f.geometry.coordinates;
    return [lat, lon, Math.min(1, (Number(f.properties.gravidade) || 1) / 5)];
  });
  // Heatmap (leaflet.heat): intensidade = gravidade / 5
  heat = L.heatLayer(pontos, { radius: 22, blur: 18, maxZoom: 13 }).addTo(mapa);
}

// ---------------------------------------------------------------- coroplético

// Quantis (decis de 6 classes) sem cortes repetidos.
function quantis(valores, n) {
  const v = valores.filter(Number.isFinite).sort((a, b) => a - b);
  if (!v.length) return [];
  const posicao = (p) => {
    const i = (v.length - 1) * p;
    const lo = Math.floor(i);
    const hi = Math.ceil(i);
    return v[lo] + (v[hi] - v[lo]) * (i - lo);
  };
  const cortes = [];
  for (let k = 1; k < n; k++) {
    const q = posicao(k / n);
    if (!cortes.length || q > cortes[cortes.length - 1]) cortes.push(q);
  }
  return cortes;
}

function classeDe(v) {
  return coroCfg.cortes.filter((t) => v > t).length;
}

function corDaClasse(k) {
  const total = coroCfg.cortes.length + 1;
  if (total === 1) return RAMPA[RAMPA.length - 1];
  return RAMPA[Math.round((k * (RAMPA.length - 1)) / (total - 1))];
}

function renderLegendaCoro() {
  const el = $('legenda-coro');
  if (!el) return;
  const total = coroCfg.cortes.length + 1;
  const rotulo = coroCfg.campo === 'por_km2' ? 'Ocorrências por km²' : 'Total de ocorrências';
  const linhas = [];
  for (let k = 0; k < total; k++) {
    const lo = k === 0 ? coroCfg.min : coroCfg.cortes[k - 1];
    const hi = k < coroCfg.cortes.length ? coroCfg.cortes[k] : coroCfg.max;
    linhas.push(
      `<div class="legenda-item"><span class="escala-cor" style="background:${corDaClasse(k)}"></span>` +
      `${fmtNum(lo)} – ${fmtNum(hi)}</div>`,
    );
  }
  el.innerHTML = `<div class="legenda-grupo"><b>Coroplético: ${esc(rotulo)}</b>${linhas.join('')}</div>`;
  el.hidden = false;
}

export async function atualizarCoropletico() {
  const legenda = $('legenda-coro');
  grupos.coropletico.clearLayers();
  mapa.removeLayer(grupos.coropletico);
  if (!$('chk-coropletico').checked) {
    if (legenda) legenda.hidden = true;
    return;
  }
  const campo = document.querySelector('input[name="coro-metrica"]:checked').value;
  const fc = await api.get('/api/consultas/coropletico', filtrosQuery());
  const valores = fc.features.map((f) => Number(f.properties[campo]) || 0);
  coroCfg = {
    campo,
    cortes: quantis(valores, 6),
    min: valores.length ? Math.min(...valores) : 0,
    max: valores.length ? Math.max(...valores) : 0,
  };
  grupos.coropletico.addData(fc);
  grupos.coropletico.addTo(mapa);
  renderLegendaCoro();
}

// ---------------------------------------------------------------- checkboxes

export function bindCamadas() {
  const liga = (id, fn) => $(id).addEventListener('change', seguro((e) => fn(e.target.checked)));

  liga('chk-municipios', async (on) => {
    if (on) await carregarMunicipios();
    alternar(grupos.municipios, on);
  });
  liga('chk-bairros', async (on) => {
    if (on) await ensureBairros();
    alternar(grupos.bairros, on);
  });
  liga('chk-areas', async (on) => {
    if (on) await carregarAreas();
    alternar(grupos.areas, on);
  });
  liga('chk-unidades', async (on) => {
    if (on) await carregarUnidades();
    alternar(grupos.unidades, on);
  });
  liga('chk-ocorrencias', (on) => alternar(grupos.ocorrencias, on));
  liga('chk-heatmap', () => atualizarHeat());
  liga('chk-coropletico', () => atualizarCoropletico());

  $('sel-nivel-area').addEventListener('change', seguro(async () => {
    if ($('chk-areas').checked) await carregarAreas();
  }));
  document.querySelectorAll('input[name="coro-metrica"]').forEach((r) =>
    r.addEventListener('change', seguro(() => atualizarCoropletico())),
  );

  // Liga as camadas marcadas por padrão.
  document.querySelectorAll('#painel input[type="checkbox"]').forEach((c) => {
    if (c.checked) c.dispatchEvent(new Event('change'));
  });
}

// ---------------------------------------------------------------- legenda

export function criarLegenda(map, tipos) {
  const ctrl = L.control({ position: 'bottomright' });
  ctrl.onAdd = () => {
    const div = L.DomUtil.create('div', 'legenda');
    div.innerHTML = `
      <div class="legenda-titulo">Legenda</div>
      <div class="legenda-grupo"><b>Ocorrências</b>
        ${tipos.map((t) => `<div class="legenda-item"><span class="bolinha" style="background:${esc(t.cor)}"></span>${esc(t.nome)}</div>`).join('')}
      </div>
      <div class="legenda-grupo"><b>Unidades policiais</b>
        <div class="legenda-item"><span class="simbolo-unidade" style="width:18px;height:18px"></span>Batalhão</div>
        <div class="legenda-item"><span class="simbolo-unidade" style="width:14px;height:14px"></span>Delegacia</div>
        <div class="legenda-item"><span class="simbolo-unidade" style="width:10px;height:10px"></span>Posto</div>
      </div>
      <div class="legenda-grupo"><b>Áreas policiais</b>
        ${Object.entries(COR_NIVEL).map(([nivel, cor]) =>
          `<div class="legenda-item"><span class="quadrado" style="border-color:${cor};background:${cor}33"></span>${esc(nivel)}</div>`).join('')}
      </div>
      <div class="legenda-grupo"><b>Bairros</b>
        <div class="legenda-item"><span class="linha-bairro"></span>Contorno (tracejado = sintético)</div>
      </div>
      <div id="legenda-coro" class="legenda-grupo" hidden></div>`;
    L.DomEvent.disableClickPropagation(div);
    L.DomEvent.disableScrollPropagation(div);
    return div;
  };
  ctrl.addTo(map);
}
