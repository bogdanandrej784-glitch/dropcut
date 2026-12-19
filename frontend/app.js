(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const KEY = 'anime-edit.settings.v1';
  const TITLES = { 1: 'Загрузка и трек', 2: 'Монтаж и стиль', 3: 'Готово и описание' };

  const PRESETS = {
    mono_drop: { bw: true, vignette_grain: true, flash: false, zoom_shake: true, flip_intro: true, outro_black: true,
      intro_enabled: true, intro_text: 'NO MORE DREAMING' },
    voice_drop_shake: { bw: false, vignette_grain: false, flash: true, zoom_shake: true, flip_intro: false, outro_black: true,
      intro_enabled: false, intro_text: 'WAIT FOR IT' },
  };

  const S = {
    backend: '', format: '9:16', variants: 3, style: 'mono_drop', ...PRESETS.mono_drop,
    random: true, wm_enabled: false, wm_text: '@', wm_opacity: 0.6, wm_pos: 'tl', subtitles: false,
  };
  const R = { tab: 1, clips: [], track: null, jobId: null, busy: false, results: [], sel: 0, timer: null, nextId: 1 };

  // ───── хранилище настроек ─────
  try { Object.assign(S, JSON.parse(localStorage.getItem(KEY) || '{}')); } catch (_) { /* пусто */ }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (_) { /* нет доступа */ } };

  // ───── утилиты ─────
  const base = () => (S.backend || '').trim().replace(/\/+$/, '');
  const url = (p) => base() + p;
  function toast(msg) {
    const t = $('#toast');
    t.textContent = msg; t.hidden = false;
    clearTimeout(toast.t); toast.t = setTimeout(() => { t.hidden = true; }, 2200);
  }
  const fmtDur = (s) => (isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}` : '—');
  const spaced = (s) => s.toUpperCase().split(/\s+/).filter(Boolean).map((w) => [...w].join(' ')).join('   ');

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); }
    catch (_) {
      const ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
    }
    toast('Скопировано');
  }

  function download(href) {
    const B = window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.Browser;
    if (B) { B.open({ url: href }); return; }
    const a = document.createElement('a');
    a.href = href; a.download = ''; document.body.appendChild(a); a.click(); a.remove();
  }

  // ───── вкладки ─────
  function showTab(n) {
    R.tab = n;
    $$('.tab').forEach((el, i) => { el.hidden = i + 1 !== n; });
    $$('.tabbtn').forEach((b) => b.setAttribute('aria-selected', String(+b.dataset.tab === n)));
    $('#screen-title').textContent = TITLES[n];
    window.scrollTo(0, 0);
    if (n === 2) renderPreview();
  }
  $$('.tabbtn').forEach((b) => b.addEventListener('click', () => showTab(+b.dataset.tab)));
  $('#to-tab1').addEventListener('click', () => showTab(1));
  $('#empty-go').addEventListener('click', () => showTab(1));

  // ───── привязка контролов ─────
  function setControl(el, v) {
    if (el.matches('.seg')) $$('button', el).forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === String(v))));
    else if (el.type === 'checkbox') el.checked = !!v;
    else el.value = v;
  }
  function syncControls() { $$('[data-k]').forEach((el) => setControl(el, S[el.dataset.k])); }

  function applyPreset(id) { S.style = id; Object.assign(S, PRESETS[id]); syncControls(); }

  $$('.seg').forEach((seg) => seg.addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    const k = seg.dataset.k;
    if (k === 'style') applyPreset(b.dataset.v);
    else { S[k] = /^\d+$/.test(b.dataset.v) ? +b.dataset.v : b.dataset.v; setControl(seg, S[k]); }
    save(); renderPreview();
  }));
  $$('input[data-k]').forEach((el) => el.addEventListener('input', () => {
    S[el.dataset.k] = el.type === 'checkbox' ? el.checked : el.type === 'range' ? parseFloat(el.value) : el.value;
    save(); renderPreview();
  }));

  // ───── сервер ─────
  const dot = (cls, text) => { $('#server-dot').className = 'dot ' + cls; $('#server-state').textContent = text; };
  async function checkServer(manual) {
    if (!base()) { dot('', 'нет адреса'); if (manual) toast('Введите адрес сервера'); return false; }
    dot('', 'проверка…');
    try {
      const ctl = new AbortController(); const to = setTimeout(() => ctl.abort(), 25000);
      const r = await fetch(url('/api/health'), { signal: ctl.signal }); clearTimeout(to);
      const j = await r.json();
      if (!j.ok) throw new Error('bad');
      dot('ok', 'на связи');
      $('#server-note').textContent = `FFmpeg ${j.ffmpeg ? 'есть' : 'не найден'} · субтитры ${j.whisper ? 'включены' : 'не установлены'}`;
      if (manual) toast('Сервер отвечает');
      return true;
    } catch (_) {
      dot('bad', 'нет связи');
      $('#server-note').textContent = 'Сервер не отвечает. Бесплатный хостинг просыпается до минуты — попробуйте ещё раз.';
      return false;
    }
  }
  $('#dot-btn').addEventListener('click', () => { showTab(1); $('#server-card').hidden = !$('#server-card').hidden; });
  $('#server-check').addEventListener('click', () => checkServer(true));
  $('#backend').addEventListener('change', (e) => { S.backend = e.target.value.trim(); save(); checkServer(false); });

  // ───── клипы ─────
  function renderClips() {
    const ul = $('#clip-list'); ul.innerHTML = '';
    R.clips.forEach((c, i) => {
      const li = document.createElement('li'); li.className = 'clip';
      li.innerHTML = `<video muted playsinline preload="metadata"></video>
        <div class="min-w-0 flex-1"><p class="truncate text-sm text-white"></p><p class="text-xs text-dim"></p></div>
        <button class="ibtn" data-a="up" aria-label="Выше">▲</button>
        <button class="ibtn" data-a="down" aria-label="Ниже">▼</button>
        <button class="ibtn" data-a="del" aria-label="Убрать">✕</button>`;
      const v = $('video', li); v.src = c.url + '#t=0.5';
      v.addEventListener('loadedmetadata', () => { c.dur = v.duration; $('.text-xs', li).textContent = `${i + 1}. ${fmtDur(c.dur)}`; });
      $('.truncate', li).textContent = c.file.name;
      $('.text-xs', li).textContent = `${i + 1}. ${c.dur ? fmtDur(c.dur) : ''}`;
      $('[data-a=up]', li).disabled = i === 0;
      $('[data-a=down]', li).disabled = i === R.clips.length - 1;
      li.addEventListener('click', (e) => {
        const a = e.target.closest('[data-a]'); if (!a) return;
        if (a.dataset.a === 'del') { URL.revokeObjectURL(c.url); R.clips.splice(i, 1); }
        else { const j = i + (a.dataset.a === 'up' ? -1 : 1); [R.clips[i], R.clips[j]] = [R.clips[j], R.clips[i]]; }
        renderClips(); renderPreview();
      });
      ul.appendChild(li);
    });
    $('#clip-count').textContent = `${R.clips.length} из 12 · минимум 2`;
  }
  $('#clip-input').addEventListener('change', (e) => {
    const files = [...e.target.files]; e.target.value = '';
    for (const f of files) {
      if (R.clips.length >= 12) { toast('Максимум 12 клипов'); break; }
      R.clips.push({ id: R.nextId++, file: f, url: URL.createObjectURL(f), dur: 0 });
    }
    renderClips(); renderPreview();
  });

  // ───── трек ─────
  function renderTrack() {
    $('#track-name').textContent = R.track ? R.track.name : 'MP3 или MP4-референс — звук возьмём автоматически';
    $('#track-name').className = 'mt-2 truncate text-sm ' + (R.track ? 'text-white' : 'text-dim');
    $('#track-clear').hidden = !R.track;
  }
  $('#track-input').addEventListener('change', (e) => { R.track = e.target.files[0] || null; e.target.value = ''; renderTrack(); });
  $('#track-clear').addEventListener('click', () => { R.track = null; renderTrack(); });

  // ───── предпросмотр ─────
  function renderPreview() {
    const pv = $('#pv'); pv.dataset.fmt = S.format;
    pv.classList.toggle('bw', !!S.bw); pv.classList.toggle('vig', !!S.vignette_grain);
    const vid = $('#pv-video');
    const first = R.clips[0] ? R.clips[0].url + '#t=1' : '';
    if (vid.dataset.src !== first) { vid.dataset.src = first; if (first) vid.src = first; else vid.removeAttribute('src'); }
    const W = pv.clientWidth || 300;
    const t = $('#pv-text'); const txt = spaced(S.intro_text || '');
    t.hidden = !(S.intro_enabled && txt);
    t.textContent = txt;
    t.style.fontSize = Math.max(9, Math.min(W * 0.062, (W * 0.88) / (Math.max(txt.length, 1) * 0.58))) + 'px';
    $('#pv-sub').hidden = !S.subtitles;
    const wm = $('#pv-wm'); wm.hidden = !(S.wm_enabled && (S.wm_text || '').trim());
    wm.textContent = S.wm_text; wm.dataset.pos = S.wm_pos; wm.style.opacity = S.wm_opacity;
  }
  window.addEventListener('resize', renderPreview);

  // ───── запуск обработки ─────
  function setProgress(p, msg) {
    $('#pct').textContent = Math.round(p) + '%'; $('#bar').style.width = p + '%'; if (msg) $('#status').textContent = msg;
  }
  function showError(msg) {
    const e = $('#error-card'); e.textContent = msg; e.hidden = !msg;
  }
  function setBusy(b) {
    R.busy = b; $('#go').disabled = b; $('#go').textContent = b ? 'Идёт обработка…' : 'Обработать видео';
    $('#progress-card').hidden = !b && !R.jobId;
  }

  function settingsPayload() {
    return {
      format: S.format, variants: S.variants, style: S.style, bw: S.bw, vignette_grain: S.vignette_grain, flash: S.flash,
      zoom_shake: S.zoom_shake, flip_intro: S.flip_intro, outro_black: S.outro_black, random: S.random,
      intro_text: { enabled: S.intro_enabled, text: S.intro_text }, subtitles: S.subtitles,
      watermark: { enabled: S.wm_enabled, text: S.wm_text, opacity: S.wm_opacity, position: S.wm_pos },
    };
  }

  function validate() {
    if (!base()) return 'Укажите адрес сервера: нажмите на индикатор справа вверху.';
    if (R.clips.length < 2) return 'Добавьте минимум 2 клипа.';
    if (R.clips.length > 12) return 'Максимум 12 клипов.';
    if (!R.track) return 'Выберите трек: MP3 или MP4 со звуком.';
    return '';
  }

  $('#go').addEventListener('click', () => {
    if (R.busy) return;
    const bad = validate();
    if (bad) { showError(bad); if (!base()) $('#server-card').hidden = false; return; }
    showError('');
    if (R.jobId) fetch(url('/api/jobs/' + R.jobId), { method: 'DELETE' }).catch(() => {});
    R.jobId = null; R.results = [];
    const fd = new FormData();
    R.clips.forEach((c) => fd.append('clips', c.file, c.file.name));
    fd.append('track', R.track, R.track.name);
    fd.append('settings', JSON.stringify(settingsPayload()));
    setBusy(true); $('#progress-card').hidden = false; setProgress(0, 'Загрузка файлов…');

    const xhr = new XMLHttpRequest();
    xhr.open('POST', url('/api/jobs'));
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) setProgress((e.loaded / e.total) * 100, `Загрузка файлов… ${Math.round((e.loaded / e.total) * 100)}%`); };
    xhr.onerror = () => fail('Нет связи с сервером. Проверьте адрес и интернет.');
    xhr.ontimeout = xhr.onerror;
    xhr.onload = () => {
      let j = {}; try { j = JSON.parse(xhr.responseText); } catch (_) { /* не JSON */ }
      if (xhr.status !== 200) return fail(j.detail || `Сервер вернул ошибку ${xhr.status}.`);
      R.jobId = j.job_id; setProgress(0, 'В очереди…'); poll();
    };
    xhr.send(fd);
  });

  function fail(msg) { clearTimeout(R.timer); setBusy(false); $('#progress-card').hidden = true; showError(msg); }

  async function poll() {
    try {
      const r = await fetch(url('/api/jobs/' + R.jobId));
      if (r.status === 404) return fail('Сессия на сервере устарела. Запустите обработку заново.');
      const j = await r.json();
      if (j.status === 'error') return fail(j.error || 'Не удалось собрать видео.');
      setProgress(j.progress, j.message);
      if (j.status === 'done') {
        R.results = j.results; R.sel = 0; setBusy(false);
        setProgress(100, 'Готово'); renderResults(j.warnings || []); showTab(3); return;
      }
    } catch (_) { /* временный сбой сети — пробуем снова */ }
    R.timer = setTimeout(poll, 1000);
  }

  // ───── результаты ─────
  function renderResults(warnings) {
    const has = R.results.length > 0;
    $('#empty').hidden = has; $('#done').hidden = !has;
    if (!has) return;
    $('#warns').innerHTML = '';
    warnings.forEach((w) => {
      const d = document.createElement('div');
      d.className = 'rounded-2xl border border-edge bg-grape p-3 text-sm text-lilac'; d.textContent = w;
      $('#warns').appendChild(d);
    });
    const ul = $('#cards'); ul.innerHTML = '';
    R.results.forEach((r, i) => {
      const li = document.createElement('li'); li.className = 'vcard' + (i === R.sel ? ' on' : '');
      li.innerHTML = `<div class="flex items-center gap-3" data-a="play">
          <img alt=""><div class="min-w-0 flex-1"><p class="font-semibold text-white"></p><p class="text-sm text-dim"></p></div>
          <span class="text-lilac">▶</span></div>
        <p class="cap mt-3 text-white"></p><div class="tags mt-2"></div>
        <div class="mt-3 flex gap-2"><button class="btn-ghost flex-1" data-a="copy">Скопировать</button>
        <button class="btn-soft flex-1" data-a="dl">Скачать MP4</button></div>`;
      $('img', li).src = url(r.thumb);
      $('.font-semibold', li).textContent = r.title;
      $('.text-dim', li).textContent = `${r.duration.toFixed(1)} с · ${r.size_mb} МБ`;
      $('.cap', li).textContent = r.caption;
      r.hashtags.forEach((h) => { const s = document.createElement('span'); s.className = 'chip'; s.textContent = h; $('.tags', li).appendChild(s); });
      li.addEventListener('click', (e) => {
        const a = e.target.closest('[data-a]'); if (!a) return;
        if (a.dataset.a === 'copy') copyText(`${r.caption}\n\n${r.hashtags.join(' ')}`);
        else if (a.dataset.a === 'dl') download(url(r.download));
        else play(i);
      });
      ul.appendChild(li);
    });
    play(R.sel, false);
  }
  function play(i, auto = true) {
    R.sel = i;
    $$('.vcard').forEach((el, k) => el.classList.toggle('on', k === i));
    const p = $('#player'); p.src = url(R.results[i].video); p.poster = url(R.results[i].thumb);
    if (auto) { p.scrollIntoView({ block: 'center', behavior: 'smooth' }); p.play().catch(() => {}); }
  }

  $('#cleanup').addEventListener('click', async () => {
    if (!confirm('Удалить готовые файлы на сервере? Скачайте нужные MP4 заранее.')) return;
    if (R.jobId) await fetch(url('/api/jobs/' + R.jobId), { method: 'DELETE' }).catch(() => {});
    R.jobId = null; R.results = []; $('#player').removeAttribute('src'); $('#player').load();
    $('#progress-card').hidden = true; renderResults([]); toast('Временные файлы удалены');
  });

  // ───── старт ─────
  syncControls(); renderClips(); renderTrack(); renderResults([]);
  $('#backend').value = S.backend;
  if (!base()) $('#server-card').hidden = false;
  showTab(1); checkServer(false);
})();
