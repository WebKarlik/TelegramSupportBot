'use strict';

const tg = window.Telegram?.WebApp;
const $ = (id) => document.getElementById(id);

const MEDIA = {
  photo: '🖼 Фото', animation: '🎞 GIF', video: '🎬 Видео', video_note: '⏺ Видеосообщение',
  voice: '🎤 Голосовое', audio: '🎵 Аудио', sticker: '🏷 Стикер', document: '📎 Файл',
};
const POLL_INTERVAL = 7000;

const state = { me: null, tab: 'open', query: '', ticketId: null, lastMessageId: 0, lastDay: '' };
const drafts = new Map();

// --- Вспомогательное ---

async function request(method, path, body) {
  const response = await fetch('api/' + path, {
    method,
    headers: {
      Authorization: 'tma ' + tg.initData,
      ...(body && { 'Content-Type': 'application/json' }),
    },
    body: body && JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || 'Ошибка ' + response.status);
  }
  return response;
}

const api = async (...args) => (await request(...args)).json();

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((child) => child !== null));
  return node;
}

function toast(text) {
  const node = el('div', { className: 'toast', textContent: text });
  document.body.append(node);
  setTimeout(() => node.remove(), 3000);
}

function ask(text) {
  return new Promise((resolve) => {
    try {
      tg.showConfirm(text, resolve);
    } catch {
      resolve(window.confirm(text));
    }
  });
}

// Блокирует кнопку на время действия и показывает ошибку, если она случилась.
async function run(button, action) {
  button.disabled = true;
  try {
    await action();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
}

const time = (date) => date.toLocaleTimeString('ru', { hour: '2-digit', minute: '2-digit' });
const day = (date) => date.toLocaleDateString('ru', { day: 'numeric', month: 'long', year: 'numeric' });

function shortDate(value) {
  const date = new Date(value);
  return date.toDateString() === new Date().toDateString()
    ? time(date)
    : date.toLocaleDateString('ru', { day: 'numeric', month: 'short' });
}

function preview(ticket) {
  const media = ticket.last_media ? MEDIA[ticket.last_media] + ' ' : '';
  return (ticket.last_sender === 'admin' ? 'Ответ: ' : '') + media + (ticket.last_text || '');
}

// --- Список обращений ---

let listRequest = 0;

async function loadList(silent = false) {
  const current = ++listRequest;
  try {
    const params = new URLSearchParams({ status: state.tab, q: state.query });
    const { tickets, stats } = await api('GET', 'tickets?' + params);
    if (current !== listRequest || state.tab === 'admins') return;
    $('stats').textContent = `Ждут ответа: ${stats.waiting} · Открыто: ${stats.open} · Закрыто: ${stats.closed}`;
    $('content').replaceChildren(
      tickets.length
        ? el('div', { className: 'card' }, ...tickets.map(ticketItem))
        : el('div', { className: 'empty', textContent: state.query ? 'Ничего не найдено' : 'Обращений нет' }),
    );
  } catch (error) {
    if (!silent) toast(error.message);
  }
}

function ticketItem(ticket) {
  const waiting = ticket.status === 'open' && ticket.last_sender === 'user';
  return el('button', { className: 'item', onclick: () => openTicket(ticket.id) },
    el('div', { className: 'line' },
      el('span', { className: 'name', textContent: `${ticket.name} · ${ticket.user_name}` }),
      waiting ? el('span', { className: 'waiting', textContent: 'ждёт' }) : null,
      ticket.status === 'closed' ? el('span', { className: 'hint', textContent: 'закрыто' }) : null,
      el('span', { className: 'hint', textContent: shortDate(ticket.updated_at) })),
    el('div', { className: 'preview', textContent: preview(ticket) }));
}

// --- Обращение ---

function openTicket(id) {
  Object.assign(state, { ticketId: id, lastMessageId: 0, lastDay: '' });
  $('home').hidden = true;
  $('ticket').hidden = false;
  $('composer').hidden = true;
  $('closed-note').hidden = true;
  $('ticket-head').replaceChildren();
  $('messages').replaceChildren();
  $('reply').value = drafts.get(id) || '';
  tg.BackButton.show();
  loadTicket();
}

function showHome() {
  state.ticketId = null;
  $('ticket').hidden = true;
  $('home').hidden = false;
  tg.BackButton.hide();
  selectTab(state.tab);
}

async function loadTicket(silent = false) {
  const id = state.ticketId;
  try {
    const { ticket, messages } = await api('GET', 'tickets/' + id);
    if (id !== state.ticketId) return;
    renderHead(ticket);
    $('composer').hidden = ticket.status === 'closed';
    $('closed-note').hidden = ticket.status === 'open';
    resizeReply();
    appendMessages(messages);
  } catch (error) {
    if (silent || id !== state.ticketId) return;
    toast(error.message);
    if (!state.lastMessageId) showHome();
  }
}

function renderHead(ticket) {
  const isOpen = ticket.status === 'open';
  const details = el('div', { className: 'hint' });
  if (ticket.username) {
    const link = el('a', { href: 'https://t.me/' + ticket.username, textContent: '@' + ticket.username });
    link.onclick = (event) => {
      event.preventDefault();
      tg.openTelegramLink(link.href);
    };
    details.append(link, ' · ');
  }
  details.append('ID ' + ticket.user_id);

  const button = el('button', { className: 'button plain', textContent: isOpen ? 'Закрыть' : 'Открыть заново' });
  button.onclick = () => run(button, async () => {
    if (isOpen && !(await ask(`Закрыть обращение ${ticket.name}? Пользователь получит уведомление.`))) return;
    await api('POST', `tickets/${ticket.id}/${isOpen ? 'close' : 'reopen'}`);
    if (state.ticketId !== ticket.id) return;
    if (isOpen) showHome();
    else await loadTicket();
  });
  $('ticket-head').replaceChildren(
    el('div', {}, el('div', { className: 'name', textContent: `${ticket.name} · ${ticket.user_name}` }), details),
    button,
  );
}

// Добавляет только новые сообщения, чтобы не сбрасывать открытые вложения.
function appendMessages(messages) {
  const fresh = messages.filter((message) => message.id > state.lastMessageId);
  if (!fresh.length) return;
  const isFirstLoad = state.lastMessageId === 0;
  const atBottom = window.innerHeight + window.scrollY >= document.body.scrollHeight - 80;
  for (const message of fresh) {
    const date = new Date(message.created_at);
    if (day(date) !== state.lastDay) {
      state.lastDay = day(date);
      $('messages').append(el('div', { className: 'day', textContent: state.lastDay }));
    }
    const author = message.admin_id === state.me.user_id ? 'Вы' : message.admin_name || 'Админ';
    $('messages').append(el('div', { className: 'bubble ' + message.sender },
      message.media_type ? attachment(message) : null,
      message.text ? el('div', { className: 'text', textContent: message.text }) : null,
      el('div', { className: 'meta', textContent: (message.sender === 'admin' ? author + ' · ' : '') + time(date) })));
  }
  state.lastMessageId = fresh.at(-1).id;
  if (isFirstLoad || atBottom) window.scrollTo(0, document.body.scrollHeight);
}

function attachment(message) {
  const label = MEDIA[message.media_type] || MEDIA.document;
  const button = el('button', { className: 'attachment' });

  const sendToChat = () => {
    button.textContent = label + ' — прислать в чат';
    button.onclick = () => run(button, async () => {
      await api('POST', `messages/${message.id}/send`);
      toast('Файл отправлен вам в чат с ботом');
    });
  };
  const show = () => run(button, async () => {
    try {
      const blob = await (await request('GET', `messages/${message.id}/file`)).blob();
      const tag = { image: 'img', video: 'video', audio: 'audio' }[blob.type.split('/')[0]];
      const media = el(tag, { src: URL.createObjectURL(blob) });
      if (tag === 'img') media.alt = label;
      else media.controls = true;
      // Например, анимированный стикер браузер показать не сможет.
      media.onerror = () => {
        media.replaceWith(button);
        sendToChat();
      };
      button.replaceWith(media);
    } catch (error) {
      sendToChat();
      throw error;
    }
  });

  if (message.media_type === 'document') {
    sendToChat();
  } else {
    button.textContent = label + ' — показать';
    button.onclick = show;
    if (message.media_type === 'photo') show();
  }
  return button;
}

function resizeReply() {
  const field = $('reply');
  field.style.height = 'auto';
  field.style.height = field.scrollHeight + 'px';
}

function sendReply() {
  const id = state.ticketId;
  const text = $('reply').value.trim();
  if (!text || $('send').disabled) return;
  run($('send'), async () => {
    await api('POST', `tickets/${id}/reply`, { text });
    drafts.delete(id);
    if (state.ticketId !== id) return;
    $('reply').value = '';
    await loadTicket();
    window.scrollTo(0, document.body.scrollHeight);
  });
}

// --- Админы ---

async function loadAdmins() {
  try {
    const { admins, superadmins } = await api('GET', 'admins');
    if (state.tab !== 'admins') return;
    $('content').replaceChildren(
      addAdminForm(),
      el('div', { className: 'card pad' },
        el('h2', { textContent: 'Админы' }),
        ...(admins.length ? admins.map(adminItem) : [el('div', { className: 'hint', textContent: 'Пока никого нет' })])),
      el('div', { className: 'card pad' },
        el('h2', { textContent: 'Суперадмины' }),
        el('div', { textContent: superadmins.join(', ') }),
        el('div', { className: 'hint', textContent: 'Задаются в файле .env' })),
    );
  } catch (error) {
    toast(error.message);
  }
}

function addAdminForm() {
  const id = el('input', { inputMode: 'numeric', placeholder: 'Telegram ID', required: true });
  const name = el('input', { placeholder: 'Имя (необязательно)', maxLength: 100 });
  const button = el('button', { className: 'button', textContent: 'Добавить' });
  const form = el('form', { className: 'card pad' },
    el('h2', { textContent: 'Новый админ' }), id, name, button,
    el('div', { className: 'hint', textContent: 'Новый админ должен хотя бы раз нажать /start в боте.' }));
  form.onsubmit = (event) => {
    event.preventDefault();
    run(button, async () => {
      await api('POST', 'admins', { user_id: id.value.trim(), name: name.value });
      await loadAdmins();
    });
  };
  return form;
}

function adminItem(admin) {
  const button = el('button', { className: 'danger', textContent: 'Удалить' });
  button.onclick = () => run(button, async () => {
    if (!(await ask(`Удалить ${admin.name || admin.user_id} из админов?`))) return;
    await api('DELETE', 'admins/' + admin.user_id);
    await loadAdmins();
  });
  return el('div', { className: 'line' },
    el('div', { className: 'name' }, admin.name || 'Без имени',
      el('div', { className: 'hint', textContent: 'ID ' + admin.user_id })),
    button);
}

// --- Запуск ---

function selectTab(tab) {
  state.tab = tab;
  for (const button of document.querySelectorAll('#tabs button')) {
    button.classList.toggle('active', button.dataset.tab === tab);
  }
  $('search').hidden = tab === 'admins';
  $('content').replaceChildren();
  if (tab === 'admins') loadAdmins();
  else loadList();
}

function fatal(text) {
  $('fatal').textContent = text;
  $('fatal').hidden = false;
}

async function init() {
  if (!tg?.initData) {
    fatal('🔒 Откройте панель из чата с ботом в Telegram.');
    return;
  }
  tg.ready();
  tg.expand();
  try {
    state.me = await api('GET', 'me');
  } catch (error) {
    fatal('🔒 ' + error.message);
    return;
  }

  $('title').textContent = `Поддержка ${state.me.support_name}`.trim();
  $('admins-tab').hidden = !state.me.is_superadmin;
  tg.BackButton.onClick(showHome);
  $('tabs').onclick = (event) => event.target.dataset.tab && selectTab(event.target.dataset.tab);

  let searchTimer;
  $('search').oninput = (event) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.query = event.target.value.trim();
      loadList();
    }, 300);
  };
  $('reply').oninput = (event) => {
    drafts.set(state.ticketId, event.target.value);
    resizeReply();
  };
  $('reply').onkeydown = (event) => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) sendReply();
  };
  $('composer').onsubmit = (event) => {
    event.preventDefault();
    sendReply();
  };

  const ticketId = Number(new URLSearchParams(location.search).get('ticket'));
  if (ticketId) openTicket(ticketId);
  else showHome();

  setInterval(() => {
    if (document.hidden) return;
    if (state.ticketId) loadTicket(true);
    else if (state.tab !== 'admins') loadList(true);
  }, POLL_INTERVAL);
}

init();
