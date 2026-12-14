// Wrapper de fetch para a API (mesma origem, base relativa '').
import { state } from './state.js';

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

let pendentes = 0;
function atualizarSpinner(delta) {
  pendentes = Math.max(0, pendentes + delta);
  const el = document.getElementById('spinner');
  if (el) el.hidden = pendentes === 0;
}

// Monta query string. Arrays viram parâmetros repetidos (?tipo=1&tipo=2).
// Valores null/undefined/'' são omitidos; 0 é mantido.
export function buildQuery(params = {}) {
  const sp = new URLSearchParams();
  for (const [chave, valor] of Object.entries(params)) {
    if (valor === null || valor === undefined || valor === '') continue;
    if (Array.isArray(valor)) {
      for (const item of valor) {
        if (item !== null && item !== undefined && item !== '') sp.append(chave, String(item));
      }
    } else {
      sp.append(chave, String(valor));
    }
  }
  return sp.toString();
}

// A API aceita data/hora ISO. Para "até <dia>", usamos o fim do dia.
function fimDoDia(dataIso) {
  return dataIso ? `${dataIso}T23:59:59` : '';
}

// Parâmetros de query a partir dos filtros atuais (GET).
export function filtrosQuery(extra = {}) {
  const f = state.filters;
  return {
    tipo: f.tipo,
    status: f.status,
    de: f.de,
    ate: fimDoDia(f.ate),
    hora_de: f.hora_de,
    hora_ate: f.hora_ate,
    municipio_id: f.municipio_id,
    ...extra,
  };
}

// Mesmos filtros como corpo JSON (POST /api/consultas/poligono).
export function filtrosBody(extra = {}) {
  const f = state.filters;
  const corpo = {};
  if (f.tipo.length) corpo.tipo = f.tipo;
  if (f.status.length) corpo.status = f.status;
  if (f.de) corpo.de = f.de;
  if (f.ate) corpo.ate = fimDoDia(f.ate);
  if (f.hora_de !== '') corpo.hora_de = f.hora_de;
  if (f.hora_ate !== '') corpo.hora_ate = f.hora_ate;
  if (f.municipio_id !== '') corpo.municipio_id = f.municipio_id;
  return { ...corpo, ...extra };
}

async function extrairDetalhe(res) {
  try {
    const json = await res.json();
    const d = json?.detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) return d.map((x) => x.msg ?? JSON.stringify(x)).join('; ');
    if (d) return JSON.stringify(d);
  } catch {
    // corpo não é JSON
  }
  return `Erro HTTP ${res.status}${res.statusText ? ` (${res.statusText})` : ''}`;
}

async function request(metodo, caminho, { query, body, form } = {}) {
  const qs = query ? buildQuery(query) : '';
  const url = qs ? `${caminho}?${qs}` : caminho;
  const opts = { method: metodo, headers: {} };
  if (form) {
    opts.body = form; // o navegador define o Content-Type multipart
  } else if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }

  atualizarSpinner(1);
  let res;
  try {
    res = await fetch(url, opts);
  } catch (e) {
    atualizarSpinner(-1);
    throw new ApiError('Não foi possível conectar à API.', 0);
  }
  try {
    if (!res.ok) throw new ApiError(await extrairDetalhe(res), res.status);
    if (res.status === 204) return null;
    return await res.json();
  } finally {
    atualizarSpinner(-1);
  }
}

export const api = {
  get: (caminho, query) => request('GET', caminho, { query }),
  post: (caminho, body) => request('POST', caminho, { body }),
  patch: (caminho, body) => request('PATCH', caminho, { body }),
  del: (caminho) => request('DELETE', caminho),
  upload: (caminho, form) => request('POST', caminho, { form }),
};
