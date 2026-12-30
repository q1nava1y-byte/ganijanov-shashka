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

  const LETTERS = 'ABCDEFGH';

  const SHOP = {
    board: [
      { id: 'emerald', name: 'Zumarrad', dark: '#12695c', light: '#dff5ee', icon: '🌿' },
      { id: 'royal',   name: 'Shohona',  dark: '#4c3b8c', light: '#e9e2fb', icon: '👑' },
      { id: 'sunset',  name: 'Quyosh',   dark: '#a84b32', light: '#fbe2d0', icon: '🌅' },
      { id: 'classic', name: 'Klassik',  dark: '#43607a', light: '#e6edf5', icon: '♟️' },
    ],
    piece: [
      { id: 'glossy', name: 'Yaltiroq', icon: '🔴' },
      { id: 'pearl',  name: 'Marvarid', icon: '⚪' },
      { id: 'gold',   name: 'Oltin',    icon: '🟡' },
    ],
    frame: [
      { id: 'teal',   name: 'Firuza',   bg: 'linear-gradient(135deg,#14b8a6,#0d9488)', icon: 'G' },
      { id: 'gold',   name: 'Oltin',    bg: 'linear-gradient(135deg,#f7c34c,#f59e0b)', icon: 'G' },
      { id: 'violet', name: 'Binafsha', bg: 'linear-gradient(135deg,#a78bfa,#7c3aed)', icon: 'G' },
      { id: 'rose',   name: 'Atirgul',  bg: 'linear-gradient(135deg,#fda4af,#e11d48)', icon: 'G' },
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

  function setStatus(text) { $('status').textContent = text; }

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
    for (const item of SHOP[shopCat]) {
      const active = saved(shopCat, shopCat === 'board' ? 'emerald' : shopCat === 'piece' ? 'glossy' : 'teal') === item.id;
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
          + `<span class="mini-disc" style="left:22%;top:44%;background:radial-gradient(circle at 30% 25%,#ff8080,#e11d48 55%,#881337);border:1px solid #7f1d1d"></span>`
          + `<span class="mini-disc" style="right:22%;bottom:44%;background:radial-gradient(circle at 30% 25%,#fff,#e2e8f0 55%,#94a3b8);border:1px solid #cbd5e1"></span>`;
      } else if (shopCat === 'piece') {
        prev.innerHTML = `<span class="mini-disc" style="left:28%;background:radial-gradient(circle at 30% 25%,#ff8080,#e11d48 55%,#881337);border:2px solid #7f1d1d"></span>`
          + `<span class="mini-disc" style="right:28%;background:radial-gradient(circle at 30% 25%,#fff,#e2e8f0 55%,#94a3b8);border:2px solid #cbd5e1"></span>`;
        if (item.id === 'gold') {
          prev.querySelectorAll('.mini-disc')[0].style.background = 'radial-gradient(circle at 30% 25%,#ffd27a,#d97706 55%,#78350f)';
          prev.querySelectorAll('.mini-disc')[1].style.background = 'radial-gradient(circle at 30% 25%,#fffbeb,#fcd34d 55%,#b45309)';
        }
      } else {
        prev.innerHTML = `<div class="shop-frame" style="background:${item.bg}">${item.icon}</div>`;
      }
      const name = document.createElement('div');
      name.className = 'shop-name';
      name.textContent = `${item.icon} ${item.name}`;
      const badge = document.createElement('div');
      badge.className = 'shop-badge';
      badge.textContent = active ? '✓ Ishlatilmoqda' : 'Bepul · Tanlash';
      btn.append(prev, name, badge);
      btn.onclick = () => {
        haptic();
        applyTheme(shopCat, item.id);
        renderShop();
        toast(`${item.name} tanlandi ✨`);
      };
      grid.appendChild(btn);
    }
  }

  // ---- tabs --------------------------------------------------------------

  const TABS = ['lobby', 'rating', 'shop', 'profile'];
  function showTab(name) {
    if (!TABS.includes(name)) name = 'lobby';
    for (const t of TABS) $(t).classList.toggle('hidden', t !== name);
    document.querySelectorAll('#tabbar .tab').forEach(b =>
      b.classList.toggle('active', b.dataset.tab === name));
    if (name === 'shop') renderShop();
    if (name === 'rating') renderLeague();
  }
  document.querySelectorAll('#tabbar .tab').forEach(btn => {
    btn.onclick = () => { haptic(); showTab(btn.dataset.tab); };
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
      el.innerHTML = '<div class="league-empty">🏆 Hali natijalar yo‘q — birinchi bo‘lib o‘ynang!</div>';
      return;
    }
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    for (const r of rows.slice(0, 50)) {
      const div = document.createElement('div');
      div.className = 'league-row';
      const rank = document.createElement('span');
      rank.className = 'league-rank';
      rank.textContent = medals[r.rank] || `${r.rank}.`;
      const name = document.createElement('span');
      name.className = 'league-name';
      name.textContent = r.name;
      const sub = document.createElement('span');
      sub.className = 'league-sub';
      sub.textContent = `🏆${r.wins} ❌${r.losses}`;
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
    $('weekly-timer').textContent = `Yangilanishiga ${d} kun ${h} soat ${m} daqiqa · hafta oxirida sovg'alar beriladi`;
  }
  weeklyCountdown();
  setInterval(weeklyCountdown, 60000);

  function historyHtml(hist) {
    if (!hist || !hist.length) return '';
    return hist.slice(0, 8).map(item => {
      const opp = item.red && me && item.red.id === me.id ? item.white : item.red;
      let res = '🤝 Durang';
      if (item.winner !== 'draw') {
        const mySideHist = item.red && me && item.red.id === me.id ? 'r' : 'w';
        res = item.winner === mySideHist ? '🏆 Yutdi' : '❌ Yutqazdi';
      }
      const dt = new Date(item.ts * 1000);
      const when = `${String(dt.getDate()).padStart(2, '0')}.${String(dt.getMonth() + 1).padStart(2, '0')} ${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}`;
      const div = document.createElement('div');
      div.textContent = `${when} · ${opp ? opp.name : 'Raqib'} — ${res}`;
      return div.outerHTML;
    }).join('');
  }

  function renderStats(d) {
    if (d.visitors) {
      $('visitors').textContent = `👥 ${d.visitors} users`;
      $('visitors-top').textContent = `👥 ${d.visitors}`;
      $('profile-sub').textContent = `👥 ${d.visitors} users`;
    }
    if (d.summary) {
      lastSummary = d.summary;
      $('stats-details').textContent = lastSummary;
    }
    if (d.leaderboard) allTimeRows = d.leaderboard;
    if (d.weekly_leaderboard) weeklyRows = d.weekly_leaderboard;
    renderLeague();
    const s = d.stats || {};
    const nums = `<span>🏆 ${s.wins || 0}</span><span>❌ ${s.losses || 0}</span><span>🤝 ${s.draws || 0}</span>`;
    $('stats-numbers').innerHTML = nums;
    $('stats-numbers-2').innerHTML = nums;
    const html = historyHtml(d.history || []);
    $('stats-history').innerHTML = html;
    $('stats-history-2').innerHTML = html || '<div>Hali duel o\'ynalmagan</div>';
  }

  function renderOnline() {
    $('online-count').textContent = String(onlineUsers.length);
    const list = $('online-list');
    list.innerHTML = '';
    if (!onlineUsers.length) {
      list.innerHTML = '<div class="online-empty">Hozircha boshqa o\'yinchi yo\'q</div>';
      return;
    }
    for (const u of onlineUsers.slice(0, 12)) {
      if (me && u.id === me.id) continue;
      const row = document.createElement('div');
      row.className = 'online-row';
      const av = document.createElement('span');
      av.className = 'avatar';
      av.textContent = (u.name || 'O')[0].toUpperCase();
      const nm = document.createElement('span');
      nm.className = 'online-name';
      nm.textContent = u.name;
      const sub = document.createElement('small');
      sub.textContent = u.username ? '@' + u.username : 'onlayn';
      nm.appendChild(sub);
      const btn = document.createElement('button');
      btn.className = 'btn btn-cta btn-sm';
      btn.textContent = 'Taklif';
      btn.onclick = () => {
        haptic();
        if (u.username) send({ type: 'search', target: '@' + u.username });
        else send({ type: 'join', target: u.id });
      };
      row.append(av, nm, btn);
      list.appendChild(row);
    }
    if (!list.children.length) list.innerHTML = '<div class="online-empty">Boshqa o\'yinchi yo\'q</div>';
  }

  // ---- websocket ---------------------------------------------------------

  function connect() {
    clearTimeout(reconnectTimer);
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
    ws = new WebSocket(`${scheme}://${location.host}/ws`);
    $('connection').textContent = 'Ulanmoqda…';
    $('connection').className = 'pill pill-off';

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
      $('connection').className = 'pill pill-off';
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
    if (!isAi) addMessage('Partiya boshlandi! Omad 🍀', 'sys');
  }

  function handle(d) {
    switch (d.type) {
      case 'ready':
        me = d.user;
        $('connection').textContent = 'Onlayn ✅';
        $('connection').className = 'pill pill-on';
        $('me-name').textContent = me.name;
        $('profile-name').textContent = me.name;
        if (d.stats) renderStats(d);
        if (d.online) { onlineUsers = d.online; renderOnline(); }
        if (d.start_param && d.start_param.startsWith('duel_')) {
          send({ type: 'join', target: Number(d.start_param.split('_')[1]) });
        }
        showLobby();
        break;
      case 'online':
        onlineUsers = d.users || [];
        renderOnline();
        break;
      case 'dnd':
        dnd = !!d.value;
        $('btn-dnd').setAttribute('aria-pressed', String(dnd));
        toast(dnd ? 'Bezovta qilmang yoqildi 🔕' : 'Takliflar qayta yoqildi 🔔');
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
        toast(d.text || `${d.from ? d.from.name : "O'yinchi"} sizni chaqirmoqda`);
        break;
      case 'match':
        mySide = d.you;
        $('opp-name').textContent = d.opponent.name;
        $('me-side').textContent = mySide === 'r' ? '🔴 Qizil' : '⚪ Oq';
        $('opp-side').textContent = mySide === 'r' ? '⚪ Oq' : '🔴 Qizil';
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
        addMessage(`${d.from}: ${d.text}`, 'other');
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
          const disc = document.createElement('span');
          disc.className = 'piece '
            + (piece.toLowerCase() === 'r' ? 'piece-red' : 'piece-white')
            + (piece === 'R' || piece === 'W' ? ' king' : '');
          if (piece === 'R' || piece === 'W') {
            const crown = document.createElement('span');
            crown.className = 'crown';
            crown.textContent = '♛';
            disc.appendChild(crown);
          }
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

    const myName = mySide === 'r' ? '🔴' : '⚪';
    if (g.winner === 'draw') setStatus('🤝 Durang!');
    else if (g.winner) setStatus(g.winner === mySide ? '🏆 Siz yutdingiz!' : (state.ai ? '😢 AI yutdi' : '😢 Raqib yutdi'));
    else setStatus(g.turn === mySide ? `▶️ Sizning navbatingiz ${myName}` : '⏳ Raqib navbati');

    $('counts').textContent = `🔴 ${redCount} · ⚪ ${whiteCount}`;
    $('me-dot').className = 'dot' + (!g.winner && g.turn === mySide ? ' active' : '');
    $('opp-dot').className = 'dot' + (!g.winner && g.turn !== mySide ? ' active' : '');
    $('partial-hint').classList.toggle('hidden', partial.length === 0);
    if (partial.length) {
      const capture = state.legal.some(m =>
        m.path.length > 2 && partial.every((s, i) => m.path[i] === s));
      $('partial-hint').textContent = capture
        ? 'Yutishni davom ettiring 🎯'
        : 'Yurish katakini tanlang 🟢';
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
    if (state.game.turn !== mySide) { toast('Hozir raqib navbati ⏳'); return; }
    const legal = state.legal || [];

    if (partial.length === 0) {
      const cands = legal.filter(m => m.path[0] === sq);
      if (!cands.length) {
        toast(legal.some(m => m.path.length > 2) ? '⚠️ Majburiy yutish kerak!' : 'Bu shashka yura olmaydi');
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
    addMessage(`${me ? me.name : 'Siz'}: ${text}`, 'me');
    input.value = '';
  };
  $('chat-text').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('btn-send').click(); });

  applyTheme('board', saved('board', 'emerald'));
  applyTheme('piece', saved('piece', 'glossy'));
  applyTheme('frame', saved('frame', 'teal'));
  renderShop();
  connect();
})();
