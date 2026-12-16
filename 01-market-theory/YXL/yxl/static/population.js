(() => {
  const form = document.getElementById('population-form');
  const lookup = document.getElementById('lookup-form');
  const lookupId = document.getElementById('lookup-id');
  const status = document.getElementById('population-status');
  const result = document.getElementById('population-result');
  const labels = { queued: '排队中', running: '处理中', succeeded: '已发布', failed: '任务失败' };
  const token = sessionStorage.getItem('yxl-expert-ui-v1-token');
  let submission, poll, lookupVersion = 0;

  async function request(path, body, key) {
    const headers = token ? {Authorization: `Bearer ${token}`} : {};
    if (body) headers['Content-Type'] = 'application/json';
    if (key) headers['Idempotency-Key'] = key;
    const response = await fetch(path, {method: body ? 'POST' : 'GET', headers, body});
    const data = await response.json();
    if (!response.ok) throw new Error(data.message ?? `HTTP ${response.status}`);
    return data;
  }

  function append(parent, tag, text) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    parent.append(element);
    return element;
  }

  function details(title, value) {
    if (!value) return;
    const section = append(result, 'details');
    append(section, 'summary', title);
    append(section, 'pre', JSON.stringify(value, null, 2));
  }

  function showPanel(panel) {
    const source = panel.original_population;
    const sampling = source.panel_sampling;
    append(result, 'h3', panel.title);
    append(result, 'p', `当前研究人群 ${panel.id} · 版本 ${panel.version}`).id = 'active-panel-version';
    append(result, 'p', `样本 ${sampling.panel_size} / ${sampling.source_size} · 有生命史 ${sampling.members_with_life_history} · 抽样种子 ${sampling.seed}`);
    append(result, 'h3', '分层配额');
    const segments = append(result, 'ul');
    for (const segment of panel.segments) {
      const count = panel.panel.filter(member => member.segment_id === segment.id).length;
      append(segments, 'li', `${segment.label}：${count} 人 · ${segment.id}`);
    }
    if (sampling.dimensions.length) {
      append(result, 'h3', '维度分布偏离');
      const table = append(result, 'table');
      const columns = append(append(table, 'thead'), 'tr');
      for (const label of ['维度', '总变差距离']) append(columns, 'th', label);
      const rows = append(table, 'tbody');
      for (const dimension of [...sampling.dimensions].sort((a, b) => b.total_variation_distance - a.total_variation_distance)) {
        const row = append(rows, 'tr');
        append(row, 'th', dimension.dimension).scope = 'row';
        const cell = append(row, 'td');
        const bar = append(cell, 'progress');
        bar.max = 1;
        bar.value = dimension.total_variation_distance;
        bar.setAttribute('aria-label', dimension.dimension);
        cell.append(` ${(bar.value * 100).toFixed(1)}%`);
      }
    }
    details('抽样分布明细', sampling.dimensions);
    details('来源人群分布与相关性', source.sampling_report);
    details('来源人群质量诊断', source.quality_report);
    details('来源人群约束检查', source.constraint_report);
    document.dispatchEvent(new CustomEvent('yxl:panel-selected', {detail: {panel, request}}));
  }

  async function follow(id, version) {
    try {
      const job = await request(`/v1/population-jobs/${encodeURIComponent(id)}`);
      if (version !== lookupVersion) return;
      status.textContent = `${labels[job.status]} · ${job.id}`;
      result.replaceChildren();
      if (job.source_population_id) append(result, 'p', `来源人群 ${job.source_population_id}`);
      if (job.error_code) append(result, 'p', `${job.error_code} · ${job.error_message}`);
      if (job.life_story_generation?.status === 'scheduled') {
        const progress = append(result, 'p', '生命史生成已排队');
        void followStories(job, version, progress);
      } else {
        details('生命史生成情况', job.life_story_generation);
      }
      if (job.population_ref) {
        const {id: panelId, version: revision} = job.population_ref;
        const panel = await request(`/v1/populations/${encodeURIComponent(panelId)}/versions/${revision}`);
        if (version === lookupVersion) showPanel(panel);
      } else if (job.status === 'queued' || job.status === 'running') {
        poll = setTimeout(() => follow(id, version), 1500);
      }
    } catch (error) {
      if (version === lookupVersion) status.textContent = error.message;
    }
  }

  async function followStories(job, version, progress) {
    try {
      const {life_story_generation: story} = await request(`/v1/population-jobs/${encodeURIComponent(job.id)}/life-stories`);
      if (version !== lookupVersion) return;
      progress.textContent = `生命史 ${story.completed} / ${story.requested} 已完成 · ${story.failed} 失败`;
      if (story.status === 'running') {
        poll = setTimeout(() => followStories(job, version, progress), 5000);
      } else if (story.completed) {
        const refresh = append(progress.parentNode, 'button', '导入已完成的生命史');
        refresh.type = 'button';
        refresh.className = 'outline-button';
        refresh.addEventListener('click', () => {
          form.elements.kind.value = 'import';
          form.elements.kind.dispatchEvent(new Event('change'));
          form.elements.source_population_id.value = job.source_population_id;
          form.elements.source_population_id.focus();
        });
      }
    } catch (error) {
      if (version === lookupVersion) progress.textContent = error.message;
    }
  }

  function track(id) {
    clearTimeout(poll);
    lookupId.value = id;
    const url = new URL(location.href);
    url.searchParams.set('job', id);
    history.replaceState(null, '', url);
    status.textContent = '正在查询任务…';
    result.replaceChildren();
    document.dispatchEvent(new Event('yxl:panel-cleared'));
    void follow(id, ++lookupVersion);
  }

  form.elements.kind.addEventListener('change', () => {
    for (const kind of ['generate', 'import']) {
      const fields = document.getElementById(`${kind}-fields`);
      fields.hidden = fields.disabled = form.elements.kind.value !== kind;
    }
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.submitter;
    const data = Object.fromEntries(new FormData(form));
    for (const field of ['panel_size', 'seed', 'total_size', 'life_story_count']) {
      if (field in data) data[field] = Number(data[field]);
    }
    if (!data.segment_by?.trim()) delete data.segment_by;
    const body = JSON.stringify(data);
    if (submission?.body !== body) submission = {body, key: crypto.randomUUID()};
    clearTimeout(poll);
    ++lookupVersion;
    button.disabled = true;
    status.textContent = '正在提交任务…';
    result.replaceChildren();
    document.dispatchEvent(new Event('yxl:panel-cleared'));
    try {
      const job = await request('/v1/population-jobs', body, submission.key);
      track(job.id);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  lookup.addEventListener('submit', event => {
    event.preventDefault();
    track(lookupId.value.trim());
  });
  const job = new URL(location.href).searchParams.get('job');
  if (job) track(job);
})();
