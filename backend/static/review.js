const get = id => document.getElementById(id);
const form = get('assessment');
const requirements = get('requirements');
const findings = get('findings');
const maxRequirements = 8;
const originals = {
  plans: 'Писал и сопровождал Python-скрипты. FastAPI и PostgreSQL планирую изучить в следующем году.',
  team: 'В проекте Python, FastAPI и PostgreSQL использовали коллеги. Я оформлял макеты в Figma и вёл документацию.'
};
const exampleRequirements = [
  ['python', 'Самостоятельная разработка на Python'],
  ['fastapi', 'Самостоятельная разработка HTTP API на FastAPI'],
  ['postgresql', 'Практическая работа с PostgreSQL']
];
const reasons = {
  model_unavailable: 'Модель недоступна.',
  context_limit: 'Текст и требования превышают лимит обработки.',
  invalid_model_output: 'Ответ модели не прошёл проверку.',
  evidence_tool_timeout: 'Истекло время проверки цитат.',
  tool_timeout: 'Истекло время проверки цитат.'
};
let nextId = 1;
let rows = [];
let reviewedInput;
let busy = false;
let activeReview;

function node(tag, value = '', className = '') {
  const element = document.createElement(tag);
  element.textContent = value;
  element.className = className;
  return element;
}

function markEdited() {
  get('stale').hidden = !reviewedInput ||
    JSON.stringify(readInput()) === JSON.stringify(reviewedInput);
}

function syncRequirements() {
  const items = [...requirements.children];
  items.forEach((item, index) => {
    item.querySelector('label').textContent = 'Требование ' + (index + 1);
    const remove = item.querySelector('button');
    remove.disabled = items.length === 1;
    remove.setAttribute('aria-label', 'Удалить требование ' + (index + 1));
  });
  get('requirement-count').textContent = items.length + ' из ' + maxRequirements;
  get('add-requirement').disabled = items.length === maxRequirements;
  markEdited();
}

function addRequirement(text = '', id = '', focus = false) {
  if (requirements.children.length >= maxRequirements) return;
  const item = node('div', '', 'requirement');
  const input = node('input');
  input.id = 'criterion-' + nextId++;
  input.dataset.requirementId = id || input.id;
  input.value = text;
  input.maxLength = 250;
  input.required = true;
  input.placeholder = 'Например, самостоятельная разработка API на FastAPI';
  const label = node('label');
  label.htmlFor = input.id;
  const remove = node('button', 'Удалить', 'secondary');
  remove.type = 'button';
  remove.addEventListener('click', () => {
    const target = item.nextElementSibling || item.previousElementSibling;
    item.remove();
    syncRequirements();
    target.querySelector('input').focus();
  });
  item.append(label, input, remove);
  requirements.append(item);
  syncRequirements();
  if (focus) input.focus();
}

function readInput() {
  return {
    vacancy_revision: get('vacancy').value.trim(),
    resume_text: get('resume').value.trim(),
    requirements: Array.from(requirements.querySelectorAll('input'), input => ({
      id: input.dataset.requirementId,
      text: input.value.trim()
    }))
  };
}

function status(message, warning = false) {
  const element = get('form-status');
  element.hidden = !message;
  element.textContent = message;
  element.classList.toggle('warning', warning);
}

function validate() {
  const inputs = [get('vacancy'), get('resume'), ...requirements.querySelectorAll('input')];
  for (const input of inputs) {
    input.setCustomValidity(input.value.trim() ? '' : 'Заполните поле.');
  }
  return form.reportValidity();
}

function updateCopyButtons() {
  get('copy-questions').disabled = !rows.some(row => row.chosen && row.question.trim());
}

function appendQuestion(card, row) {
  const box = node('div', '', 'question');
  const label = node('label', 'Вопрос для собеседования');
  const question = node('textarea');
  question.id = 'question-' + row.id;
  question.rows = 2;
  question.value = row.question;
  label.htmlFor = question.id;
  const choose = node('label', '', 'choose');
  const checked = node('input');
  checked.type = 'checkbox';
  checked.checked = row.chosen;
  choose.append(checked, 'Включить в список вопросов');
  question.addEventListener('input', () => {
    row.question = question.value;
    updateCopyButtons();
  });
  checked.addEventListener('change', () => {
    row.chosen = checked.checked;
    updateCopyButtons();
  });
  box.append(label, question, choose);
  card.append(box);
}

function manualControls(card, row, badge) {
  const box = node('div', '', 'manual-row');
  const label = node('label', 'Решение по требованию');
  const decision = node('select');
  decision.id = 'decision-' + row.id;
  label.htmlFor = decision.id;
  decision.append(new Option('Нужно уточнить', 'open'), new Option('Подтверждено вручную', 'confirmed'));
  const noteLabel = node('label', 'Основание или заметка');
  const note = node('textarea');
  note.id = 'note-' + row.id;
  note.rows = 2;
  noteLabel.htmlFor = note.id;
  note.addEventListener('input', () => { row.note = note.value; });
  decision.addEventListener('change', () => {
    row.confirmed = decision.value === 'confirmed';
    badge.textContent = row.confirmed ? 'Подтверждено вручную' : 'Нужно уточнить';
    badge.classList.toggle('open', !row.confirmed);
  });
  box.append(label, decision, noteLabel, note);
  card.append(box);
}

function renderFinding(row, manual) {
  const card = node('article', '', 'finding');
  const header = node('header');
  const badge = node('span', row.quote ? 'Есть цитата' : 'Нужно уточнить', row.quote ? 'badge' : 'badge open');
  header.append(node('h3', row.title), badge);
  card.append(header);
  if (row.quote) {
    card.append(node('blockquote', row.quote));
    const actions = node('div', '', 'actions');
    const locate = node('button', 'Найти в резюме', 'secondary');
    locate.type = 'button';
    locate.addEventListener('click', () => {
      const resume = get('resume');
      const index = resume.value.indexOf(row.quote);
      if (index < 0) {
        status('Цитату не удалось найти в текущем тексте. Проверьте исходное резюме вручную.', true);
        return;
      }
      resume.focus();
      resume.setSelectionRange(index, index + row.quote.length);
    });
    const reopen = node('button', 'Оставить открытым', 'secondary');
    reopen.type = 'button';
    reopen.addEventListener('click', () => {
      row.quote = '';
      row.question = 'Какой результат вашей личной работы подтверждает требование «' + row.title + '»?';
      const next = renderFinding(row, false);
      card.replaceWith(next);
      next.querySelector('textarea').focus();
      updateCopyButtons();
    });
    actions.append(locate, reopen);
    card.append(actions);
  } else {
    if (manual) manualControls(card, row, badge);
    appendQuestion(card, row);
  }
  return card;
}

function display(input, response, error = '') {
  reviewedInput = input;
  const manual = !response || response.state === 'manual_review';
  const matches = new Map((response?.findings ?? []).map(item => [item.requirement_id, item]));
  rows = input.requirements.map(requirement => {
    const match = matches.get(requirement.id);
    const quote = !manual && match?.status === 'evidenced' &&
      typeof match.evidence?.quote === 'string' && input.resume_text.includes(match.evidence.quote)
      ? match.evidence.quote : '';
    return {
      id: requirement.id,
      title: requirement.text,
      quote,
      question: !manual ? match?.question || (!quote ? 'Какой личный практический опыт подтверждает «' + requirement.text + '»?' : '') : '',
      chosen: false,
      confirmed: false,
      note: ''
    };
  });
  const summary = get('result-summary');
  if (manual) {
    summary.textContent = (error || reasons[response?.reason] || 'Автоматический разбор не завершился.') +
      ' Сверьте резюме с требованиями и отметьте результат вручную.';
  } else if (rows.every(row => !row.quote)) {
    summary.textContent = 'Свидетельства не найдены. Уточните все требования.';
  } else {
    summary.textContent = 'Сверьте цитаты с резюме и проверьте, что они описывают личный вклад кандидата.';
  }
  summary.classList.toggle('warning', manual);
  get('next-step').value = '';
  get('copy-fallback').hidden = true;
  get('copy-status').hidden = true;
  findings.replaceChildren(...rows.map(row => renderFinding(row, manual)));
  get('result').hidden = false;
  get('empty').hidden = true;
  markEdited();
  updateCopyButtons();
  get('results-heading').focus();
}

function setBusy(value) {
  busy = value;
  for (const id of ['fields', 'submit', 'example']) get(id).disabled = value;
  get('load-example').disabled = value || !get('example').value;
  get('submit').textContent = value ? 'Идёт разбор…' : 'Проверить отклик';
}

form.addEventListener('input', event => {
  event.target.setCustomValidity?.('');
  markEdited();
});
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (busy || !validate()) return;
  const input = readInput();
  setBusy(true);
  status('Проверяем резюме по требованиям. Можно перейти к ручному разбору.');
  const request = new AbortController();
  activeReview = request;
  const timeout = setTimeout(() => request.abort(new DOMException('Timed out', 'TimeoutError')), 60000);
  try {
    const response = await fetch('./v1/ai/assessments', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(input),
      signal: request.signal
    });
    if (response.status === 422) {
      status('Проверьте вакансию, резюме и список требований. Данные остались в форме.', true);
      return;
    }
    if (response.status === 503) {
      display(input, null, 'Сервис временно недоступен. Повторите оценку позднее.');
    } else if (response.status === 429) {
      display(input, null, 'Слишком много запросов. Повторите оценку позднее.');
    } else {
      if (!response.ok) throw new Error('Assessment failed');
      const result = await response.json();
      if (!['manual_review', 'evidence_ready'].includes(result.state) || !Array.isArray(result.findings)) {
        throw new Error('Unexpected assessment response');
      }
      display(input, result);
    }
    status('');
  } catch {
    if (request.signal.reason?.name !== 'AbortError') {
      display(input, null, 'Не удалось получить ответ от сервиса.');
      status('');
    }
  } finally {
    clearTimeout(timeout);
    activeReview = undefined;
    setBusy(false);
  }
});

get('manual').addEventListener('click', () => {
  if (validate()) {
    activeReview?.abort();
    status('');
    display(readInput(), null, 'Ручной разбор.');
  }
});
get('add-requirement').addEventListener('click', () => addRequirement('', '', true));
get('example').addEventListener('change', () => {
  get('load-example').disabled = busy || !get('example').value;
});
get('load-example').addEventListener('click', () => {
  const sample = originals[get('example').value];
  if (!sample) return;
  if (Object.values(readInput()).some(value => typeof value === 'string' && value) ||
      readInput().requirements.some(item => item.text)) {
    if (!window.confirm('Заменить введённые данные учебным примером?')) return;
  }
  get('vacancy').value = 'Python backend · учебная рубрика';
  get('resume').value = sample;
  get('vacancy').setCustomValidity('');
  get('resume').setCustomValidity('');
  requirements.replaceChildren();
  for (const [id, text] of exampleRequirements) addRequirement(text, id);
  status('');
  get('resume').focus();
});

const selectedQuestions = () => rows.filter(row => row.chosen && row.question.trim())
  .map(row => row.title + ' — ' + row.question.trim());

async function copy(text) {
  const feedback = get('copy-status');
  const fallback = get('copy-fallback');
  fallback.hidden = true;
  feedback.hidden = false;
  try {
    await navigator.clipboard.writeText(text);
    feedback.textContent = 'Скопировано.';
  } catch {
    fallback.value = text;
    fallback.hidden = false;
    fallback.focus();
    fallback.select();
    feedback.textContent = 'Текст выделен. Нажмите Ctrl+C или ⌘C, чтобы скопировать.';
  }
}

get('copy-questions').addEventListener('click', () => copy(selectedQuestions().join('\n')));
get('copy-notes').addEventListener('click', () => {
  const lines = rows.map(row => {
    const state = row.confirmed ? 'подтверждено вручную' : row.quote ? 'есть цитата для сверки' : 'нужно уточнить';
    const detail = row.note.trim() || row.quote;
    return row.title + ' — ' + state + (detail ? '. ' + detail : '');
  });
  const questions = selectedQuestions();
  const next = get('next-step').value.trim();
  if (questions.length) lines.push('', 'Вопросы к собеседованию', ...questions);
  if (next) lines.push('', 'Следующий шаг', next);
  copy([reviewedInput.vacancy_revision, '', ...lines].join('\n'));
});
get('data-notice').hidden = window.isSecureContext;
addRequirement();
