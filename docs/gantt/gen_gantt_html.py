"""生成《PKUAllinOne 第三阶段项目甘特图》HTML（飞书甘特图风格，可横向滑动）。

用法：
    uv run python docs/gantt/gen_gantt_html.py
    # 输出 docs/gantt/甘特图.html，双击即可打开

数据改 TASKS / PEOPLE 两处即可；渲染逻辑在下方 TEMPLATE 的 JS 里。
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent

START = date(2026, 9, 28)
END = date(2026, 11, 19)

# 纵轴顺序（自上而下）
PEOPLE = [
    ("郭林科", "项目管理"),
    ("李文静", "Agent"),
    ("金善煜", "RAG"),
    ("张璟怡", "数据域"),
    ("潘宇辉", "后端"),
    ("胡睿凡", "前端"),
    ("董钰", "数据域"),
    ("周雨露", "数据域"),
]

# (任务名, 开始, 结束, 参与者)
# 参与者写 "common" 表示全员；写角色名表示该角色所有人；写姓名表示指定人。
TASKS = [
    ("讨论项目方向", date(2026, 9, 28), date(2026, 10, 1), ["common"]),
    ("设计项目分工", date(2026, 10, 2), date(2026, 10, 4), ["项目管理"]),
    ("制作项目 Demo", date(2026, 10, 5), date(2026, 10, 7), ["项目管理"]),
    ("准备课堂展示材料", date(2026, 10, 7), date(2026, 10, 7), ["common"]),
    ("课堂展示", date(2026, 10, 8), date(2026, 10, 8), ["Agent"]),
    ("领取分工", date(2026, 10, 9), date(2026, 10, 10), ["common"]),
    ("调研实现", date(2026, 10, 11), date(2026, 10, 20), ["common"]),
    ("设计一阶段实现目标及分工契约", date(2026, 10, 21), date(2026, 10, 31), ["项目管理"]),
    ("一阶段实现目标规划", date(2026, 11, 1), date(2026, 11, 5), ["common"]),
    ("数据域调研及爬取", date(2026, 11, 6), date(2026, 11, 8), ["数据域"]),
    ("RAG 架构实现", date(2026, 11, 6), date(2026, 11, 9), ["RAG"]),
    ("Agent 实现", date(2026, 11, 6), date(2026, 11, 9), ["Agent"]),
    ("后端实现", date(2026, 11, 6), date(2026, 11, 9), ["后端"]),
    ("清洗入库召回", date(2026, 11, 9), date(2026, 11, 11), ["张璟怡", "董钰"]),
    ("前端实现", date(2026, 11, 9), date(2026, 11, 11), ["前端"]),
    ("阶段二连调", date(2026, 11, 11), date(2026, 11, 12), ["项目管理"]),
    ("第三阶段内容与分工", date(2026, 11, 13), date(2026, 11, 15), ["郭林科"]),
    ("教务数据完善", date(2026, 11, 16), date(2026, 11, 18), ["董钰"]),
    ("课程数据补齐", date(2026, 11, 16), date(2026, 11, 18), ["张璟怡"]),
    ("检索与评测完善", date(2026, 11, 16), date(2026, 11, 18), ["金善煜"]),
    ("Agent ReAct 升级", date(2026, 11, 16), date(2026, 11, 18), ["李文静"]),
    ("后端账号与会话", date(2026, 11, 16), date(2026, 11, 18), ["潘宇辉"]),
    ("前端登录与历史", date(2026, 11, 16), date(2026, 11, 18), ["胡睿凡"]),
    ("展示材料与进度整理", date(2026, 11, 16), date(2026, 11, 18), ["郭林科"]),
    ("第三阶段联调", date(2026, 11, 19), date(2026, 11, 19), ["郭林科"]),
    ("课堂展示", date(2026, 11, 19), date(2026, 11, 19), ["潘宇辉"]),
]

MILESTONES = [
    (date(2026, 10, 8), "课堂展示"),
    (date(2026, 10, 9), "领取分工"),
    (date(2026, 11, 6), "一阶段实现启动"),
    (date(2026, 11, 13), "第三阶段启动"),
    (date(2026, 11, 15), "分工定稿"),
    (date(2026, 11, 19), "课堂展示"),
]

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PKUAllinOne 第三阶段项目甘特图</title>
<style>
  :root {
    --blue: #3370ff;
    --blue-dark: #2559d6;
    --text: #1f2329;
    --text-2: #646a73;
    --text-3: #8f959e;
    --line: #dee0e3;
    --line-2: #ebedf0;
    --bg: #f5f6f7;
    --surface: #ffffff;
    --row-stripe: #fafbfc;
    --weekend: #f7f8fa;
    --red: #f54a45;
    --amber: #ff8800;
    --name-w: 200px;
    --row-h: 40px;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--text);
    font-family: "PingFang SC", "Noto Sans SC", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .page { max-width: 1560px; margin: 0 auto; padding: 20px 24px 56px; }

  /* ---- 顶部标签栏 ---- */
  .tabbar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
  .tab {
    display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 12px;
    border-radius: 6px; background: var(--surface); border: 1px solid var(--line);
    font-size: 13px; color: var(--text-2); cursor: pointer;
  }
  .tab.on { background: var(--blue); border-color: var(--blue); color: #fff; font-weight: 500; }
  .tab.plus { width: 30px; padding: 0; justify-content: center; font-size: 16px; }

  /* ---- 工具栏 ---- */
  .toolbar {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    background: var(--surface); border: 1px solid var(--line); border-radius: 8px;
    padding: 10px 14px; margin-bottom: 10px;
  }
  .tool {
    display: inline-flex; align-items: center; gap: 5px; height: 28px; padding: 0 10px;
    border: 1px solid var(--line); border-radius: 6px; background: var(--surface);
    font-size: 13px; color: var(--text-2); cursor: pointer; white-space: nowrap;
  }
  .tool:hover { border-color: #c9cdd4; color: var(--text); }
  .tool.primary { background: #e8f3ff; border-color: #bbdaff; color: var(--blue-dark); }
  .tool.warn { background: #fff7e6; border-color: #ffd8a8; color: #ad6800; }
  .spacer { flex: 1; }
  .seg { display: inline-flex; border: 1px solid var(--line); border-radius: 6px; overflow: hidden; }
  .seg button {
    height: 28px; padding: 0 12px; border: 0; background: var(--surface);
    font-size: 13px; color: var(--text-2); cursor: pointer; font-family: inherit;
  }
  .seg button + button { border-left: 1px solid var(--line); }
  .seg button.on { background: #e8f3ff; color: var(--blue-dark); font-weight: 500; }

  /* ---- 表格 ---- */
  .board {
    background: var(--surface); border: 1px solid var(--line); border-radius: 8px;
    overflow: auto; max-height: calc(100vh - 210px);
  }
  .inner { width: max-content; min-width: 100%; }
  .row { display: flex; align-items: stretch; border-bottom: 1px solid var(--line-2); }
  .row:hover .track { background: #f4f8ff; }
  .row.alt .track { background: var(--row-stripe); }

  .corner, .axis { background: var(--surface); position: sticky; top: 0; z-index: 8; }
  .corner {
    left: 0; z-index: 10; width: var(--name-w); flex: 0 0 var(--name-w);
    border-right: 1px solid var(--line); border-bottom: 1px solid var(--line);
  }
  .axis { display: flex; flex-direction: column; border-bottom: 1px solid var(--line); }
  .head { display: flex; position: sticky; top: 0; z-index: 9; }
  .head .corner { z-index: 11; }
  .axis-months { display: flex; height: 28px; border-bottom: 1px solid var(--line-2); }
  .axis-days { display: flex; height: 26px; }
  .month {
    display: flex; align-items: center; padding-left: 8px; font-size: 12px;
    font-weight: 600; color: var(--text-2); border-right: 1px solid var(--line);
    overflow: hidden; white-space: nowrap;
  }
  .day {
    display: flex; align-items: center; justify-content: center; font-size: 11px;
    color: var(--text-2); border-right: 1px solid var(--line-2); overflow: hidden;
    flex-direction: column; gap: 1px; line-height: 1.15;
  }
  .day .dnum { font-size: 13px; font-weight: 500; color: var(--text); }
  .day .dwk { font-size: 10px; color: var(--text-3); }
  .day.we { background: var(--weekend); color: var(--text-3); }
  .day.we .dnum { color: var(--text-3); }
  .day.today { background: #fff3e8; }
  .day.today .dnum, .day.today .dwk { color: #d83931; font-weight: 600; }

  .person {
    position: sticky; left: 0; z-index: 5; width: var(--name-w); flex: 0 0 var(--name-w);
    background: var(--surface); border-right: 1px solid var(--line);
    padding: 4px 12px; display: flex; flex-direction: column; justify-content: center; gap: 1px;
  }
  .row.alt .person { background: var(--row-stripe); }
  .person .nm { font-size: 13.5px; font-weight: 600; color: var(--text); }
  .person .tags { display: flex; gap: 4px; flex-wrap: wrap; }
  .tag {
    font-size: 11px; line-height: 16px; padding: 0 6px; border-radius: 3px;
    background: #eff0f1; color: var(--text-2); white-space: nowrap;
  }
  .tag.role { background: #e8f3ff; color: var(--blue-dark); }
  .tag.num { background: #f2f3f5; color: var(--text-3); font-variant-numeric: tabular-nums; }

  .track { position: relative; flex: 0 0 auto; }
  .grid-line { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--line-2); }
  .weekend-fill { position: absolute; top: 0; bottom: 0; background: var(--weekend); }
  .bar {
    position: absolute; top: 9px; height: 20px; border-radius: 4px; background: var(--blue);
    display: flex; align-items: center; gap: 6px; padding: 0 8px; overflow: visible;
    color: #fff; font-size: 12px; cursor: pointer; z-index: 2;
    box-shadow: 0 1px 2px rgba(31,35,41,.16);
  }
  .bar:hover { background: var(--blue-dark); z-index: 4; }
  .bar .nm { white-space: nowrap; min-width: 0; flex: 0 0 auto; }
  .bar .dur { margin-left: auto; opacity: .85; font-size: 11px; white-space: nowrap; flex: 0 0 auto; }
  /* 条太窄时：名字整体移到条外（不占条内宽度），相邻条不会互相压盖 */
  .bar .nm.outside {
    position: absolute; left: 100%; margin-left: 5px; top: 50%; transform: translateY(-50%);
    color: var(--text-2); background: #fff; padding: 0 4px; border-radius: 3px;
    box-shadow: 0 0 0 1px rgba(0,0,0,.06); z-index: 3;
  }
  .bar .nm.outside.left {
    left: auto; right: 100%; margin-left: 0; margin-right: 5px;
  }
  .ms {
    position: absolute; top: 0; bottom: 0; width: 0; border-left: 1px dashed var(--red);
    opacity: .75; z-index: 1;
  }
  .ms-label {
    position: absolute; font-size: 11px; color: var(--red); white-space: nowrap;
    background: #fff5f5; padding: 0 4px; border-radius: 3px; z-index: 6;
  }

  /* ---- 底部清单 ---- */
  .legend { display: flex; gap: 18px; align-items: center; flex-wrap: wrap; margin-top: 12px;
            font-size: 12.5px; color: var(--text-2); }
  .legend .k { display: inline-flex; align-items: center; gap: 6px; }
  .swatch { width: 14px; height: 14px; border-radius: 3px; background: var(--blue); }
  .swatch.we { background: var(--weekend); border: 1px solid var(--line); }
  .swatch.ms { width: 0; height: 16px; border-left: 1px dashed var(--red); background: none; }

  .table { margin-top: 16px; background: var(--surface); border: 1px solid var(--line);
           border-radius: 8px; overflow: hidden; }
  .table h3 { font-size: 14px; margin: 0; padding: 12px 16px; border-bottom: 1px solid var(--line-2); }
  .table table { width: 100%; border-collapse: collapse; font-size: 13px; }
  .table th, .table td { text-align: left; padding: 7px 16px; border-bottom: 1px solid var(--line-2); }
  .table th { color: var(--text-2); font-weight: 500; background: #fafbfc; }
  .table tr:last-child td { border-bottom: 0; }
  .badge {
    display: inline-flex; width: 20px; height: 20px; border-radius: 50%; background: var(--blue);
    color: #fff; font-size: 11px; align-items: center; justify-content: center;
  }
  .hint { margin-top: 10px; font-size: 12.5px; color: var(--text-3); }
</style>
</head>
<body>
<div class="page">
  <div class="tabbar">
    <div class="tab">PKUAllinOne 第三阶段计划</div>
    <div class="tab on">甘特图</div>
    <div class="tab plus">+</div>
  </div>

  <div class="toolbar">
    <div class="tool primary">＋ 添加记录</div>
    <div class="tool warn">字段配置</div>
    <div class="tool">甘特图配置</div>
    <div class="tool">筛选</div>
    <div class="tool">分组</div>
    <div class="tool">排序</div>
    <div class="tool">提醒</div>
    <div class="tool">生成表单</div>
    <div class="spacer"></div>
    <div class="seg" id="gran">
      <button data-g="day" class="on">日</button>
      <button data-g="week">周</button>
      <button data-g="month">月</button>
    </div>
    <div class="tool" id="todayBtn">今天</div>
  </div>

  <div class="board" id="board">
    <div class="inner" id="inner"></div>
  </div>

  <div class="legend">
    <span class="k"><span class="swatch"></span>任务条（任务名直接写在条上，右端为工期）</span>
    <span class="k"><span class="swatch we"></span>周末</span>
    <span class="k"><span class="swatch ms"></span>关键节点</span>
    <span class="k">每行一位成员，鼠标悬停条可看起止日期</span>
  </div>

  <div class="table">
    <h3>任务清单</h3>
    <table>
      <thead><tr><th style="width:52px">编号</th><th>任务</th><th style="width:150px">起止</th><th style="width:230px">参与人</th></tr></thead>
      <tbody id="tbody"></tbody>
    </table>
  </div>
  <div class="hint">提示：表格区域可横向拖动滚动查看完整时间轴；点击右上「今天」定位到今日所在列。</div>
</div>

<script>
const DATA = __DATA__;
const TODAY = "__TODAY__";

const MS_DAY = 86400000;
const dayMs = d => Date.parse(d + "T00:00:00Z");
const daysBetween = (a, b) => Math.round((dayMs(b) - dayMs(a)) / MS_DAY);
const fmt = d => { const p = d.split("-"); return (+p[1]) + "/" + (+p[2]); };
const isWeekend = d => { const w = new Date(dayMs(d)).getUTCDay(); return w === 0 || w === 6; };

// 每列：{key, label, sub, start, end, we}
function buildAxis(grain) {
  const cols = [];
  const start = DATA.start, end = DATA.end;
  if (grain === "day") {
    for (let t = dayMs(start); t <= dayMs(end); t += MS_DAY) {
      const d = new Date(t).toISOString().slice(0, 10);
      cols.push({ key: d, label: fmt(d), sub: d.slice(0, 7), start: d, end: d, we: isWeekend(d) });
    }
  } else if (grain === "week") {
    let cur = start;
    while (cur <= end) {
      const d = new Date(dayMs(cur));
      const dow = (d.getUTCDay() + 6) % 7;           // 周一为 0
      const base = dayMs(cur) - dow * MS_DAY;       // 本周一
      const mon = new Date(base).toISOString().slice(0, 10);
      let sun = new Date(base + 6 * MS_DAY).toISOString().slice(0, 10);
      if (sun > end) sun = end;
      cols.push({ key: mon, label: fmt(mon), sub: "周", start: mon, end: sun, we: false });
      cur = new Date(base + 7 * MS_DAY).toISOString().slice(0, 10);
    }
  } else {
    let y = +start.slice(0, 4), m = +start.slice(5, 7);
    while (true) {
      const first = `${y}-${String(m).padStart(2, "0")}-01`;
      const nextM = m === 12 ? 1 : m + 1, nextY = m === 12 ? y + 1 : y;
      const next = `${nextY}-${String(nextM).padStart(2, "0")}-01`;
      const last = new Date(dayMs(next) - MS_DAY).toISOString().slice(0, 10);
      cols.push({ key: first, label: m + "月", sub: String(y), start: first, end: last > end ? end : last, we: false });
      if (next > end) break;
      m = nextM; y = nextY;
    }
  }
  return cols;
}

// 日列宽取 44px（原 132 的 1/3）
const WIDTH = { day: 44, week: 150, month: 260 };
const ROW_H = 40;
const WEEKDAY = ["日", "一", "二", "三", "四", "五", "六"];

// 粗略文本宽度：中文按 12px，其余按 7px
const textWidth = s => [...s].reduce((w, ch) => w + (ch.charCodeAt(0) > 0x2e80 ? 12 : 7), 0);

function personTasks(person, role) {
  return DATA.tasks
    .map((t, i) => ({ ...t, idx: i + 1 }))   // 编号全局唯一，与下方任务清单一致
    .filter(t => t.owners.includes("common") || t.owners.includes(role) || t.owners.includes(person))
    .sort((a, b) => a.start < b.start ? -1 : a.start > b.start ? 1 : 0);
}

function render(grain) {
  const cols = buildAxis(grain);
  const cw = WIDTH[grain];
  const axisW = cols.length * cw;

  // 上层：月份分组
  let months = [];
  for (const c of cols) {
    const last = months[months.length - 1];
    if (last && last.key === c.sub) last.n += 1;
    else months.push({ key: c.sub, n: 1 });
  }

  const head = document.createElement("div");
  head.className = "head";
  const corner = document.createElement("div");
  corner.className = "corner";
  corner.innerHTML = '<div style="padding:7px 12px;font-size:12.5px;color:#646a73">成员 / 任务</div>';
  head.appendChild(corner);

  const axis = document.createElement("div");
  axis.className = "axis";
  axis.style.width = axisW + "px";
  const mrow = document.createElement("div");
  mrow.className = "axis-months";
  mrow.style.width = axisW + "px";
  for (const m of months) {
    const el = document.createElement("div");
    el.className = "month";
    el.style.width = (m.n * cw) + "px";
    el.textContent = grain === "month" ? m.key + " 月" : (m.key.length === 7 ? (+m.key.slice(5)) + " 月" : m.key);
    mrow.appendChild(el);
  }
  const drow = document.createElement("div");
  drow.className = "axis-days";
  drow.style.width = axisW + "px";
  for (const c of cols) {
    const el = document.createElement("div");
    const isToday = c.start <= TODAY && TODAY <= c.end;
    el.className = "day" + (c.we ? " we" : "") + (isToday ? " today" : "");
    el.style.width = cw + "px";
    if (grain === "day") {
      const d = new Date(dayMs(c.start));
      el.innerHTML = '<span class="dnum">' + (+c.start.slice(8)) + "</span>" +
        '<span class="dwk">周' + WEEKDAY[d.getUTCDay()] + "</span>";
    } else {
      el.textContent = c.label;
    }
    el.title = c.start + (c.start !== c.end ? " ~ " + c.end : "");
    drow.appendChild(el);
  }
  axis.appendChild(mrow);
  axis.appendChild(drow);
  head.appendChild(axis);

  const inner = document.getElementById("inner");
  inner.innerHTML = "";
  inner.appendChild(head);

  // 关键节点标注：放在表头（日期轴下方），不与内容行抢位置
  const msPositions = [];
  let msRight = -999, msLine = 0;
  for (const [d, label] of DATA.milestones) {
    const ci = cols.findIndex(c => c.start <= d && d <= c.end);
    if (ci < 0) continue;
    const x = (ci + 0.5) * cw + 4;
    const w = textWidth(label) + 10;
    if (x < msRight + 6) { msLine = 1 - msLine; } else { msLine = 0; }
    msRight = x + w;
    msPositions.push({ x, label, line: msLine });
  }
  const msLines = msPositions.length ? Math.max(...msPositions.map(p => p.line)) + 1 : 1;
  const msRow = document.createElement("div");
  msRow.className = "row";
  const msCell = document.createElement("div");
  msCell.className = "person";
  msCell.style.height = (4 + msLines * 15) + "px";
  msCell.innerHTML = '<div class="tags"><span class="tag">关键节点</span></div>';
  msRow.appendChild(msCell);
  const msTrack = document.createElement("div");
  msTrack.className = "track";
  msTrack.style.width = axisW + "px";
  msTrack.style.height = (4 + msLines * 15) + "px";
  for (const p of msPositions) {
    const el = document.createElement("div");
    el.className = "ms-label";
    el.style.left = p.x + "px";
    el.style.top = (2 + p.line * 15) + "px";
    el.textContent = p.label;
    msTrack.appendChild(el);
  }
  msRow.appendChild(msTrack);
  inner.appendChild(msRow);

  // 画底纹与网格线的辅助函数
  const paintGrid = (track) => {
    cols.forEach((c, i) => {
      if (c.we) {
        const w = document.createElement("div");
        w.className = "weekend-fill";
        w.style.left = (i * cw) + "px";
        w.style.width = cw + "px";
        track.appendChild(w);
      }
      const l = document.createElement("div");
      l.className = "grid-line";
      l.style.left = (i * cw) + "px";
      track.appendChild(l);
    });
  };
  const paintMilestones = (track) => {
    for (const [d] of DATA.milestones) {
      const ci = cols.findIndex(c => c.start <= d && d <= c.end);
      if (ci < 0) continue;
      const line = document.createElement("div");
      line.className = "ms";
      line.style.left = ((ci + 0.5) * cw) + "px";
      track.appendChild(line);
    }
  };
  // 任务条：任务名直接写在条上；条太窄时名字移到条外（飞书同款做法）
  // side: "right" | "left"，决定条外名字放哪一侧
  const makeBar = (t, track, lane, side) => {
    const s = cols.findIndex(c => c.start <= t.start && t.start <= c.end);
    let e = -1;
    for (let i = cols.length - 1; i >= 0; i--) {
      if (cols[i].start <= t.end && t.end <= cols[i].end) { e = i; break; }
    }
    if (s < 0 || e < s) return;
    const left = s * cw, width = (e - s + 1) * cw;
    const bar = document.createElement("div");
    bar.className = "bar";
    bar.style.left = left + "px";
    bar.style.width = width + "px";
    bar.style.top = (5 + lane * 24) + "px";
    const days = daysBetween(t.start, t.end) + 1;
    const nameW = textWidth(t.name);
    const durW = textWidth(days + " 天");
    const need = nameW + 16 + durW + 10;
    if (width >= need) {
      // 宽度够：名字和工期都写在条内
      bar.innerHTML = '<span class="nm">' + t.name + "</span>";
      const dur = document.createElement("span");
      dur.className = "dur";
      dur.textContent = days + " 天";
      bar.appendChild(dur);
    } else if (width >= nameW + 16) {
      // 只放得下名字
      bar.innerHTML = '<span class="nm">' + t.name + "</span>";
    } else {
      // 放不下：名字移到条外
      bar.innerHTML = '<span class="nm outside' + (side === "left" ? " left" : "") + '">' +
                      t.name + "</span>";
      bar.style.zIndex = "3";
    }
    bar.title = t.name + "｜" + t.start + " ~ " + t.end + "｜" + t.days + " 天";
    track.appendChild(bar);
  };

  DATA.people.forEach((p, pi) => {
    const tasks = personTasks(p.name, p.role);

    // 泳道分配：同一人时段重叠的任务分上下两层
    const laneEnd = [];
    const placed = tasks.map(t => {
      let lane = -1;
      for (let i = 0; i < laneEnd.length; i++) {
        if (t.start > laneEnd[i]) { lane = i; break; }
      }
      if (lane < 0) { lane = laneEnd.length; laneEnd.push(t.end); }
      else laneEnd[lane] = t.end;
      return { ...t, lane };
    });
    const lanes = Math.max(1, laneEnd.length);

    const row = document.createElement("div");
    row.className = "row" + (pi % 2 ? " alt" : "");

    const cell = document.createElement("div");
    cell.className = "person";
    cell.innerHTML =
      '<div class="nm">' + p.name + "</div>" +
      '<div class="tags"><span class="tag role">' + p.role + "</span>" +
      '<span class="tag num">' + tasks.length + " 项</span></div>";
    row.appendChild(cell);

    const track = document.createElement("div");
    track.className = "track";
    track.style.width = axisW + "px";
    track.style.height = (6 + lanes * 24 + 6) + "px";
    paintGrid(track);
    paintMilestones(track);

    // 条外名字放左还是放右：看左右两侧到相邻条的空隙，宽松的一侧
    const spans = placed.map(t => {
      const s = cols.findIndex(c => c.start <= t.start && t.start <= c.end);
      let e = -1;
      for (let i = cols.length - 1; i >= 0; i--) {
        if (cols[i].start <= t.end && t.end <= cols[i].end) { e = i; break; }
      }
      return { t, left: s * cw, right: (e + 1) * cw, lane: t.lane };
    });
    for (const sp of spans) {
      const sameLane = spans.filter(o => o.lane === sp.lane).sort((a, b) => a.left - b.left);
      const i = sameLane.indexOf(sp);
      const prev = sameLane[i - 1], next = sameLane[i + 1];
      const roomLeft = prev ? sp.left - prev.right : sp.left;
      const roomRight = next ? next.left - sp.right : axisW - sp.right;
      sp.side = roomRight >= roomLeft ? "right" : "left";
    }
    for (const sp of spans) makeBar(sp.t, track, sp.lane, sp.side);

    row.appendChild(track);
    inner.appendChild(row);
  });
}

function renderTable() {
  const tb = document.getElementById("tbody");
  tb.innerHTML = "";
  DATA.tasks.forEach((t, i) => {
    const tr = document.createElement("tr");
    tr.innerHTML =
      '<td><span class="badge">' + (i + 1) + "</span></td>" +
      "<td>" + t.name + "</td>" +
      "<td>" + fmt(t.start) + " – " + fmt(t.end) + "</td>" +
      "<td>" + t.people + "</td>";
    tb.appendChild(tr);
  });
}

document.getElementById("gran").addEventListener("click", e => {
  const btn = e.target.closest("button");
  if (!btn) return;
  [...e.currentTarget.children].forEach(b => b.classList.remove("on"));
  btn.classList.add("on");
  render(btn.dataset.g);
});

document.getElementById("todayBtn").addEventListener("click", () => {
  const el = document.querySelector(".day.today");
  if (el) el.scrollIntoView({ block: "nearest", inline: "center" });
});

render("day");
renderTable();
</script>
</body>
</html>
"""


def build_data() -> dict:
    tasks = []
    for name, s, e, owners in TASKS:
        people = []
        for person, role in PEOPLE:
            if "common" in owners or role in owners or person in owners:
                people.append(person)
        tasks.append(
            {
                "name": name,
                "start": s.isoformat(),
                "end": e.isoformat(),
                "owners": owners,
                "people": "、".join(people),
                "days": (e - s).days + 1,
            }
        )
    return {
        "start": START.isoformat(),
        "end": END.isoformat(),
        "people": [{"name": n, "role": r} for n, r in PEOPLE],
        "tasks": tasks,
        "milestones": [[d.isoformat(), label] for d, label in MILESTONES],
    }


def main() -> None:
    html = TEMPLATE.replace("__DATA__", json.dumps(build_data(), ensure_ascii=False))
    today = datetime.now(timezone(timedelta(hours=8))).date()
    html = html.replace("__TODAY__", today.isoformat())
    out = HERE / "甘特图.html"
    out.write_text(html, encoding="utf-8")
    print(f"已生成 {out}")


if __name__ == "__main__":
    main()
