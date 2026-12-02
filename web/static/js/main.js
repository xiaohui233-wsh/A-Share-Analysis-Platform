// 上市公司经营分析平台 -- 通用前端工具
// =============================================================
// 提供: 请求封装 / 后台任务轮询 / 数字与时间格式化 / 通知

window.App = (function () {
  'use strict';

  const DEFAULT_TIMEOUT_MS = 28000;

  /** REST 请求 (GET/POST)，超时后中断并给出可读错误 */
  async function request(url, opts = {}) {
    opts.headers = Object.assign(
      { 'Content-Type': 'application/json' },
      opts.headers || {}
    );
    if (opts.body && typeof opts.body !== 'string') {
      opts.body = JSON.stringify(opts.body);
    }
    const timeoutMs = opts.timeoutMs !== undefined ? opts.timeoutMs : DEFAULT_TIMEOUT_MS;
    delete opts.timeoutMs;
    const ctrl = new AbortController();
    const tid = setTimeout(() => ctrl.abort(), timeoutMs);
    opts.signal = ctrl.signal;
    let r;
    try {
      r = await fetch(url, opts);
    } catch (e) {
      if (e && e.name === 'AbortError') {
        throw new Error('请求超时（约 ' + Math.round(timeoutMs / 1000) + ' 秒）。可稍后重试，或减少同时运行的任务。');
      }
      throw e;
    } finally {
      clearTimeout(tid);
    }
    const ct = r.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      return await r.json();
    }
    return await r.text();
  }

  const get = (url, opts = {}) => request(url, Object.assign({ method: 'GET' }, opts));
  const del = (url, opts = {}) => request(url, Object.assign({ method: 'DELETE' }, opts));

  /**
   * POST：HTTP 非 2xx 时统一成 { ok: false, message }，避免业务里 typeof r === 'object' && r.ok 误判
   */
  async function post(url, body, extra = {}) {
    const timeoutMs = extra.timeoutMs !== undefined ? extra.timeoutMs : DEFAULT_TIMEOUT_MS;
    const ctrl = new AbortController();
    const tid = setTimeout(() => ctrl.abort(), timeoutMs);
    const opts = {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: typeof body === 'string' ? body : JSON.stringify(body),
      signal: ctrl.signal,
    };
    let r;
    try {
      r = await fetch(url, opts);
    } catch (e) {
      clearTimeout(tid);
      if (e && e.name === 'AbortError') {
        return {
          ok: false,
          message: '请求超时（约 ' + Math.round(timeoutMs / 1000) + ' 秒）。可稍后重试，或减少同时运行的任务。',
        };
      }
      throw e;
    }
    clearTimeout(tid);
    const ct = r.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      const data = await r.json();
      if (!r.ok) {
        let msg = 'HTTP ' + r.status;
        if (data && data.detail !== undefined) {
          msg = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
        } else if (data && data.message) {
          msg = data.message;
        }
        return { ok: false, message: msg };
      }
      return data;
    }
    const text = await r.text();
    if (!r.ok) {
      return {
        ok: false,
        message: 'HTTP ' + r.status + (text ? ': ' + text.slice(0, 160) : ''),
      };
    }
    return text;
  }

  /** 数字格式化 */
  function fmtNum(v, digits = 2) {
    if (v === null || v === undefined || isNaN(v)) return '-';
    return Number(v).toLocaleString('zh-CN', {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }
  function fmtPct(v, digits = 2) {
    if (v === null || v === undefined || isNaN(v)) return '-';
    return (Number(v) * 100).toFixed(digits) + '%';
  }
  function fmtSign(v, digits = 2, suffix = '') {
    if (v === null || v === undefined || isNaN(v)) return '-';
    const n = Number(v);
    const sign = n > 0 ? '+' : '';
    return sign + n.toFixed(digits) + suffix;
  }

  /** 展示用：只取文件名，不暴露目录 */
  function fileLabel(path) {
    if (!path || typeof path !== 'string') return '';
    const p = path.replace(/\\/g, '/');
    const i = p.lastIndexOf('/');
    return i >= 0 ? p.slice(i + 1) : p;
  }

  /** 时间戳格式化: ISO -> 'MM-DD HH:MM' */
  function fmtSignalTs(ts) {
    if (!ts || typeof ts !== 'string') return '-';
    const m = ts.match(/^(\d{4})-(\d{2})-(\d{2})[T\s](\d{2}):(\d{2})(?::\d{2})?/);
    if (!m) return ts;
    return `${m[2]}-${m[3]} ${m[4]}:${m[5]}`;
  }

  /** 简单 toast */
  function toast(msg, kind = 'info') {
    const el = document.createElement('div');
    const colors = {
      info:    '#3f4a3c',
      success: '#2f8a4e',
      warn:    '#b7791f',
      danger:  '#c43c3c',
    };
    el.className =
      'fixed top-4 right-4 z-[200] max-w-md px-4 py-3 text-white text-sm font-medium leading-snug';
    el.style.background = colors[kind] || colors.info;
    el.style.borderRadius = '3px';
    el.textContent = msg;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 3000);
  }

  /**
   * 后台任务：提交 -> 记录到本地 -> 轮询进度，切换页面后可恢复。
   *
   * 单次请求只给 8 秒：采集与工作流动辄几十秒到几分钟，
   * 不该拿一个 HTTP 连接的超时预算去死等。onLog(snap) 每轮调一次，页面就能实时看到进度行。
   */
  const JOBS_KEY = 'app.activeJobs';

  function _readJobs() {
    try {
      const raw = localStorage.getItem(JOBS_KEY);
      const data = raw ? JSON.parse(raw) : {};
      return data && typeof data === 'object' ? data : {};
    } catch (e) {
      return {};
    }
  }

  function rememberJob(job) {
    const jobs = _readJobs();
    jobs[job.kind || 'job'] = job;
    try {
      localStorage.setItem(JOBS_KEY, JSON.stringify(jobs));
    } catch (e) { /* 隐私模式等场景下静默跳过 */ }
  }

  function activeJob(kind) {
    const job = _readJobs()[kind || 'job'];
    return job || null;
  }

  function clearJob(jobId) {
    const jobs = _readJobs();
    let changed = false;
    for (const key of Object.keys(jobs)) {
      if (!jobId || jobs[key].jobId === jobId) {
        delete jobs[key];
        changed = true;
      }
    }
    if (changed) {
      try {
        localStorage.setItem(JOBS_KEY, JSON.stringify(jobs));
      } catch (e) { /* 忽略 */ }
    }
  }

  async function pollJob(jobId, onLog, opts = {}) {
    const pollMs = opts.pollMs === undefined ? 2000 : opts.pollMs;
    const maxMs = opts.maxMs === undefined ? 600000 : opts.maxMs;
    const until = Date.now() + maxMs;
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, pollMs));
      let snap;
      try {
        snap = await get('/api/jobs/' + jobId, { timeoutMs: 8000 });
      } catch (e) {
        // 单次轮询失手不算任务失败，下一轮接着看
        if (Date.now() > until) {
          return { ok: false, message: '取不到任务进度，请稍后刷新页面看结果', snapshot: null };
        }
        continue;
      }
      if (onLog) onLog(snap);
      if (snap.status === 'done') {
        clearJob(jobId);
        return { ok: true, message: '', snapshot: snap };
      }
      if (snap.status === 'running') {
        if (Date.now() > until) {
          return { ok: false, message: '任务跑得比预期久，可稍后刷新页面看结果', snapshot: snap };
        }
        continue;
      }
      if (snap.status === 'unknown') {
        clearJob(jobId);
        return { ok: false, message: '后台已没有这个任务记录（服务可能重启过）', snapshot: snap };
      }
      clearJob(jobId);
      return { ok: false, message: snap.error || '任务异常结束', snapshot: snap };
    }
  }

  async function startJob(url, body, onLog, opts = {}) {
    const started = await post(url, body, { timeoutMs: 8000 });
    if (!started || started.ok === false || !started.job_id) {
      return { ok: false, message: (started && started.message) || '任务没起来', snapshot: null };
    }
    rememberJob({
      jobId: started.job_id,
      kind: opts.kind || 'job',
      code: opts.code || '',
      startedAt: Date.now(),
    });
    return pollJob(started.job_id, onLog, opts);
  }

  /** 公司选择跨页记忆：只存 localStorage，不落库 */
  const COMPANY_KEY = 'app.lastCompany';
  function lastCompany() {
    try {
      return localStorage.getItem(COMPANY_KEY) || '';
    } catch (e) {
      return '';
    }
  }
  function rememberCompany(code) {
    const v = (code || '').trim();
    if (!v) return;
    try {
      localStorage.setItem(COMPANY_KEY, v);
    } catch (e) { /* 隐私模式等场景下静默跳过 */ }
  }

  return {
    get, post, del, request, startJob,
    resumeJob: pollJob, rememberJob, activeJob, clearJob,
    fmtNum, fmtPct, fmtSign, fmtSignalTs, fileLabel, toast,
    lastCompany, rememberCompany,
  };
})();

// 公司代码/名称联想：挂在带 x-model 的输入框上，按名录模糊检索，选中后回填标准代码。
// 页面只需写 x-company-picker，输入框原有 x-model 与回车逻辑保持不变。
document.addEventListener('alpine:init', () => {
  Alpine.directive('company-picker', (el, _meta, { cleanup }) => {
    if (!(el instanceof HTMLInputElement)) return;

    // 包一层相对定位容器，用来放浮层；不改变输入框的绑定对象
    const wrap = document.createElement('div');
    wrap.className = 'company-picker';
    const inlineWidth = el.style.width;
    el.parentNode.insertBefore(wrap, el);
    wrap.appendChild(el);
    wrap.style.width = inlineWidth || '100%';
    el.style.width = '100%';

    const list = document.createElement('div');
    list.className = 'company-picker-list';
    list.hidden = true;
    wrap.appendChild(list);

    let items = [];
    let lastQuery = '';
    let active = -1;
    let timer = null;
    let seq = 0;

    const hide = () => {
      list.hidden = true;
      active = -1;
    };

    const render = () => {
      list.innerHTML = '';
      if (!items.length) {
        const empty = document.createElement('div');
        empty.className = 'company-picker-empty';
        empty.textContent = '名录里没有匹配的公司';
        list.appendChild(empty);
      } else {
        items.forEach((item, i) => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'company-picker-item' + (i === active ? ' is-active' : '');
          const name = document.createElement('span');
          name.className = 'cp-name';
          name.textContent = item.name || '';
          const code = document.createElement('span');
          code.className = 'cp-code';
          code.textContent = item.ts_code || '';
          const industry = document.createElement('span');
          industry.className = 'cp-industry';
          industry.textContent = item.industry || '';
          btn.append(name, code, industry);
          // 阻止 mousedown 触发 blur 把浮层提前关掉
          btn.addEventListener('mousedown', (ev) => ev.preventDefault());
          btn.addEventListener('click', () => choose(i));
          list.appendChild(btn);
        });
      }
      list.hidden = false;
    };

    const choose = (i) => {
      const item = items[i];
      if (!item) return;
      el.value = item.ts_code;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      App.rememberCompany(item.ts_code);
      items = [];
      lastQuery = '';
      hide();
      el.focus();
    };

    const query = async () => {
      const q = el.value.trim();
      lastQuery = q;
      const mine = ++seq;
      if (!q) {
        items = [];
        hide();
        return;
      }
      try {
        const r = await fetch('/api/company/search?q=' + encodeURIComponent(q) + '&limit=8');
        const data = await r.json();
        if (mine !== seq || el.value.trim() !== lastQuery) return;
        items = Array.isArray(data) ? data : [];
        active = -1;
        render();
      } catch (e) {
        if (mine !== seq) return;
        items = [];
        hide();
      }
    };

    const isCode = (v) => /^\d{6}$/.test(v) || /^\d{6}\.(SH|SZ|BJ)$/i.test(v);

    const onInput = () => {
      clearTimeout(timer);
      timer = setTimeout(query, 180);
    };

    // 捕获阶段抢在页面 @keydown.enter 之前：浮层打开时回车先选公司，第二次回车才提交
    const onKeydown = (ev) => {
      if (list.hidden || !items.length) return;
      if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        active = ev.key === 'ArrowDown'
          ? (active + 1) % items.length
          : (active - 1 + items.length) % items.length;
        render();
      } else if (ev.key === 'Enter') {
        if (isCode(el.value.trim())) return;
        ev.preventDefault();
        ev.stopImmediatePropagation();
        choose(active >= 0 ? active : 0);
      } else if (ev.key === 'Escape') {
        ev.stopImmediatePropagation();
        hide();
      }
    };

    const onFocus = () => {
      if (el.value.trim() && el.value.trim() === lastQuery && items.length) render();
    };

    const onBlur = () => {
      // 名称直接转成名录里的标准代码，避免把中文名称提交给只认代码的接口
      const v = el.value.trim();
      if (v && !isCode(v) && v === lastQuery && items.length) {
        el.value = items[0].ts_code;
        el.dispatchEvent(new Event('input', { bubbles: true }));
      }
      App.rememberCompany(el.value);
      setTimeout(() => {
        if (!wrap.contains(document.activeElement)) hide();
      }, 150);
    };

    el.addEventListener('input', onInput);
    // 捕获阶段挂在父容器上，保证先于输入框自身 @keydown.enter 执行
    wrap.addEventListener('keydown', onKeydown, true);
    el.addEventListener('focus', onFocus);
    el.addEventListener('blur', onBlur);
    cleanup(() => {
      clearTimeout(timer);
      el.removeEventListener('input', onInput);
      wrap.removeEventListener('keydown', onKeydown, true);
      el.removeEventListener('focus', onFocus);
      el.removeEventListener('blur', onBlur);
    });
  });
});
