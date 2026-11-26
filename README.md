# app-card-video · App 窗口卡片视频

一个 AI 技能（Skill）：把一段**竖屏真人口播**做成「App 窗口卡片视频」。

![成片效果：四个时间点的画面 + 封面（圆框里的人像已打码）](docs/preview.jpg)

- 3:4 画面里一个白色圆角 App 窗口，主卡随口播换屏（标题卡 / 聊天气泡 / 逐条高亮的清单）
- 左下圆形真人小窗，右下逐句笔记卡，底部字幕和进度条
- 自动剪口误和气口、降噪、响度标准化、变速
- 出片后再出 3D 黏土风封面（竖 3:4 + 横 4:3）和视频号 / 抖音 / 小红书三平台发布文案

适合「给观众一个能拿走的东西」的内容：一句提示词、一个设置、一套做法。

支持 **WorkBuddy**、Claude Code、Codex 等能读 Skill、能在本机跑命令的 AI 助手；Mac 和 Windows 都能用。

## 一、安装技能

### WorkBuddy

任选一种：

1. **上传 zip**：在 [Releases](../../releases) 下载 `app-card-video.zip` → WorkBuddy「技能」→「添加技能」→「上传技能」，选这个 zip。
2. **放进技能目录**：点仓库页面的「Code → Download ZIP」，解压后把文件夹改名为 `app-card-video`，放到
   - Mac：`~/.workbuddy/skills/app-card-video/`
   - Windows：`C:\Users\<你的用户名>\.workbuddy\skills\app-card-video\`

   重开 WorkBuddy，或刷新技能页。

确认 `SKILL.md` 就在 `app-card-video` 文件夹的第一层。

### Claude Code / Codex

```
npx skills add nibaba001/app-card-video
```

或者手动 `git clone` 到 `~/.claude/skills/app-card-video`（Claude Code）或 `~/.codex/skills/app-card-video`（Codex）。

## 二、装依赖（每台电脑一次）

需要：Python 3.9+、ffmpeg、Node.js 18+，以及一个装了 funasr 的 Python 环境（中文语音识别）。
装完在技能目录里跑 `python scripts/check_env.py`（Mac 用 `python3`），全部 ✓ 就可以了。
也可以直接对 AI 助手说「帮我检查 app-card-video 的环境」，它会跑自检并告诉你缺什么。

### Mac

```bash
brew install ffmpeg node
python3 -m pip install --user -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
python3 -m venv ~/.venvs/funasr
~/.venvs/funasr/bin/python -m pip install torch torchaudio funasr modelscope -i https://mirrors.aliyun.com/pypi/simple/
```

### Windows（PowerShell）

```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
winget install OpenJS.NodeJS.LTS
# 装完关掉 PowerShell 重新打开，再继续
python -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
python -m venv $env:USERPROFILE\.venvs\funasr
& "$env:USERPROFILE\.venvs\funasr\Scripts\python.exe" -m pip install torch torchaudio funasr modelscope -i https://mirrors.aliyun.com/pypi/simple/
```

说明：
- 第一次剪口播时会从魔搭（国内）下载中文识别模型，约 1GB，只下一次
- 第一次渲染时会下载渲染器；国内装 npm 包慢可以先执行 `npm config set registry https://registry.npmmirror.com`
- funasr 装在别处也行，设环境变量 `FUNASR_PYTHON` 指向那个 Python 即可
- **封面（可选）**：要直接出图需要阿里云百炼 API Key，设环境变量 `DASHSCOPE_API_KEY`；不配也行，技能会给出提示词，拿去任何生图工具用

## 三、怎么用

把口播原片放进一个文件夹，对 AI 助手说：

> 用 app-card-video 把 `原片.mp4` 做成 App 窗口卡片视频，选题是「……」

它会按 `SKILL.md` 的流程走：转写 → 标口误 → 剪 → 圆框人像 → 写卡片配置 → 渲染 → 封面 → 发布文案。
只想剪口播就说「用 app-card-video 帮我剪一下这段口播，去掉口误和气口」。

一条 80 秒左右的成片，剪辑约 3 分钟、渲染约 2–3 分钟（看电脑配置）。

## 目录

```
SKILL.md                 技能主流程（AI 读这个）
references/
  card-json.md           卡片配置格式和全部校验规则
  design.md              内容与版式：内容怎么设计、画面结构、节奏
  editing.md             剪辑手册：口播剪辑的标注规则和坑
scripts/
  check_env.py           环境自检
  auto_koubo.py          口播自动剪（--dump 导出待标注稿 → --spans 按标注剪）
  asr_paraformer.py      中文逐字转写
  find_face.py           定圆框人像裁切位置
  prep_take.py           裁圆框人像 + 提声音
  check_cues.py          渲染前校验锚点词
  build_card.py          生成 HyperFrames 工程
  card-template.html     画面模板
  gen_cover.py           黏土风封面
  copy_facts.py          整理写发布文案要用的事实
assets/fonts/            内置字体（Noto Sans SC、JetBrains Mono）
```

## 授权

- 代码和文档：[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/deed.zh-hans)，可以自由使用、修改、转发，要注明出处，不能用于商业目的。见 `LICENSE`
- 字体：Noto Sans SC、JetBrains Mono，均为 SIL Open Font License 1.1，见 `assets/fonts/OFL.txt`
- 渲染用 [HyperFrames](https://github.com/heygen-com/hyperframes)，动画用 GSAP（渲染时从 CDN 加载）
