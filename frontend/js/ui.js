// Utilidades de interface: escape, formatação, toasts e tratamento de erro.

export function esc(valor) {
  return String(valor ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

export function fmtNum(n, casas = 2) {
  const v = Number(n ?? 0);
  return Number.isFinite(v)
    ? v.toLocaleString('pt-BR', { maximumFractionDigits: casas })
    : '—';
}

export function fmtData(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('pt-BR', {
    day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
    timeZone: 'America/Sao_Paulo',
  });
}

export function fmtDistancia(m) {
  if (m === null || m === undefined || m === '') return '—';
  const v = Number(m);
  return v >= 1000 ? `${fmtNum(v / 1000)} km` : `${fmtNum(Math.round(v), 0)} m`;
}

export const STATUS_LABEL = {
  aberta: 'Aberta',
  em_atendimento: 'Em atendimento',
  encerrada: 'Encerrada',
};

export function toast(mensagem, tipo = 'info', duracao = 4500) {
  const area = document.getElementById('toasts');
  if (!area) return;
  const el = document.createElement('div');
  el.className = `toast toast-${tipo}`;
  el.textContent = mensagem;
  area.appendChild(el);
  setTimeout(() => el.remove(), duracao);
}

export function showError(erro) {
  console.error(erro);
  toast(erro?.message || String(erro), 'erro', 6000);
}

// Envolve um handler assíncrono: erros viram toast vermelho.
export function seguro(fn) {
  return (...args) => Promise.resolve().then(() => fn(...args)).catch(showError);
}

export function setContador(n) {
  const texto = `${Number(n).toLocaleString('pt-BR')} ocorrências exibidas`;
  document.querySelectorAll('[data-contador]').forEach((el) => {
    el.textContent = texto;
  });
}
