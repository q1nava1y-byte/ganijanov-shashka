(() => {
  const $ = (id) => document.getElementById(id);
  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg) { tg.ready(); tg.expand(); }

  const params = new URLSearchParams(location.search);
  const devMode = params.get('dev') === '1';

  let ws = null;
  let me = null;
  let mySide = null;
  let state = null;       // latest game state
  let partial = [];       // selected path during multi-capture
  let toastTimer = null;
  let reconnectTimer = null;
  let reconnectAttempts = 0;
  let pendingMove = false;
  let lastSummary = '';
  let allTimeRows = [];
  let weeklyRows = [];
  let onlineUsers = [];
  let dnd = false;
  let ratingPeriod = 'week';
  let shopCat = 'board';
  let readyOnce = false;

  const LETTERS = 'ABCDEFGH';

  const SHOP = {
    board: [
      { id: 'royal',   name: 'Shohona',  dark: '#4C3B8C', light: '#E6E1F3' },
      { id: 'emerald', name: 'Zumarrad', dark: '#12695C', light: '#DFF5EE' },
      { id: 'sunset',  name: 'Quyosh',   dark: '#A84B32', light: '#FBE2D0' },
      { id: 'classic', name: 'Klassik',  dark: '#43607A', light: '#E6EDF5' },
    ],
    piece: [
      { id: 'glossy', name: 'Yaltiroq', red: 'red', white: 'white' },
      { id: 'pearl',  name: 'Marvarid', red: 'red', white: 'pearl' },
      { id: 'gold',   name: 'Oltin',    red: 'gold', white: 'silver' },
    ],
    frame: [
      { id: 'gold',   name: 'Oltin ramka',    bg: 'radial-gradient(circle at 30% 25%,#FFE9AE,#D5AF6B 55%,#8C6A34)' },
      { id: 'violet', name: 'Binafsha ramka', bg: 'radial-gradient(circle at 30% 25%,#C9B8FF,#7655F5 55%,#4A2DB0)' },
      { id: 'rose',   name: 'Atirgul ramka',  bg: 'radial-gradient(circle at 30% 25%,#F9C4D9,#C24A78 55%,#7A2148)' },
      { id: 'teal',   name: 'Firuza ramka',   bg: 'radial-gradient(circle at 30% 25%,#A6F5E5,#14B8A6 55%,#0B6F66)' },
    ],
    emoji: [
      { id: 'none',   name: 'Sodda',     symbol: 'g-disc-red' },
      { id: 'crown',  name: 'Toj',       symbol: 'g-crown' },
      { id: 'fire',   name: 'Olov',      symbol: 'g-flame' },
      { id: 'star',   name: 'Yulduz',    symbol: 'g-star' },
    ],
    heart: [
      { id: 'lime',   name: 'Yashil yurak',  filter: 'hue-rotate(62deg) saturate(1.5) drop-shadow(0 6px 10px rgba(0,0,0,.45))' },
      { id: 'rose',   name: 'Pushti yurak',  filter: 'hue-rotate(-32deg) saturate(1.2) drop-shadow(0 6px 10px rgba(0,0,0,.45))' },
      { id: 'gold',   name: 'Oltin yurak',   filter: 'drop-shadow(0 6px 10px rgba(0,0,0,.45))' },
      { id: 'violet', name: 'Binafsha',      filter: 'hue-rotate(145deg) saturate(1.3) drop-shadow(0 6px 10px rgba(0,0,0,.45))' },
    ],
  };

  function haptic() {
    try { tg && tg.HapticFeedback && tg.HapticFeedback.impactOccurred('light'); } catch (_) {}
  }

  function toast(text) {
    const el = $('toast');
    el.textContent = text;
    el.classList.remove('hidden');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add('hidden'), 2600);
  }

  function svgUse(id, cls) { return `<svg class="${cls || 'ic-inline'}"><use href="#${id}"/></svg>`; }
  // Only keep what the UI font can render: letters, digits, accent marks and basic
  // punctuation. Emoji, pictographs, math letters and decorative symbols become
  // empty boxes (tofu) in Telegram WebView, so they are stripped instead.
  function cleanName(n, fallback) {
    let s = String(n == null ? '' : n);
    try { s = s.normalize('NFKC'); } catch (_) {}
    s = s
      .replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE00}-\u{FE0F}\u{200D}\u{20E3}\u{E0020}-\u{E007F}]/gu, '')
      // Latin + Cyrillic (Uzbek/English/Russian names), digits and basic punctuation only;
      // exotic scripts (Bamum, Javanese, math alphanumerics…) have no glyphs in WebView fonts.
      .replace(/[^\p{Script=Latin}\p{Script=Cyrillic}\p{M}\p{Nd} ._\-'’()!?&+]/gu, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    return s || fallback || 'Raqib';
  }
  // Piece look for a side ('r' = Qizil, 'w' = Oq) under the active shop skin.
  // Both sides must always stay visually different (gold pit against silver, etc.).
  function skinSym(color, skin) {
    const s = skin || document.body.dataset.piece || 'glossy';
    if (s === 'gold') return color === 'r' ? 'g-disc-gold' : 'g-disc-silver';
    if (s === 'pearl') return color === 'r' ? 'g-disc-red' : 'g-disc-pearl';
    return color === 'r' ? 'g-disc-red' : 'g-disc-white';
  }

  function setStatus(html) { $('status').innerHTML = html; }

  function send(obj) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(obj));
      if (obj.type === 'move') {
        setTimeout(() => { if (pendingMove) { pendingMove = false; render(); } }, 5000);
      }
    } else {
      pendingMove = false;
      toast('Ulanish yo‘q, qayta ulanishni kuting…');
    }
  }

  // ---- theme / shop ------------------------------------------------------

  function saved(key, fallback) {
    try { return localStorage.getItem('gs_' + key) || fallback; } catch (_) { return fallback; }
  }
  function applyTheme(key, value) {
    document.body.dataset[key] = value;
    try { localStorage.setItem('gs_' + key, value); } catch (_) {}
  }
  function renderShop() {
    const grid = $('shop-grid');
    grid.innerHTML = '';
    const defaults = { board: 'royal', piece: 'glossy', frame: 'gold', emoji: 'none', heart: 'lime' };
    for (const item of SHOP[shopCat]) {
      const active = saved(shopCat, defaults[shopCat]) === item.id;
      const btn = document.createElement('button');
      btn.className = 'shop-item' + (active ? ' active' : '');
      const prev = document.createElement('div');
      prev.className = 'shop-preview';
      if (shopCat === 'board') {
        prev.innerHTML = `<div class="mini-board" style="--sw-dark:${item.dark};--sw-light:${item.light}">`
          + '<i class="d"></i><i class="l"></i><i class="l"></i><i class="d"></i>'
          + '<i class="l"></i><i class="d"></i><i class="d"></i><i class="l"></i>'
          + '<i class="l"></i><i class="d"></i><i class="d"></i><i class="l"></i>'
          + '<i class="d"></i><i class="l"></i><i class="l"></i><i class="d"></i></div>'
          + `<svg class="shop-disc3d" style="left:14%;top:38%"><use href="#g-disc-red"/></svg>`
          + `<svg class="shop-disc3d" style="right:14%;bottom:38%"><use href="#g-disc-white"/></svg>`;
      } else if (shopCat === 'piece') {
        const redSym = skinSym('r', item.id);
        const whiteSym = skinSym('w', item.id);
        prev.innerHTML = `<svg class="shop-disc3d" style="left:18%"><use href="#${redSym}"/></svg>`
          + `<svg class="shop-disc3d" style="right:18%"><use href="#${whiteSym}"/></svg>`;
      } else if (shopCat === 'frame') {
        prev.innerHTML = `<div class="shop-frame" style="background:${item.bg}">`
          + '<svg class="shop-frame-disc"><use href="#g-disc-red"/></svg></div>';
      } else if (shopCat === 'emoji') {
        prev.innerHTML = `<div class="shop-emoji-badge"><svg class="ic3d-big"><use href="#${item.symbol}"/></svg></div>`;
      } else {
        prev.innerHTML = `<svg class="shop-heart" viewBox="0 0 64 64" style="filter:${item.filter}"><use href="#g-heart"/></svg>`;
      }
      const name = document.createElement('div');
      name.className = 'shop-name';
      name.textContent = item.name;
      const badge = document.createElement('div');
      badge.className = 'shop-badge';
      badge.textContent = active ? '✓ Ishlatilmoqda' : 'Bepul · Tanlash';
      btn.append(prev, name, badge);
      btn.onclick = () => {
        haptic();
        applyTheme(shopCat, item.id);
        renderShop();
        toast(`${item.name} tanlandi`);
      };
      grid.appendChild(btn);
    }
  }

  // ---- tabs --------------------------------------------------------------

  const TABS = ['lobby', 'rating', 'shop', 'profile', 'rank'];
  function showTab(name) {
    if (!TABS.includes(name)) name = 'lobby';
    for (const t of TABS) $(t).classList.toggle('hidden', t !== name);
    $('tabbar').classList.toggle('hidden', name === 'rank');
    document.querySelectorAll('#tabbar .tab').forEach(b =>
      b.classList.toggle('active', b.dataset.tab === name));
    if (name === 'shop') renderShop();
    if (name === 'rating') renderLeague();
  }
  document.querySelectorAll('#tabbar .tab').forEach(btn => {
    btn.onclick = () => { haptic(); showTab(btn.dataset.tab); };
  });
  document.querySelectorAll('[data-go]').forEach(btn => {
    btn.onclick = () => { haptic(); showTab(btn.dataset.go); };
  });
  document.querySelectorAll('#rating-tabs .seg').forEach(btn => {
    btn.onclick = () => {
      haptic();
      ratingPeriod = btn.dataset.period;
      document.querySelectorAll('#rating-tabs .seg').forEach(b => b.classList.toggle('active', b === btn));
      $('weekly-info').classList.toggle('hidden', ratingPeriod !== 'week');
      renderLeague();
    };
  });
  document.querySelectorAll('#shop-tabs .seg').forEach(btn => {
    btn.onclick = () => {
      haptic();
      shopCat = btn.dataset.cat;
      document.querySelectorAll('#shop-tabs .seg').forEach(b => b.classList.toggle('active', b === btn));
      renderShop();
    };
  });

  // ---- league / stats ----------------------------------------------------

  function renderLeague() {
    const el = $('league');
    const rows = ratingPeriod === 'week' ? weeklyRows : allTimeRows;
    el.innerHTML = '';
    if (!rows || !rows.length) {
      el.innerHTML = `<div class="league-empty">${svgUse('g-trophy', 'ic-inline3d')} Hali natijalar yo‘q — birinchi bo‘lib o‘ynang!</div>`;
      return;
    }
    for (const r of rows.slice(0, 50)) {
      const div = document.createElement('div');
      div.className = 'league-row';
      div.dataset.rank = r.rank;
      const rank = document.createElement('span');
      rank.className = 'league-rank';
      rank.textContent = r.rank;
      const name = document.createElement('span');
      name.className = 'league-name';
      name.textContent = cleanName(r.name, 'Raqib');
      const sub = document.createElement('span');
      sub.className = 'league-sub';
      sub.innerHTML = `${svgUse('i-trophy', 'ic-mini')}${r.wins} ${svgUse('i-cross', 'ic-mini')}${r.losses}`;
      const pts = document.createElement('span');
      pts.className = 'league-pts';
      pts.textContent = `${r.points} pts`;
      div.append(rank, name, sub, pts);
      el.appendChild(div);
    }
  }

  function weeklyCountdown() {
    const now = new Date();
    const next = new Date(now);
    next.setDate(now.getDate() + (7 - now.getDay()) % 7 || 7);
    next.setHours(0, 0, 0, 0);
    const left = Math.max(0, Math.floor((next - now) / 1000));
    const d = Math.floor(left / 86400);
    const h = Math.floor((left % 86400) / 3600);
    const m = Math.floor((left % 3600) / 60);
    $('weekly-timer').textContent = `yangilanishiga ${d} kun ${h} soat ${m} daqiqa`;
  }
  weeklyCountdown();
  setInterval(weeklyCountdown, 60000);

  function rankFor(wins) {
    if (wins >= 25) return { name: 'AFSONA', meta: 'Eng yuqori rang — barcha sovg‘alar ochildi' };
    if (wins >= 10) return { name: 'OLTIN', meta: 'Keyingi rang: AFSONA (25 g‘alaba)' };
    if (wins >= 3) return { name: 'KUMUSH', meta: 'Keyingi rang: OLTIN (10 g‘alaba)' };
    return { name: 'NOYOB', meta: 'Liga ochkosi yig‘ib yangi rang oching' };
  }

  function historyHtml(hist) {
    if (!hist || !hist.length) return '';
    return hist.slice(0, 8).map(item => {
      const opp = item.red && me && item.red.id === me.id ? item.white : item.red;
      const mySideHist = item.red && me && item.red.id === me.id ? 'r' : 'w';
      const res = item.winner === 'draw'
        ? svgUse('i-draw') + ' Durang'
        : (item.winner === mySideHist ? svgUse('g-trophy', 'ic-inline3d') + ' Yutdi' : svgUse('i-cross') + ' Yutqazdi');
      const dt = new Date(item.ts * 1000);
      const when = `${String(dt.getDate()).padStart(2, '0')}.${String(dt.getMonth() + 1).padStart(2, '0')} ${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}`;
      const div = document.createElement('div');
      div.innerHTML = `${when} · <span class="hist-name"></span> — ${res}`;
      div.querySelector('.hist-name').textContent = cleanName(opp && opp.name);
      return div.outerHTML;
    }).join('');
  }

  function renderStats(d) {
    if (d.visitors) {
      $('visitors').textContent = `${d.visitors} users`;
      $('visitors-top').textContent = String(d.visitors);
      $('visitors-hero').textContent = String(d.visitors);
      $('profile-sub').textContent = `${d.visitors} users`;
    }
    if (d.summary) {
      lastSummary = d.summary;
      $('stats-details').textContent = lastSummary;
    }
    if (d.leaderboard) allTimeRows = d.leaderboard;
    if (d.weekly_leaderboard) weeklyRows = d.weekly_leaderboard;
    renderLeague();
    const s = d.stats || {};
    const nums = `<span><svg class="ic"><use href="#i-trophy"/></svg>${s.wins || 0}</span>`
      + `<span><svg class="ic"><use href="#i-cross"/></svg>${s.losses || 0}</span>`
      + `<span><svg class="ic"><use href="#i-draw"/></svg>${s.draws || 0}</span>`;
    $('stats-numbers').innerHTML = nums;
    $('stats-numbers-2').innerHTML = nums;
    const rk = rankFor(s.wins || 0);
    $('rank-label').textContent = rk.name;
    $('rank-label-2').textContent = rk.name;
    $('rank-name').textContent = rk.name;
    $('rank-meta').textContent = rk.meta;
    const html = historyHtml(d.history || []);
    $('stats-history').innerHTML = html;
    $('stats-history-2').innerHTML = html || '<div>Hali duel o\'ynalmagan</div>';
  }

  function renderOnline() {
    const visible = onlineUsers.filter(u => !me || u.id !== me.id);
    $('online-count').textContent = String(visible.length);
    const list = $('online-list');
    list.innerHTML = '';
    if (!visible.length) {
      list.innerHTML = '<div class="invite-empty">Hozircha boshqa o\'yinchi yo\'q</div>';
      return;
    }
    for (const u of visible.slice(0, 12)) {
      const row = document.createElement('div');
      row.className = 'invite-row';
      const av = document.createElement('span');
      av.className = 'avatar';
      const uname = cleanName(u.name, "O'yinchi");
      av.textContent = (uname[0] || 'O').toUpperCase();
      const nm = document.createElement('span');
      nm.className = 'invite-name';
      nm.textContent = uname;
      const sub = document.createElement('small');
      sub.textContent = u.username ? '@' + u.username : 'onlayn';
      nm.appendChild(sub);
      const btn = document.createElement('button');
      btn.className = 'btn btn-cream btn-sm invite-btn';
      btn.textContent = 'Taklif qilish';
      btn.onclick = () => {
        haptic();
        if (u.username) send({ type: 'search', target: '@' + u.username });
        else send({ type: 'join', target: u.id });
      };
      row.append(av, nm, btn);
      list.appendChild(row);
    }
  }

  // ---- websocket ---------------------------------------------------------

  function connect() {
    clearTimeout(reconnectTimer);
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
    ws = new WebSocket(`${scheme}://${location.host}/ws`);
    $('connection').textContent = 'Ulanmoqda…';
    $('connection').className = 'status-pill off';

    ws.onopen = () => {
      reconnectAttempts = 0;
      send({
        type: 'auth',
        initData: tg ? tg.initData || '' : '',
        devUid: devMode ? Number(params.get('uid') || 1) : undefined,
        devName: devMode ? (params.get('name') || `Test${params.get('uid') || 1}`) : undefined,
        devUsername: devMode ? (params.get('username') || `test${params.get('uid') || 1}`) : undefined,
      });
    };
    ws.onclose = () => {
      $('connection').textContent = 'Uzildi · qayta ulanmoqda';
      $('connection').className = 'status-pill off';
      pendingMove = false;
      reconnectAttempts++;
      const delay = Math.min(1500 * reconnectAttempts, 10000);
      clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connect, delay);
    };
    ws.onmessage = (ev) => {
      let d;
      try { d = JSON.parse(ev.data); } catch (_) { return; }
      handle(d);
    };
  }

  function showLobby() {
    $('game').classList.add('hidden');
    $('tabbar').classList.remove('hidden');
    showTab('lobby');
    state = null;
    mySide = null;
    partial = [];
    pendingMove = false;
    $('chat').classList.add('hidden');
    render();
  }

  function showGame(isAi) {
    for (const t of TABS) $(t).classList.add('hidden');
    $('game').classList.remove('hidden');
    $('tabbar').classList.add('hidden');
    $('chat-log').innerHTML = '';
    partial = [];
    pendingMove = false;
    if (!isAi) addMessage('Partiya boshlandi! Omad tilaymiz', 'sys');
  }

  function handle(d) {
    switch (d.type) {
      case 'ready':
        me = d.user;
        $('connection').textContent = 'Onlayn';
        $('connection').className = 'status-pill on';
        $('me-name').textContent = cleanName(me.name, 'Siz');
        $('profile-name').textContent = cleanName(me.name, 'Siz');
        if (d.stats) renderStats(d);
        if (d.online) { onlineUsers = d.online; renderOnline(); }
        if (d.start_param && d.start_param.startsWith('duel_')) {
          send({ type: 'join', target: Number(d.start_param.split('_')[1]) });
        }
        // First load or a reconnect while a game screen is open -> reset to lobby.
        // A reconnect while the user browses shop/rating/profile must not yank them back.
        if (!readyOnce || !$('game').classList.contains('hidden')) showLobby();
        readyOnce = true;
        break;
      case 'online':
        onlineUsers = d.users || [];
        renderOnline();
        break;
      case 'dnd':
        dnd = !!d.value;
        $('btn-dnd').setAttribute('aria-pressed', String(dnd));
        $('btn-dnd').querySelector('use').setAttribute('href', dnd ? '#i-bell-off' : '#i-bell');
        toast(dnd ? 'Bezovta qilmang rejimi yoqildi' : 'Takliflar qayta yoqildi');
        break;
      case 'queue':
        if (d.status === 'idle') { $('queue-status').classList.add('hidden'); break; }
        $('queue-status').classList.remove('hidden');
        $('queue-text').textContent = d.status === 'random'
          ? 'Tasodifiy o\'yinchi qidirilmoqda…'
          : (d.text || 'O\'yinchi qidirilmoqda…');
        break;
      case 'stats':
        renderStats(d);
        break;
      case 'invite':
        toast(d.text || `${d.from ? cleanName(d.from.name, "O'yinchi") : "O'yinchi"} sizni chaqirmoqda`);
        break;
      case 'match':
        mySide = d.you;
        $('opp-name').textContent = cleanName(d.opponent.name);
        $('me-side').innerHTML = (mySide === 'r' ? svgUse(skinSym('r'), 'ic-inline3d') + ' Qizil' : svgUse(skinSym('w'), 'ic-inline3d') + ' Oq');
        $('opp-side').innerHTML = (mySide === 'r' ? svgUse(skinSym('w'), 'ic-inline3d') + ' Oq' : svgUse(skinSym('r'), 'ic-inline3d') + ' Qizil');
        $('queue-status').classList.add('hidden');
        $('chat').classList.toggle('hidden', !!d.ai);
        showGame(d.ai);
        break;
      case 'state':
        state = d;
        partial = [];
        pendingMove = false;
        render();
        break;
      case 'chat':
        addMessage(`${cleanName(d.from, 'Raqib')}: ${d.text}`, 'other');
        break;
      case 'toast':
        if (d.text && d.text.includes('Noto\'g\'ri')) { pendingMove = false; render(); }
        toast(d.text);
        break;
      case 'error':
        pendingMove = false;
        render();
        toast(d.text);
        break;
      case 'opponent_left':
        toast(d.text || 'Raqib chiqib ketdi');
        showLobby();
        break;
    }
  }

  function addMessage(text, cls) {
    const div = document.createElement('div');
    div.className = `msg ${cls}`;
    div.textContent = text;
    const log = $('chat-log');
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  // ---- board grid --------------------------------------------------------

  const boardEl = $('board');
  const cells = [];
  for (let dr = 0; dr < 9; dr++) {
    cells[dr] = [];
    for (let dc = 0; dc < 9; dc++) {
      const el = document.createElement(dr === 0 || dc === 0 ? 'div' : 'button');
      el.className = 'cell';
      if (dr > 0 && dc > 0) el.addEventListener('click', () => onSquare(dr - 1, dc - 1));
      boardEl.appendChild(el);
      cells[dr][dc] = el;
    }
  }

  function displayToRC(dr, dc) {
    return mySide === 'w' ? [7 - dr, 7 - dc] : [dr, dc];
  }

  function render() {
    if (!state || !mySide) return;
    const g = state.game;
    const legal = state.legal || [];
    const flip = mySide === 'w';
    const headers = flip ? 'HGFEDCBA' : LETTERS;

    cells[0][0].className = 'cell coord';
    cells[0][0].textContent = '';
    for (let dc = 1; dc <= 8; dc++) {
      cells[0][dc].className = 'cell coord';
      cells[0][dc].textContent = headers[dc - 1];
    }

    const lastPath = g.last_path || [];
    const isMyTurn = !g.winner && g.turn === mySide;
    const sources = new Set(isMyTurn ? legal.map(m => m.path[0]) : []);
    let targets = new Set();
    let captureTarget = false;
    if (partial.length && isMyTurn) {
      const step = partial.length;
      for (const m of legal) {
        if (m.path.length > step && partial.every((s, i) => m.path[i] === s)) {
          targets.add(m.path[step]);
          if (m.path.length > 2) captureTarget = true;
        }
      }
    }

    let redCount = 0, whiteCount = 0;
    for (let dr = 1; dr <= 8; dr++) {
      const rank = flip ? dr : 9 - dr;
      cells[dr][0].className = 'cell coord coord-row';
      cells[dr][0].textContent = rank;
      for (let dc = 1; dc <= 8; dc++) {
        const [r, c] = displayToRC(dr - 1, dc - 1);
        const sq = r * 8 + c;
        const dark = (r + c) % 2 === 1;
        const piece = g.board[sq];
        const el = cells[dr][dc];
        el.className = 'cell ' + (dark ? 'dark' : 'light');
        el.textContent = '';
        el.disabled = !dark || !isMyTurn || pendingMove;

        if (dark && piece && piece !== '.') {
          const isRed = piece.toLowerCase() === 'r';
          const isKing = piece === 'R' || piece === 'W';
          const disc = document.createElement('span');
          disc.className = 'piece '
            + (isRed ? 'piece-red' : 'piece-white')
            + (isKing ? ' king' : '');
          const sym = skinSym(isRed ? 'r' : 'w');
          disc.innerHTML = `<svg class="piece-svg" viewBox="0 0 64 64"><use href="#${sym}"/></svg>`
            + (isKing ? '<svg class="crown-svg" viewBox="0 0 40 30"><use href="#g-crown-sm"/></svg>' : '');
          el.appendChild(disc);
        }
        if (dark && lastPath.includes(sq)) el.classList.add('last-to');
        if (dark && partial.length && partial[partial.length - 1] === sq) {
          el.classList.add('selected');
        } else if (dark && partial.length === 0 && sources.has(sq)) {
          el.classList.add('selectable');
        }
        if (dark && targets.has(sq)) el.classList.add(captureTarget ? 'target-capture' : 'target');
        if (piece === 'r' || piece === 'R') redCount++;
        if (piece === 'w' || piece === 'W') whiteCount++;
      }
    }

    const myName = svgUse(skinSym(mySide), 'ic-inline3d');
    if (g.winner === 'draw') setStatus(`${svgUse('i-draw')} Durang!`);
    else if (g.winner) setStatus(g.winner === mySide
      ? `${svgUse('g-trophy', 'ic-inline3d')} Siz yutdingiz!`
      : `${svgUse('i-cross')} ${state.ai ? 'AI yutdi' : 'Raqib yutdi'}`);
    else setStatus(g.turn === mySide
      ? `${svgUse('i-play')} Sizning navbatingiz ${myName}`
      : `${svgUse('i-clock')} Raqib navbati`);

    $('counts').innerHTML = `${svgUse(skinSym('r'), 'ic-inline3d')} ${redCount} · ${svgUse(skinSym('w'), 'ic-inline3d')} ${whiteCount}`;
    $('me-dot').className = 'dot' + (!g.winner && g.turn === mySide ? ' active' : '');
    $('opp-dot').className = 'dot' + (!g.winner && g.turn !== mySide ? ' active' : '');
    $('partial-hint').classList.toggle('hidden', partial.length === 0);
    if (partial.length) {
      const capture = state.legal.some(m =>
        m.path.length > 2 && partial.every((s, i) => m.path[i] === s));
      $('partial-hint').innerHTML = capture
        ? `${svgUse('i-cross', 'ic-mini')} Yutishni davom ettiring`
        : `${svgUse('i-play', 'ic-mini')} Yurish katakini tanlang`;
    }
    $('btn-rematch').classList.toggle('hidden', !g.winner);
    $('btn-leave').classList.toggle('wide', !g.winner);
  }

  function onSquare(dr, dc) {
    haptic();
    const [r, c] = displayToRC(dr, dc);
    const sq = r * 8 + c;
    if (!state || state.game.winner || pendingMove) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      toast('Ulanish uzildi · qayta ulanmoqda…');
      return;
    }
    if (state.game.turn !== mySide) { toast('Hozir raqib navbati'); return; }
    const legal = state.legal || [];

    if (partial.length === 0) {
      const cands = legal.filter(m => m.path[0] === sq);
      if (!cands.length) {
        toast(legal.some(m => m.path.length > 2) ? 'Majburiy yutish kerak!' : 'Bu shashka yura olmaydi');
        return;
      }
      if (cands.length === 1 && cands[0].path.length === 2) {
        pendingMove = true;
        send({ type: 'move', path: cands[0].path });
        render();
        return;
      }
      partial = [sq];
      render();
      return;
    }

    const step = partial.length;
    const next = legal.filter(m => m.path.length > step
      && partial.every((s, i) => m.path[i] === s) && m.path[step] === sq);
    if (!next.length) {
      partial = [sq];
      const fresh = legal.filter(m => m.path[0] === sq);
      if (!fresh.length) { partial = []; toast('Noto\'g\'ri katak'); }
      render();
      return;
    }
    partial.push(sq);
    const done = next.find(m => m.path.length === partial.length);
    if (done) {
      const path = done.path.slice();
      partial = [];
      pendingMove = true;
      send({ type: 'move', path });
    }
    render();
  }

  // ---- controls ----------------------------------------------------------

  $('btn-random').onclick = () => { haptic(); send({ type: 'random' }); };
  $('btn-ai').onclick = () => { haptic(); send({ type: 'ai' }); };
  $('btn-dnd').onclick = () => { haptic(); send({ type: 'dnd', value: !dnd }); };
  $('btn-search').onclick = () => {
    haptic();
    const target = $('target').value.trim().replace(/^@/, '');
    if (!target) { toast('Username kiriting'); return; }
    send({ type: 'search', target });
  };
  $('target').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('btn-search').click(); });
  $('btn-cancel').onclick = () => {
    $('queue-status').classList.add('hidden');
    send({ type: 'cancel' });
  };
  $('btn-stats').onclick = () => {
    haptic();
    $('stats-details').classList.toggle('hidden');
    if (lastSummary) $('stats-details').textContent = lastSummary;
  };
  $('btn-league').onclick = () => { haptic(); showTab('rating'); };
  $('btn-rematch').onclick = () => { haptic(); send({ type: 'rematch' }); };
  $('btn-leave').onclick = () => {
    haptic();
    send({ type: 'leave' });
    $('chat').classList.add('hidden');
    showLobby();
    if (ws) ws.close();
  };
  $('btn-send').onclick = () => {
    const input = $('chat-text');
    const text = input.value.trim();
    if (!text) return;
    send({ type: 'chat', text });
    addMessage(`${cleanName(me && me.name, 'Siz')}: ${text}`, 'me');
    input.value = '';
  };
  $('chat-text').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('btn-send').click(); });

  applyTheme('board', saved('board', 'royal'));
  applyTheme('piece', saved('piece', 'glossy'));
  applyTheme('frame', saved('frame', 'gold'));
  applyTheme('emoji', saved('emoji', 'none'));
  applyTheme('heart', saved('heart', 'lime'));
  renderShop();
  connect();
})();
