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

// 早期 PDF 折行造成的属地残片，前端展示与筛选时归一化为完整名称
const REGION_ALIASES = {
  '族自治': '广西壮族自治区',
  '吾尔自': '新疆维吾尔自治区',
};

const EXCEL_FILENAME = '生成式AI备案信息.xlsx';

let filings = [];
let subsidies = [];
let filtered = [];
let currentPage = 1;
let pageSize = 10;

function normalizeRegion(raw) {
  const s = String(raw || '').trim();
  return REGION_ALIASES[s] || s;
}

async function loadData() {
  const [f, s] = await Promise.all([
    fetch('data/filings.json').then(r => r.json()).catch(() => []),
    fetch('data/subsidies.json').then(r => r.json()).catch(() => []),
  ]);
  filings = f;
  subsidies = s;

  document.getElementById('total-count').textContent = filings.length.toLocaleString();
  document.getElementById('batch-count').textContent =
    new Set(filings.map(x => x.batch).filter(Boolean)).size;
  document.getElementById('data-date').textContent =
    filings.map(x => x.filing_date).filter(Boolean).sort().pop() || '—';

  buildRegionOptions();
  document.getElementById('download-excel').href =
    'data/excel/' + encodeURIComponent(EXCEL_FILENAME);
  renderSubsidyTable();
  applyFilter();
}

function buildRegionOptions() {
  const counts = new Map();
  filings.forEach(r => {
    const k = normalizeRegion(r.region);
    if (k) counts.set(k, (counts.get(k) || 0) + 1);
  });
  const entries = [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh'));
  document.getElementById('q-region').innerHTML =
    '<option value="">全部属地（' + filings.length + '）</option>' +
    entries.map(([k, n]) =>
      `<option value="${escapeHtml(k)}">${escapeHtml(k)} (${n})</option>`).join('');
}

function getQuery() {
  return {
    keyword: document.getElementById('q-keyword').value.trim().toLowerCase(),
    region: document.getElementById('q-region').value,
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
    if (q.region && normalizeRegion(r.region) !== q.region) return false;
    if (q.type && r.type !== q.type) return false;
    return true;
  });
  currentPage = 1;
  render();
}

function subsidyMatches(region) {
  const key = normalizeRegion(region).replace(/[省市自治区]/g, '').slice(0, 2);
  const cities = SUBSIDY_REGION_MAP[key] || [];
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
  const matches = subsidyMatches(r.region);
  const subsidyHtml = matches.length
    ? `<div class="subsidy-hit">💰 可能符合 ${matches.length} 项地方补贴政策</div>`
    : '';

  return `
    <div class="row">
      <div class="row-main">
        <div class="row-title">${escapeHtml(r.model || '（未命名模型）')} <span class="badge badge-${r.type || 'filing'}">${typeLabel}</span></div>
        <div class="row-meta">
          <span>属地：${escapeHtml(normalizeRegion(r.region) || '—')}</span>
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

function renderTop10() {
  const counts = new Map();
  filtered.forEach(r => {
    const u = (r.unit || '').trim();
    if (u) counts.set(u, (counts.get(u) || 0) + 1);
  });
  const top = [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh'))
    .slice(0, 10);
  const max = top.length ? top[0][1] : 1;
  const el = document.getElementById('top10-list');
  if (!top.length) {
    el.innerHTML = '<div class="empty" style="padding:16px">当前筛选下暂无备案单位</div>';
    return;
  }
  el.innerHTML = top.map(([unit, n], i) => `
    <div class="top-item">
      <div class="top-rank ${i < 3 ? 'gold' : ''}">${i + 1}</div>
      <a class="top-unit" href="#" data-unit="${escapeHtml(unit)}" title="${escapeHtml(unit)}">${escapeHtml(unit)}</a>
      <div class="top-bar"><div class="top-bar-fill" style="width:${(n / max * 100).toFixed(1)}%"></div></div>
      <div class="top-count">${n}</div>
    </div>
  `).join('');
}

function render() {
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  if (currentPage > totalPages) currentPage = totalPages;
  const start = (currentPage - 1) * pageSize;
  const pageRows = filtered.slice(start, start + pageSize);
  const container = document.getElementById('results');
  document.getElementById('result-count').textContent = filtered.length.toLocaleString();

  if (!pageRows.length) {
    container.innerHTML = '<div class="empty">没有匹配的记录。试试调整筛选条件。</div>';
    document.getElementById('pagination').innerHTML = '';
    renderTop10();
    return;
  }
  container.innerHTML = pageRows.map(renderRow).join('');
  document.getElementById('pagination').innerHTML = `
    <button data-act="prev" ${currentPage <= 1 ? 'disabled' : ''}>上一页</button>
    <span>第 ${currentPage} / ${totalPages} 页</span>
    <button data-act="next" ${currentPage >= totalPages ? 'disabled' : ''}>下一页</button>
    <span>跳至</span>
    <input id="page-jump" type="number" min="1" max="${totalPages}" value="${currentPage}" aria-label="跳至页码">
    <span>页</span>
  `;
  renderTop10();
}

function gotoPage(p) {
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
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
      <a href="${escapeHtml(s.source || '#')}" target="_blank" rel="noopener">查看原文 ↗</a>
    </div>
  `).join('');
}

function switchTab(name) {
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab-panel').forEach(p =>
    p.classList.toggle('active', p.id === 'panel-' + name));
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('q-keyword').addEventListener('input', applyFilter);
  document.getElementById('q-region').addEventListener('change', applyFilter);
  document.getElementById('q-type').addEventListener('change', applyFilter);

  document.getElementById('page-size').addEventListener('change', e => {
    pageSize = Number(e.target.value) || 10;
    document.getElementById('page-size-hint').textContent =
      pageSize === 10 ? '默认 10 条' : `当前每页 ${pageSize} 条`;
    currentPage = 1;
    render();
  });

  document.getElementById('pagination').addEventListener('click', e => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    gotoPage(currentPage + (btn.dataset.act === 'next' ? 1 : -1));
  });
  document.getElementById('pagination').addEventListener('change', e => {
    if (e.target.id === 'page-jump') gotoPage(Number(e.target.value));
  });
  document.getElementById('pagination').addEventListener('keydown', e => {
    if (e.target.id === 'page-jump' && e.key === 'Enter') gotoPage(Number(e.target.value));
  });

  document.getElementById('top10-list').addEventListener('click', e => {
    const a = e.target.closest('.top-unit');
    if (!a) return;
    e.preventDefault();
    document.getElementById('q-keyword').value = a.dataset.unit;
    applyFilter();
    document.getElementById('panel-search').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  document.querySelectorAll('.tab').forEach(b =>
    b.addEventListener('click', () => switchTab(b.dataset.tab)));

  loadData();
});
