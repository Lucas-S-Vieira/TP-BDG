// Ponto de entrada: monta o mapa, o painel e liga os módulos.
import { api } from './api.js';
import { state, disarmClick } from './state.js';
import { showError } from './ui.js';
import * as layers from './layers.js';
import * as filters from './filters.js';
import * as queries from './queries.js';
import * as forms from './forms.js';
import * as stats from './stats.js';

const $ = (id) => document.getElementById(id);

function iniciarMapa() {
  const map = L.map('mapa', { center: [-19.92, -43.94], zoom: 10 });
  state.map = map;

  const osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; OpenStreetMap contributors',
  });
  const hot = L.tileLayer('https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png', {
    subdomains: 'ab',
    maxZoom: 19,
    attribution: '&copy; OpenStreetMap contributors, estilo Humanitarian OSM Team, tiles OpenStreetMap France',
  });
  osm.addTo(map);
  L.control.layers({ 'OpenStreetMap': osm, 'OSM Humanitário': hot }, null, { position: 'topright' }).addTo(map);
  L.control.scale({ metric: true, imperial: false, position: 'bottomleft' }).addTo(map);

  // Dispatcher único de cliques: executa o modo ativo (raio, mover, registrar...).
  map.on('click', (e) => {
    const handler = state.clickHandler;
    if (handler) {
      disarmClick();
      handler(e.latlng);
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') disarmClick();
  });

  return map;
}

function iniciarPainel(map) {
  const painel = $('painel');
  const estreita = window.matchMedia('(max-width: 800px)');
  if (estreita.matches) painel.classList.add('recolhido');

  $('btn-painel').addEventListener('click', () => {
    painel.classList.toggle('recolhido');
    setTimeout(() => map.invalidateSize(), 280);
  });
  painel.addEventListener('transitionend', () => map.invalidateSize());
}

function iniciarAbas() {
  document.querySelectorAll('.aba').forEach((botao) => {
    botao.addEventListener('click', () => {
      const alvo = botao.dataset.aba;
      document.querySelectorAll('.aba').forEach((b) => {
        b.classList.toggle('ativa', b === botao);
        b.setAttribute('aria-selected', String(b === botao));
      });
      document.querySelectorAll('.aba-conteudo').forEach((s) => {
        s.hidden = s.dataset.aba !== alvo;
      });
      if (alvo === 'estatisticas') stats.atualizar().catch(showError);
    });
  });
}

async function init() {
  const map = iniciarMapa();

  layers.initLayers(map);
  queries.initQueries(map);
  forms.initForms(map);
  state.hooks.dataChanged = () => filters.aplicarFiltros();

  iniciarPainel(map);
  iniciarAbas();

  try {
    const [tipos, municipios] = await Promise.all([api.get('/api/tipos'), api.get('/api/municipios')]);
    state.tipos = tipos;
    state.municipios = municipios;
  } catch (e) {
    showError(e);
  }

  filters.initFiltros();
  forms.preencherTipos();
  layers.criarLegenda(map, state.tipos);
  layers.bindCamadas();

  await filters.aplicarFiltros();
}

window.addEventListener('unhandledrejection', (e) => showError(e.reason));

init().catch(showError);
