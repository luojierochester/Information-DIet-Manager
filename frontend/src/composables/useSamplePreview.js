// Pure client-side synthetic "Interactive Sample Tasting Menu" composable.
// Zero network calls, zero private database reads, RFC 2606 .invalid URLs only,
// and an honest null-gap day to demonstrate strict missing-data semantics.
import { ref, computed } from 'vue'
import { analysisSnapshot, cognitiveMetabolismSnapshot } from '../dashboard-data.js'

const DAY_MS = 86400000

/**
 * Format an epoch timestamp as UTC YYYY-MM-DD for deterministic synthetic series dates.
 *
 * @param {number} ts
 * @returns {string}
 */
function utcIsoDate(ts) {
  return new Date(ts).toISOString().slice(0, 10)
}

/**
 * Build a complete, deterministic, non-private synthetic dataset for the interactive
 * Information Tasting preview. Celebrates nourishing whole-food leisure (cinema,
 * coffee craft, architecture, literature) alongside systems craftsmanship.
 *
 * @param {'zh'|'en'} [lang='zh']
 * @param {number} [anchorNow] - Fixed epoch ms for deterministic snapshots/tests.
 */
export function buildSamplePreviewBundle(lang = 'zh', anchorNow = Date.UTC(2026, 8, 24, 14, 0, 0)) {
  const isZh = lang !== 'en'
  const dayStart = Date.UTC(
    new Date(anchorNow).getUTCFullYear(),
    new Date(anchorNow).getUTCMonth(),
    new Date(anchorNow).getUTCDate()
  )
  const fromTs = dayStart - 6 * DAY_MS
  const toTs = anchorNow
  const d = offset => utcIsoDate(fromTs + offset * DAY_MS)

  const items = [
    {
      id: 9001,
      url: 'https://cinema.example.invalid/essays/kurosawa-rain-and-time',
      title: isZh
        ? '黑泽明镜头里的雨幕与时间质感：重看《七武士》的视觉语法'
        : "Rain, Rhythm, and Time in Akira Kurosawa's Seven Samurai",
      source: 'plugin',
      channel: 'ent',
      ts: anchorNow - 2 * 3600000,
      tags: isZh ? ['电影美学', '视听语法', '黑泽明'] : ['film-essay', 'cinema', 'kurosawa'],
      attention: { visits: 2, visit_count: 2, total_dwell_ms: 860000, max_scroll_pct: 92 },
      curation: { starred: true, custom_category: null, custom_tags: [], digestion_override: null },
      nutrition: {
        item_id: 9001,
        diet_quality: 'whole_food',
        sodium_level: 12,
        category: 'Entertainment',
        refined_tags: isZh ? ['电影长评', '慢镜头节奏'] : ['longform-cinema', 'visual-craft'],
        one_line_essence: isZh
          ? '以暴雨、风声与多机位剪辑为切口，细拆经典影像如何塑造可触摸的时间感。'
          : 'Traces how rain, wind, and multi-camera editing sculpt tactile cinematic time.',
        digestion_tip: isZh
          ? '适合晚间配一杯热茶细读，感受非功利审美带来的松弛余韵。'
          : 'Ideal unhurried evening reading; savor the craft without rushing.',
      },
    },
    {
      id: 9002,
      url: 'https://roastery.example.invalid/notes/yirgacheffe-washed-fermentation',
      title: isZh
        ? '高海拔水洗耶加雪菲的发酵曲线与风味轮实录'
        : 'High-Altitude Washed Yirgacheffe Fermentation & Sensory Wheel',
      source: 'plugin',
      channel: 'edu',
      ts: anchorNow - 5 * 3600000,
      tags: isZh ? ['手冲咖啡', '感官品鉴', '发酵'] : ['coffee-craft', 'sensory', 'fermentation'],
      attention: { visits: 1, visit_count: 1, total_dwell_ms: 525000, max_scroll_pct: 86 },
      curation: { starred: false, custom_category: null, custom_tags: [], digestion_override: null },
      nutrition: {
        item_id: 9002,
        diet_quality: 'whole_food',
        sodium_level: 8,
        category: 'Learning',
        refined_tags: isZh ? ['风味化学', '手冲笔记'] : ['flavor-chemistry', 'pour-over'],
        one_line_essence: isZh
          ? '从水洗温度到浅烘萃取率，把一杯花香清冽的咖啡拆解成清晰可复现的感官笔记。'
          : 'Connects fermentation temperature and roast curves to jasmine-citrus clarity in the cup.',
        digestion_tip: isZh
          ? '实操感强、信息密度适中，下次冲煮前可以回头对照研磨参数。'
          : 'Grounded sensory guide worth revisiting before your next morning brew.',
      },
    },
    {
      id: 9003,
      url: 'https://arch.example.invalid/kyoto-machiya-shadow-and-courtyard',
      title: isZh
        ? '京都町家的光影、中庭与「阴翳礼赞」的空间呼吸'
        : 'Courtyards, Shadow, and Spatial Breathing in Kyoto Machiya',
      source: 'plugin',
      channel: 'ent',
      ts: anchorNow - 1 * DAY_MS - 3 * 3600000,
      tags: isZh ? ['建筑空间', '光影', '传统民居'] : ['architecture', 'light-shadow', 'kyoto'],
      attention: { visits: 2, visit_count: 2, total_dwell_ms: 670000, max_scroll_pct: 88 },
      curation: { starred: true, custom_category: null, custom_tags: [], digestion_override: null },
      nutrition: {
        item_id: 9003,
        diet_quality: 'whole_food',
        sodium_level: 6,
        category: 'Entertainment',
        refined_tags: isZh ? ['建筑美学', '空间留白'] : ['spatial-craft', 'quiet-design'],
        one_line_essence: isZh
          ? '透过格栅、坪庭与天然木质肌理，观察传统建筑如何把四季光线请进日常生活。'
          : 'Explores how timber latticework and inner gardens invite shifting daylight indoors.',
        digestion_tip: isZh
          ? '图文节拍柔和，与电影视觉语法形成有趣的跨领域呼应。'
          : 'Calm visual cadence that echoes themes from cinematic framing.',
      },
    },
    {
      id: 9004,
      url: 'https://sqlite-craft.example.invalid/wal-concurrency-local-first',
      title: isZh
        ? 'SQLite WAL 模式下的并发读写与本地优先软件设计'
        : 'SQLite WAL Concurrency & Crafting Local-First Tools',
      source: 'plugin',
      channel: 'other',
      ts: anchorNow - 1 * DAY_MS - 8 * 3600000,
      tags: isZh ? ['SQLite', '本地优先', '系统设计'] : ['sqlite', 'local-first', 'systems'],
      attention: { visits: 3, visit_count: 3, total_dwell_ms: 570000, max_scroll_pct: 91 },
      curation: { starred: false, custom_category: 'Tools', custom_tags: [], digestion_override: null },
      nutrition: {
        item_id: 9004,
        diet_quality: 'whole_food',
        sodium_level: 10,
        category: 'Tools',
        refined_tags: isZh ? ['存储引擎', '隐私架构'] : ['storage-engine', 'privacy-design'],
        one_line_essence: isZh
          ? '详述单文件数据库在 WAL 快照隔离下如何兼顾可靠持久化与低延迟交互。'
          : 'Breaks down single-file WAL snapshot isolation for resilient local-first apps.',
        digestion_tip: isZh
          ? '高蛋白技术主菜，回看率高，适合作为工程设计参考。'
          : 'High-signal technical main course worth keeping as an architecture reference.',
      },
    },
    {
      id: 9005,
      url: 'https://literature.example.invalid/calvino-invisible-cities-memory',
      title: isZh
        ? '重读卡尔维诺《看不见的城市》：记忆如何在地图上折叠'
        : "Re-reading Calvino's Invisible Cities: How Memory Folds a Map",
      source: 'plugin',
      channel: 'edu',
      ts: anchorNow - 2 * DAY_MS - 4 * 3600000,
      tags: isZh ? ['文学随笔', '卡尔维诺', '城市想象'] : ['literature', 'calvino', 'essays'],
      attention: { visits: 1, visit_count: 1, total_dwell_ms: 195000, max_scroll_pct: 46 },
      curation: { starred: false, custom_category: null, custom_tags: [], digestion_override: null },
      nutrition: null,
    },
    {
      id: 9006,
      url: 'https://ceramics.example.invalid/stoneware-kiln-glaze-physics',
      title: isZh
        ? '手工陶瓷拉坯与窑变釉色的物理之美（长篇图文志）'
        : 'The Quiet Physics of Hand-Thrown Stoneware & Kiln Glaze',
      source: 'plugin',
      channel: 'edu',
      ts: anchorNow - 4 * DAY_MS - 2 * 3600000,
      tags: isZh ? ['手作器物', '陶艺', '材料科学'] : ['ceramics', 'craft', 'materials'],
      attention: { visits: 1, visit_count: 1, total_dwell_ms: 260000, max_scroll_pct: 62 },
      curation: { starred: false, custom_category: null, custom_tags: [], digestion_override: null },
      nutrition: null,
    },
    {
      id: 9007,
      url: 'https://dispatch.example.invalid/neighborhood-bookshops-slow-rooms',
      title: isZh
        ? '独立书店如何在城市街角重建「慢阅读客厅」'
        : 'How Neighborhood Bookshops Are Rebuilding Slow Reading Rooms',
      source: 'plugin',
      channel: 'news',
      ts: anchorNow - 5 * DAY_MS - 5 * 3600000,
      tags: isZh ? ['社区书店', '城市观察', '慢阅读'] : ['bookshops', 'urban-culture', 'slow-reading'],
      attention: { visits: 1, visit_count: 1, total_dwell_ms: 250000, max_scroll_pct: 66 },
      curation: { starred: false, custom_category: null, custom_tags: [], digestion_override: null },
      nutrition: {
        item_id: 9007,
        diet_quality: 'light_snack',
        sodium_level: 18,
        category: 'News',
        refined_tags: isZh ? ['人文纪实', '社区空间'] : ['feature-journalism', 'community'],
        one_line_essence: isZh
          ? '记录五座城市的独立书店以夜读会与选书沙龙重拾邻里温度的故事。'
          : 'Profiles five local bookshops fostering quiet evening reading clubs.',
        digestion_tip: isZh
          ? '轻松清爽的餐前小菜，情绪平和且带来良好空间想象。'
          : 'Light, refreshing feature read with a calm tone.',
      },
    },
    {
      id: 9008,
      url: 'https://chatter.example.invalid/viral-hot-take-thread-11s',
      title: isZh
        ? '三分钟速览：今晚又一场热搜情绪论战（11 秒后主动关闭）'
        : 'Viral Outrage Thread Recap (Closed After 11 Seconds)',
      source: 'plugin',
      channel: 'soc',
      ts: anchorNow - 6 * DAY_MS - 2 * 3600000,
      tags: isZh ? ['热议碎片', '短促掠影'] : ['quick-skim', 'thread'],
      attention: { visits: 1, visit_count: 1, total_dwell_ms: 11000, max_scroll_pct: 14 },
      curation: { starred: false, custom_category: null, custom_tags: [], digestion_override: null },
      nutrition: {
        item_id: 9008,
        diet_quality: 'high_sodium',
        sodium_level: 78,
        category: 'Social',
        refined_tags: isZh ? ['高情绪盐分', '浅层掠影'] : ['high-sodium', 'skim'],
        one_line_essence: isZh
          ? '标题刺激性强但缺少一手论据，短暂浏览后迅速离开，未消耗过多注意力。'
          : 'High-arousal headline with thin evidence; exited swiftly after 11 seconds.',
        digestion_tip: isZh
          ? '及时浅尝即止是很好的节律自觉，留出胃口给真正想读的长文。'
          : 'Stepping away quickly preserved focus for nourishing reads.',
      },
    },
  ]

  // Note: day offset 3 (d(3)) is intentionally omitted so dailySeries preserves a genuine null gap!
  const globalSeries = [
    { date: d(0), count: 1, repeat_ratio: 0, positive_ratio: 0, neutral_ratio: 0, negative_ratio: 1 },
    { date: d(1), count: 1, repeat_ratio: 0, positive_ratio: 1, neutral_ratio: 0, negative_ratio: 0 },
    { date: d(2), count: 1, repeat_ratio: 0, positive_ratio: 1, neutral_ratio: 0, negative_ratio: 0 },
    // d(3): unobserved rest day -> strictly null in charts!
    { date: d(4), count: 1, repeat_ratio: 0, positive_ratio: 0, neutral_ratio: 1, negative_ratio: 0 },
    { date: d(5), count: 2, repeat_ratio: 0.12, positive_ratio: 0.5, neutral_ratio: 0.5, negative_ratio: 0 },
    { date: d(6), count: 2, repeat_ratio: 0.08, positive_ratio: 1, neutral_ratio: 0, negative_ratio: 0 },
  ]

  const rawAnalysis = {
    analysis_status: 'ready',
    minimum_records: 5,
    generated_at: anchorNow,
    date_timezone: 'UTC',
    cached: false,
    window: {
      days: 7,
      from_ts: fromTs,
      to_ts: toTs,
      input_count: 8,
      available_count: 8,
      processed_count: 8,
      truncated: false,
    },
    coverage: {
      record_count: 8,
      timestamp_count: 8,
      category_count: 8,
      comparison_count: 7,
      sentiment_count: 8,
    },
    category_counts: {
      learning: 3,
      entertainment: 2,
      tools: 1,
      news: 1,
      social: 1,
    },
    global: {
      time_series: globalSeries,
      hourly_distribution: { '9': 1, '13': 1, '19': 2, '21': 3, '22': 1 },
      similarity_histogram: { '0.0-0.2': 3, '0.2-0.4': 2, '0.4-0.6': 1, '0.6-0.8': 1, '0.8-1.0': 0 },
      sentiment_distribution: { positive: 0.625, neutral: 0.25, negative: 0.125 },
    },
    categories: {
      learning: {
        time_series: [
          { date: d(2), count: 1, repeat_ratio: 0, positive_ratio: 1, neutral_ratio: 0, negative_ratio: 0 },
          { date: d(4), count: 1, repeat_ratio: 0, positive_ratio: 0, neutral_ratio: 1, negative_ratio: 0 },
          { date: d(6), count: 1, repeat_ratio: 0, positive_ratio: 1, neutral_ratio: 0, negative_ratio: 0 },
        ],
      },
      entertainment: {
        time_series: [
          { date: d(5), count: 1, repeat_ratio: 0, positive_ratio: 1, neutral_ratio: 0, negative_ratio: 0 },
          { date: d(6), count: 1, repeat_ratio: 0, positive_ratio: 1, neutral_ratio: 0, negative_ratio: 0 },
        ],
      },
      tools: {
        time_series: [
          { date: d(5), count: 1, repeat_ratio: 0, positive_ratio: 0, neutral_ratio: 1, negative_ratio: 0 },
        ],
      },
      news: {
        time_series: [
          { date: d(1), count: 1, repeat_ratio: 0, positive_ratio: 1, neutral_ratio: 0, negative_ratio: 0 },
        ],
      },
      social: {
        time_series: [
          { date: d(0), count: 1, repeat_ratio: 0, positive_ratio: 0, neutral_ratio: 0, negative_ratio: 1 },
        ],
      },
    },
  }

  const circadianHours = Array.from({ length: 24 }, (_, hour) => {
    const slot = { hour, item_count: 0, visit_count: 0, dwell_ms: 0, deep_dwell_ms: 0, feed_dwell_ms: 0 }
    if (hour === 9) { slot.item_count = 1; slot.visit_count = 1; slot.dwell_ms = 525000; slot.deep_dwell_ms = 525000 }
    if (hour === 13) { slot.item_count = 1; slot.visit_count = 1; slot.dwell_ms = 250000; slot.deep_dwell_ms = 180000; slot.feed_dwell_ms = 90000 }
    if (hour === 19) { slot.item_count = 2; slot.visit_count = 3; slot.dwell_ms = 765000; slot.deep_dwell_ms = 570000 }
    if (hour === 21) { slot.item_count = 3; slot.visit_count = 4; slot.dwell_ms = 1530000; slot.deep_dwell_ms = 1480000 }
    if (hour === 22) { slot.item_count = 1; slot.visit_count = 2; slot.dwell_ms = 421000; slot.deep_dwell_ms = 410000; slot.feed_dwell_ms = 170000 }
    return slot
  })

  const rawMetabolism = {
    generated_at: anchorNow,
    window_days: 7,
    diet_mode: { mode: 'balanced' },
    rings: {
      deep_signal: { score: 78.4, target: 50 },
      focus_calm: { score: 86.2, target: 80, rapid_switch_pct: 12.5 },
      perspective_entropy: { score: 74.5, target: 40 },
    },
    circadian_hours: circadianHours,
    constellation: {
      dim: 256,
      node_count: 8,
      edge_count: 7,
      cross_domain_bridges: 4,
      nodes: [
        { id: 9001, title: items[0].title, url: items[0].url, domain: 'cinema.example.invalid', category: 'entertainment', channel: 'ent', x: -0.62, y: 0.44, dwell_ms: 860000, scroll_pct: 92 },
        { id: 9003, title: items[2].title, url: items[2].url, domain: 'arch.example.invalid', category: 'entertainment', channel: 'ent', x: -0.44, y: 0.24, dwell_ms: 670000, scroll_pct: 88 },
        { id: 9005, title: items[4].title, url: items[4].url, domain: 'literature.example.invalid', category: 'learning', channel: 'edu', x: -0.18, y: 0.56, dwell_ms: 195000, scroll_pct: 46 },
        { id: 9007, title: items[6].title, url: items[6].url, domain: 'dispatch.example.invalid', category: 'news', channel: 'news', x: 0.14, y: 0.48, dwell_ms: 250000, scroll_pct: 66 },
        { id: 9002, title: items[1].title, url: items[1].url, domain: 'roastery.example.invalid', category: 'learning', channel: 'edu', x: 0.48, y: 0.18, dwell_ms: 525000, scroll_pct: 86 },
        { id: 9006, title: items[5].title, url: items[5].url, domain: 'ceramics.example.invalid', category: 'learning', channel: 'edu', x: 0.64, y: -0.06, dwell_ms: 260000, scroll_pct: 62 },
        { id: 9004, title: items[3].title, url: items[3].url, domain: 'sqlite-craft.example.invalid', category: 'tools', channel: 'other', x: -0.12, y: -0.48, dwell_ms: 570000, scroll_pct: 91 },
        { id: 9008, title: items[7].title, url: items[7].url, domain: 'chatter.example.invalid', category: 'social', channel: 'soc', x: 0.78, y: -0.58, dwell_ms: 11000, scroll_pct: 14 },
      ],
      edges: [
        { source: 9001, target: 9003, similarity: 0.81, bridge: false },
        { source: 9003, target: 9005, similarity: 0.76, bridge: true },
        { source: 9005, target: 9007, similarity: 0.73, bridge: true },
        { source: 9002, target: 9006, similarity: 0.79, bridge: false },
        { source: 9003, target: 9006, similarity: 0.68, bridge: true },
        { source: 9004, target: 9003, similarity: 0.64, bridge: true },
        { source: 9002, target: 9005, similarity: 0.61, bridge: false },
      ],
    },
    serendipity: [
      {
        id: 9003,
        title: items[2].title,
        url: items[2].url,
        domain: 'arch.example.invalid',
        dwell_ms: 670000,
        scroll_pct: 88,
        similarity_pct: 81,
        starred: true,
      },
    ],
    feed_snacking: {
      total_dwell_ms: 260000,
      session_count: 2,
      scroll_bursts: 9,
      top_hosts: [{ host: 'stream.example.invalid', dwell_ms: 260000, session_count: 2 }],
    },
    window_delta: {
      has_baseline: true,
      deep_pct_delta: 6.4,
      focus_calm_delta: 4.1,
      feed_dwell_delta_ms: -120000,
      prev_measured_visits: 10,
    },
  }

  return {
    isSample: true,
    synthetic: true,
    lang: isZh ? 'zh' : 'en',
    records: {
      items,
      total: items.length,
      page: 1,
      pageSize: 50,
      hasMore: false,
      nextCursor: null,
      snapshotAt: anchorNow,
    },
    analysis: analysisSnapshot(rawAnalysis),
    metabolism: cognitiveMetabolismSnapshot(rawMetabolism),
  }
}

/**
 * Interactive Sample Preview state composable.
 * Never activates automatically; strictly client-side and read-only.
 *
 * @param {import('vue').Ref<'zh'|'en'>} langRef
 */
export function useSamplePreview(langRef) {
  const samplePreviewActive = ref(false)
  const sampleCurationOverrides = ref({})

  const sampleBundle = computed(() => buildSamplePreviewBundle(langRef.value === 'en' ? 'en' : 'zh'))
  const sampleRecords = computed(() => {
    const base = sampleBundle.value.records
    const overrides = sampleCurationOverrides.value
    const keys = Object.keys(overrides)
    if (!keys.length) return base
    return {
      ...base,
      items: base.items.map(item => {
        const patch = overrides[String(item.id)]
        if (!patch) return item
        return {
          ...item,
          curation: { ...(item.curation || {}), ...patch },
        }
      }),
    }
  })
  const sampleAnalysis = computed(() => sampleBundle.value.analysis)
  const sampleMetabolism = computed(() => sampleBundle.value.metabolism)

  function curateSampleItem(patch) {
    if (!patch || patch.item_id === null || patch.item_id === undefined) return
    const key = String(patch.item_id)
    const prev = sampleCurationOverrides.value[key] || {}
    const next = { ...prev }
    if (patch.starred !== undefined) next.starred = Boolean(patch.starred)
    if (patch.clear_custom_category) next.custom_category = null
    else if (patch.custom_category !== undefined) next.custom_category = patch.custom_category
    if (Array.isArray(patch.custom_tags)) next.custom_tags = [...patch.custom_tags]
    if (patch.clear_digestion_override) {
      next.digestion_override = null
    } else if (patch.digestion_override !== undefined) {
      next.digestion_override = typeof patch.digestion_override === 'number' && patch.digestion_override >= 90
        ? 'deep'
        : patch.digestion_override
    }
    sampleCurationOverrides.value = { ...sampleCurationOverrides.value, [key]: next }
  }

  function markSampleItemDone(itemId) {
    curateSampleItem({ item_id: itemId, digestion_override: 'deep' })
  }

  function enterSamplePreview() {
    sampleCurationOverrides.value = {}
    samplePreviewActive.value = true
  }

  function exitSamplePreview() {
    samplePreviewActive.value = false
    sampleCurationOverrides.value = {}
  }

  return {
    samplePreviewActive,
    sampleBundle,
    sampleRecords,
    sampleAnalysis,
    sampleMetabolism,
    enterSamplePreview,
    exitSamplePreview,
    curateSampleItem,
    markSampleItemDone,
  }
}
