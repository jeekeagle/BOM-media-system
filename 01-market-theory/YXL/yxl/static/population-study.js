(() => {
  const section = document.getElementById('study-section');
  const form = document.getElementById('study-form');
  const start = document.getElementById('study-run');
  const status = document.getElementById('study-status');
  const result = document.getElementById('study-result');
  const growth = document.getElementById('study-growth');
  const record = document.getElementById('record-exposure');
  const growthStatus = document.getElementById('growth-status');
  let selection, confirmation, exposure, pending = false, timer, revision = 0;

  function append(parent, tag, text) {
    const element = document.createElement(tag);
    element.textContent = text;
    parent.append(element);
    return element;
  }

  function clear() {
    clearTimeout(timer);
    revision++;
    confirmation = undefined;
    exposure = undefined;
    start.hidden = true;
    growth.hidden = true;
    growthStatus.textContent = '';
    status.textContent = '';
    result.replaceChildren();
  }

  document.addEventListener('yxl:panel-cleared', () => {
    clear();
    section.hidden = true;
    selection = undefined;
  });
  document.addEventListener('yxl:panel-selected', async ({detail}) => {
    clear();
    selection = detail;
    section.hidden = false;
    const engines = form.elements.engine;
    engines.replaceChildren();
    try {
      const capabilities = await detail.request('/v1/capabilities');
      if (selection !== detail) return;
      for (const engine of capabilities.engines) {
        engines.add(new Option(engine === 'llm' ? '大模型' : '规则引擎', engine));
      }
      if (capabilities.engines.includes('llm')) engines.value = 'llm';
    } catch (error) {
      if (selection === detail) status.textContent = error.message;
    }
  });

  form.addEventListener('input', clear);
  form.elements.mode.addEventListener('change', () => {
    const mode = form.elements.mode.value;
    for (const [value, id] of [['survey', 'survey-fields'], ['comparison', 'pricing-fields'], ['strategy', 'strategy-fields']]) {
      const fields = document.getElementById(id);
      fields.hidden = fields.disabled = mode !== value;
    }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (pending || !selection) return;
    clear();
    const current = revision;
    const {panel, request} = selection;
    const data = Object.fromEntries(new FormData(form));
    const post = (path, body) => request(path, JSON.stringify(body));
    const pricing = data.mode === 'comparison';
    const strategy = data.mode === 'strategy';
    const comparison = pricing || strategy;
    const items = [];
    if (data.mode === 'survey') items.push({id: 'score', kind: 'scale', prompt: data.scale_prompt, minimum: 1, maximum: 5});
    if (comparison) items.push({
      id: 'choice', kind: 'variant_choice',
      prompt: pricing ? '在相同权益下，你会选择哪个价格方案？' : '你更愿意接受哪一个营销方案？',
    });
    items.push({id: 'reason', kind: 'open_text', prompt: data.open_prompt});
    const counts = new Map();
    for (const member of panel.panel) counts.set(member.segment_id, (counts.get(member.segment_id) ?? 0) + 1);
    const variants = comparison ? ['a', 'b'].map(id => {
      const label = `方案 ${id.toUpperCase()}`;
      if (strategy) return {id, label, content: data[`strategy_${id}`].trim()};
      const price = Math.round(Number(data[`price_${id}`]) * 100);
      return {id, label, content: `权益相同，月费 ${(price / 100).toFixed(2)} 元`,
        price: {amount_minor: price, currency: 'CNY', billing_period: 'month'}};
    }) : [];
    if (pricing && variants[0].price.amount_minor === variants[1].price.amount_minor) {
      status.textContent = '两个方案请选择不同的月费。';
      return;
    }
    if (!data.engine) {
      status.textContent = '无法读取可用的执行引擎。';
      return;
    }
    if (strategy && (
      data.engine !== 'llm' || variants.some(variant => !variant.content) || variants[0].content === variants[1].content
    )) {
      status.textContent = '营销方案比较需要大模型和两份不同的方案内容。';
      return;
    }
    pending = true;
    event.submitter.disabled = true;
    status.textContent = '正在预检…';
    try {
      const instrument = await post('/v1/instruments', {title: data.title, items});
      const study = await post('/v1/studies', {
        title: data.title, mode: comparison ? 'comparison' : data.mode, objective: data.scenario, scenario: data.scenario,
        population_ref: {id: panel.id, version: panel.version}, instrument_ref: instrument, variants,
        design: {
          engine: data.engine, exposure: comparison ? 'choice_set' : 'none', allow_no_choice: comparison,
          primary_item_id: items[0].id,
          allocations: [...counts].map(([segment_id, target_n]) => ({segment_id, target_n})),
        },
      });
      const path = `/v1/studies/${study.id}`;
      const check = await post(`${path}/validate`, {});
      if (current !== revision) return;
      for (const note of [...check.errors, ...check.warnings]) append(result, 'p', note.message);
      if (!check.valid) {
        status.textContent = '预检未通过。';
        return;
      }
      status.textContent = `预检通过 · ${check.expected_units} 个执行单元 · 额度 ${check.estimated_credits}`;
      confirmation = {
        request, path, key: crypto.randomUUID(),
        body: JSON.stringify({preflight_id: check.preflight_id, max_simulation_credits: check.estimated_credits}),
      };
      start.hidden = false;
    } catch (error) {
      if (current === revision) status.textContent = error.message;
    } finally {
      pending = false;
      event.submitter.disabled = false;
    }
  });

  start.addEventListener('click', async () => {
    if (!confirmation || pending) return;
    const {request, path, key, body} = confirmation;
    const current = revision;
    pending = start.disabled = true;
    try {
      const run = await request(`${path}/runs`, body, key);
      if (current !== revision) return;
      start.hidden = true;
      await follow(request, run.id, current);
    } catch (error) {
      if (current === revision) status.textContent = error.message;
    } finally {
      pending = start.disabled = false;
    }
  });

  async function follow(request, id, current) {
    try {
      const run = await request(`/v1/runs/${id}`);
      if (current !== revision) return;
      status.textContent = `${run.status} · ${run.completed_units} / ${run.expected_units} · ${id}`;
      if (['queued', 'running'].includes(run.status)) {
        timer = setTimeout(() => follow(request, id, current), 1500);
        return;
      }
      if (!run.report_url) return;
      const [report, sample] = await Promise.all([
        request(run.report_url), request(`/v1/runs/${id}/responses?item_id=reason&limit=10`),
      ]);
      if (current !== revision) return;
      const details = append(result, 'details', '');
      details.open = true;
      append(details, 'summary', '合成研究报告');
      append(details, 'pre', JSON.stringify(report, null, 2));
      const answers = append(result, 'details', '');
      append(answers, 'summary', '开放回答样例');
      append(answers, 'pre', JSON.stringify(sample.items, null, 2));
      exposure = {id, key: crypto.randomUUID()};
      record.hidden = false;
      growth.hidden = false;
    } catch (error) {
      if (current === revision) status.textContent = error.message;
    }
  }

  record.addEventListener('click', async () => {
    if (!selection || !exposure || pending) return;
    const current = revision;
    const {panel, request} = selection;
    const {id, key} = exposure;
    pending = record.disabled = true;
    growthStatus.textContent = '正在发布人群版本…';
    try {
      const {population_ref: next, changed_sample_ids: changed} = await request(
        `/v1/populations/${panel.id}/versions/${panel.version}/evolutions`,
        JSON.stringify({source_run_id: id, external_ref: {namespace: 'workspace', id},
          record_observed_exposure: true}), key,
      );
      if (current !== revision) return;
      selection = {...selection, panel: {...panel, version: next.version}};
      document.getElementById('active-panel-version').textContent = `当前研究人群 ${next.id} · 版本 ${next.version}`;
      growthStatus.textContent = `已发布版本 ${next.version}，记录 ${changed.length} 位个体的经历。`;
      record.hidden = true;
      exposure = undefined;
    } catch (error) {
      if (current === revision) growthStatus.textContent = error.message;
    } finally {
      pending = record.disabled = false;
    }
  });
})();
