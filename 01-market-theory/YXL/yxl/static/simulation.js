window.initYxlSimulation = function (request, base) {
  const el = id => document.getElementById(id);
  const dialog = el('simulation-dialog');
  const message = el('simulation-message');
  const create = el('create-simulation-draft');
  const output = document.createElement('section');
  const controls = document.createElement('div');
  controls.className = 'dialog-foot';
  message.after(output, controls);

  const terminal = new Set(['succeeded', 'partially_succeeded', 'failed', 'cancelled']);
  const labels = {
    queued: '排队中', running: '运行中', cancelling: '正在取消', succeeded: '已完成',
    partially_succeeded: '部分完成', failed: '运行失败', cancelled: '已取消',
  };
  let study, preflight, confirmation, run, origin, reportScenario, pending = false, timer;

  function button(text, action) {
    const node = document.createElement('button');
    node.type = 'button';
    node.className = 'outline-button';
    node.textContent = text;
    node.addEventListener('click', () => act(action));
    return node;
  }
  const validate = button('执行预检', validateStudy);
  const start = button('确认并启动模拟', startRun);
  const refresh = button('刷新运行状态', syncRun);
  const cancel = button('取消运行', cancelRun);
  controls.append(validate, start, refresh, cancel);

  function updateControls() {
    validate.hidden = !study || !!run || !!confirmation;
    start.hidden = !preflight?.valid || !preflight?.preflight_id || !!run;
    refresh.hidden = !run;
    cancel.hidden = !run || run.status === 'cancelling' || terminal.has(run.status);
    create.disabled = pending || !!confirmation && !run || !!run && !terminal.has(run.status);
    for (const node of controls.children) node.disabled = pending;
  }
  function append(tag, text, root = output) {
    const node = document.createElement(tag);
    node.textContent = text;
    root.append(node);
    return node;
  }
  function details(title, data) {
    const node = document.createElement('details');
    append('summary', title, node);
    const pre = append('pre', JSON.stringify(data, null, 2), node);
    pre.style.whiteSpace = 'pre-wrap';
    pre.style.overflowWrap = 'anywhere';
    output.append(node);
  }
  function post(path, data, headers) {
    return request(path, {method: 'POST', body: data === undefined ? undefined : JSON.stringify(data), headers});
  }
  function studyPath() { return `/v1/studies/${encodeURIComponent(study.id)}`; }
  function runPath() { return `/v1/runs/${encodeURIComponent(run.id)}`; }

  async function act(action) {
    if (pending) return;
    clearTimeout(timer);
    pending = true;
    updateControls();
    try {
      if (action !== createStudy && origin !== base()) {
        throw new Error('请切回创建此草稿时使用的 API 地址。');
      }
      await action();
    } catch (error) {
      message.textContent = `操作未完成：${error.message}`;
      if (action === startRun && confirmation && !run) {
        message.textContent += '。如启动结果未知，请用相同确认参数重试。';
      }
    } finally {
      pending = false;
      updateControls();
    }
  }
  create.addEventListener('click', () => act(createStudy));
  dialog.addEventListener('close', () => clearTimeout(timer));
  dialog.addEventListener('yxl:simulation-open', event => {
    reportScenario = event.detail.scenario;
    if (run && !terminal.has(run.status)) act(syncRun);
  });

  async function createStudy() {
    const scenario = reportScenario ?? '';
    if (scenario.length < 5) throw new Error('请填写至少 5 个字符的研究场景。');
    const title = el('sim-title').value.trim();
    if (!title) throw new Error('请填写研究标题。');
    let population, instrument, design, variants;
    try {
      population = JSON.parse(el('sim-population').value);
      instrument = JSON.parse(el('sim-instrument').value);
      design = JSON.parse(el('sim-design').value);
      variants = JSON.parse(variantsField.value || '[]');
    } catch {
      throw new Error('人群、问卷、设计和方案需要有效的 JSON。');
    }
    const mode = modeField.value;
    const currentOrigin = base();
    message.textContent = '正在创建研究草稿…';
    const workflow = await post('/v1/workflows', {scenario, max_theories: 5});
    const result = await post(`/v1/workflows/${encodeURIComponent(workflow.id)}/simulation-studies`, {
      title, mode, objective: scenario, scenario, variants,
      population_ref: population, instrument_ref: instrument, design,
    });
    study = result.study;
    origin = currentOrigin;
    preflight = confirmation = run = null;
    output.replaceChildren();
    details('已保存的研究配置', study);
    message.textContent = `草稿 ${study.id} 已保存。尚未运行模拟。`;
  }

  async function validateStudy() {
    preflight = null;
    message.textContent = '正在预检…';
    const result = await post(`${studyPath()}/validate`);
    output.replaceChildren();
    details('已保存的研究配置', study);
    if (result.valid) {
      append('p', `计划执行 ${result.expected_units} 个单元，额度上限 ${result.estimated_credits}。`);
      details('预检快照', {configuration_digest: result.configuration_digest});
    }
    for (const [title, notices] of [['错误', result.errors], ['警告', result.warnings]]) {
      for (const notice of notices) append('p', `${title}：${notice.message}`);
    }
    preflight = result;
    message.textContent = result.valid ? '预检通过，等待确认。' : '预检未通过，请修正研究配置。';
  }

  async function startRun() {
    if (!preflight?.valid || !preflight.preflight_id) return;
    confirmation ??= {
      key: Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join(''),
      body: {preflight_id: preflight.preflight_id, max_simulation_credits: preflight.estimated_credits},
    };
    message.textContent = '正在提交模拟运行…';
    try {
      run = await post(`${studyPath()}/runs`, confirmation.body, {'Idempotency-Key': confirmation.key});
    } catch (error) {
      if (error.data?.code === 'STALE_PREFLIGHT' || error.status === 412 || error.status === 422) {
        confirmation = preflight = null;
      }
      throw error;
    }
    await showRun();
  }

  async function syncRun() {
    run = await request(runPath());
    await showRun();
  }
  async function cancelRun() {
    run = await post(`${runPath()}/cancel`);
    await showRun();
  }
  async function showRun() {
    message.textContent = `${labels[run.status] ?? run.status}：${run.completed_units}/${run.expected_units} · ${run.id}`;
    if (run.error_code) message.textContent += ` · ${run.error_code}`;
    if (!terminal.has(run.status)) {
      if (dialog.open) timer = setTimeout(() => act(syncRun), 1500);
      return;
    }
    if (!run.report_url) return;
    const report = await request(`${runPath()}/report`);
    if (report.basis?.type !== 'simulation') throw new Error('报告缺少模拟来源标记。');
    output.replaceChildren();
    append('strong', '数字人模拟结果 · 不代表真实市场调查');
    append('p', `引擎 ${report.basis.engine} · ${report.metrics.length} 项指标 · ${report.comparisons.length} 项比较`);
    for (const limit of report.limitations) append('p', limit.message);
    details('结构化模拟报告', report);
  }

  const modeField = document.createElement('select');
  modeField.id = 'sim-mode';
  modeField.className = 'settings-input';
  for (const [value, label] of [['survey', '问卷预试'], ['comparison', '方案比较'], ['interview', '访谈预试']]) {
    modeField.add(new Option(label, value));
  }
  const variantsField = document.createElement('textarea');
  variantsField.id = 'sim-variants';
  variantsField.className = 'settings-input';
  variantsField.rows = 3;
  variantsField.placeholder = '[]';
  for (const [field, label] of [[modeField, '研究模式'], [variantsField, '实验方案 JSON（可选）']]) {
    const caption = document.createElement('label');
    caption.className = 'field-label';
    caption.htmlFor = field.id;
    caption.textContent = label;
    create.parentElement.before(caption, field);
  }
  updateControls();
};
