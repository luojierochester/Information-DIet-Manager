(() => {
  'use strict';
  if (globalThis.__idmCollectorMounted) return;
  globalThis.__idmCollectorMounted = true;
  const monotonicNow = () => (typeof performance !== 'undefined' && typeof performance.now === 'function'
    ? performance.now() : Date.now());
  let lastAcknowledged = '', acknowledgedUrl = '', acknowledgedTs = 0;
  let visibleSince = null, accumulatedDwellMs = 0, maxScrollPct = null;
  let lastFlushedDwellMs = 0, lastFlushedScrollPct = null, lastFlushedAt = -Infinity;
  let feedUrl = '', feedStartedAt = 0, feedVisibleSince = null, feedDwellMs = 0;
  let feedScrollBursts = 0, feedLastBurstY = 0, feedLastFlushedDwellMs = 0, feedLastFlushedAt = -Infinity, feedNudged = false, feedNudgeChecking = false;
  let busy = false, pending = false, timer = null, firstScheduled = null;
  let lastAttempt = -Infinity, retryDelay = 5000, retryUntil = -Infinity;
  const MAX_DWELL_TICK_MS = 60000;
  const IDLE_TIMEOUT_MS = 180000;
  const MOUSEMOVE_THROTTLE_MS = 1000;
  const MAX_EXTRACTED_TAGS = 128;
  const CAPSULE_AUTO_DISMISS_MS = 14000;
  let windowFocused = typeof document.hasFocus === 'function' ? Boolean(document.hasFocus()) : true;
  let lastActivityAt = monotonicNow(), lastMouseMoveAt = -Infinity;
  let capsuleHost = null, capsuleTimer = null, dismissedForUrl = '';
  let capsuleHovered = false, capsuleFocused = false;
  let tornDown = false, mutationObserver = null, mutationObserving = false, pollIntervalId = null;
  const supportsShadowDom = typeof HTMLElement !== 'undefined' && typeof document.createElement === 'function';
  const EDITABLE_STRIP_SELECTOR = 'form,input,textarea,select,[contenteditable],[role="textbox"],script,style,noscript';
  const SENSITIVE_INPUT_SELECTOR = 'input[type="password"],input[autocomplete~="current-password"],input[autocomplete~="new-password"],input[autocomplete~="one-time-code"],input[autocomplete~="cc-number"],input[autocomplete~="cc-csc"],input[autocomplete~="cc-exp"],input[autocomplete~="cc-exp-month"],input[autocomplete~="cc-exp-year"]';
  const MAX_SENSITIVE_NODES = 25000;
  const MAX_SENSITIVE_DEPTH = 12;
  const isContextAlive = () => {
    try { return typeof chrome !== 'undefined' && Boolean(chrome.runtime?.id); } catch { return false; }
  };
  function getShadowRoot(el) {
    if (!el) return null;
    if (typeof chrome !== 'undefined' && typeof chrome.dom?.openOrClosedShadowRoot === 'function') {
      if (typeof HTMLElement === 'undefined' || el instanceof HTMLElement) {
        return chrome.dom.openOrClosedShadowRoot(el) || el.shadowRoot || null;
      }
    }
    return el.shadowRoot || null;
  }
  function hasSensitiveInput(root) {
    if (!root) return false;
    const stack = [{ node: root, depth: 0 }];
    const visited = new Set();
    let inspected = 0;
    while (stack.length > 0) {
      const { node, depth } = stack.pop();
      if (!node || visited.has(node)) continue;
      if (depth > MAX_SENSITIVE_DEPTH) return true;
      visited.add(node);
      try {
        if (typeof node.querySelector === 'function' && node.querySelector(SENSITIVE_INPUT_SELECTOR)) {
          return true;
        }
        if (typeof node.querySelectorAll === 'function') {
          const nodes = node.querySelectorAll('*');
          const len = nodes?.length || 0;
          for (let i = 0; i < len; i++) {
            inspected++;
            if (inspected > MAX_SENSITIVE_NODES) return true;
            const sr = getShadowRoot(nodes[i]);
            if (sr) {
              if (depth + 1 > MAX_SENSITIVE_DEPTH) return true;
              stack.push({ node: sr, depth: depth + 1 });
            }
          }
        }
      } catch {
        return true; // fail closed on unexpected DOM or security exceptions
      }
    }
    return false;
  }
  const clean = value => String(value || '').replace(/\s+/g, ' ').trim();
  const sliceChars = (value, max) => Array.from(String(value || '')).slice(0, max).join('');
  const cleanUrl = value => String(value || '').split('#')[0];
  let observedUrl = cleanUrl(location.href);
  const CHANNEL_RULES = [
    ['edu', ['github.com', 'gitlab.com', 'stackoverflow.com', 'leetcode.com', 'leetcode.cn', 'arxiv.org', 'scholar.google.com', 'wikipedia.org', 'developer.mozilla.org', 'docs.python.org', 'coursera.org', 'edx.org', 'juejin.cn', 'csdn.net']],
    ['ent', ['bilibili.com', 'youtube.com', 'youtu.be', 'netflix.com', 'twitch.tv', 'iqiyi.com', 'youku.com', 'douyin.com', 'music.163.com', 'spotify.com', 'steampowered.com']],
    ['soc', ['zhihu.com', 'weibo.com', 'x.com', 'twitter.com', 'reddit.com', 'xiaohongshu.com', 'tieba.baidu.com', 'douban.com', 'v2ex.com', 'discord.com']],
    ['news', ['bbc.com', 'reuters.com', 'nytimes.com', 'theguardian.com', 'thepaper.cn', '36kr.com', 'huxiu.com', '163.com', 'sina.com.cn', 'qq.com', 'sohu.com', 'ifeng.com', 'news.ycombinator.com']],
  ];
  const GENERIC_TAG_STOPWORDS = new Set([
    '首页', '官网', '官方网站', '官方', '网站', '网页', '新闻', '资讯', '视频', '高清', '弹幕', '在线',
    '在线观看', '免费', '原创', '转载', '合集', '中字', '熟肉', '正文', '全文', '专栏', '文章', '博客',
    '社区', '论坛', '分享', '推荐', '热门', '最新', '搜索', '登录', '注册', '知乎', '哔哩哔哩', 'bilibili',
    'b站', '微博', '小红书', '抖音', '百度', '腾讯', '腾讯网', '网易', '新浪', '搜狐', '凤凰网', '今日头条',
    '豆瓣', '虎嗅', '36氪', '掘金', 'csdn', 'v2ex', 'github', 'youtube', 'google', 'reddit', 'twitter',
    'home', 'index', 'news', 'video', 'blog', 'article', 'post', 'official', '4k', '1080p', 'hd',
  ]);
  const MEDIA_WATCH_PATTERNS = [
    ['bilibili.com', /^\/(video|bangumi\/play|festival)\/[A-Za-z0-9_-]+/i],
    ['youtube.com', /^\/(watch(\/|\?|$)|shorts\/[A-Za-z0-9_-]+|live\/[A-Za-z0-9_-]+)/i],
    ['youtu.be', /^\/[A-Za-z0-9_-]{4,}/i],
    ['xiaoyuzhoufm.com', /^\/episode\/[A-Za-z0-9_-]+/i],
    ['podcasts.apple.com', /\/podcast\//i],
    ['open.spotify.com', /^\/(episode|show)\//i],
    ['ted.com', /^\/talks\//i],
    ['vimeo.com', /^\/\d+/],
    ['twitch.tv', /^\/videos\/\d+/i],
    ['netflix.com', /^\/watch\//i],
    ['iqiyi.com', /^\/v_/i],
    ['v.qq.com', /^\/x\/(cover|page)\//i],
    ['youku.com', /^\/v_show\//i],
  ];
  function isMediaWatchUrl(rawUrl) {
    try {
      const parsed = new URL(rawUrl);
      const host = parsed.hostname.toLowerCase().replace(/\.$/, '');
      const fullPath = (parsed.pathname || '/') + (parsed.search || '');
      for (const [domain, pathRe] of MEDIA_WATCH_PATTERNS) {
        if ((host === domain || host.endsWith('.' + domain)) && pathRe.test(fullPath)) {
          if (domain === 'youtube.com' && (parsed.pathname === '/watch' || parsed.pathname === '/watch/') && !parsed.searchParams.has('v')) return false;
          return true;
        }
      }
    } catch { /* ignore invalid URL */ }
    return false;
  }
  const TOPIC_LEXICON = [
    ['SQLite', /\bsqlite\b/i], ['Python', /\bpython\b/i], ['Rust', /\brust\b/i],
    ['TypeScript', /\btypescript\b/i], ['JavaScript', /\bjavascript\b/i],
    ['Vue', /\bvue(?:\.?js|3)?\b/i], ['React', /\breact\b/i], ['Linux', /\blinux\b/i],
    ['Docker', /\bdocker\b/i], ['Kubernetes', /\bkubernetes\b|\bk8s\b/i],
    ['大模型', /大模型|\bllm\b|gpt-?\d|claude|gemini|deepseek/i],
    ['人工智能', /人工智能|\bai\b|机器学习|深度学习/i],
    ['数据库', /数据库|postgres|mysql|redis/i],
    ['系统架构', /架构|分布式|高并发|微服务/i],
    ['前端工程', /前端|\bcss\b|webgl|vite|浏览器/i],
    ['信息安全', /安全漏洞|加密|零信任|隐私保护|\bcve-\d+/i],
    ['开源项目', /开源|open[\s-]?source/i],
    ['算法', /算法|数据结构/i],
    ['天体物理', /天文|宇宙|黑洞|星系|望远镜|\bnasa\b/i],
    ['生命科学', /基因|蛋白质|细胞|神经科学|生物学/i],
    ['物理学', /量子|相对论|超导|粒子物理/i],
    ['医学健康', /临床|医学|睡眠|营养学|免疫|心血管/i],
    ['影评', /影评|电影解析|院线|导演|奥斯卡|戛纳/i],
    ['书评与阅读', /书评|读书笔记|长篇小说|文学|书单/i],
    ['科幻', /科幻|赛博朋克/i],
    ['纪录片', /纪录片/i],
    ['音乐', /音乐|专辑|交响乐|爵士|摇滚|黑胶|乐评/i],
    ['历史人文', /历史|考古|古籍|文明史|人类学/i],
    ['哲学思考', /哲学|存在主义|伦理学/i],
    ['视觉艺术', /绘画|展览|美术馆|建筑设计|摄影/i],
    ['游戏文化', /独立游戏|游戏设计|\bsteam\b|任天堂|塞尔达/i],
    ['动画与ACG', /动画|番剧|漫画|宫崎骏/i],
    ['产品设计', /产品设计|交互设计|\bui\b|\bux\b|设计系统/i],
    ['心理学', /心理学|认知科学|情绪管理/i],
    ['宏观经济', /宏观经济|美联储|通胀|利率|汇率|\bgdp\b/i],
    ['商业观察', /商业模式|财报|创业|供应链|半导体/i],
    ['美食与烹饪', /食谱|烹饪|咖啡|手冲|烘焙|探店|美食/i],
    ['旅行漫游', /旅行|徒步|露营|游记|国家公园/i],
    ['数码评测', /评测|开箱|相机|镜头|机械键盘|耳机/i],
    ['运动健身', /跑步|马拉松|力量训练|骑行|网球/i],
  ];
  function safeNodeText(node, skipEditable) {
    if (!node) return '';
    if (!skipEditable) return clean(node.textContent);
    try {
      if (typeof node.closest === 'function' && node.closest(EDITABLE_STRIP_SELECTOR)) return '';
      if (typeof node.querySelector === 'function' && typeof node.cloneNode === 'function' && node.querySelector(EDITABLE_STRIP_SELECTOR)) {
        const sub = node.cloneNode(true);
        sub.querySelectorAll?.(EDITABLE_STRIP_SELECTOR)?.forEach(el => el.remove());
        return clean(sub.textContent);
      }
    } catch { /* fallback to clean text */ }
    return clean(node.textContent);
  }
  function collectRawDomSignals(root, { skipEditable = false } = {}) {
    const explicit = [], keywords = [];
    let author = '', metaDesc = '', mediaDesc = '';
    try {
      if (typeof root?.querySelectorAll !== 'function') {
        return { explicit, keywords, author, metaDesc, mediaDesc };
      }
      const nodes = root.querySelectorAll(
        'meta[property="article:tag"],meta[property="book:tag"],meta[property="video:tag"],'
        + 'meta[name="news_keywords"],meta[name="keywords"],meta[name="author"],'
        + 'meta[property="og:description"],meta[name="description"],meta[name="twitter:description"],'
        + '#v_desc,.basic-desc-info,#description-inline-expander,.episode-shownotes,'
        + '.up-name,#owner-name a,[itemprop="author"],'
        + 'a.topic-tag,[data-testid="topic-tag"],.Tag-content'
      );
      for (const node of nodes || []) {
        const tagName = String(node.tagName || '').toLowerCase();
        if (tagName === 'meta') {
          const prop = String(node.getAttribute?.('property') || node.getAttribute?.('name') || '').toLowerCase();
          const val = clean(node.getAttribute?.('content') || node.content);
          if (!val) continue;
          if (prop === 'author') { if (!author) author = val; }
          else if (prop === 'og:description' || prop === 'description' || prop === 'twitter:description') {
            if (val.length > metaDesc.length) metaDesc = val;
          } else if (prop === 'keywords') {
            if (keywords.length < MAX_EXTRACTED_TAGS) {
              const parts = val.split(/[,，;；|、]/).slice(0, MAX_EXTRACTED_TAGS - keywords.length);
              for (const part of parts) keywords.push(part);
            }
          } else {
            if (explicit.length < MAX_EXTRACTED_TAGS) {
              const parts = val.split(/[,，;；|、]/).slice(0, MAX_EXTRACTED_TAGS - explicit.length);
              for (const part of parts) explicit.push(part);
            }
          }
        } else {
          const idAttr = String(node.id || '').toLowerCase();
          const clsAttr = String(node.className || '');
          const itemProp = String(node.getAttribute?.('itemprop') || '').toLowerCase();
          const textVal = safeNodeText(node, skipEditable);
          if (!textVal) continue;
          if (idAttr === 'v_desc' || idAttr === 'description-inline-expander'
            || clsAttr.includes('basic-desc-info') || clsAttr.includes('episode-shownotes')) {
            if (textVal.length > mediaDesc.length) mediaDesc = textVal;
          } else if (clsAttr.includes('up-name') || itemProp === 'author' || node.closest?.('#owner-name')) {
            if (!author && textVal.length <= 60) author = textVal;
          } else if (explicit.length < MAX_EXTRACTED_TAGS) {
            explicit.push(textVal);
          }
        }
      }
    } catch { /* safe fallback on minimal DOM environments */ }
    return { explicit, keywords, author, metaDesc, mediaDesc };
  }
  function distillPageTags(title, rawUrl, signals) {
    const out = [], seen = new Set();
    const titleNorm = clean(title).toLowerCase();
    const pushTag = raw => {
      if (out.length >= 4) return;
      const val = clean(String(raw || '').replace(/^#+/, '').replace(/^[\[【《(（]+|[\]】》)）]+$/g, ''));
      if (!val || val.length < 2) return;
      const isAscii = /^[\x20-\x7e]+$/.test(val);
      if ((isAscii && val.length > 22) || (!isAscii && val.length > 14)) return;
      if (/^\d+$/.test(val) || /https?:\/\/|\.(com|cn|org|net|io)\b/i.test(val)) return;
      const key = val.toLowerCase();
      if (key === titleNorm || GENERIC_TAG_STOPWORDS.has(key) || seen.has(key)) return;
      seen.add(key);
      out.push(val);
    };
    for (const item of signals?.explicit || []) pushTag(item);
    for (const match of String(title || '').matchAll(/《([^《》]{2,14})》|【([^【】]{2,10})】/g)) {
      pushTag(match[1] || match[2]);
    }
    for (const item of signals?.keywords || []) {
      if (out.length >= 3) break;
      pushTag(item);
    }
    try {
      const parsed = new URL(rawUrl);
      const host = parsed.hostname.toLowerCase().replace(/\.$/, '');
      if (host === 'arxiv.org' || host.endsWith('.arxiv.org')) pushTag('arXiv论文');
      if (host === 'reddit.com' || host.endsWith('.reddit.com')) {
        const sub = parsed.pathname.match(/^\/r\/([A-Za-z0-9_]{2,20})(\/|$)/);
        if (sub) pushTag('r/' + sub[1]);
      }
      if (host === 'github.com') {
        const segs = parsed.pathname.split('/').filter(Boolean);
        if (segs.length >= 2 && !['orgs', 'topics', 'trending', 'settings', 'marketplace', 'notifications'].includes(segs[0].toLowerCase())) {
          pushTag('开源项目');
        }
      }
    } catch { /* ignore invalid URL */ }
    for (const [label, pattern] of TOPIC_LEXICON) {
      if (out.length >= 4) break;
      if (pattern.test(title)) pushTag(label);
    }
    return out;
  }
  function inferChannel(rawUrl) {
    try {
      const host = new URL(rawUrl).hostname.toLowerCase().replace(/\.$/, '');
      for (const [channel, domains] of CHANNEL_RULES) {
        if (domains.some(domain => host === domain || host.endsWith('.' + domain))) return channel;
      }
    } catch { /* fallback to web */ }
    return 'web';
  }
  function currentScrollPct() {
    const sh = Number(document.documentElement?.scrollHeight || 0);
    const vh = Number(window.innerHeight || 0);
    const sy = Number(window.scrollY || 0);
    if (sh <= 0 || vh <= 0) return null;
    return Math.min(100, Math.max(0, Math.round(((sy + vh) / sh) * 100)));
  }
  function hasPlayingMedia() {
    try {
      if (typeof document.querySelectorAll !== 'function') return false;
      const media = document.querySelectorAll('video, audio');
      const len = media?.length || 0;
      for (let i = 0; i < len; i++) {
        const el = media[i];
        if (el && !el.paused && !el.ended && Number(el.readyState) > 2) return true;
      }
    } catch { /* ignore minimal DOM mocks */ }
    return false;
  }
  function isFocusActive() {
    if (!windowFocused) return false;
    if (typeof document.hasFocus === 'function') {
      try { return Boolean(document.hasFocus()); } catch { /* ignore */ }
    }
    return true;
  }
  function isDwellActive(nowMono = monotonicNow()) {
    if (document.visibilityState !== 'visible') return false;
    if (hasPlayingMedia()) return true;
    if (!isFocusActive()) return false;
    return (nowMono - lastActivityAt) < IDLE_TIMEOUT_MS;
  }
  function creditElapsed(since, nowMono) {
    if (since === null) return 0;
    const rawDelta = nowMono - since;
    if (!Number.isFinite(rawDelta) || rawDelta <= 0 || rawDelta > MAX_DWELL_TICK_MS) {
      return 0; // Discard clock anomalies and OS sleep/hibernate gaps (> 60s)
    }
    if (hasPlayingMedia()) return rawDelta;
    const idleCutoff = lastActivityAt + IDLE_TIMEOUT_MS;
    if (idleCutoff <= since) return 0;
    return Math.min(rawDelta, idleCutoff - since);
  }
  function syncDwellClock(nowMono = monotonicNow()) {
    if (typeof document.hasFocus === 'function') {
      try {
        const focusedNow = Boolean(document.hasFocus());
        if (focusedNow && !windowFocused) {
          windowFocused = true;
          lastActivityAt = nowMono;
        } else if (!focusedNow && windowFocused) {
          windowFocused = false;
        }
      } catch { /* ignore */ }
    }
    const cleanHref = cleanUrl(location.href);
    const active = isDwellActive(nowMono);
    if (acknowledgedUrl && cleanHref === acknowledgedUrl) {
      if (visibleSince !== null) {
        accumulatedDwellMs += creditElapsed(visibleSince, nowMono);
        visibleSince = active ? nowMono : null;
      } else if (active) {
        visibleSince = nowMono;
      }
    }
    if (feedUrl && cleanHref === feedUrl) {
      if (feedVisibleSince !== null) {
        feedDwellMs += creditElapsed(feedVisibleSince, nowMono);
        feedVisibleSince = active ? nowMono : null;
      } else if (active) {
        feedVisibleSince = nowMono;
      }
    }
  }
  function markUserActivity() {
    if (tornDown) return;
    const nowMono = monotonicNow();
    if (typeof document.hasFocus === 'function') {
      try {
        if (document.hasFocus()) windowFocused = true;
      } catch { /* ignore */ }
    }
    syncDwellClock(nowMono);
    lastActivityAt = nowMono;
    syncDwellClock(nowMono);
  }
  function onUserActivity() {
    markUserActivity();
  }
  function onMouseMove() {
    if (tornDown) return;
    const nowMono = monotonicNow();
    if (nowMono - lastMouseMoveAt < MOUSEMOVE_THROTTLE_MS) return;
    lastMouseMoveAt = nowMono;
    markUserActivity();
  }
  function updateScrollDepth() {
    markUserActivity();
    const cleanHref = cleanUrl(location.href);
    if (feedUrl && cleanHref === feedUrl) {
      const sy = Number(window.scrollY || 0);
      if (Math.abs(sy - feedLastBurstY) >= 420) {
        feedScrollBursts++;
        feedLastBurstY = sy;
      }
      return;
    }
    if (!acknowledgedUrl || cleanHref !== acknowledgedUrl) return;
    const pct = currentScrollPct();
    if (pct !== null) maxScrollPct = maxScrollPct === null ? pct : Math.max(maxScrollPct, pct);
  }
  function clearCapsuleTimer() {
    if (capsuleTimer) { clearTimeout(capsuleTimer); capsuleTimer = null; }
  }
  function scheduleCapsuleDismiss() {
    clearCapsuleTimer();
    if (!capsuleHost || capsuleHovered || capsuleFocused) return;
    capsuleTimer = setTimeout(() => removeAmbientCapsule(), CAPSULE_AUTO_DISMISS_MS);
  }
  function removeAmbientCapsule() {
    clearCapsuleTimer();
    capsuleHovered = false;
    capsuleFocused = false;
    if (capsuleHost) {
      try { capsuleHost.remove(); } catch { /* ignore detached */ }
      capsuleHost = null;
    }
  }
  function renderAmbientCapsule(nudge) {
    if (tornDown || !supportsShadowDom || !document.documentElement || dismissedForUrl === cleanUrl(location.href)) return;
    if (typeof document.contentType === 'string' && !/html/i.test(document.contentType)) return;
    removeAmbientCapsule();
    const host = document.createElement('div');
    if (!host || typeof host.attachShadow !== 'function') return;
    host.id = 'idm-ambient-focus-host';
    const safeKind = nudge.kind === 'feed_snacking' || nudge.kind === 'rapid_switch' ? nudge.kind : 'rhythm';
    host.setAttribute('data-idm-capsule', safeKind);
    let shadow;
    try {
      shadow = host.attachShadow({ mode: 'closed' });
    } catch {
      return;
    }
    if (!shadow) return;
    const modeNames = {
      deep_work: '深读',
      detox: '清淡',
      exploration: '漫游',
      balanced: '均衡',
    };
    const safeMode = typeof nudge.mode === 'string' && Object.hasOwn(modeNames, nudge.mode)
      ? nudge.mode : '';
    const modeLabel = safeMode ? modeNames[safeMode] : '均衡';
    if (safeMode) host.setAttribute('data-idm-mode', safeMode);
    const minutes = Number.isFinite(Number(nudge.minutes)) && Number(nudge.minutes) >= 1
      ? Math.round(Number(nudge.minutes)) : 3;
    const count = Number.isFinite(Number(nudge.count)) && Number(nudge.count) >= 1
      ? Math.trunc(Number(nudge.count)) : 3;
    const copyText = safeKind === 'feed_snacking'
      ? `已在信息流刷了 ${minutes} 分钟，要不要换篇想读的长文？`
      : safeKind === 'rapid_switch'
        ? `近 10 分钟快速切过 ${count} 页，慢下来挑一篇细读吧`
        : `当前「${modeLabel}」节律，慢下来挑一篇细读吧`;
    const orbColor = safeKind === 'feed_snacking' ? '#a78bfa' : (safeKind === 'rapid_switch' ? '#fbbf24' : '#38bdf8');
    const cssText = [
      ':host { all: initial; position: fixed; top: 16px; right: 16px; z-index: 2147483646; pointer-events: none; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei UI", "Noto Sans CJK SC", "Source Han Sans SC", system-ui, sans-serif; }',
      '.island { pointer-events: auto; display: inline-flex; align-items: center; gap: 10px; max-width: min(460px, calc(100vw - 32px)); padding: 9px 14px; border-radius: 999px; background: rgba(10, 15, 28, 0.86); backdrop-filter: blur(24px) saturate(180%); -webkit-backdrop-filter: blur(24px) saturate(180%); border: 1px solid rgba(255, 255, 255, 0.18); box-shadow: inset 0 1px 0.5px rgba(255, 255, 255, 0.22), 0 14px 36px -8px rgba(0, 0, 0, 0.55); color: #f8fafc; font-size: 13.5px; line-height: 1.38; animation: island-in 0.42s cubic-bezier(0.22, 1, 0.36, 1) both; }',
      `.orb { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; background: ${orbColor}; box-shadow: 0 0 10px ${orbColor}; animation: breathe 3.8s ease-in-out infinite; }`,
      '.msg { font-weight: 540; letter-spacing: -0.01em; }',
      '.btn { border: 1px solid rgba(255, 255, 255, 0.18); background: rgba(255, 255, 255, 0.08); color: #e2e8f0; border-radius: 999px; min-height: 28px; min-width: 28px; display: inline-flex; align-items: center; justify-content: center; box-sizing: border-box; padding: 4px 10px; font: inherit; font-size: 12.5px; cursor: pointer; white-space: nowrap; transition: background 0.2s ease; }',
      '.btn:hover { background: rgba(56, 189, 248, 0.24); border-color: rgba(56, 189, 248, 0.5); color: #fff; }',
      '.btn:focus-visible { outline: 2px solid #38bdf8; outline-offset: 2px; }',
      '@keyframes island-in { from { opacity: 0; transform: translateY(-10px) scale(0.94); } to { opacity: 1; transform: translateY(0) scale(1); } }',
      '@keyframes breathe { 0%, 100% { transform: scale(0.86); opacity: 0.72; } 50% { transform: scale(1.22); opacity: 1; } }',
      '@media (prefers-reduced-transparency: reduce) { .island { background: #0f172a; backdrop-filter: none; -webkit-backdrop-filter: none; } }',
      '@media (prefers-reduced-motion: reduce) { .island, .orb { animation: none !important; } .btn { transition: none !important; } }',
      '@media (forced-colors: active) { .island { background: Canvas; color: CanvasText; border: 1px solid CanvasText; box-shadow: none; } .orb { background: Highlight; box-shadow: none; forced-color-adjust: none; } .btn { background: ButtonFace; color: ButtonText; border: 1px solid ButtonText; } .btn:focus-visible { outline: 2px solid Highlight; } }',
    ].join('\n');
    let styleApplied = false;
    if (typeof CSSStyleSheet === 'function' && 'adoptedStyleSheets' in shadow) {
      try {
        const sheet = new CSSStyleSheet();
        if (typeof sheet.replaceSync === 'function') {
          sheet.replaceSync(cssText);
          shadow.adoptedStyleSheets = [sheet];
          styleApplied = true;
        }
      } catch { /* fall back to inline <style> when constructable stylesheets are unsupported */ }
    }
    const island = document.createElement('div');
    island.className = 'island';
    island.addEventListener('keydown', ev => {
      if (ev?.key === 'Escape') {
        ev.stopPropagation?.();
        dismissedForUrl = cleanUrl(location.href);
        removeAmbientCapsule();
      }
    });
    island.addEventListener('pointerenter', () => {
      capsuleHovered = true;
      clearCapsuleTimer();
    });
    island.addEventListener('pointerleave', () => {
      capsuleHovered = false;
      scheduleCapsuleDismiss();
    });
    island.addEventListener('focusin', () => {
      capsuleFocused = true;
      clearCapsuleTimer();
    });
    island.addEventListener('focusout', ev => {
      if (ev?.relatedTarget && island.contains?.(ev.relatedTarget)) return;
      capsuleFocused = false;
      scheduleCapsuleDismiss();
    });
    const orb = document.createElement('span');
    orb.className = 'orb';
    orb.setAttribute('aria-hidden', 'true');
    const msg = document.createElement('span');
    msg.className = 'msg';
    msg.setAttribute('role', 'status');
    msg.setAttribute('aria-live', 'polite');
    msg.textContent = copyText;
    const snoozeBtn = document.createElement('button');
    snoozeBtn.type = 'button';
    snoozeBtn.className = 'btn';
    snoozeBtn.id = 'idm-nudge-snooze';
    snoozeBtn.textContent = '静默 25m';
    snoozeBtn.addEventListener('click', () => {
      dismissedForUrl = cleanUrl(location.href);
      removeAmbientCapsule();
      message({ type: 'SNOOZE_AMBIENT_NUDGE', payload: { minutes: 25 } });
    });
    const dismissBtn = document.createElement('button');
    dismissBtn.type = 'button';
    dismissBtn.className = 'btn';
    dismissBtn.id = 'idm-nudge-dismiss';
    dismissBtn.setAttribute('aria-label', '关闭提醒');
    dismissBtn.textContent = '✕';
    dismissBtn.addEventListener('click', () => {
      dismissedForUrl = cleanUrl(location.href);
      removeAmbientCapsule();
    });
    island.appendChild(orb);
    island.appendChild(msg);
    island.appendChild(snoozeBtn);
    island.appendChild(dismissBtn);
    if (!styleApplied) {
      const styleEl = document.createElement('style');
      styleEl.textContent = cssText;
      shadow.appendChild(styleEl);
    }
    shadow.appendChild(island);
    document.documentElement.appendChild(host);
    capsuleHost = host;
    scheduleCapsuleDismiss();
  }
  function startMutationObserver(rethrow = false) {
    if (tornDown || !mutationObserver || mutationObserving || !document.documentElement) return;
    try {
      mutationObserver.observe(document.documentElement, { childList: true, subtree: true, characterData: true });
      mutationObserving = true;
    } catch (err) {
      if (rethrow) throw err;
    }
  }
  function stopMutationObserver() {
    if (!mutationObserver || !mutationObserving) return;
    try { mutationObserver.disconnect?.(); } catch { /* ignore */ }
    mutationObserving = false;
  }
  function teardown() {
    if (tornDown) return;
    tornDown = true;
    globalThis.__idmCollectorMounted = false;
    clearTimeout(timer); timer = null;
    if (pollIntervalId !== null) { clearInterval(pollIntervalId); pollIntervalId = null; }
    if (mutationObserver) {
      try { mutationObserver.disconnect?.(); } catch { /* ignore */ }
      mutationObserver = null;
      mutationObserving = false;
    }
    try { document.removeEventListener?.('visibilitychange', onVisibilityChange); } catch { /* ignore */ }
    try { document.removeEventListener?.('freeze', onFreeze); } catch { /* ignore */ }
    try { window.removeEventListener?.('scroll', updateScrollDepth); } catch { /* ignore */ }
    try { window.removeEventListener?.('pagehide', onPageHide); } catch { /* ignore */ }
    try { window.removeEventListener?.('pageshow', onPageShow); } catch { /* ignore */ }
    try { window.removeEventListener?.('popstate', onPopState); } catch { /* ignore */ }
    try { window.removeEventListener?.('focus', onWindowFocus); } catch { /* ignore */ }
    try { window.removeEventListener?.('blur', onWindowBlur); } catch { /* ignore */ }
    try { window.removeEventListener?.('pointerdown', onUserActivity); } catch { /* ignore */ }
    try { window.removeEventListener?.('mousemove', onMouseMove); } catch { /* ignore */ }
    try { window.removeEventListener?.('keydown', onUserActivity); } catch { /* ignore */ }
    try { window.removeEventListener?.('wheel', onUserActivity); } catch { /* ignore */ }
    try { window.removeEventListener?.('touchstart', onUserActivity); } catch { /* ignore */ }
    try { chrome.runtime?.onMessage?.removeListener?.(onRuntimeMessage); } catch { /* ignore */ }
    removeAmbientCapsule();
  }
  async function checkAmbientCapsule(channel, capturedCleanUrl = cleanUrl(location.href)) {
    if (tornDown || !supportsShadowDom) return;
    const res = await message({ type: 'CHECK_AMBIENT_NUDGE', payload: { channel } });
    if (tornDown || cleanUrl(location.href) !== capturedCleanUrl || document.visibilityState !== 'visible') return;
    if (res?.ok && res.show) renderAmbientCapsule(res);
  }
  function message(value) {
    if (tornDown || !isContextAlive()) {
      teardown();
      return Promise.resolve(null);
    }
    return new Promise(resolve => {
      try {
        chrome.runtime.sendMessage(value, response => {
          resolve(chrome.runtime.lastError ? null : response);
        });
      } catch {
        if (!isContextAlive()) teardown();
        resolve(null);
      }
    });
  }
  function flushVisitTelemetry(resetSession = false, forcePause = false) {
    if (!acknowledgedUrl || !acknowledgedTs) return;
    const nowMono = monotonicNow();
    if (visibleSince !== null) {
      accumulatedDwellMs += creditElapsed(visibleSince, nowMono);
      visibleSince = (!resetSession && !forcePause && isDwellActive(nowMono)) ? nowMono : null;
    }
    const dwell = Math.min(86400000, Math.trunc(accumulatedDwellMs));
    if (dwell >= 1000 && (dwell > lastFlushedDwellMs || maxScrollPct !== lastFlushedScrollPct)) {
      lastFlushedDwellMs = dwell;
      lastFlushedScrollPct = maxScrollPct;
      lastFlushedAt = nowMono;
      message({
        type: 'RECORD_VISIT',
        payload: { url: acknowledgedUrl, visitedAt: acknowledgedTs, activeDwellMs: dwell, maxScrollPct },
      });
    }
    if (resetSession) {
      acknowledgedUrl = ''; lastAcknowledged = '';
      acknowledgedTs = 0; visibleSince = null; accumulatedDwellMs = 0; maxScrollPct = null;
      lastFlushedDwellMs = 0; lastFlushedScrollPct = null; lastFlushedAt = -Infinity;
    }
  }
  async function flushFeedTelemetry(resetSession = false, forcePause = false) {
    if (!feedUrl || !feedStartedAt) return;
    const nowMono = monotonicNow();
    if (feedVisibleSince !== null) {
      feedDwellMs += creditElapsed(feedVisibleSince, nowMono);
      feedVisibleSince = (!resetSession && !forcePause && isDwellActive(nowMono)) ? nowMono : null;
    }
    const dwell = Math.min(86400000, Math.trunc(feedDwellMs));
    const currentFeedUrl = feedUrl;
    const currentFeedStart = feedStartedAt;
    const currentBursts = feedScrollBursts;
    if (dwell >= 1000 && dwell > feedLastFlushedDwellMs) {
      feedLastFlushedDwellMs = dwell;
      feedLastFlushedAt = nowMono;
      message({
        type: 'RECORD_FEED',
        payload: {
          url: currentFeedUrl,
          channel: inferChannel(currentFeedUrl),
          startedAt: currentFeedStart,
          activeDwellMs: dwell,
          scrollBursts: currentBursts,
        },
      });
    }
    if (!resetSession && !forcePause && !feedNudged && !feedNudgeChecking && supportsShadowDom && dwell >= 60000 && currentBursts >= 3) {
      feedNudgeChecking = true;
      try {
        const res = await message({
          type: 'CHECK_AMBIENT_NUDGE',
          payload: {
            channel: inferChannel(currentFeedUrl),
            feedMode: true,
            activeDwellMs: dwell,
            scrollBursts: currentBursts,
          },
        });
        if (!tornDown && feedStartedAt === currentFeedStart && cleanUrl(location.href) === currentFeedUrl && document.visibilityState === 'visible' && res?.ok && res.show) {
          feedNudged = true;
          renderAmbientCapsule(res);
        }
      } finally {
        feedNudgeChecking = false;
      }
    }
    if (resetSession) {
      feedUrl = ''; feedStartedAt = 0; feedVisibleSince = null; feedDwellMs = 0;
      feedScrollBursts = 0; feedLastBurstY = 0; feedLastFlushedDwellMs = 0; feedLastFlushedAt = -Infinity; feedNudged = false; feedNudgeChecking = false;
    }
  }
  function schedule(delay = 1200, force = false) {
    if (tornDown || !isContextAlive()) { teardown(); return; }
    const cleanHref = cleanUrl(location.href);
    if (document.visibilityState !== 'visible' || cleanHref === acknowledgedUrl || cleanHref === feedUrl) return;
    const nowMono = monotonicNow();
    if (!force && retryUntil > nowMono) return;
    if (force) retryUntil = -Infinity;
    if (firstScheduled === null) firstScheduled = nowMono;
    clearTimeout(timer);
    // Debounce a changing DOM, but do not starve indefinitely on busy pages.
    const due = Math.max(force ? nowMono : lastAttempt + 5000, Math.min(nowMono + delay, firstScheduled + 5000));
    timer = setTimeout(capture, Math.max(0, due - nowMono));
  }
  function extract(minTextLength = 80) {
    // Skip password / payment / sensitive auth pages (including open & closed Shadow DOM) and strip form/editable/script content.
    if (hasSensitiveInput(document)) return null;
    const mediaPage = isMediaWatchUrl(location.href);
    let cloned = null;
    let signals;
    if (mediaPage && typeof document.querySelectorAll === 'function') {
      // Avoid expensive full-DOM cloneNode(true) on heavy YouTube/Bilibili watch pages.
      signals = collectRawDomSignals(document, { skipEditable: true });
    } else {
      cloned = document.cloneNode(true);
      cloned.querySelectorAll(EDITABLE_STRIP_SELECTOR).forEach(node => node.remove());
      signals = collectRawDomSignals(cloned);
    }
    let fallback = null;
    let article;
    if (!mediaPage && cloned) {
      fallback = cloned.querySelector('article,main,[role="main"]') || cloned.body;
      try { if (typeof Readability !== 'undefined') article = new Readability(cloned).parse(); } catch { /* bounded fallback below */ }
    }
    const rawTitle = sliceChars(clean(article?.title || document.title), 300);
    // Strip trailing platform suffix noise on media titles while keeping real title
    const title = mediaPage
      ? sliceChars(clean(rawTitle.replace(/\s*[-_|]\s*(哔哩哔哩_bilibili|bilibili|YouTube|小宇宙.*)\s*$/i, '')), 300) || rawTitle
      : rawTitle;
    if (mediaPage && (!title || GENERIC_TAG_STOPWORDS.has(title.toLowerCase()))) {
      return null;
    }
    const author = sliceChars(clean(article?.byline || signals.author), 120) || null;
    let bodyText;
    if (mediaPage) {
      const synopsis = clean(signals.mediaDesc || signals.metaDesc);
      const hostLabel = (() => {
        try { return new URL(location.href).hostname.replace(/^www\./i, ''); } catch { return 'media'; }
      })();
      if (synopsis.length >= 96) {
        bodyText = synopsis;
      } else if (synopsis || title.length >= 6) {
        bodyText = clean([
          title,
          author || '',
          hostLabel,
          synopsis,
        ].filter(Boolean).join(' · '));
      } else {
        bodyText = '';
      }
    } else {
      const articleText = clean(article?.textContent);
      const fallbackText = (!articleText || articleText.length < minTextLength) ? clean(fallback?.textContent) : '';
      bodyText = (articleText.length >= fallbackText.length ? articleText : fallbackText) || clean(signals.metaDesc);
    }
    return {
      url: location.href, title,
      text: sliceChars(bodyText, 1000), ts: Date.now(),
      lang: document.documentElement.lang || navigator.language || 'zh-CN',
      channel: inferChannel(location.href),
      author,
      tags: distillPageTags(title, location.href, signals),
    };
  }
  async function capture() {
    timer = null; firstScheduled = null; retryUntil = -Infinity;
    if (tornDown || !isContextAlive()) { teardown(); return; }
    if (busy) { pending = true; return; }
    const cleanHref = cleanUrl(location.href);
    if (document.visibilityState !== 'visible' || cleanHref === acknowledgedUrl || cleanHref === feedUrl) return;
    busy = true; lastAttempt = monotonicNow();
    let retry = false;
    const capturedClean = cleanHref;
    try {
      const policy = await message({ type: 'CAN_COLLECT' });
      if (!policy?.ok) { retry = true; return; }
      const currentClean = cleanUrl(location.href);
      if (acknowledgedUrl && acknowledgedUrl !== currentClean) flushVisitTelemetry(true);
      if (feedUrl && feedUrl !== currentClean) void flushFeedTelemetry(true);
      if (policy.enabled && !policy.allowed && policy.feedMode && currentClean === capturedClean && document.visibilityState === 'visible') {
        if (acknowledgedUrl) flushVisitTelemetry(true);
        if (feedUrl) void flushFeedTelemetry(true);
        // Dual-Ledger Feed Mode: track foreground dwell & scroll rhythm only; NEVER scrape feed DOM text.
        const nowMono = monotonicNow();
        lastActivityAt = nowMono;
        feedUrl = capturedClean;
        feedStartedAt = Date.now();
        feedVisibleSince = isDwellActive(nowMono) ? nowMono : null;
        feedDwellMs = 0;
        feedScrollBursts = 0;
        feedLastBurstY = Number(window.scrollY || 0);
        feedLastFlushedDwellMs = 0;
        feedLastFlushedAt = nowMono;
        feedNudged = false;
        feedNudgeChecking = false;
        stopMutationObserver();
        retryDelay = 5000;
        return;
      }
      // Ask the worker before reading page content, even on an initial static document.
      if (!policy.enabled || !policy.allowed || currentClean !== capturedClean || document.visibilityState !== 'visible') return;
      const minTextLength = typeof policy.minTextLength === 'number' && Number.isFinite(policy.minTextLength)
        ? Math.max(0, policy.minTextLength) : 80;
      const payload = extract(minTextLength);
      if (!payload?.title || payload.text.length < minTextLength) return;
      const fp = JSON.stringify([cleanUrl(payload.url), payload.title, payload.text]);
      if (fp === lastAcknowledged) return;
      const response = await message({ type: 'INGEST_ITEM', payload });
      if (response?.ok && ['queued', 'duplicate'].includes(response.reason)) {
        if (cleanUrl(location.href) === capturedClean) {
          if (acknowledgedUrl && acknowledgedUrl !== capturedClean) flushVisitTelemetry(true);
          if (feedUrl) void flushFeedTelemetry(true);
          const nowMono = monotonicNow();
          lastActivityAt = nowMono;
          lastAcknowledged = fp;
          acknowledgedUrl = capturedClean;
          acknowledgedTs = payload.ts;
          visibleSince = isDwellActive(nowMono) ? nowMono : null;
          accumulatedDwellMs = 0;
          maxScrollPct = currentScrollPct();
          lastFlushedDwellMs = 0;
          lastFlushedScrollPct = null;
          lastFlushedAt = nowMono;
          stopMutationObserver();
          checkAmbientCapsule(payload.channel, capturedClean);
        }
        retryDelay = 5000;
      } else retry = !['disabled', 'filtered', 'invalid_record', 'invalid_url'].includes(response?.reason);
    } finally {
      busy = false;
      if (tornDown) return;
      if (pending || cleanUrl(location.href) !== capturedClean) {
        pending = false; schedule(300, true);
      } else if (retry) {
        clearTimeout(timer); firstScheduled = null;
        retryUntil = monotonicNow() + retryDelay;
        timer = setTimeout(capture, retryDelay);
        retryDelay = Math.min(60000, retryDelay * 2);
      }
    }
  }
  function onRuntimeMessage(msg) {
    if (tornDown || !isContextAlive()) { teardown(); return; }
    if (msg?.type === 'COLLECTION_SETTINGS_CHANGED') {
      removeAmbientCapsule();
      retryUntil = -Infinity;
      if (acknowledgedUrl || feedUrl) {
        message({ type: 'CAN_COLLECT' }).then(policy => {
          if (!policy?.ok) return;
          if (!policy.enabled || !policy.allowed) flushVisitTelemetry(true);
          if (!policy.enabled || !policy.feedMode) flushFeedTelemetry(true);
          if (!acknowledgedUrl && !feedUrl) startMutationObserver();
          if (policy.enabled && (policy.allowed || policy.feedMode)) schedule(1200, true);
        });
      } else {
        startMutationObserver();
        schedule(1200, true);
      }
    }
  }
  function onVisibilityChange() {
    if (tornDown || !isContextAlive()) { teardown(); return; }
    const cleanHref = cleanUrl(location.href);
    const nowMono = monotonicNow();
    if (document.visibilityState === 'visible') {
      lastActivityAt = nowMono;
      if (typeof document.hasFocus === 'function') {
        try { windowFocused = Boolean(document.hasFocus()); } catch { /* ignore */ }
      }
      if (acknowledgedUrl && cleanHref === acknowledgedUrl) visibleSince = isDwellActive(nowMono) ? nowMono : null;
      else if (feedUrl && cleanHref === feedUrl) feedVisibleSince = isDwellActive(nowMono) ? nowMono : null;
      else schedule(300);
    } else {
      flushVisitTelemetry(false, true);
      void flushFeedTelemetry(false, true);
    }
  }
  function onWindowFocus() {
    if (tornDown || !isContextAlive()) { teardown(); return; }
    const nowMono = monotonicNow();
    windowFocused = true;
    lastActivityAt = nowMono;
    syncDwellClock(nowMono);
  }
  function onWindowBlur() {
    if (tornDown || !isContextAlive()) { teardown(); return; }
    if (typeof document.hasFocus === 'function') {
      try { if (document.hasFocus()) return; } catch { /* ignore */ }
    }
    const nowMono = monotonicNow();
    if (acknowledgedUrl && cleanUrl(location.href) === acknowledgedUrl && visibleSince !== null) {
      accumulatedDwellMs += creditElapsed(visibleSince, nowMono);
      visibleSince = nowMono;
    }
    if (feedUrl && cleanUrl(location.href) === feedUrl && feedVisibleSince !== null) {
      feedDwellMs += creditElapsed(feedVisibleSince, nowMono);
      feedVisibleSince = nowMono;
    }
    windowFocused = false;
    if (!hasPlayingMedia()) {
      flushVisitTelemetry(false, true);
      void flushFeedTelemetry(false, true);
    }
  }
  function onFreeze() {
    removeAmbientCapsule();
    flushVisitTelemetry(false, true);
    void flushFeedTelemetry(false, true);
  }
  function onPageHide() {
    removeAmbientCapsule();
    flushVisitTelemetry(true, true);
    void flushFeedTelemetry(true, true);
  }
  function onPageShow() {
    if (tornDown || !isContextAlive()) { teardown(); return; }
    lastActivityAt = monotonicNow();
    if (!acknowledgedUrl && !feedUrl) startMutationObserver();
    schedule(300);
  }
  function onPopState() {
    if (tornDown || !isContextAlive()) { teardown(); return; }
    const cleanHref = cleanUrl(location.href);
    if (observedUrl !== cleanHref) {
      removeAmbientCapsule();
      startMutationObserver();
    }
    if (acknowledgedUrl && cleanHref !== acknowledgedUrl) flushVisitTelemetry(true, true);
    if (feedUrl && cleanHref !== feedUrl) void flushFeedTelemetry(true, true);
    observedUrl = cleanHref;
    schedule(300, true);
  }
  try {
    if (!document.documentElement) { teardown(); return; }
    chrome.runtime.onMessage.addListener(onRuntimeMessage);
    document.addEventListener('visibilitychange', onVisibilityChange);
    document.addEventListener('freeze', onFreeze);
    window.addEventListener('scroll', updateScrollDepth, { passive: true });
    window.addEventListener('pagehide', onPageHide);
    window.addEventListener('pageshow', onPageShow);
    window.addEventListener('popstate', onPopState);
    window.addEventListener('focus', onWindowFocus);
    window.addEventListener('blur', onWindowBlur);
    window.addEventListener('pointerdown', onUserActivity, { passive: true });
    window.addEventListener('mousemove', onMouseMove, { passive: true });
    window.addEventListener('keydown', onUserActivity, { passive: true });
    window.addEventListener('wheel', onUserActivity, { passive: true });
    window.addEventListener('touchstart', onUserActivity, { passive: true });
    mutationObserver = new MutationObserver(() => {
      if (tornDown || !isContextAlive()) { teardown(); return; }
      schedule();
    });
    startMutationObserver(true);
    // Content scripts run in an isolated world: patching history here does not intercept page-world SPA navigation.
    pollIntervalId = setInterval(() => {
      if (tornDown || !isContextAlive()) { teardown(); return; }
      const cleanHref = cleanUrl(location.href);
      const nowMono = monotonicNow();
      if (observedUrl !== cleanHref) {
        removeAmbientCapsule();
        startMutationObserver();
        if (acknowledgedUrl && cleanHref !== acknowledgedUrl) flushVisitTelemetry(true, true);
        if (feedUrl && cleanHref !== feedUrl) void flushFeedTelemetry(true, true);
        observedUrl = cleanHref;
        if (document.visibilityState === 'visible') schedule(300, true);
      } else if (document.visibilityState === 'visible') {
        syncDwellClock(nowMono);
        if (acknowledgedUrl && cleanHref === acknowledgedUrl && nowMono - lastFlushedAt >= 30000) {
          flushVisitTelemetry(false);
        }
        if (feedUrl && cleanHref === feedUrl && nowMono - feedLastFlushedAt >= 15000) {
          void flushFeedTelemetry(false);
        }
      }
    }, 1000);
    schedule(300);
  } catch {
    teardown();
  }
})();
