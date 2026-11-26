---
name: app-card-video
description: 把一段竖屏真人口播原片做成「App 窗口卡片视频」：3:4 画面里一个白色圆角 App 窗口，主卡随口播换屏（标题卡 / 聊天气泡 / 逐条高亮的清单），左下圆形真人小窗，右下逐句笔记卡，底部字幕；自动剪口误和气口、降噪、响度标准化、变速，HyperFrames 渲染出片，再出黏土风封面和视频号 / 抖音 / 小红书三平台发布文案。触发词：App 窗口视频、卡片视频、圆框小窗、逐句笔记卡、提示词卡片视频、口播自动剪、去气口、剪口播、做一条口播视频、生成封面、写发布文案。
---

# App 窗口卡片视频

成片是 1080×1440（3:4）竖屏：一个白色圆角 App 窗口占满画布，上半是主卡，随口播换屏；
左下是圆形真人小窗，右下是逐句换内容的笔记卡，底部是字幕和进度条。
适合「给观众一个能拿走的东西」的内容（一句提示词、一个设置、一套做法），观众会为了截图保存而转发。

**完整交付物 = 成片（3:4）+ 抖音版（9:16）+ 封面（竖 3:4、横 4:3）+ 4–5 张关键帧 + 三平台发布文案。**
只出成片不算做完。

## 什么时候用

- 用户给一段**竖屏真人口播原片**，要做成卡片视频 / App 窗口视频
- 只要**口播自动剪**（去口误、去气口、变速、响度标准化）→ 只做第 2 步
- 要给成片做**封面** → 第 6 步；要写**发布文案** → 第 7 步

不适用：横屏素材；需要大量插画、多镜头叙事的片子；没有真人出镜的纯配音片。

## 约定

- `<SKILL>` 指本技能所在目录（SKILL.md 所在的文件夹）。
- 命令里的 `python`：Mac / Linux 一般是 `python3`，Windows 是 `python`。**以第 0 步 `check_env.py` 最后一行打印的 Python 为准**，后面所有脚本都用它跑。
- 命令按一行写，Windows PowerShell 和 Mac 终端都能直接跑；路径有空格或中文就加引号。

## 0. 环境自检（每台电脑第一次用时跑）

```
python <SKILL>/scripts/check_env.py
```

逐项打印 ✓ / ✗ 和安装命令。必需：Python ≥ 3.9（带 numpy、fontTools、brotli）、ffmpeg、Node.js ≥ 18、装了 funasr 的 Python（语音识别）。
百炼 API Key 只有直接出封面才要，可选。**有 ✗ 就先照提示装好再往下走**，装法详见 `README.md`。

## 1. 建工程目录

每条视频一个工程目录，原片放进去（或记下原片路径）：

```
<工程>/
  原片.mp4
  job/          ← card.json、face.mp4、vo.m4a 放这里
```

`package.json` / `hyperframes.json` / `meta.json` 不用手写，第 5 步生成工程时自动写出。

## 2. 剪口播（标注口误由你来做）

**第一步：转写，导出待标注稿**

```
python <SKILL>/scripts/auto_koubo.py 原片.mp4 --out-dir 自动剪 --dump
```

产出 `自动剪/<名>-待标注.md`（标注规则 + 对照稿 + 带序号的逐字转写）和 `<名>-原片转写.json`（缓存，别删）。
第一次跑会从魔搭下载中文识别模型（约 1GB），之后就快了。

**第二步：你来标口误**

完整读一遍 `<名>-待标注.md`，**严格按里面的六类规则**标出要剪的序号范围，写成 `自动剪/<名>-要剪的.json`：

```json
{"cuts": [{"from": 7, "to": 7, "reason": "改口", "text": "有"},
          {"from": 109, "to": 111, "reason": "改口", "text": "在然后"}]}
```

- `from` / `to` 是逐字转写里的序号（含两端），`text` 抄被删的字，**两者必须对得上**
- 单独的「嗯、呃」不用标，脚本会自动剪
- 拿不准的不剪；参考量：两分钟的口播剪 20 处左右是正常的
- 如果用户给了文稿 / 字幕稿，以它为准：文稿里没有的说法才剪

**第三步：按标注剪**

```
python <SKILL>/scripts/auto_koubo.py 原片.mp4 --out-dir 自动剪 --spans 自动剪/<名>-要剪的.json --speed 1.25 --denoise 中 --lufs -14
```

默认 1.25 倍速，用户觉得快就改 1.2。脚本会把刀口吸到音量低谷，剪完再转写一遍复听，自动修正没剪干净或切到字的刀口。
产出：`<名>-剪好.mp4`、`<名>-剪辑报告.md`、`<名>-字级时间轴.json`（**剪后的**，后面 cue 和字幕都靠它）、`<名>-剪辑方案.json`。

读一遍剪辑报告：「⚠️ 请听一下」里多数是二次识别的同音误听（见 `references/editing.md`），真有问题就改剪辑方案后用 `--plan` 重剪。

## 3. 圆框人像 + 声音

```
python <SKILL>/scripts/find_face.py 自动剪/<名>-剪好.mp4 --size 960 --bottom 1400
```

打印 `--crop x,y,960`（肤色检测定人脸，避开底部烧录字幕）。先写一个空剪辑方案 `job/plan-take.json`，内容是
`{"cuts":[],"pause_max":0.35,"pause_keep":0.24}`，然后：

```
python <SKILL>/scripts/prep_take.py --video 自动剪/<名>-剪好.mp4 --crop <上一步的值> --plan job/plan-take.json --out-dir job
```

产出 `job/face.mp4`（720² 圆框用）和 `job/vo.m4a`。

## 4. 写 card.json（最关键的一步）

格式、全部校验规则、排版公式 → **`references/card-json.md`**，写之前先读。内容怎么设计 → `references/design.md`。

要点：
- `captions` 是字幕稿，按剪后的口播逐句写（每句 ≤23 字），只改识别错字，不改说法
- **先定 3–4 个高亮词**，再反推笔记卡、进度、流程胶囊（同一件事用四种形态说四遍）
- 一两分钟的片子要 3–5 屏，只两屏会呆；有对话情节就做聊天屏
- 每个 `cue` 都要和 `captions` **逐字一致**（不是和识别稿一致），同一屏内按口播先后写

写完先校验锚点（省一轮渲染）：

```
python <SKILL>/scripts/check_cues.py job/card.json
```

## 5. 生成工程 + 渲染

```
python <SKILL>/scripts/build_card.py --config job/card.json --words 自动剪/<名>-字级时间轴.json --audio job/vo.m4a --video job/face.mp4 --out . --force
npm run check
npm run render
```

- `build_card.py` 报的配置 / 时间问题照提示改 card.json，直到通过
- `npm run check` 必须 0 error；`content_overlap` 是笔记卡切换的正常叠层，warning 可忽略
- 渲染产物在 `renders/`，80 秒的片子约 3 分钟；第一次会下载渲染器
- **别把 `card-template.html` 复制进工程目录**，会报 `multiple_root_compositions`
- 国内装包慢：`npm config set registry https://registry.npmmirror.com`

渲染完**必须抽帧看**（见第 8 步自查），检查器查不出画面重叠和空白。

## 6. 封面（必做）

封面和正片分开做：正片是扁平 UI，封面是 3D 黏土风物件 + 两行中文大字直接画进图里。
你来定两行大字和主体画面：
- 第一行 ≤6 字，**和视频第一屏标题一致**，最好带数字反差；第二行 ≤8 字
- 主体画面写具体（什么东西放在什么东西上），不要人物脸，不要真实品牌 logo

```
python <SKILL>/scripts/gen_cover.py --out-dir cover --title "27 张发票" --subtitle "5 分钟一张没填" --scene 发票
```

`--scene` 可用预设（发票 / 文档 / 通用 / 小程序 / 对比）或直接写一句画面描述。
有百炼 Key 就直接出 `cover/cover-3x4.jpg` 和 `cover-4x3.jpg`（已裁到精确尺寸）；
没有 Key 就加 `--print-prompt`，把提示词拿去当前工具自带的生图功能出图。**出图后逐字核对图里的中文**，有错字就重出。

## 7. 发布文案（必做）

```
python <SKILL>/scripts/copy_facts.py --project .
```

打印工程里的硬事实（主标题、高亮词、笔记卡、时长、口播结尾、全文）和写文案的规则。
照着写三平台文案到 `job/发布文案.md`：每个平台一个标题 + 2–3 条备选 + 简介 + 话题；钩子和口播结尾对齐；只写视频里讲过的东西。

## 8. 交付

```
<工程>/成片/
  <选题>-3比4.mp4            # 主版，视频号 / 小红书
  <选题>-抖音9比16.mp4
  <选题>-封面-竖3比4.jpg
  <选题>-封面-横4比3.jpg
  帧-<秒>s.jpg               # 4–5 张关键帧
  <选题>-发布文案.md
```

```
ffmpeg -i renders/<渲染出的文件>.mp4 -vf "scale=1080:1440,pad=1080:1920:0:240:0xEFEBE4" -c:a copy 成片/<选题>-抖音9比16.mp4
ffmpeg -ss 18 -i 成片/<选题>-3比4.mp4 -frames:v 1 成片/帧-18s.jpg
```

**交付前自查**（缺一项都别交）：
- [ ] 成片有声音，时长和字级时间轴最后一个字对得上
- [ ] 抽 4–5 帧（每屏至少一帧）看：`**` 没漏出来、高亮不是空白方块、笔记卡没和主卡重叠、圆框里脸没被切
- [ ] 封面大字和视频第一屏标题一致，图里中文没错字
- [ ] 三平台文案已出，钩子和口播结尾对齐

## 关键约束速查

| 约束 | 值 |
|---|---|
| 画幅 | 1080×1440（3:4），抖音另出 9:16 |
| 主卡 | 1–5 屏；第一屏不写 cue，其余必写；两屏至少隔 2 秒 |
| 笔记卡 | 第一张不写 cue，其余必写；title ≤10 字、desc ≤16 字、`progress` 0–3；两张至少隔 1.2 秒 |
| 段落排版 | `行数×59 + 17×(段数−1) + 48 ≤ boxHeight` |
| 面板底部 | `326 + boxHeight + chips 81 + banners 74 ≤ 830` |
| 字幕 | 每句 ≤880px（约 23 字），按文稿校对，别直接用识别结果 |
| 配色 | 米白 `#EFEBE4` 打底 + 芥黄 `#C9A96E` 点缀 |

## 常见报错 → 原因

| 报错 | 原因 |
|---|---|
| `ModuleNotFoundError: numpy / fontTools` | 用的 Python 没装依赖 → 用 check_env.py 打印的那个 Python，或按提示 pip install |
| `找不到装了 funasr 的 Python` | 没装语音识别环境，或装在别处 → 按 README 装，或设环境变量 `FUNASR_PYTHON` |
| `--dump、--spans、--plan 三选一` | 第 2 步要分两次跑：先 `--dump`，标完再 `--spans` |
| `锚点词找不到` | cue 在字幕稿里不存在或顺序错 → 跑 `check_cues.py` |
| `文稿和录音只对上 xx%` | captions 和剪后口播差太多（下限 80%）→ 按剪后逐字稿重写字幕 |
| `不在这一屏能看清的时间段` | 屏内元素的 cue 落到下一屏之后了 |
| `会压到页脚` | 调小 `boxHeight` 或去掉 banners（公式见 references/card-json.md） |
| `multiple_root_compositions` | 工程目录里多了一份 card-template.html，删掉 |
