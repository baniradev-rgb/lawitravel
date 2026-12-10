(function () {
  'use strict';
  var C = window.LAWI_CONFIG || {};
  var D = window.LAWI_DATA || { personas: [], packages: [], budgets: [], faq: [], trust: { partners: [], disclaimer: '' } };
  var personas = D.personas, packages = D.packages;
  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var state = { persona: C.defaultPersona || (personas[0] && personas[0].id), consent: false };

  function $(s, r) { return (r || document).querySelector(s); }
  function $all(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function h(tag, props) {
    var e = document.createElement(tag), kids = Array.prototype.slice.call(arguments, 2);
    Object.keys(props || {}).forEach(function (k) {
      var v = props[k];
      if (v === false || v == null) return;
      if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v;
      else if (k.indexOf('on') === 0) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    });
    kids.forEach(function (k) { if (k == null) return; (Array.isArray(k) ? k : [k]).forEach(function (c) { e.append(c.nodeType ? c : document.createTextNode(c)); }); });
    return e;
  }
  function personaOf(id) { return personas.filter(function (p) { return p.id === id; })[0] || personas[0]; }
  function tripsOf(id) { return packages.filter(function (t) { return t.persona === id; }); }
  function accentVars(el, p) { el.style.setProperty('--accent', p.accent); el.style.setProperty('--fill', p.fill); el.style.setProperty('--on-fill', p.onFill); }

  /* ---------- WhatsApp links ---------- */
  var NOT_SET = '#whatsapp-not-configured';
  function waUrl(text) {
    var n = String(C.whatsappNumber || '').replace(/\D/g, '');
    return n ? 'https://wa.me/' + n + '?text=' + encodeURIComponent(text) : NOT_SET;
  }
  function openText(p) { return 'Hi ' + p.name + ", I'd like to plan a trip with Lawi Vacations and Safaris."; }
  function tripText(t) { return 'Hi ' + personaOf(t.persona).name + ", I'm interested in the " + t.title + '. Could you tell me more about it for my group and dates?'; }
  function toast(msg) {
    var t = $('#toast'); t.textContent = msg; t.classList.add('show');
    clearTimeout(toast.timer); toast.timer = setTimeout(function () { t.classList.remove('show'); }, 4200);
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href="' + NOT_SET + '"]');
    if (a) { e.preventDefault(); toast('The WhatsApp number has not been set up yet. Add it in assets/js/config.js.'); }
  });
  function setPrimaryLinks() {
    var p = personaOf(state.persona), url = waUrl(openText(p));
    $all('[data-wa]').forEach(function (a) {
      a.setAttribute('href', url);
      if (url !== NOT_SET) { a.setAttribute('target', '_blank'); a.setAttribute('rel', 'noopener'); }
      if (a.getAttribute('data-wa') === 'hero') a.textContent = 'Chat on WhatsApp';
    });
  }

  /* ---------- Persona tabs and panel ---------- */
  function renderPersonaTabs() {
    var wrap = $('#persona-tabs'); wrap.textContent = '';
    personas.forEach(function (p) {
      var tab = h('button', { class: 'persona-tab', role: 'tab', id: 'tab-' + p.id, type: 'button', 'aria-controls': 'persona-panel', 'aria-selected': 'false', tabindex: '-1', 'data-id': p.id },
        p.name);
      accentVars(tab, p);
      tab.addEventListener('click', function () { setPersona(p.id); });
      tab.addEventListener('keydown', function (e) {
        var i = personas.map(function (x) { return x.id; }).indexOf(p.id), n = null;
        if (e.key === 'ArrowRight') n = (i + 1) % personas.length; else if (e.key === 'ArrowLeft') n = (i - 1 + personas.length) % personas.length;
        else if (e.key === 'Home') n = 0; else if (e.key === 'End') n = personas.length - 1;
        if (n !== null) { e.preventDefault(); setPersona(personas[n].id); $('#tab-' + personas[n].id).focus(); }
      });
      wrap.append(tab);
    });
  }
  function avatarEl(p, extra) {
    var wrap = h('span', { class: 'avatar ' + extra }, h('img', { src: p.avatar, alt: '', width: '132', height: '132', loading: 'lazy' }), h('span', { class: 'ai-chip', text: 'AI' }));
    accentVars(wrap, p); return wrap;
  }
  function renderPersonaPanel() {
    var p = personaOf(state.persona), panel = $('#persona-panel'); panel.textContent = '';
    panel.setAttribute('aria-labelledby', 'tab-' + p.id);
    panel.className = 'persona-card'; accentVars(panel, p);
    var chat = h('button', { class: 'btn btn-ghost', type: 'button', text: 'Try the web chat with ' + p.name, onclick: function () { openChat(); } });
    var wa = h('a', { class: 'btn btn-primary', 'data-wa': 'panel', href: waUrl(openText(p)), text: 'Chat with ' + p.name + ' on WhatsApp' });
    if (wa.getAttribute('href') !== NOT_SET) { wa.setAttribute('target', '_blank'); wa.setAttribute('rel', 'noopener'); }
    panel.append(
      h('div', { class: 'persona-photo' }, h('img', { src: p.photo || p.avatar, alt: p.photoAlt || '', width: '900', height: '1000', loading: 'lazy' }), h('span', { class: 'ai-label', text: 'AI concierge' })),
      h('div', { class: 'persona-body' },
        h('h3', { text: p.name }), h('p', { class: 'persona-tag', text: p.tag }), h('p', { text: p.blurb }),
        h('ul', { class: 'chips', 'aria-label': 'Regions covered' }, p.regions.map(function (r) { return h('li', { text: r }); })),
        h('div', { class: 'panel-actions' }, wa, chat)));
  }

  /* ---------- Trips ---------- */
  function rateNote() {
    var priced = packages.filter(function (t) { return t.priceFrom != null && t.verifiedOn; });
    var label = C.ratesVerifiedLabel || (priced[0] && priced[0].verifiedOn) || '';
    $('#rates-note').textContent = priced.length
      ? "Indicative 'from' rates, last verified " + label + '. Binding quotes come from licensed operators after they confirm your dates and group.'
      : 'Rates are shared by your concierge. Final binding quotes come from licensed operators after they confirm your dates and group.';
  }
  function money(n, cur) { return new Intl.NumberFormat('en-US', { style: 'currency', currency: cur, maximumFractionDigits: 0 }).format(n); }
  function planeIcon(deg) {
    var NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), g = document.createElementNS(NS, 'g'), path = document.createElementNS(NS, 'path');
    svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('width', '20'); svg.setAttribute('height', '20'); svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('fill', 'currentColor');
    g.setAttribute('transform', 'rotate(' + deg + ' 12 12)');
    path.setAttribute('d', 'M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5z');
    g.append(path); svg.append(g); return svg;
  }
  function rateBlock(t, nights) {
    var nightsLine = nights + (nights === 1 ? ' night' : ' nights');
    if (t.priceFrom != null && t.verifiedOn) {
      var lo = t.priceFrom, hi = t.priceTo != null ? t.priceTo : t.priceFrom, same = lo === hi;
      var per = Math.round(lo / nights), perHi = Math.round(hi / nights);
      return h('p', { class: 'rate' }, same ? 'From ' : 'Range ',
        h('strong', { text: same ? money(lo, t.currency) : money(lo, t.currency) + ' to ' + money(hi, t.currency) }), ' ' + t.basis,
        h('small', { text: nightsLine + ': about ' + (same ? money(per, t.currency) : money(per, t.currency) + ' to ' + money(perHi, t.currency)) + ' per person per night.' }),
        h('small', { text: "Indicative rate. Verified " + t.verifiedOn + '. Binding quote from the operator.' }));
    }
    return h('p', { class: 'rate' }, h('span', { class: 'rate-on-request', text: 'Rate on request' }),
      h('small', { text: nightsLine + '. Your concierge shares an indicative per-person range for your dates, and the operator confirms the binding quote.' }));
  }
  function planItems(t) {
    var last = t.plan.length - 1, n = 0;
    return t.plan.map(function (d, i) {
      var marker;
      if (i === 0) marker = h('span', { class: 'tl-travel', role: 'img', 'aria-label': 'Arrival' }, planeIcon(125));
      else if (i === last) marker = h('span', { class: 'tl-travel', role: 'img', 'aria-label': 'Departure' }, planeIcon(55));
      else { n += 1; marker = h('span', { class: 'tl-day' }, h('small', { text: 'DAY' }), String(n)); }
      var where = (i === 0 ? 'Arrival \u00b7 ' : i === last ? 'Departure \u00b7 ' : '') + d.place;
      return h('li', null, marker, h('div', { class: 'tl-body' }, h('span', { class: 'tl-place', text: where }), h('strong', { text: d.title }), h('span', { class: 'tl-text', text: d.text })));
    });
  }
  function renderTrips() {
    var grid = $('#trip-grid'); grid.textContent = '';
    packages.forEach(function (t) {
      var p = personaOf(t.persona), nights = t.nights || Math.max(t.days - 1, 1), tripDays = Math.max(t.plan.length - 2, 0);
      var pill = h('span', { class: 'pill trip-persona', text: p.name }); accentVars(pill, p);
      var photo = h('div', { class: 'trip-photo', role: 'img', 'aria-label': t.photoAlt, 'data-photo': t.photo }, h('span', { class: 'duration', text: t.days + ' days' }));
      var ask = h('a', { class: 'btn btn-primary', href: waUrl(tripText(t)), text: 'Ask ' + p.name + ' about this trip' });
      if (ask.getAttribute('href') !== NOT_SET) { ask.setAttribute('target', '_blank'); ask.setAttribute('rel', 'noopener'); }
      var detailId = 'trip-detail-' + t.id, label = h('span', { text: 'More details' });
      var more = h('button', { class: 'btn btn-ghost trip-more', type: 'button', 'aria-expanded': 'false', 'aria-controls': detailId }, label);
      var detail = h('div', { class: 'trip-detail', id: detailId, hidden: true },
        h('div', { class: 'trip-plan' }, h('h4', { text: 'Day by day: ' + tripDays + ' trip days, plus arrival and departure' }), h('ol', { class: 'timeline' }, planItems(t))),
        h('aside', { class: 'trip-about' }, h('h4', { text: 'Destination details' }),
          h('ul', { class: 'chips' }, t.places.map(function (x) { return h('li', { text: x }); })),
          h('p', { text: t.about }),
          t.draft ? h('p', { class: 'fine', text: 'Draft itinerary. ' + p.name + ' and a human designer adjust it to your dates, and the licensed operator confirms days, stops and the binding quote.' }) : null));
      more.addEventListener('click', function () {
        var open = more.getAttribute('aria-expanded') !== 'true';
        more.setAttribute('aria-expanded', open ? 'true' : 'false'); detail.hidden = !open; label.textContent = open ? 'Hide details' : 'More details';
      });
      var card = h('article', { class: 'trip', 'data-persona': t.persona },
        h('div', { class: 'trip-main' }, photo,
          h('div', { class: 'trip-info' },
            h('div', { class: 'trip-meta' }, pill, h('span', { text: t.days + ' days, ' + nights + ' nights \u00b7 ' + t.regions })),
            h('h3', { text: t.title }),
            h('ul', { class: 'trip-inc' }, t.inclusions.map(function (i) { return h('li', { text: i }); }))),
          h('div', { class: 'trip-side' }, rateBlock(t, nights), ask, more)),
        detail);
      accentVars(card, p); grid.append(card);
    });
    $all('.trip-photo[data-photo]').forEach(function (el) { loadPhoto(el, el.getAttribute('data-photo')); });
    highlightTrips();
  }
  function highlightTrips() { $all('.trip').forEach(function (c) { c.classList.toggle('is-active-persona', c.getAttribute('data-persona') === state.persona); }); }
  function loadPhoto(el, src, prop) {
    var img = new Image(); img.onload = function () { el.style.setProperty(prop || '--photo', 'url("' + new URL(src, document.baseURI).href + '")'); }; img.src = src;
  }

  /* ---------- Trust, FAQ, forms ---------- */

  function initSteps() {
    var btns = document.querySelectorAll('.step-btn');
    btns.forEach(function (b) {
      b.addEventListener('click', function () {
        var open = b.getAttribute('aria-expanded') === 'true';
        btns.forEach(function (o) {
          o.setAttribute('aria-expanded', 'false');
          document.getElementById(o.getAttribute('aria-controls')).hidden = true;
        });
        if (!open) {
          b.setAttribute('aria-expanded', 'true');
          document.getElementById(b.getAttribute('aria-controls')).hidden = false;
        }
      });
    });
  }

  function renderTrust() {
    var ul = $('#trust-badges'); ul.textContent = '';
    (D.trust.partners || []).filter(function (x) { return x.verified; }).forEach(function (x) { ul.append(h('li', { text: x.label })); });
    if (!ul.children.length) ul.hidden = true;
    $('#trust-disclaimer').textContent = D.trust.disclaimer;
  }
  function renderFaq() {
    var list = $('#faq-list'); list.textContent = '';
    D.faq.forEach(function (f) { list.append(h('details', { class: 'faq' }, h('summary', { text: f.q }), h('p', { text: f.a }))); });
  }
  function fillSelects() {
    var b = $('#f-budget'), i = $('#f-interest');
    D.budgets.forEach(function (x) { b.append(h('option', { value: x.value, text: x.label })); });
    packages.forEach(function (t) { i.append(h('option', { value: t.id, text: t.title })); });
    i.append(h('option', { value: 'custom', text: 'Something different' }));
  }
  function syncInterest() { var first = tripsOf(state.persona)[0]; if (first) $('#f-interest').value = first.id; }

  function digitsOnly(s) { return String(s || '').replace(/\D/g, ''); }
  function fieldError(id, msg) {
    var input = $('#' + id.replace('e-', 'f-')), err = $('#' + id);
    err.textContent = msg || '';
    if (input) { if (msg) input.setAttribute('aria-invalid', 'true'); else input.removeAttribute('aria-invalid'); }
    return !!msg;
  }
  function validateForm(form) {
    var bad = [];
    var name = form.name.value.trim(), nat = digitsOnly(form.phone.value).replace(/^0+/, '');
    if (fieldError('e-name', name.length < 2 ? 'Please enter your full name.' : '')) bad.push('f-name');
    if (fieldError('e-phone', (nat.length < 6 || nat.length > 12) ? 'Enter your WhatsApp number without the country code.' : '')) bad.push('f-phone');
    if (fieldError('e-when', form.when.value.trim().length < 2 ? 'Tell us roughly when you would like to travel.' : '')) bad.push('f-when');
    var a = parseInt(form.adults.value, 10), c = parseInt(form.children.value || '0', 10);
    if (fieldError('e-adults', !(a >= 1 && a <= 40) ? 'Enter 1 to 40 adults.' : '')) bad.push('f-adults');
    if (fieldError('e-children', !(c >= 0 && c <= 20) ? 'Enter 0 to 20 children.' : '')) bad.push('f-children');
    if (fieldError('e-consent', !form.consent.checked ? 'Please agree so we can contact you on WhatsApp.' : '')) bad.push('f-consent');
    return bad;
  }
  function leadFromForm(form) {
    var t = packages.filter(function (x) { return x.id === form.interest.value; })[0];
    var budget = D.budgets.filter(function (x) { return x.value === form.budget.value; })[0];
    return { name: form.name.value.trim(), whatsapp: '+' + form.cc.value + digitsOnly(form.phone.value).replace(/^0+/, ''), travel_when: form.when.value.trim(),
      adults: parseInt(form.adults.value, 10), children: parseInt(form.children.value || '0', 10), budget: budget ? budget.label : '', interest: t ? t.title : 'Something different',
      persona: state.persona, consent: true, consent_text: $('.consent-label span').textContent, consent_at: new Date().toISOString(), source: 'web-form' };
  }
  function summaryText(lead) {
    var p = personaOf(state.persona);
    return 'Hi ' + p.name + ", I'd like help planning a trip.\nInterest: " + lead.interest + '\nWhen: ' + lead.travel_when + '\nTravellers: ' + lead.adults + ' adults, ' + lead.children + ' children\nBudget: ' + (lead.budget || 'not sure') +
      '\nName: ' + lead.name + '\nI agree Lawi Vacations and Safaris may store these details and contact me on WhatsApp.';
  }
  function waButton(url, label) {
    var a = h('a', { class: 'btn btn-primary', href: url, text: label });
    if (url !== NOT_SET) { a.setAttribute('target', '_blank'); a.setAttribute('rel', 'noopener'); } return a;
  }
  function onSubmit(ev) {
    ev.preventDefault();
    var form = ev.target, status = $('#form-status'); status.textContent = '';
    var bad = validateForm(form);
    if (bad.length) { $('#' + bad[0]).focus(); return; }
    if (form.website.value) { status.append(h('div', { class: 'ok' }, h('p', { text: 'Thank you.' }))); return; }
    var lead = leadFromForm(form), fallback = waButton(waUrl(summaryText(lead)), 'Send this on WhatsApp instead');
    if (!C.apiBase) {
      status.append(h('div', { class: 'ok' }, h('p', { text: 'Almost done. Tap the button to send your request to ' + personaOf(state.persona).name + ' on WhatsApp. Nothing has been stored on this website.' }), waButton(waUrl(summaryText(lead)), 'Open WhatsApp')));
      return;
    }
    var btn = form.querySelector('button[type="submit"]'); btn.disabled = true;
    fetch(C.apiBase.replace(/\/$/, '') + (C.leadEndpoint || '/api/leads'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(lead) })
      .then(function (r) {
        if (r.status === 422) { status.append(h('div', { class: 'bad' }, h('p', { text: 'Please check your WhatsApp number (include the country code) and tick the consent box, then try again.' }))); return; }
        if (r.status === 429) { status.append(h('div', { class: 'bad' }, h('p', { text: 'Too many requests from your connection. Please wait a minute, or send the same details on WhatsApp.' }), fallback)); return; }
        if (!r.ok) throw new Error('http ' + r.status);
        status.append(h('div', { class: 'ok' }, h('p', { text: 'Thank you, ' + lead.name.split(' ')[0] + '. ' + personaOf(state.persona).name + ' will message you on WhatsApp soon. Reply STOP there at any time to delete your details.' }))); form.reset();
      })
      .catch(function () { status.append(h('div', { class: 'bad' }, h('p', { text: "We couldn't reach our server. You can send the same details on WhatsApp instead." }), fallback)); })
      .then(function () { btn.disabled = false; });
  }

  /* ---------- Persona selection ---------- */
  var chatApi = null;
  function setPersona(id) {
    state.persona = id;
    $all('.persona-tab').forEach(function (t) { var on = t.getAttribute('data-id') === id; t.setAttribute('aria-selected', on ? 'true' : 'false'); t.tabIndex = on ? 0 : -1; });
    renderPersonaPanel(); setPrimaryLinks(); highlightTrips(); syncInterest();
    if (chatApi) chatApi.personaChanged();
  }

  /* ---------- Web chat widget ---------- */
  var CARD = /\b(?:\d[ -]?){13,19}\b/, PASSPORT = /\b[A-Z]{1,2}\d{6,8}\b/;
  function redact(t) { return t.replace(CARD, '[removed]').replace(PASSPORT, '[removed]'); }
  function buildChat() {
    var root = $('#chat-root');
    var launcher = h('button', { class: 'chat-launcher', type: 'button', id: 'chat-launcher', 'aria-haspopup': 'dialog', 'aria-expanded': 'false' });
    var panel = h('section', { class: 'chat-panel', id: 'chat-panel', role: 'dialog', 'aria-label': 'Chat with a Lawi AI travel concierge' });
    var headAvatar = h('span', { class: 'avatar' }), name = h('strong'), statusLine = h('span', { class: 'status' }, h('span', { class: 'dot', 'aria-hidden': 'true' }), 'AI concierge, online');
    var select = h('select', { 'aria-label': 'Switch concierge' }, personas.map(function (p) { return h('option', { value: p.id, text: p.name }); }));
    var closeBtn = h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close chat', text: '\u00d7' });
    var head = h('div', { class: 'chat-head' }, headAvatar, h('div', { class: 'chat-id' }, name, statusLine), select, closeBtn);
    var thread = h('div', { class: 'thread', role: 'log', 'aria-live': 'polite', 'aria-label': 'Conversation', tabindex: '0' });
    var overlay = h('div', { class: 'consent-overlay' });
    var input = h('input', { type: 'text', id: 'chat-input', maxlength: '500', placeholder: 'Type your message', 'aria-label': 'Your message', autocomplete: 'off' });
    var form = h('form', { class: 'chat-form' }, input, h('button', { type: 'submit', text: 'Send' }));
    var waLinkEl = h('a', { href: NOT_SET, text: 'Switch to WhatsApp' });
    var foot = h('div', { class: 'chat-foot' }, form, h('div', { class: 'chat-meta' }, h('span', { id: 'chat-disclosure', text: C.aiDisclosure || 'AI Travel Concierge for Lawi Vacations and Safaris' }), waLinkEl));
    panel.append(head, h('div', { class: 'chat-body' }, thread, overlay), foot); root.append(launcher, panel);

    var chat = { step: 'interest', answers: {}, started: false, mode: C.apiBase ? 'api' : 'guided', session: null };
    var STEP_ORDER = ['interest', 'when', 'group', 'budget'];

    function refreshHead() {
      var p = personaOf(state.persona);
      headAvatar.textContent = ''; headAvatar.className = 'avatar'; accentVars(headAvatar, p);
      headAvatar.append(h('img', { src: p.avatar, alt: '', width: '44', height: '44' }), h('span', { class: 'ai-chip', text: 'AI' }));
      name.textContent = p.name; select.value = p.id;
      launcher.textContent = ''; var la = h('span', { class: 'avatar' }, h('img', { src: p.avatar, alt: '', width: '44', height: '44' })); accentVars(la, p);
      launcher.append(la, 'Chat with ' + p.name);
      waLinkEl.setAttribute('href', waUrl(openText(p))); if (waLinkEl.getAttribute('href') !== NOT_SET) { waLinkEl.setAttribute('target', '_blank'); waLinkEl.setAttribute('rel', 'noopener'); }
    }
    function scroll() { thread.scrollTop = thread.scrollHeight; }
    function addMsg(role, text) { var m = h('div', { class: 'msg ' + role, text: text }); thread.append(m); scroll(); return m; }
    function clearOptions() { $all('.options', thread).forEach(function (o) { o.remove(); }); }
    function addOptions(opts) {
      if (!opts || !opts.length) return; var box = h('div', { class: 'options', role: 'group', 'aria-label': 'Quick replies' });
      opts.forEach(function (o) {
        if (typeof o === 'string') o = { label: o };
        var el = o.href ? h('a', { class: 'option' + (o.primary ? ' primary' : ''), href: o.href, text: o.label }) : h('button', { class: 'option' + (o.primary ? ' primary' : ''), type: 'button', text: o.label, onclick: function () { send(o.value || o.label, o.label, true); } });
        if (o.href && o.href !== NOT_SET) { el.setAttribute('target', '_blank'); el.setAttribute('rel', 'noopener'); }
        box.append(el);
      }); thread.append(box); scroll();
    }
    function botSay(text, opts) {
      var go = function () { addMsg('bot', text); addOptions(opts); };
      if (reduceMotion) go(); else { var typing = addMsg('note', '...'); setTimeout(function () { typing.remove(); go(); }, 350); }
    }
    function ask(step) {
      var p = personaOf(state.persona);
      if (step === 'interest') return { text: 'What kind of trip are you thinking about? Pick a starter trip or describe it in your own words.', options: tripsOf(p.id).map(function (t) { return t.title; }).concat(['Something different']) };
      if (step === 'when') return { text: 'When are you hoping to travel? A month or season is fine.', options: ['In the next 3 months', 'In 3 to 6 months', 'In 6 to 12 months', 'Not sure yet'] };
      if (step === 'group') return { text: 'Who is travelling? Tell me how many adults and children (with ages).', options: ['2 adults', 'Family with children', 'Group of friends', 'Travelling solo'] };
      if (step === 'budget') return { text: 'What budget per person feels comfortable, excluding international flights?', options: D.budgets.map(function (b) { return b.label; }) };
    }
    function finishOptions() {
      var a = chat.answers, p = personaOf(state.persona);
      var text = 'Hi ' + p.name + ", I'd like help planning a trip.\nInterest: " + a.interest + '\nWhen: ' + a.when + '\nTravellers: ' + a.group + '\nBudget: ' + a.budget + '\nI agree Lawi Vacations and Safaris may store these details and contact me on WhatsApp.';
      return [{ label: 'Continue on WhatsApp', href: waUrl(text), primary: true }, { label: 'Start over', value: '__restart' }];
    }
    function say(step) {
      if (step === 'done') { botSay('Whenever you are ready, you can continue on WhatsApp.', finishOptions()); return; }
      var q = ask(step); botSay(q.text, q.options);
    }
    function startFlow() {
      var p = personaOf(state.persona); chat.step = 'interest'; chat.answers = {}; chat.started = true;
      botSay(p.greeting + ' A human designer reviews every plan, and licensed local operators confirm prices.');
      setTimeout(function () { say('interest'); }, reduceMotion ? 0 : 420);
    }
    function summarise() {
      var a = chat.answers;
      botSay("Here is what I have:\n\u2022 Trip: " + a.interest + '\n\u2022 When: ' + a.when + '\n\u2022 Travellers: ' + a.group + '\n\u2022 Budget: ' + a.budget + "\n\nTap below to send this to our team on WhatsApp, where a human designer will review it. Nothing has been saved on this website.", finishOptions());
    }
    function resetAll(msg) {
      thread.textContent = ''; chat.answers = {}; chat.step = 'interest'; chat.started = false; state.consent = false; chat.session = null;
      showConsent(); if (msg) addMsg('note', msg);
    }
    function guided(text, picked) {
      var low = text.toLowerCase();
      if (CARD.test(text) || PASSPORT.test(text)) { botSay("Please don't share card or passport numbers in chat. I've ignored that message. We'll never ask for them here."); return; }
      if (/\bstop\b|delete my|forget me/.test(low)) { resetAll('Done. This chat is cleared and nothing was saved. If you also messaged us on WhatsApp, type STOP there to delete your details.'); return; }
      if (text === '__restart') { chat.answers = {}; startFlow(); return; }
      if (!picked && /\b(talk|speak|chat) (to|with) (a |an |the )?(person|human|designer|someone|agent)\b|\b(real|actual) person\b|\bhuman\b|\bdesigner\b/.test(low)) { botSay('Of course. A human designer can take over on WhatsApp.', [{ label: 'Talk to a person on WhatsApp', href: waUrl(openText(personaOf(state.persona)) + ' I would like to speak to a designer.'), primary: true }]); return; }
      if (!picked && /\b(price|cost|how much|quote|cheap|discount)\b/.test(low)) { botSay('Final prices come from the licensed operator after they confirm availability, and I can\u2019t offer discounts. A designer gives you an indicative range once I have your dates and group size.'); setTimeout(function () { say(chat.step); }, reduceMotion ? 0 : 500); return; }
      if (!picked && /\b(visa|vaccin|yellow fever|malaria|entry requirement)/.test(low)) { botSay('Entry and health rules depend on your passport and change often. Please check the official government site for your passport. A designer will confirm the details for you.'); setTimeout(function () { say(chat.step); }, reduceMotion ? 0 : 500); return; }
      if (chat.step === 'done') { botSay("Thanks. I can't change the summary here, but you can add anything else when you continue on WhatsApp, where a designer will pick it up.", finishOptions()); return; }
      chat.answers[chat.step] = text.slice(0, 200);
      var i = STEP_ORDER.indexOf(chat.step);
      if (i < STEP_ORDER.length - 1) { chat.step = STEP_ORDER[i + 1]; say(chat.step); } else { chat.step = 'done'; summarise(); }
    }
    function api(text) {
      if (!chat.session) chat.session = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random();
      fetch(C.apiBase.replace(/\/$/, '') + (C.chatEndpoint || '/api/web-chat'), { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: chat.session, persona: state.persona, message: redact(text), consent: true }) })
        .then(function (r) { if (r.status === 429) return { replies: [{ text: 'You are sending messages quickly. Please give me a moment, or continue on WhatsApp.' }] }; if (!r.ok) throw new Error('http ' + r.status); return r.json(); })
        .then(function (d) { (d.replies || []).forEach(function (r) { botSay(r.text, (r.options || []).concat(r.whatsapp_text ? [{ label: 'Continue on WhatsApp', href: waUrl(r.whatsapp_text), primary: true }] : [])); }); })
        .catch(function () { chat.mode = 'guided'; addMsg('note', 'Our live assistant is unavailable, so I switched to guided mode.'); guided(text); });
    }
    function send(value, label, picked) {
      var text = String(value || '').trim(); if (!text) return;
      clearOptions(); addMsg('user', CARD.test(text) || PASSPORT.test(text) ? '[removed for your safety]' : (label || text));
      if (chat.mode === 'api' && text !== '__restart') api(text); else guided(text, picked);
    }
    function showConsent() {
      overlay.textContent = ''; overlay.hidden = false;
      overlay.append(h('h3', { text: 'Before we chat' }),
        h('p', { text: 'This is an AI travel concierge, not a person. If you continue, Lawi Vacations and Safaris may store the trip details you share here to prepare your plan.' }),
        h('p', { text: 'Please do not share card or passport numbers. Type STOP at any time to delete your details.' }),
        h('button', { class: 'btn btn-primary', type: 'button', id: 'consent-yes', text: 'I agree, continue', onclick: function () { state.consent = true; overlay.hidden = true; if (!chat.started) startFlow(); input.focus(); } }),
        waButton(waUrl(openText(personaOf(state.persona))), 'No thanks, use WhatsApp'));
      var no = overlay.lastChild; no.className = 'btn btn-ghost'; no.textContent = 'No thanks, use WhatsApp';
    }
    function open() {
      panel.classList.add('open'); launcher.hidden = true; launcher.setAttribute('aria-expanded', 'true'); refreshHead();
      if (!state.consent) { showConsent(); setTimeout(function () { var b = $('#consent-yes'); if (b) b.focus(); }, 0); } else { overlay.hidden = true; input.focus(); }
    }
    function close() { panel.classList.remove('open'); launcher.hidden = false; launcher.setAttribute('aria-expanded', 'false'); launcher.focus(); }
    launcher.addEventListener('click', open); closeBtn.addEventListener('click', close);
    panel.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
    select.addEventListener('change', function () { setPersona(select.value); });
    form.addEventListener('submit', function (e) { e.preventDefault(); var v = input.value; input.value = ''; send(v); });
    overlay.hidden = true; refreshHead();
    return {
      open: open,
      personaChanged: function () { refreshHead(); if (chat.started && panel.classList.contains('open')) { thread.textContent = ''; addMsg('note', 'You are now chatting with ' + personaOf(state.persona).name); startFlow(); } else { chat.started = false; thread.textContent = ''; } }
    };
  }
  function openChat() { if (chatApi) chatApi.open(); }

  /* ---------- Page chrome ---------- */
  function initNav() {
    var btn = $('#nav-toggle'), nav = $('#site-nav'), header = $('.site-header');
    var scrim = h('div', { class: 'nav-scrim', 'aria-hidden': 'true' }); document.body.appendChild(scrim);
    var mq = window.matchMedia ? window.matchMedia('(max-width: 860px)') : { matches: false };
    function setMenu(open, returnFocus) {
      nav.classList.toggle('open', open); scrim.classList.toggle('show', open && mq.matches);
      header.classList.toggle('nav-open', open); document.body.classList.toggle('menu-open', open && mq.matches);
      btn.setAttribute('aria-expanded', open ? 'true' : 'false'); btn.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
      if (open) header.classList.remove('is-hidden'); else if (returnFocus) btn.focus();
    }
    btn.setAttribute('aria-label', 'Open menu');
    btn.addEventListener('click', function () { setMenu(!nav.classList.contains('open')); });
    scrim.addEventListener('click', function () { setMenu(false); });
    $all('#site-nav a').forEach(function (a) { a.addEventListener('click', function () { setMenu(false); }); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && nav.classList.contains('open')) setMenu(false, true); });
    window.addEventListener('resize', function () { if (!mq.matches && nav.classList.contains('open')) setMenu(false); });
    /* Floating header: tucks away while reading down, floats back in the moment the visitor scrolls up. */
    var lastY = window.pageYOffset || 0, ticking = false, hasHero = !!document.querySelector('.hero');
    if (!hasHero) header.classList.remove('over-hero');
    function onScroll() {
      var y = Math.max(0, window.pageYOffset || 0), delta = y - lastY;
      if (Math.abs(delta) > 6) {
        if (nav.classList.contains('open') || header.contains(document.activeElement)) header.classList.remove('is-hidden');
        else if (delta > 0 && y > 140) header.classList.add('is-hidden');
        else if (delta < 0) header.classList.remove('is-hidden');
        lastY = y;
      }
      header.classList.toggle('is-floating', y > 90 && !header.classList.contains('is-hidden'));
      header.classList.toggle('over-hero', hasHero && y <= 24);
      if (y <= 4) { header.classList.remove('is-hidden', 'is-floating'); }
      ticking = false;
    }
    window.addEventListener('scroll', function () { if (!ticking) { ticking = true; window.requestAnimationFrame(onScroll); } }, { passive: true });
    header.addEventListener('focusin', function () { header.classList.remove('is-hidden'); if ((window.pageYOffset || 0) > 90) header.classList.add('is-floating'); });
    onScroll();
    if ('IntersectionObserver' in window) {
      var links = $all('#site-nav a[href^="#"]:not(.btn)');
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) { if (en.isIntersecting) links.forEach(function (l) { if (l.getAttribute('href') === '#' + en.target.id) l.setAttribute('aria-current', 'true'); else l.removeAttribute('aria-current'); }); });
      }, { rootMargin: '-40% 0px -55% 0px' });
      ['trips', 'personas', 'about', 'faq'].forEach(function (id) { var s = document.getElementById(id); if (s) io.observe(s); });
    }
  }
  function init() {
    renderPersonaTabs(); initSteps(); renderTrips(); renderTrust(); renderFaq(); fillSelects(); rateNote(); initNav();
    $('#year').textContent = new Date().getFullYear();
    if (C.contactEmail) { var li = $('#footer-email'); li.append(h('a', { href: 'mailto:' + C.contactEmail, text: C.contactEmail })); }
    $('#lead-form').addEventListener('submit', onSubmit);
    var phone = window.matchMedia && window.matchMedia('(max-width:640px)').matches;
    loadPhoto($('.hero'), phone ? 'assets/photos/hero-mobile.jpg' : 'assets/photos/hero.jpg', '--hero-photo');
    chatApi = buildChat(); setPersona(state.persona); document.body.setAttribute('data-ready', 'true');
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
