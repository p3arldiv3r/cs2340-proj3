/* Shared progressive enhancement. Conversation text stays in this page's DOM. */
(() => {
  'use strict';
  const root = document.documentElement;
  const readPreference = key => { try { return localStorage.getItem(key); } catch { return null; } };
  const savePreference = (key, value) => { try { localStorage.setItem(key, value); } catch { /* Storage is optional. */ } };
  const sizes = ['standard', 'large', 'largest'];
  function setTextSize(size) {
    root.dataset.textSize = sizes.includes(size) ? size : 'standard';
    document.querySelectorAll('[data-text-size]').forEach(button => {
      if (button.tagName === 'BUTTON') button.setAttribute('aria-pressed', String(button.dataset.textSize === root.dataset.textSize));
    });
  }
  // The Color buttons use data-color, not data-contrast: <html> carries
  // data-contrast, so a [data-contrast] selector would match the whole page.
  function setContrast(enabled) {
    root.dataset.contrast = String(enabled);
    document.querySelectorAll('button[data-color]').forEach(button => {
      button.setAttribute('aria-pressed', String((button.dataset.color === 'high-contrast') === enabled));
    });
  }
  setTextSize(readPreference('garden.textSize'));
  setContrast(readPreference('garden.contrast') === 'true');
  document.querySelectorAll('button[data-text-size]').forEach(button => button.addEventListener('click', () => {
    setTextSize(button.dataset.textSize);
    savePreference('garden.textSize', root.dataset.textSize);
  }));
  document.querySelectorAll('button[data-color]').forEach(button => button.addEventListener('click', () => {
    setContrast(button.dataset.color === 'high-contrast');
    savePreference('garden.contrast', root.dataset.contrast);
  }));

  const staffMenu = document.querySelector('details[data-staff-menu]');
  if (staffMenu) {
    document.addEventListener('click', event => {
      if (staffMenu.open && !staffMenu.contains(event.target)) staffMenu.open = false;
    });
    staffMenu.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || !staffMenu.open) return;
      staffMenu.open = false;
      staffMenu.querySelector('summary').focus();
    });
  }

  const popup = document.querySelector('#chat-popup');
  let opener;
  document.querySelectorAll('[data-open-chat]').forEach(trigger => trigger.addEventListener('click', event => {
    if (!popup || typeof popup.showModal !== 'function') return; // Link remains a usable fallback.
    event.preventDefault();
    opener = trigger;
    popup.showModal();
    trigger.setAttribute('aria-expanded', 'true');
    popup.querySelector('[data-question-input]').focus();
  }));
  popup?.querySelector('[data-close-chat]')?.addEventListener('click', () => popup.close());
  popup?.addEventListener('close', () => {
    stopReading();
    opener?.setAttribute('aria-expanded', 'false');
    opener?.focus();
  });

  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  function message(author, text) {
    const article = element('article', `message message-${author === 'You' ? 'user' : 'assistant'}`);
    article.append(element('p', 'message-label', author), element('div', 'answer-copy', text));
    return article;
  }
  function appendAnswer(article, answer) {
    if (answer.from_web) article.append(element('p', 'web-notice', 'From the web. Our team hasn’t checked this page yet, so please confirm details on the original page.'));
    if (answer.sources?.length) {
      const labels = { factual: 'Facts', explanation: 'Explaining', recommendation: 'Suggestions', program_list: 'Your list', groups: 'Interest groups' };
      article.append(element('p', 'intent-pill', labels[answer.intent] || 'Facts'));
    }
    if (answer.recommendations?.length) {
      const list = element('div', 'recommendation-list');
      list.setAttribute('aria-label', 'Suggested activities');
      for (const activity of answer.recommendations) {
        const card = element('article', 'recommendation-card');
        const heading = element('h3', '', activity.title + ' ');
        heading.append(element('span', 'recommendation-citation', `[${activity.source_number}]`));
        card.append(heading);
        if (activity.tags?.length) {
          const tags = element('div', 'recommendation-tags');
          tags.setAttribute('aria-label', 'Activity details');
          for (const tag of activity.tags) tags.append(element('span', 'recommendation-tag', tag));
          card.append(tags);
        }
        card.append(element('p', '', activity.description));
        if (activity.schedule) {
          const when = element('p', 'recommendation-schedule');
          when.append(element('strong', '', 'When:'), ` ${activity.schedule}`);
          card.append(when);
        }
        if (activity.calendar_url) card.append(calendarLink(activity.calendar_url, 'Add to My calendar', activity.title));
        list.append(card);
      }
      article.append(list);
      if (answer.calendar_url) {
        const actions = element('p', 'calendar-actions');
        actions.append(calendarLink(answer.calendar_url, 'Choose programs for My calendar'));
        article.append(actions);
      }
    } else {
      article.append(element('div', 'answer-copy', answer.text));
    }
    if (answer.group_actions?.length) {
      const actions = element('div', 'form-actions');
      for (const action of answer.group_actions) actions.append(calendarLink(action.url, action.label));
      article.append(actions);
    }
    appendSources(article, answer.sources);
  }

  // Calendar links go to our own choose-and-review page; only same-origin paths are used.
  function calendarLink(href, label, title) {
    const link = element('a', title ? 'button button-secondary calendar-link' : 'button calendar-link', label);
    const url = new URL(href, window.location.origin);
    if (url.origin === window.location.origin) link.href = url.pathname + url.search;
    if (title) link.append(element('span', 'visually-hidden', `: ${title}`));
    return link;
  }

  // Read aloud uses the browser's own voice, so there is nothing to install.
  // Buttons are only added where the browser supports speech.
  const speech = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window ? window.speechSynthesis : null;
  const blockSelector = 'h1,h2,h3,h4,p,li,dt,dd,th,td,blockquote,summary,.answer-copy';
  const inlineSelector = 'a,button,.recommendation-tag';
  const skipSelector = '[aria-hidden="true"],[hidden],script,style,form,.read-aloud,.message-label,.intent-pill,.quick-questions,.source-list,.recommendation-citation';
  function readableText(container) {
    const copy = container.cloneNode(true);
    copy.querySelectorAll(skipSelector).forEach(node => node.remove());
    copy.querySelectorAll('br').forEach(br => br.replaceWith('\n'));
    // Innermost blocks, plus links and buttons that sit outside any block, in reading order.
    return [...copy.querySelectorAll(`${blockSelector},${inlineSelector}`)]
      .filter(node => node.matches(blockSelector) ? !node.querySelector(blockSelector) : !node.parentElement.closest(blockSelector))
      .map(node => node.textContent.replace(/[^\S\n]+/g, ' ').trim())
      .filter(Boolean);
  }
  let readingButton;
  let readingSession = 0;
  let utterances = []; // Held so Chrome does not drop their end events.
  function showReading(button, reading) {
    button.querySelector('[data-read-icon]').textContent = reading ? '■' : '▶\uFE0E';
    button.querySelector('[data-read-label]').textContent = reading ? 'Stop reading' : button.dataset.idleLabel;
  }
  function stopReading() {
    if (!speech) return;
    readingSession += 1;
    speech.cancel();
    utterances = [];
    if (readingButton) showReading(readingButton, false);
    readingButton = undefined;
  }
  function toggleReading(button, chunks) {
    const wasReading = readingButton === button;
    stopReading();
    if (wasReading) return;
    // One sentence per utterance: Chrome stops long utterances partway through.
    const sentences = chunks.flatMap(chunk => chunk.split(/\n+/)).flatMap(chunk => chunk.match(/[^.!?]+(?:[.!?]+|$)/g) || [chunk]).map(text => text.trim()).filter(Boolean);
    if (!sentences.length) return;
    const session = readingSession;
    readingButton = button;
    showReading(button, true);
    utterances = sentences.map(text => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = root.lang || 'en';
      utterance.rate = 0.9;
      return utterance;
    });
    const last = utterances[utterances.length - 1];
    last.onend = last.onerror = () => { if (session === readingSession) stopReading(); };
    utterances.forEach(utterance => speech.speak(utterance));
  }
  function readAloudButton(idleLabel, getChunks) {
    const button = element('button', 'read-aloud');
    button.type = 'button';
    button.dataset.idleLabel = idleLabel;
    const icon = element('span', '', '▶\uFE0E');
    icon.setAttribute('aria-hidden', 'true');
    icon.dataset.readIcon = '';
    const label = element('span', '', idleLabel);
    label.dataset.readLabel = '';
    button.append(icon, label);
    button.addEventListener('click', () => toggleReading(button, getChunks()));
    return button;
  }
  function addReadAloud(article) {
    if (!speech) return;
    const button = readAloudButton('Read aloud', () => readableText(article));
    const label = article.querySelector('.message-label');
    if (label) label.after(button); else article.prepend(button);
  }
  if (speech) {
    const main = document.querySelector('main');
    document.querySelector('.reading-controls')?.append(readAloudButton('Read page aloud', () => readableText(main)));
    document.querySelectorAll('.message-assistant').forEach(addReadAloud);
    window.addEventListener('pagehide', stopReading);
  }

  function appendSources(article, sources) {
    if (!sources?.length) return;
    const wrapper = element('div', 'source-list');
    wrapper.append(element('h3', '', 'Sources used'));
    const list = element('ol');
    for (const source of sources) {
      const item = element('li');
      const details = element('details', 'source-detail');
      details.append(element('summary', '', `Source ${source.number}: ${source.title}`));
      const content = element('div', 'source-content');
      content.append(element('p', 'record-id', `Record ID: ${source.external_id}`), element('blockquote', '', source.excerpt));
      let url;
      try { url = new URL(source.url); } catch { /* File sources have no URL. */ }
      if (url && ['http:', 'https:'].includes(url.protocol)) {
        const link = element('a', '', `Read original: ${source.title} ↗`);
        link.href = url.href;
        link.rel = 'noopener noreferrer';
        content.append(link);
      } else {
        content.append(element('p', 'muted', source.external_id?.startsWith('group-') ? 'Saved community group record. Review the group for current details.' : 'This document was provided as a file. The supporting passage is shown above.'));
      }
      details.append(content);
      item.append(details);
      list.append(item);
    }
    wrapper.append(list);
    article.append(wrapper);
  }

  document.querySelectorAll('[data-chat-root]').forEach(surface => {
    const form = surface.querySelector('[data-chat-form]');
    const input = surface.querySelector('[data-question-input]');
    const log = surface.querySelector('[data-chat-log]');
    const errors = surface.querySelector('[data-chat-errors]');
    const status = surface.querySelector('[data-chat-status]');
    const send = surface.querySelector('[data-send]');
    const stop = surface.querySelector('[data-stop]');
    let controller;
    surface.querySelectorAll('[data-quick-question]').forEach(button => button.addEventListener('click', () => {
      input.value = button.dataset.quickQuestion;
      input.focus();
    }));
    stop.addEventListener('click', () => controller?.abort());
    // Enter sends; Shift+Enter adds a new line. Skip while an IME is composing text.
    input.addEventListener('keydown', event => {
      if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
      event.preventDefault();
      if (typeof form.requestSubmit === 'function') form.requestSubmit(); else send.click();
    });
    form.addEventListener('submit', async event => {
      if (!window.fetch || !window.AbortController) return;
      event.preventDefault();
      if (controller) return;
      const question = input.value.trim();
      if (!question || question.length > 1000) {
        errors.textContent = 'Enter a question between 1 and 1,000 characters.';
        errors.hidden = false;
        input.focus();
        return;
      }
      errors.hidden = true;
      errors.textContent = '';
      controller = new AbortController();
      const timeout = window.setTimeout(() => controller?.abort(), 30000);
      send.hidden = true;
      stop.hidden = false;
      if (document.activeElement === send) stop.focus();
      status.textContent = 'Looking through our sources…';
      form.setAttribute('aria-busy', 'true');
      try {
        const body = new FormData(form);
        body.set('question', question);
        const response = await fetch(form.dataset.endpoint, { method: 'POST', body, signal: controller.signal, credentials: 'same-origin', headers: { Accept: 'application/json' } });
        if (!(response.headers.get('content-type') || '').includes('application/json')) throw new Error('We could not answer right now. Refresh the page and try again.');
        const answer = await response.json();
        if (!response.ok) throw new Error(answer.error || 'We could not answer right now. Please try again shortly.');
        const reply = element('article', 'message message-assistant');
        reply.append(element('p', 'message-label', 'Assistant'));
        appendAnswer(reply, answer);
        addReadAloud(reply);
        const turn = element('div', 'chat-turn');
        turn.append(message('You', question), reply);
        log.append(turn);
        // Preserve any new draft typed while this answer was being prepared.
        if (input.value.trim() === question) input.value = '';
        // Show the start of the new turn so long answers are read from the top down.
        log.scrollTop += turn.getBoundingClientRect().top - log.getBoundingClientRect().top - 12;
        status.textContent = '';
      } catch (error) {
        errors.textContent = error.name === 'AbortError' ? 'The request stopped. Your question is still here; you can send it again.' : error.message;
        errors.hidden = false;
        status.textContent = '';
      } finally {
        window.clearTimeout(timeout);
        controller = undefined;
        form.removeAttribute('aria-busy');
        send.hidden = false;
        stop.hidden = true;
        // Do not move focus away from a different page control or a closed popup.
        if (document.activeElement === stop) input.focus();
      }
    });
  });
})();
