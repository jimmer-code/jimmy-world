// 更新日志：版本数据与原生 <dialog> 弹层控制（含 Safari closedby 回退与未读红点）。
import { esc } from "./util.js";
import { bindLightDismissFallback } from "./dialog.js";

const SEEN_KEY = "jworld.changelog.seen";

// 按时间倒序维护：每次发布新版本在顶部追加一条即可。
export const CHANGELOG = [
  {
    version: "v1.12",
    date: "2026-12-02",
    title: "双视角榜单与宽屏数据区重构",
    items: [
      "首页要闻新增「世界大事 / 中国视角」双视角与「前 5 / 前 10」切换，联动总述、地球编号、右栏榜单与手机卡片流；榜单卡直接展示重要度评分与核心影响",
      "新增「五大资产速览」卡片与三层时间轴（现在与最近收盘 / 未来待公布 / 资料库），并全面重构桌面宽屏下半页排版密度",
      "五大资产改为 5 列速览条，A 股复盘与全球日程按条目数自适应 7+5 并排（稀疏日程自动回退通栏双列），资料库收为紧凑跳转条，事件主线按数量零孤立铺满",
      "美联储与 FOMC 改为 2×2 对齐网格（下次押注、官方点阵图、后续路径与官员鹰鸽指数），两张走势图按宽屏比例满宽铺开；美国经济固定 5×2 顶对齐，全球市场拆为「全球股市 / 能源与大宗 / 贵金属与加密」三列并去除重复美元指数",
    ],
  },
  {
    version: "v1.11",
    date: "2026-12-01",
    title: "美联储鹰鸽指数、美国经济速览与冬日主题",
    items: [
      "美联储卡片接入「官员鹰鸽指数」（宏观边际 MacroMargin），呈现 −10 到 +10 立场刻度、官员分歧度与近一年走势及历次议息标记",
      "新增「美国经济速览」卡片，汇总 FRED 发布的通胀、就业、GDP、消费与房贷利率等 10 项最新可算读数与迷你走势线",
      "接入上海黄金（上金所 Au99.99 元/克）并优先显示于行情脉搏条；统一补齐商品、美元指数与国债报价口径，要闻卡片展示报道发布时间",
      "上线 12 月冬日圣诞主题皮肤（暖羊皮纸浅色 / 深云杉夜色、雪夜小镇页脚与克制微饰），保持红涨绿跌与类别色不变",
    ],
  },
  {
    version: "v1.10",
    date: "2026-11-27",
    title: "地球仪质感升级",
    items: [
      "海洋按真实海底深度分层上色：近岸浅色大陆架、远洋更深的深海平原，海沟与海岭一目了然",
      "深色模式夜半球亮起约 2500 座城市灯光，晨昏线加一道暖色细边，随真实昼夜实时移动",
      "陆地加一层轻微的浮起投影，赤道、回归线与极圈单独标出，球缘带一圈大气辉光",
      "新增效果只填色、不加粗描边，海底与城市数据在首屏之后才低优先级加载，尽量不拖慢转动",
    ],
  },
  {
    version: "v1.9",
    date: "2026-11-26",
    title: "内容置信度升级、盲评排序与 RSS / Agent 订阅",
    items: [
      "事件评分改为媒体盲评，消除媒体招牌双重光环；自动隔离多事件早晚报汇总稿，五件大事排序更聚焦真正硬新闻",
      "事实闸门新增数字溯源与标题党/AI 套话拦截，总览与核心主线中的关键数字均需可回溯至当期事件或已核实数据，并加强防提示注入与弱证据降级纪律",
      "事件卡片参考来源按一手权威度优先排序（通讯社与官方源前置），并新增跨版次可比口径热度趋势，信源波动时不误报暴涨暴跌",
      "新增静态 RSS 2.0 订阅（/data/feed.xml）与面向 AI Agent 的站点清单（/data/llms.txt），方便阅读器与自动化工具直接接入",
    ],
  },
  {
    version: "v1.8",
    date: "2026-11-26",
    title: "赞赏咖啡与社交分享卡片",
    items: [
      "顶栏与要闻详情底部新增「请作者喝杯咖啡」入口，支持支付宝收款码、手机长按保存与本地下载",
      "要闻详情新增分享卡片生成，可切换「本条要闻 / 今日整期」，一键导出适配小红书、朋友圈与 X 的高清竖图",
      "补齐社交分享 OG 元信息，并支持系统分享或自动复制标题与链接",
    ],
  },
  {
    version: "v1.7",
    date: "2026-11-26",
    title: "手机端全屏阅读与地球联动头条卡",
    items: [
      "手机端要闻详情与国家、主线列表全面升级为 100% 全屏沉浸视图，配套吸顶返回栏、一键地图定位、底部大拇指翻页条与顶部下拉关闭",
      "地球首屏底部升级为可左右滑动的「五件大事」联动卡片流，划卡实时飞转地球聚焦发生地，点卡直达全屏详情",
      "底部导航栏精简为更舒展的 4 格（地球 / 要闻 / 市场 / 数据），将「主线」并入「要闻」顶部分段切换",
      "优化手机首屏视觉层级与触控手感：无框脉搏条、右侧竖排地球工具柱，消除触屏点击后残留悬停底色",
    ],
  },
  {
    version: "v1.6",
    date: "2026-11-26",
    title: "美联储利率预期与官方点阵图",
    items: [
      "新增「美联储利率预期与 FOMC」卡片，直观呈现下次议息时间、现行利率区间与市场主流预期概率",
      "接入 Polymarket 利率预测与 Kalshi 交叉参考，明确标注高于预期（偏鹰）与低于预期（偏鸽）情景及后续议息路径",
      "新增美联储官方 SEP 点阵图，展示各位委员对未来各年及长期利率的预测分布，并对照上期中位数与当前利率中点",
      "支持展示上次决议与会前预期的对比结果，桌面右栏「市场」页签新增直达入口",
    ],
  },
  {
    version: "v1.5",
    date: "2026-11-25",
    title: "手机端分页导航与体验打磨",
    items: [
      "手机端升级为底部 5 格常驻 Tab Bar 分页（地球 / 要闻 / 市场 / 主线 / 数据），首屏满屏 3D 地球不再与上下滑冲突，底部把手可点按或上拉看五件大事",
      "顶栏右上角新增「更新日志」入口，随时查看每个版本的新增与优化内容",
      "首页行情脉搏条升级为连续匀速横向滚动，鼠标悬停自动暂停，右侧可手动暂停或继续",
      "美股日程精简为高关注度宏观数据、美联储讲话和核心巨头财报，重点更突出",
      "全球数据卡片去掉顶部冗长导语，直接用胶囊标签呈现核心指标",
    ],
  },
  {
    version: "v1.4",
    date: "2026-11-25",
    title: "实时大盘与早晚两期导航",
    items: [
      "新增「实时大盘 / 大盘走势」卡片，开盘时段每 30 秒刷新 A 股与美股分时走势，收盘后附带行情概要",
      "A 股面板接入国家队资金动向与 5 分钟成交柱图，并自动与下方 A 股复盘去重",
      "往期版次精简为每天早报、晚报两期加当前最新一版，翻页与回看更清爽",
      "新增美股日程快轨，数据公布后自动刷新实际值与预期对比",
    ],
  },
  {
    version: "v1.3",
    date: "2026-11-24",
    title: "跨端阅读体验与地图标注升级",
    items: [
      "桌面端在首屏以下点开要闻时改为右侧宽抽屉阅读，不打断当前浏览位置",
      "手机端优化地图防误滑，上下滑动页面更顺手，轻点地图即可自由拖动地球",
      "重构五件大事标题卡就近布局与避让算法，减少引线交叉与国家标签遮挡",
      "地球按地区筛选时同步联动右栏榜单，切换专题不再重置当前视角",
    ],
  },
  {
    version: "v1.2",
    date: "2026-11-24",
    title: "每日 7 档更新与多维评分",
    items: [
      "后端流水线升级为每日 7 档定时更新，要闻与市场信息更及时",
      "右栏与全部要闻支持「五件大事 / 最热关注」双榜切换，详情页可展开查看评分依据",
      "加强多源归并去重与事实核查，减少重复报道和口径偏差",
    ],
  },
  {
    version: "v1.1",
    date: "2026-11-24",
    title: "3D 交互式地球与双主题图集",
    items: [
      "上线可自由旋转缩放的 3D 交互式地球，支持与平面图平滑变形切换",
      "支持浅色白昼地球与深色星空夜地球两套主题，夜间模式带真实晨昏线",
      "提供要闻、海上咽喉航运、全球股市三大地图专题，配套 A 股复盘、汇率、国债与灾害数据",
    ],
  },
];

function latestVersion() {
  return CHANGELOG[0]?.version || "";
}

function renderChangelog(listEl) {
  listEl.innerHTML = CHANGELOG.map((entry, idx) => `
    <article class="cl-ver${idx === 0 ? " is-latest" : ""}">
      <header class="cl-vh">
        <span class="cl-tag num">${esc(entry.version)}</span>
        ${idx === 0 ? `<span class="cl-new">最新</span>` : ""}
        <h3 class="cl-vt">${esc(entry.title)}</h3>
        <time class="cl-date num" datetime="${esc(entry.date)}">${esc(entry.date)}</time>
      </header>
      <ul class="cl-items">
        ${entry.items.map((text) => `<li>${esc(text)}</li>`).join("")}
      </ul>
    </article>
  `).join("");
}

export function initChangelog({ getEl }) {
  const btn = getEl("changelogBtn");
  const dialog = getEl("changelogModal");
  const listEl = getEl("changelogList");
  if (!btn || !dialog || !listEl) return;

  let rendered = false;
  const latest = latestVersion();
  const syncDot = () => {
    try {
      const seen = localStorage.getItem(SEEN_KEY);
      btn.classList.toggle("has-new", Boolean(latest && seen !== latest));
    } catch { /* 忽略隐私模式 storage 限制 */ }
  };
  const markSeen = () => {
    if (!latest) return;
    try { localStorage.setItem(SEEN_KEY, latest); } catch { /* 忽略 */ }
    btn.classList.remove("has-new");
  };

  syncDot();
  bindLightDismissFallback(dialog);

  btn.addEventListener("click", () => {
    if (!rendered) {
      renderChangelog(listEl);
      rendered = true;
    }
    markSeen();
    if (!dialog.open) dialog.showModal();
  });

  dialog.addEventListener("close", () => {
    dialog.returnValue = "";
  });
}
