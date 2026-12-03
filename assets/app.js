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
  '宁波': ['宁波高新区'], '浙江': ['宁波高新区'],
  '上海': [], '北京': [],
};

// 早期 PDF 折行造成的属地残片，前端展示与筛选时归一化为完整名称
const REGION_ALIASES = {
  '族自治': '广西壮族自治区',
  '吾尔自': '新疆维吾尔自治区',
};

const EXCEL_FILENAME = '生成式AI备案信息.xlsx';

// 与官方公告 Excel 的 5 张工作表一一对应
const TYPE_DEFS = [
  { key: '', name: '全部类型', color: '#185fa5' },
  { key: 'filing', name: '已备案信息', color: '#185fa5' },
  { key: 'registration', name: '已登记信息', color: '#0f6e56' },
  { key: 'mobile', name: '手机端侧备案', color: '#7c3aed' },
  { key: 'persona', name: '拟人化互动', color: '#db2777' },
  { key: 'change', name: '备案变更', color: '#ba7517' },
];
const TYPE_LABEL = {
  filing: '备案', registration: '登记', change: '变更',
  mobile: '手机端侧', persona: '拟人化互动',
};

const STATUS_RANK = { soon: 0, active: 1, unknown: 2, expired: 3 };
const STATUS_CHIP = {
  active: ['现行有效', 'ss-active'],
  soon: ['半年内到期', 'ss-soon'],
  expired: ['已过期 / 已截止', 'ss-expired'],
  unknown: ['以申报通知为准', 'ss-unknown'],
};

let filings = [];
let subsidies = [];
let filtered = [];
let currentPage = 1;
let pageSize = 10;
let currentType = '';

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
  // 默认按备案时间倒序，最新的排在最前
  filings.sort((a, b) => String(b.filing_date || '').localeCompare(String(a.filing_date || '')));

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
  };
}

// 不含「类型」条件的筛选结果，用于统计各类型分布
function baseFiltered() {
  const q = getQuery();
  return filings.filter(r => {
    if (q.keyword) {
      const hay = `${r.model || ''} ${r.unit || ''} ${r.filing_no || ''}`.toLowerCase();
      if (!hay.includes(q.keyword)) return false;
    }
    if (q.region && normalizeRegion(r.region) !== q.region) return false;
    return true;
  });
}

function renderTypeSwitch() {
  const el = document.getElementById('type-switch');
  const base = baseFiltered();
  const total = base.length || 1;
  const counts = new Map();
  base.forEach(r => counts.set(r.type || '', (counts.get(r.type || '') || 0) + 1));

  // 按钮只创建一次，之后仅更新数字与选中态：避免整块 DOM 重建导致焦点丢失
  if (!el.children.length) {
    el.innerHTML = TYPE_DEFS.map(d => `
      <button class="type-btn" data-type="${d.key}">
        <span class="type-name">${escapeHtml(d.name)}</span>
        <span class="type-num" style="color:${d.color}"></span>
        <span class="type-pct"></span>
        <span class="type-bar"><i style="background:${d.color}"></i></span>
      </button>
    `).join('');
  }
  [...el.children].forEach((btn, i) => {
    const d = TYPE_DEFS[i];
    const n = d.key ? (counts.get(d.key) || 0) : base.length;
    const pct = (n / total * 100).toFixed(1);
    btn.classList.toggle('active', currentType === d.key);
    btn.title = `${d.name}：${n} 条`;
    btn.querySelector('.type-num').textContent = n.toLocaleString();
    btn.querySelector('.type-pct').textContent = `占 ${pct}%`;
    btn.querySelector('.type-bar i').style.width = pct + '%';
  });
}

function applyFilter() {
  filtered = baseFiltered().filter(r => !currentType || r.type === currentType);
  currentPage = 1;
  renderTypeSwitch();
  render();
}

function subsidyMatches(region) {
  const key = normalizeRegion(region).replace(/[省市自治区]/g, '').slice(0, 2);
  const cities = SUBSIDY_REGION_MAP[key] || [];
  if (!cities.length) return [];
  return subsidies.filter(s => cities.some(c => (s.city || '').includes(c)));
}

function parseYmd(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || '').trim());
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

// 依据政策原文的有效期 / 申报窗口计算状态，供卡片与检索结果共用
function subsidyStatus(s) {
  const from = parseYmd(s.valid_from);
  const until = parseYmd(s.valid_until);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const isWindow = s.valid_kind === 'window';
  const kicker = isWindow ? '本批申报截止' : '政策有效期至';

  if (!until) {
    return { kind: 'unknown', kicker: '无固定有效期', date: '以当年申报通知为准',
             label: '窗口以当年通知为准', days: null, progress: 0 };
  }
  const days = Math.round((until - today) / 86400000);
  const total = from ? Math.round((until - from) / 86400000) : 0;
  const elapsed = from ? Math.round((today - from) / 86400000) : 0;
  const progress = total > 0 ? Math.max(0, Math.min(100, elapsed / total * 100)) : 0;
  const date = until.getFullYear() + '-' +
    String(until.getMonth() + 1).padStart(2, '0') + '-' +
    String(until.getDate()).padStart(2, '0');

  if (days < 0) {
    return { kind: 'expired', kicker, date,
             label: isWindow ? '申报窗口已截止' : '政策已过期', days, progress: 100 };
  }
  if (days <= 180) {
    return { kind: 'soon', kicker, date, label: `即将到期 · 仅剩 ${days} 天`, days, progress };
  }
  return { kind: 'active', kicker, date, label: `现行有效 · 剩余 ${days} 天`, days, progress };
}

function safeUrl(u) {
  const s = String(u || '').trim();
  return /^https?:\/\//i.test(s) ? s : '#';
}

function renderRow(r) {
  const q = r.unit || '';
  const links = PLATFORMS.map(p =>
    `<a class="platform-link" href="${p.build(q)}" target="_blank" rel="noopener">${p.name} ↗</a>`
  ).join('');
  const typeLabel = TYPE_LABEL[r.type] || r.type || '—';
  const matches = subsidyMatches(r.region);
  const active = matches.filter(s => subsidyStatus(s).kind !== 'expired');
  const closed = matches.length - active.length;
  let subsidyHtml = '';
  if (active.length) {
    subsidyHtml = `<div class="subsidy-hit">可能符合 <a href="#" data-goto="subsidy">${active.length} 项现行补贴政策</a>` +
      (closed ? ` · 另有 ${closed} 项申报窗口已截止` : '') + '</div>';
  } else if (closed) {
    subsidyHtml = `<div class="subsidy-hit">另有 ${closed} 项地方补贴申报窗口已截止，<a href="#" data-goto="subsidy">查看政策与有效期</a></div>`;
  }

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
  const summary = document.getElementById('subsidy-summary');
  if (!subsidies.length) {
    el.innerHTML = '<div class="empty">暂无补贴政策数据</div>';
    summary.innerHTML = '';
    return;
  }

  const items = subsidies.map((s, i) => ({ s, i, st: subsidyStatus(s) }));
  items.sort((a, b) => {
    const ra = STATUS_RANK[a.st.kind], rb = STATUS_RANK[b.st.kind];
    if (ra !== rb) return ra - rb;
    if (a.st.days !== null && b.st.days !== null) return a.st.days - b.st.days;
    return a.i - b.i;
  });

  const counts = { active: 0, soon: 0, expired: 0, unknown: 0 };
  items.forEach(x => counts[x.st.kind]++);
  const chips = ['active', 'soon', 'expired', 'unknown']
    .filter(k => counts[k])
    .map(k => `<span class="ss-chip ${STATUS_CHIP[k][1]}">${STATUS_CHIP[k][0]} ${counts[k]}</span>`)
    .join('');
  summary.innerHTML = `<strong>共 ${items.length} 项政策</strong>${chips}` +
    `<span class="subsidy-sort-hint">有效期依据官方原文 · 按到期日由近到远排序</span>`;

  el.innerHTML = items.map(({ s, st }) => {
    const extras = (s.extra_links || []).map(x =>
      `<a href="${escapeHtml(safeUrl(x.url))}" target="_blank" rel="noopener">${escapeHtml(x.label)} ↗</a>`
    ).join('');
    const docLine = s.doc_no ? `<span class="subsidy-docno">${escapeHtml(s.doc_no)}</span>` : '';
    return `
      <div class="subsidy-card status-${st.kind}">
        <div class="validity">
          <div class="validity-top">
            <div>
              <div class="validity-kicker">${escapeHtml(st.kicker)}</div>
              <div class="validity-date">${escapeHtml(st.date)}</div>
            </div>
            <span class="validity-badge">${escapeHtml(st.label)}</span>
          </div>
          <div class="validity-progress" title="政策期已过 ${st.progress.toFixed(0)}%"><i style="width:${st.progress.toFixed(1)}%"></i></div>
          <div class="validity-note">${escapeHtml(s.valid_note || '')}</div>
        </div>
        <div class="subsidy-body">
          <div class="subsidy-head"><span class="subsidy-city">${escapeHtml(s.city || '')}</span>${docLine}</div>
          <div class="subsidy-name">${escapeHtml(s.name || '')}</div>
          <div class="subsidy-amount">${escapeHtml(s.amount || '')}</div>
          <div class="subsidy-cond">${escapeHtml(s.condition || '')}</div>
          <div class="subsidy-source">
            <div class="subsidy-issuer">发布机构：${escapeHtml(s.issuer || '—')}</div>
            <a class="primary" href="${escapeHtml(safeUrl(s.source))}" target="_blank" rel="noopener">官方原文：${escapeHtml(s.doc_title || s.name || '')} ↗</a>
            <div class="subsidy-issuer" style="margin-top:4px">来源页面：${escapeHtml(s.source_label || '政府官网政策文件页')}</div>
            ${extras}
          </div>
        </div>
      </div>
    `;
  }).join('');
}

function switchTab(name) {
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab-panel').forEach(p =>
    p.classList.toggle('active', p.id === 'panel-' + name));
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('q-keyword').addEventListener('input', applyFilter);
  document.getElementById('q-region').addEventListener('change', applyFilter);
  document.getElementById('type-switch').addEventListener('click', e => {
    const btn = e.target.closest('.type-btn');
    if (!btn) return;
    currentType = btn.dataset.type;
    applyFilter();
  });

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

  // 结果行里的补贴提示可一键切到补贴 Tab
  document.addEventListener('click', e => {
    const a = e.target.closest('[data-goto]');
    if (!a) return;
    e.preventDefault();
    switchTab(a.dataset.goto);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });

  document.querySelectorAll('.tab').forEach(b =>
    b.addEventListener('click', () => switchTab(b.dataset.tab)));

  loadData();
});
