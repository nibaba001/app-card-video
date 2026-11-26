# card.json 配置规范

`build_card.py` 的全部校验规则。写完直接跑脚本，它会一次性告诉你哪里不合格。

## 顶层结构

```json
{
  "header": { "title": "AI 办公", "sub": "实战笔记", "right": "发票报销" },
  "phases": [ ... ],
  "notes":  [ ... ],
  "captions": [ "第一句", "第二句", ... ]
}
```

| 字段 | 说明 |
|---|---|
| `header` | 窗口头部栏三段文字，≤12 字为宜 |
| `phases` | 主卡屏，1–5 屏。**第一屏不写 `cue`**（开场就在），其余每屏必须写 |
| `notes` | 圆形小窗里的逐句笔记卡，建议 7–15 张（30 秒片 7 张，90 秒片 15 张）。**第一张不写 `cue`**，其余必须写 |
| `captions` | 纯字符串数组，逐句。**必须和录音逐字对得上**（错字率超 20% 直接报错） |

## phases

### 标题屏（`type: "title"`，只能第一屏用）

```json
{
  "type": "title",
  "no": "01",
  "kicker": "一次真实的发票报销实战",
  "title": ["27 张发票", "5 分钟搞定"],
  "subtitle": "我一张都没有手填",
  "feature": { "icon": "spark", "title": "全部丢给 AI", "desc": "只说了两句话" },
  "pills": ["发票 行程单混在一起", "→", "分好类的表格"],
  "pillsCue": "我就一张",
  "info": { "text": "它到底干了什么 · 后面一屏看完", "cue": "其实这一次", "offset": 0.2 }
}
```

- `title` 恰好两行，第二行会用强调色
- `pills` 最多 3 个（中间那个通常是 `→`），总宽 ≤820px
- `pillsCue` / `info.cue` 的字出现时机必须**落在本屏时间窗内**（0.6s 到下一屏 cue 前 0.85s），否则报「不在这一屏能看清的时间段」

### 内容屏（`type: "panel"`）

```json
{
  "type": "panel",
  "cue": "我把发票全部丢给了",
  "icon": "check",
  "title": "它按顺序干了这些",
  "label": "一个文件夹 · 不到五分钟",
  "tag": "全程自己来",
  "boxHeight": 415,
  "paragraphs": ["① 行程单**挪进废纸篓**，不是删除", "② 核对 27 张，找出**一张重复**的"],
  "paragraphCues": ["然后他把行程单", "然后他就开始"],
  "focus": [{ "index": 1, "cue": "然后他就开始", "untilCue": "总金额" }],
  "chips": [{ "icon": "target", "text": "会核对" },
            { "icon": "check", "text": "能对账", "accent": true },
            { "icon": "spark", "text": "会记规则" }],
  "chipsCue": "做完了之后",
  "banners": [{ "text": "数字都是它自己算的", "tone": "cta", "cue": "总金额" }],
  "footer": ["暂停截图 · 保存使用", "发票报销"]
}
```

**`paragraphs` 和 `chat` 二选一**（同时写或都不写会报错）。

- 聊天气泡版：`chat: [{ "who": "me", "text": "...", "cue": "..." }, { "who": "ai|verdict", ... }]`
- `**加粗**` 是荧光笔高亮（强调色字 + 浅色底）
- `focus` 的 `index` 指向 `paragraphs` 的第几段（从 0 数），这段会临时高亮
- `chips` 要么不写，要么正好 3 个，每个 ≤4 字
- `footer` 两段：左边是行动提示，右边是栏目名

## 排版硬约束（超了必报）

```
段落所需高度  need = 行数 × 59 + 17 × (段数 − 1) + 48
              行数 = ceil(width(去掉 ** 的文本, 34px) ÷ 745)
              need ≤ boxHeight

面板底部      326 + boxHeight + (chips ? 81 : 0) + (banners ? (chips ? 74 : 82) : 0) ≤ 830
```

**结论**：5 段文字至少要 `boxHeight ≥ 411`；带 chips 时上限 423；chips + banners 同时要 ≤349（放不下 5 段）。
常见做法：去掉 banners，把提示语并进 `footer`，`boxHeight` 定 415。

## 宽度上限（超了会提示缩短）

| 位置 | 字号 | 上限 px |
|---|---|---|
| 标题屏 title[0]/[1] | 62 | 800 |
| 标题屏 subtitle | 27 | 790 |
| 标题屏 kicker | 25 | 700 |
| feature.title / desc | 37 / 26 | 610 |
| info / banners | 25 | 720 |
| 内容屏 title | 39 | 730 |
| 内容屏 label / tag | 22 / 21 | 420 / 440 |
| notes[].title | 31 | 340（≈10 字） |
| notes[].desc | 25 | 410（≈16 字） |
| captions[] | 38 | 880（≈23 字） |
| verdict 气泡 | 28 | 700 |

## 枚举值

| 字段 | 可选 |
|---|---|
| `icon` | `chat` `ask` `target` `spark` `layers` `check` `copy` `doc` |
| `banners[].tone` | `info`（普通）`warn`（提醒）`cta`（引导行动） |
| `chat[].who` | `me`（我）`ai`（AI）`verdict`（结论） |
| `notes[].progress` | 0–3（三格进度条点亮几格） |

## cue 怎么写

- cue 是**口播锚点词**：`build_card.py` 拿它去字级时间戳里定位，找不到直接报错，不猜
- 必须是**剪完后**录音里逐字存在的片段
- 检索是**从上一个 cue 之后往后找**，所以同一屏内所有 cue 必须按口播先后顺序写
- 剪得越碎，ASR 二次转写波动越大（「二是把发票」可能变成「然后他还发票现进」）。
  锚点要短、要稳：优先用名词短语（「报销模板」「二十七张发票」），别用带虚词的长串
- 写完先跑 `python <SKILL>/scripts/check_cues.py job/card.json`

## cue 找的是**字幕稿**，不是 ASR 稿（最容易搞错）

`build_card.py` 里锚点是这样定位的：

```python
script = normalize("".join(cfg["captions"]))     # ← 用的是字幕文稿
Cues(script, times).find(cue)                     # 再用 align() 对齐到 ASR 时间轴
```

也就是说 **cue 必须和你写的 `captions` 逐字一致**，不是和 ASR 转写稿一致。
ASR 只提供「这个字在第几秒」，不提供「文稿里有没有这句话」。

> 实例：ASR 转写是「以前老人做一个开发」（「你」被听成「老人」），
> 但字幕写的是「以前找人做一个开发」→ cue 必须写后者，否则报「锚点词找不到」。

**phases 和 notes 是两条独立的锚点序列**，校验时别串在一起：

- `phases`：`ph0.cue` →（ph1 起）`ph1.cue` → 屏内 chat/paragraph/banner/focus 依次推进
- `notes`：单独从第 0 字开始顺序推进，不受 phases 影响

`check_cues.py` 就是按这个规则查的，跑 `npm run check` 之前先跑它，能省掉一轮几分钟的渲染。

## 聊天气泡里的 `**高亮**`

`chat[].text` 支持 `**加粗**`，和 `paragraphs` 一样渲染成荧光笔高亮，气泡和 verdict 都支持。

高度和宽度校验前会先剥掉 `**`，所以不会因为标记多算字数。

## 工程目录里不要留模板副本

`npm run check` 会报：

```
✗ multiple_root_compositions: card-template.html, index.html
```

`build_card.py` 已经内置模板，**不要**手动把 `card-template.html` 复制到工程目录。
要改模板就改技能里的那份（`<SKILL>/scripts/card-template.html`）。

## notes 结构

```json
{
  "cue": "然后他把行程单",
  "left": "发票报销", "leftMono": false,
  "right": "不删除只挪走", "rightMono": false,
  "icon": "layers",
  "title": "挪进废纸篓",
  "desc": "弄错了还能恢复",
  "progress": 2
}
```

`leftMono` / `rightMono` 给页码类文字加等宽字体（界面感）。
