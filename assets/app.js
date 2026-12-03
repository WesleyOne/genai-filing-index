/* AI 备案数据工具 · 前端逻辑（纯静态，无依赖） */

const PLATFORMS = [
  { name: '企查查', build: (q) => `https://www.qcc.com/web/search?key=${encodeURIComponent(q)}` },
  { name: '天眼查', build: (q) => `https://www.tianyancha.com/search?key=${encodeURIComponent(q)}` },
  { name: '爱企查', build: (q) => `https://aiqicha.baidu.com/s?q=${encodeURIComponent(q)}` },
  { name: '启信宝', build: (q) => `https://www.qixin.com/search?key=${encodeURIComponent(q)}` },
];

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

const STATUS_RANK = { soon: 0, active: 1, ongoing: 2, unknown: 2, expired: 3 };
const STATUS_CHIP = {
  active: ['现行有效', 'ss-active'],
  soon: ['半年内到期', 'ss-soon'],
  expired: ['已过期 / 已截止', 'ss-expired'],
  ongoing: ['长期施行', 'ss-unknown'],
  unknown: ['以申报通知为准', 'ss-unknown'],
};

// 补贴按地区分组：浙江杭州专题置顶，其余单独一组
const SUBSIDY_GROUPS = [
  { key: 'all', label: '全部地区' },
  { key: '浙江杭州', label: '浙江 · 杭州专题' },
  { key: '其他地区', label: '其他地区' },
];

let filings = [];
let subsidies = [];
let filtered = [];
let currentPage = 1;
let pageSize = 10;
let currentType = '';
let subsidyGroup = 'all';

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
  // 选中「已备案 / 已登记」时，高亮对应的精简说明栏
  document.querySelectorAll('#type-explain .explain-col').forEach(col => {
    col.classList.toggle('active', col.dataset.explain === currentType);
  });
}

function applyFilter() {
  filtered = baseFiltered().filter(r => !currentType || r.type === currentType);
  currentPage = 1;
  renderTypeSwitch();
  render();
}

function parseYmd(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || '').trim());
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

function formatYmd(d) {
  return d.getFullYear() + '-' +
    String(d.getMonth() + 1).padStart(2, '0') + '-' +
    String(d.getDate()).padStart(2, '0');
}

// 依据政策原文的有效期 / 申报窗口计算状态，供补贴卡片使用
function subsidyStatus(s) {
  const from = parseYmd(s.valid_from);
  const until = parseYmd(s.valid_until);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const isWindow = s.valid_kind === 'window';
  const kicker = isWindow ? '本批申报截止' : '政策有效期至';

  if (!until) {
    // 无固定失效日：长期施行的政策显示施行起始日；申报窗口类提示等下一批通知
    if (isWindow || s.valid_kind === 'window') {
      return { kind: 'unknown', kicker: '本批申报截止', date: '以当年申报通知为准',
               label: '窗口以当年通知为准', days: null, progress: 0 };
    }
    return { kind: 'ongoing', kicker: '施行起始',
             date: from ? formatYmd(from) : '见政策原文',
             label: '长期施行 · 无固定失效日', days: null, progress: 0 };
  }
  const days = Math.round((until - today) / 86400000);
  const total = from ? Math.round((until - from) / 86400000) : 0;
  const elapsed = from ? Math.round((today - from) / 86400000) : 0;
  const progress = total > 0 ? Math.max(0, Math.min(100, elapsed / total * 100)) : 0;
  const date = formatYmd(until);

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

// 可点击的搜索链接：region 走属地下拉，keyword 走关键词框
function searchLink(value, mode, cls) {
  const v = String(value || '').trim();
  if (!v) return '—';
  return `<a class="meta-link${cls ? ' ' + cls : ''}" href="#" data-search="${mode}" ` +
    `data-value="${escapeHtml(v)}" title="点击搜索：${escapeHtml(v)}">${escapeHtml(v)}</a>`;
}

// 备案变更的单位形如「新公司(原为旧公司)」，拆成两个可独立搜索的公司名。
// 兼容全角/半角括号，并去掉尾部右括号。
function unitParts(unit) {
  const s = String(unit || '').trim();
  const i = s.indexOf('原为');
  if (i < 0) return [s];
  const left = s.slice(0, i).replace(/[\(（]\s*$/, '').trim();
  const right = s.slice(i + '原为'.length).replace(/[\)）]\s*$/, '').trim();
  return [left, right].filter(Boolean);
}

function unitHtml(unit) {
  const parts = unitParts(unit);
  if (parts.length < 2) return searchLink(parts[0], 'keyword');
  return searchLink(parts[0], 'keyword') +
    `<span class="unit-orig">（原为 ${searchLink(parts[1], 'keyword')}）</span>`;
}

function renderRow(r) {
  const q = r.unit || '';
  const links = PLATFORMS.map(p =>
    `<a class="platform-link" href="${p.build(q)}" target="_blank" rel="noopener">${p.name} ↗</a>`
  ).join('');
  const typeLabel = TYPE_LABEL[r.type] || r.type || '—';

  return `
    <div class="row">
      <div class="row-main">
        <div class="row-title">${escapeHtml(r.model || '（未命名模型）')} <span class="badge badge-${r.type || 'filing'}">${typeLabel}</span></div>
        <div class="row-meta">
          <span>属地：${searchLink(normalizeRegion(r.region), 'region')}</span>
          <span>备案单位：${unitHtml(r.unit)}</span>
          <span>备案号：${searchLink(r.filing_no, 'keyword', 'mono')}</span>
          <span>时间：${escapeHtml(r.filing_date || '—')}</span>
        </div>
      </div>
      <div class="row-links">${links}</div>
    </div>
  `;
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
    <span class="page-size-wrap">
      <label for="page-size">每页显示</label>
      <select id="page-size" aria-label="每页显示条数">
        ${[10, 20, 100].map(n => `<option value="${n}" ${n === pageSize ? 'selected' : ''}>${n} 条</option>`).join('')}
      </select>
    </span>
  `;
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

function groupOf(s) {
  return s.group === '浙江杭州' ? '浙江杭州' : '其他地区';
}

function renderSubsidyCard(s, st, focus) {
  const extras = (s.extra_links || []).map(x =>
    `<a href="${escapeHtml(safeUrl(x.url))}" target="_blank" rel="noopener">${escapeHtml(x.label)} ↗</a>`
  ).join('');
  const docLine = s.doc_no ? `<span class="subsidy-docno">${escapeHtml(s.doc_no)}</span>` : '';
  const focusBadge = focus ? '<span class="subsidy-focus-badge">重点地区</span>' : '';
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
        <div class="subsidy-head"><span class="subsidy-city">${escapeHtml(s.city || '')}</span>${docLine}${focusBadge}</div>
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
}

function renderSubsidyTable() {
  const el = document.getElementById('subsidy-list');
  const summary = document.getElementById('subsidy-summary');
  const filter = document.getElementById('region-filter');
  if (!subsidies.length) {
    el.innerHTML = '<div class="empty">暂无补贴政策数据</div>';
    summary.innerHTML = '';
    filter.innerHTML = '';
    return;
  }

  const all = subsidies.map((s, i) => ({ s, i, st: subsidyStatus(s), g: groupOf(s) }));
  const counts = { active: 0, soon: 0, ongoing: 0, unknown: 0, expired: 0 };
  all.forEach(x => counts[x.st.kind]++);
  const chips = ['active', 'soon', 'ongoing', 'unknown', 'expired']
    .filter(k => counts[k])
    .map(k => `<span class="ss-chip ${STATUS_CHIP[k][1]}">${STATUS_CHIP[k][0]} ${counts[k]}</span>`)
    .join('');
  const focusN = all.filter(x => x.g === '浙江杭州').length;
  summary.innerHTML = `<strong>共 ${all.length} 项政策</strong>` +
    `<span class="ss-chip ss-unknown">浙江杭州 ${focusN} 项</span>${chips}` +
    `<span class="subsidy-sort-hint">有效期依据官方原文 · 组内按到期日由近到远排序</span>`;

  filter.innerHTML = SUBSIDY_GROUPS.map(d => {
    const n = d.key === 'all' ? all.length : all.filter(x => x.g === d.key).length;
    return `<button class="region-btn${subsidyGroup === d.key ? ' active' : ''}" data-group="${d.key}">${escapeHtml(d.label)} (${n})</button>`;
  }).join('');

  const sections = [
    { key: '浙江杭州', title: '浙江 · 杭州专题', desc: '重点检索：省级 / 杭州市 / 杭州区县三级政策', focus: true },
    { key: '其他地区', title: '其他地区', desc: '', focus: false },
  ].filter(sec => subsidyGroup === 'all' || subsidyGroup === sec.key);

  el.innerHTML = sections.map(sec => {
    const items = all.filter(x => x.g === sec.key).slice().sort((a, b) => {
      const ra = STATUS_RANK[a.st.kind], rb = STATUS_RANK[b.st.kind];
      if (ra !== rb) return ra - rb;
      if (a.st.days !== null && b.st.days !== null) return a.st.days - b.st.days;
      return a.i - b.i;
    });
    if (!items.length) return '';
    return `
      <div class="subsidy-section${sec.focus ? ' focus' : ''}">
        <div class="subsidy-section-head">
          <h3>${escapeHtml(sec.title)}</h3>
          <span class="sec-count">${items.length} 项</span>
          ${sec.focus ? '<span class="subsidy-focus-badge">置顶重点</span>' : ''}
          ${sec.desc ? `<span class="sec-desc">${escapeHtml(sec.desc)}</span>` : ''}
        </div>
        <div class="subsidy-grid">${items.map(x => renderSubsidyCard(x.s, x.st, sec.focus)).join('')}</div>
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

  // 分页区：翻页、跳页、每页显示条数（元素每次 render 都会重建，故用事件委托）
  document.getElementById('pagination').addEventListener('click', e => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    gotoPage(currentPage + (btn.dataset.act === 'next' ? 1 : -1));
  });
  document.getElementById('pagination').addEventListener('change', e => {
    if (e.target.id === 'page-jump') {
      gotoPage(Number(e.target.value));
    } else if (e.target.id === 'page-size') {
      pageSize = Number(e.target.value) || 10;
      currentPage = 1;
      render();
    }
  });
  document.getElementById('pagination').addEventListener('keydown', e => {
    if (e.target.id === 'page-jump' && e.key === 'Enter') gotoPage(Number(e.target.value));
  });

  // 列表字段点击即搜索：属地设置下拉，单位 / 备案号填入关键词框
  document.getElementById('results').addEventListener('click', e => {
    const a = e.target.closest('a.meta-link[data-search]');
    if (!a) return;
    e.preventDefault();
    const val = a.dataset.value;
    if (a.dataset.search === 'region') {
      const sel = document.getElementById('q-region');
      const exists = [...sel.options].some(o => o.value === val);
      sel.value = exists ? val : '';
    } else {
      document.getElementById('q-keyword').value = val;
    }
    applyFilter();
    document.getElementById('panel-search').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  // 补贴地区筛选（浙江杭州专题 / 其他地区 / 全部）
  document.getElementById('region-filter').addEventListener('click', e => {
    const btn = e.target.closest('.region-btn');
    if (!btn) return;
    subsidyGroup = btn.dataset.group;
    renderSubsidyTable();
  });

  document.querySelectorAll('.tab').forEach(b =>
    b.addEventListener('click', () => switchTab(b.dataset.tab)));

  loadData();
});
