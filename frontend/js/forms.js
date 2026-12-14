// Aba Registrar: cadastro por clique no mapa e importação de CSV.
import { api } from './api.js';
import { state, armClick } from './state.js';
import { esc, toast, seguro } from './ui.js';

const $ = (id) => document.getElementById(id);
let mapa = null;
let marcador = null;
let posicao = null; // L.LatLng

export function initForms(map) {
  mapa = map;
  $('btn-posicionar').addEventListener('click', () =>
    armClick(seguro((ll) => posicionar(ll)), 'Clique no mapa para posicionar a ocorrência'));
  $('btn-registrar').addEventListener('click', seguro(() => salvar()));
  $('btn-importar').addEventListener('click', seguro(() => importarCsv()));
  $('link-modelo').addEventListener('click', (e) => {
    e.preventDefault();
    baixarModeloCsv();
  });
}

// Preenche o select de tipos e a data/hora padrão (agora, no horário local).
export function preencherTipos() {
  $('reg-tipo').innerHTML = state.tipos
    .map((t) => `<option value="${t.id}">${esc(t.nome)}</option>`)
    .join('');
  $('reg-data').value = agoraLocal();
}

function agoraLocal() {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16); // YYYY-MM-DDTHH:mm
}

function atualizarCoords(ll) {
  posicao = ll;
  $('reg-coords').textContent = `Posição: lat ${ll.lat.toFixed(5)}, lon ${ll.lng.toFixed(5)}`;
}

function posicionar(ll) {
  if (!marcador) {
    marcador = L.marker(ll, { draggable: true }).addTo(mapa);
    marcador.on('dragend', () => atualizarCoords(marcador.getLatLng()));
  } else {
    marcador.setLatLng(ll);
  }
  atualizarCoords(ll);
}

async function salvar() {
  const erroBox = $('reg-erro');
  erroBox.hidden = true;
  if (!posicao) {
    toast('Clique no mapa para posicionar a ocorrência antes de salvar.', 'aviso');
    return;
  }
  const dataLocal = $('reg-data').value;
  if (!dataLocal) {
    toast('Informe a data e a hora.', 'aviso');
    return;
  }
  // Horário de Brasília (America/Sao_Paulo, UTC-03:00 sem horário de verão desde 2019).
  const dataHora = (dataLocal.length === 16 ? `${dataLocal}:00` : dataLocal) + '-03:00';
  const corpo = {
    tipo_id: Number($('reg-tipo').value),
    data_hora: dataHora,
    status: $('reg-status').value,
    lat: posicao.lat,
    lon: posicao.lng,
  };
  const descricao = $('reg-descricao').value.trim();
  if (descricao) corpo.descricao = descricao;

  try {
    const feature = await api.post('/api/ocorrencias', corpo);
    const p = feature.properties;
    toast(`Ocorrência #${p.id} registrada — unidade responsável: ${p.unidade ?? '—'}`, 'ok', 6000);
    $('reg-descricao').value = '';
    await state.hooks.dataChanged?.();
  } catch (e) {
    // 422 = trigger rejeitou o ponto (fora da RMBH): mostrar a mensagem do servidor em destaque.
    if (e.status === 422) {
      erroBox.textContent = e.message;
      erroBox.hidden = false;
    } else {
      throw e;
    }
  }
}

async function importarCsv() {
  const arquivo = $('csv-arquivo').files[0];
  if (!arquivo) {
    toast('Selecione um arquivo CSV.', 'aviso');
    return;
  }
  const form = new FormData();
  form.append('arquivo', arquivo, arquivo.name);
  const r = await api.upload('/api/ocorrencias/importar', form);

  $('csv-resumo').innerHTML =
    `<p><b>${r.inseridas}</b> ocorrência(s) inserida(s); <b>${r.rejeitadas.length}</b> rejeitada(s).</p>`;
  const tbody = $('csv-rejeitadas').querySelector('tbody');
  tbody.innerHTML = r.rejeitadas
    .map((x) => `<tr><td>${esc(x.linha)}</td><td>${esc(x.motivo)}</td></tr>`)
    .join('');
  $('csv-rejeitadas-wrap').hidden = r.rejeitadas.length === 0;
  if (r.inseridas > 0) await state.hooks.dataChanged?.();
}

function baixarModeloCsv() {
  const conteudo =
    'lat,lon,tipo,data_hora,descricao\n' +
    '-19.9245,-43.9352,Furto,2026-05-01T14:30:00,Exemplo dentro de BH\n' +
    '-22.90,-43.20,Furto,2026-05-01T14:30:00,Exemplo fora da RMBH\n';
  const blob = new Blob([conteudo], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'modelo_ocorrencias.csv';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
