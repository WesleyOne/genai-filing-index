/* AI 备案数据工具 · 前端逻辑（纯静态，无依赖） */

const PLATFORMS = [
  { name: '企查查', build: (q) => `https://www.qcc.com/web/search?key=${encodeURIComponent(q)}` },
  { name: '天眼查', build: (q) => `https://www.tianyancha.com/search?key=${encodeURIComponent(q)}` },
  { name: '爱企查', build: (q) => `https://aiqicha.baidu.com/s?q=${encodeURIComponent(q)}` },
  { name: '启信宝', build: (q) => `https://www.qixin.com/search?key=${encodeURIComponent(q)}` },
];

// 属地 → 可匹配补贴的城市（基于已知地方政策）
const SUBSIDY_REGION_MAP = {
  '广州': ['广州海珠'], '广东': ['广州海珠', '珠海'],
  '福州': ['福州'], '福建': ['福州'],
  '宁波': ['宁波'], '浙江': ['宁波'],
  '上海': [], '北京': [],
};

let filings = [];
let subsidies = [];
let filtered = [];
let currentPage = 1;
const PAGE_SIZE = 50;

async function loadData() {
  const [f, s] = await Promise.all([
    fetch('data/filings.json').then(r => r.json()).catch(() => []),
    fetch('data/subsidies.json').then(r => r.json()).catch(() => []),
  ]);
  filings = f;
  subsidies = s;
  document.getElementById('total-count').textContent = filings.length.toLocaleString();
  const batchCount = new Set(filings.map(x => x.batch).filter(Boolean)).size;
  document.getElementById('batch-count').textContent = batchCount;
  const maxDate = filings.map(x => x.filing_date).filter(Boolean).sort().pop();
  document.getElementById('data-date').textContent = maxDate || '—';
  applyFilter();
}

function getQuery() {
  return {
    keyword: document.getElementById('q-keyword').value.trim().toLowerCase(),
    region: document.getElementById('q-region').value.trim(),
    type: document.getElementById('q-type').value,
  };
}

function applyFilter() {
  const q = getQuery();
  filtered = filings.filter(r => {
    if (q.keyword) {
      const hay = `${r.model || ''} ${r.unit || ''} ${r.filing_no || ''}`.toLowerCase();
      if (!hay.includes(q.keyword)) return false;
    }
    if (q.region && !(r.region || '').includes(q.region)) return false;
    if (q.type && r.type !== q.type) return false;
    return true;
  });
  currentPage = 1;
  render();
}

function subsidyMatches(region) {
  const cities = SUBSIDY_REGION_MAP[region] || [];
  if (!cities.length) return [];
  return subsidies.filter(s => cities.some(c => (s.city || '').includes(c)));
}

function renderRow(r) {
  const q = r.unit || '';
  const links = PLATFORMS.map(p =>
    `<a class="platform-link" href="${p.build(q)}" target="_blank" rel="noopener">${p.name} ↗</a>`
  ).join('');
  const typeLabel = {
    filing: '备案', registration: '登记', change: '变更',
    mobile: '手机端侧', persona: '拟人化互动',
  }[r.type] || r.type || '—';
  const matches = subsidyMatches((r.region || '').replace(/[省市自治区]/g, '').slice(0, 2));
  const subsidyHtml = matches.length
    ? `<div class="subsidy-hit">💰 可能符合 ${matches.length} 项地方补贴政策</div>`
    : '';

  return `
    <div class="row">
      <div class="row-main">
        <div class="row-title">${escapeHtml(r.model || '（未命名模型）')} <span class="badge badge-${r.type || 'filing'}">${typeLabel}</span></div>
        <div class="row-meta">
          <span>属地：${escapeHtml(r.region || '—')}</span>
          <span>备案单位：${escapeHtml(r.unit || '—')}</span>
          <span>备案号：<code>${escapeHtml(r.filing_no || '—')}</code></span>
          <span>时间：${escapeHtml(r.filing_date || '—')}</span>
        </div>
        ${subsidyHtml}
      </div>
      <div class="row-links">${links}</div>
    </div>
  `;
}

function render() {
  const start = (currentPage - 1) * PAGE_SIZE;
  const pageRows = filtered.slice(start, start + PAGE_SIZE);
  const container = document.getElementById('results');
  document.getElementById('result-count').textContent = filtered.length.toLocaleString();

  if (!pageRows.length) {
    container.innerHTML = '<div class="empty">没有匹配的记录。试试调整筛选条件。</div>';
    return;
  }
  container.innerHTML = pageRows.map(renderRow).join('');

  const totalPages = Math.ceil(filtered.length / PAGE_SIZE);
  document.getElementById('pagination').innerHTML = `
    <button onclick="gotoPage(${currentPage - 1})" ${currentPage <= 1 ? 'disabled' : ''}>上一页</button>
    <span>第 ${currentPage} / ${totalPages} 页</span>
    <button onclick="gotoPage(${currentPage + 1})" ${currentPage >= totalPages ? 'disabled' : ''}>下一页</button>
  `;
}

function gotoPage(p) {
  const totalPages = Math.ceil(filtered.length / PAGE_SIZE);
  if (p < 1 || p > totalPages) return;
  currentPage = p;
  render();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

function renderSubsidyTable() {
  const el = document.getElementById('subsidy-list');
  if (!subsidies.length) {
    el.innerHTML = '<div class="empty">暂无补贴政策数据</div>';
    return;
  }
  el.innerHTML = subsidies.map(s => `
    <div class="subsidy-card">
      <div class="subsidy-city">${escapeHtml(s.city || '')}</div>
      <div class="subsidy-name">${escapeHtml(s.name || '')}</div>
      <div class="subsidy-amount">${escapeHtml(s.amount || '')}</div>
      <div class="subsidy-cond">${escapeHtml(s.condition || '')}</div>
      <a href="${s.source || '#'}" target="_blank" rel="noopener">查看原文 ↗</a>
    </div>
  `).join('');
}

document.addEventListener('DOMContentLoaded', () => {
  ['q-keyword', 'q-region', 'q-type'].forEach(id => {
    document.getElementById(id).addEventListener('input', applyFilter);
  });
  loadData().then(renderSubsidyTable);
});
