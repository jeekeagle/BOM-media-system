'use strict';

const byId = (id) => document.getElementById(id);
const scene = byId('scene');
const dimensions = byId('dimensions');
const matrix = byId('matrix');
const legend = byId('legend');
const caseList = byId('case-list');
const dialog = byId('person-dialog');
const palette = ['#467da7', '#b38142', '#3e8a81', '#986d87', '#6374a7', '#748746'];
const attributeLabels = {
  gender: '性别', age: '年龄段', occupation: '职业', region: '所在地区',
  city_tier: '城市层级', education: '最高学历', income: '个人月收入',
  marital_status: '婚姻状况', consumer_segment: '消费分群', marketing_preference: '消费偏好',
};
const sortedCategories = {
  gender: ['女', '男'],
  city_tier: ['一线城市', '新一线/省会', '二三线城市', '县级市/县城'],
};

let cases;
let people;
let visiblePeople;
let activeCase;
let selected;
let selectedPoint;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function groups(items, category, order) {
  const counts = new Map();
  for (const item of items) {
    const label = category(item);
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  const labels = order ?? Array.from(counts.keys()).sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true }));
  return labels.flatMap((label, index) => counts.has(label)
    ? [{ label, count: counts.get(label), color: palette[index % palette.length] }]
    : []);
}

function updateProfile(index) {
  if (selectedPoint) {
    selectedPoint.tabIndex = -1;
    selectedPoint.setAttribute('aria-pressed', 'false');
  }
  selectedPoint = matrix.children[index];
  selectedPoint.tabIndex = 0;
  selectedPoint.setAttribute('aria-pressed', 'true');
  selected = visiblePeople[index];
  byId('previous-person').disabled = index === 0;
  byId('next-person').disabled = index === visiblePeople.length - 1;

  const { attributes, answers, example, name } = selected;
  byId('person-mark').textContent = Array.from(name)[0];
  byId('profile-case').textContent = example.title;
  byId('person-name').textContent = name;
  byId('person-attrs').textContent = [attributes.gender, attributes.age, attributes.occupation].join(' · ');
  byId('person-pref').textContent = attributes.marketing_preference;
  byId('person-quote').textContent = answers[3];
}

function renderMatrix() {
  const previous = visiblePeople?.[selectedPoint?.dataset.index];
  const example = cases.find(({ key }) => key === scene.value);
  visiblePeople = example?.people ?? people;
  const preference = dimensions.querySelector('[value="marketing_preference"]');
  preference.disabled = !example;
  if (!example && preference.checked) dimensions.querySelector('[value="case"]').checked = true;
  const dimension = dimensions.querySelector(':checked').value;
  const category = dimension === 'case' ? (person) => person.example.title : (person) => person.attributes[dimension];
  const order = dimension === 'case' ? cases.map(({ title }) => title) : sortedCategories[dimension];
  const distribution = groups(visiblePeople, category, order);
  const colors = new Map(distribution.map(({ label, color }) => [label, color]));

  matrix.dataset.density = example ? 'case' : 'all';
  matrix.replaceChildren(...visiblePeople.map((person, index) => {
    const point = element('button', undefined, 'point');
    point.type = 'button';
    point.tabIndex = -1;
    point.dataset.index = index;
    point.setAttribute('aria-label', `${person.name}，${attributeLabels[dimension] ?? '营销案例'}：${category(person)}`);
    point.setAttribute('aria-pressed', 'false');
    point.style.setProperty('--point-color', colors.get(category(person)));
    return point;
  }));
  selectedPoint = null;
  updateProfile(Math.max(0, visiblePeople.indexOf(previous)));
  byId('count').textContent = `${visiblePeople.length} 人`;
  legend.replaceChildren(...distribution.map(({ label, count, color }) => {
    const entry = element('li');
    const swatch = element('i', undefined, 'swatch');
    swatch.style.setProperty('--point-color', color);
    swatch.setAttribute('aria-hidden', 'true');
    const share = (count / visiblePeople.length * 100).toFixed(1);
    const value = dimension === 'gender' ? `${count} 人 · ${share}%` : `${count} 人`;
    entry.append(swatch, document.createTextNode(label), element('b', value));
    return entry;
  }));
}

function renderCase(example) {
  activeCase = example;
  for (const button of caseList.querySelectorAll('button')) {
    button.setAttribute('aria-pressed', String(button.dataset.case === example.key));
  }
  byId('case-size').textContent = `${example.people.length} 人`;
  byId('case-question').textContent = example.questions[0];
  const breakdown = groups(example.people, (person) => person.answers[0]);
  byId('case-bars').replaceChildren(...breakdown.map(({ label, color, count }) => {
    const share = `${(count / example.people.length * 100).toFixed(1)}%`;
    const item = element('li');
    const text = element('div', undefined, 'bar-text');
    text.append(element('span', label), element('b', `${count} 人 · ${share}`));
    const track = element('div', undefined, 'bar-track');
    const fill = element('i', undefined, 'bar-fill');
    fill.style.setProperty('--share', share);
    fill.style.setProperty('--point-color', color);
    track.append(fill);
    item.append(text, track);
    return item;
  }));
}

function definition(label, value) {
  const entry = element('div');
  entry.append(element('dt', label), element('dd', value));
  return entry;
}

function showDialog() {
  const { attributes, answers, example, history, name } = selected;
  byId('dialog-title').textContent = name;
  byId('dialog-case').textContent = `${example.title} · 内置合成样本`;
  byId('dialog-attributes').replaceChildren(...Object.entries(attributeLabels)
    .map(([key, label]) => definition(label, attributes[key])));
  byId('dialog-answers').replaceChildren(...example.questions.map((question, index) => definition(question, answers[index])));
  byId('dialog-history').hidden = !history;
  if (history) {
    byId('dialog-timeline').replaceChildren(...history.events.map(({ year, description }) => element('li', `${year} 年 · ${description}`)));
    byId('dialog-belief').textContent = `形成的信念：${history.belief}`;
  }
  dialog.showModal();
}

function selectScene() {
  const example = cases.find(({ key }) => key === scene.value);
  if (example) renderCase(example);
  renderMatrix();
}

matrix.addEventListener('click', (event) => {
  const point = event.target.closest('.point');
  if (point) updateProfile(Number(point.dataset.index));
});

matrix.addEventListener('keydown', (event) => {
  const point = event.target.closest('.point');
  if (!point) return;
  const index = Number(point.dataset.index);
  const columns = Number(getComputedStyle(matrix).getPropertyValue('--columns'));
  const movement = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns };
  if (!(event.key in movement)) return;
  event.preventDefault();
  const next = Math.min(visiblePeople.length - 1, Math.max(0, index + movement[event.key]));
  updateProfile(next);
  selectedPoint.focus();
});

caseList.addEventListener('click', (event) => {
  const button = event.target.closest('[data-case]');
  if (button) renderCase(cases.find(({ key }) => key === button.dataset.case));
});

byId('case-explore').addEventListener('click', () => {
  if (!activeCase) return;
  scene.value = activeCase.key;
  dimensions.querySelector('[value="marketing_preference"]').checked = true;
  selectScene();
});
byId('open-profile').addEventListener('click', showDialog);
byId('previous-person').addEventListener('click', () => updateProfile(Number(selectedPoint.dataset.index) - 1));
byId('next-person').addEventListener('click', () => updateProfile(Number(selectedPoint.dataset.index) + 1));
dimensions.addEventListener('change', renderMatrix);
scene.addEventListener('change', selectScene);

async function initialize() {
  byId('matrix-status').textContent = '正在载入示例';
  byId('matrix-status').hidden = false;
  const response = await fetch('./marketing-examples.json');
  if (!response.ok) throw new Error(`Demo data returned ${response.status}`);
  cases = await response.json();
  for (const example of cases) {
    scene.add(new Option(example.title, example.key));
    for (const person of example.people) person.example = example;
  }
  people = cases.flatMap((example) => example.people);
  renderMatrix();
  renderCase(cases[0]);
  byId('matrix-status').hidden = true;
  scene.disabled = false;
  dimensions.disabled = false;
  byId('open-profile').disabled = false;
  for (const button of caseList.querySelectorAll('button')) button.disabled = false;
}

initialize().catch((error) => {
  byId('matrix-status').textContent = '示例载入失败，请刷新后重试。';
  console.error(error);
});
