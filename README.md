# CNWords · 小学语文听词

[![GitHub Pages](https://img.shields.io/badge/GitHub%20Pages-部署成功-brightgreen?style=flat-square)](https://xiaoyuchen.github.io/CNWords/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=flat-square)](./LICENSE)

纯前端单文件小学语文词语听写网页，支持田字格展示、在线 TTS 听写、错题本、艾宾浩斯默写纸多页生成与打印。

### 🌐 [立即访问在线演示 →](https://xiaoyuchen.github.io/CNWords/)

---

## ✨ 功能特性

| 模块 | 说明 |
|------|------|
| 📖 年级/册别 | 12 册下拉选择，已上线：二上、二下、三上 |
| 🗂 单元/课文三态树 | 左侧联动复选树，记忆上次选择状态 |
| 🀄 田字格 + 四线三格 | 护眼豆绿主题，楷体字 + 拼音，补词红字标记 |
| 📝 按课分组 | 词语自动按课文分组显示，带批量全选 checkbox |
| 🔊 在线 TTS 听写 | 可配置遍数、间隔秒数、乱序；有道词典语音接口 |
| ⭐ 错题本 | 一键加入/移除，localStorage 持久化，45 个种子词预置 |
| 📄 艾宾浩斯默写纸 | 15 行/页，超出自动多页；自动识别整课/随机选择生成标题；支持多图下载和打印（A4 横向） |
| 📱 响应式 | 桌面左右布局、Pad 侧栏收缩、手机抽屉式菜单 |
| 🔒 纯前端 | 无后端依赖，数据全部本地化 |

---

## 🛠 本地开发

```bash
# 安装依赖（仅用于 PDF 导入和词典抓取）
pip install -r requirements.txt

# 构建单文件 index.html
python build.py

# 本地预览
python -m http.server 8000
```

访问 http://localhost:8000 即可预览。

---

## 📁 目录结构

```
CNWords/
├── template.html              # 唯一源文件（HTML + CSS + JS，含 /*__CN_DATA__*/ 占位符）
├── build.py                   # 构建脚本：注入 data → 生成 index.html
├── requirements.txt
├── scripts/
│   ├── import_pdf.py          # PDF → 词库 JSON（黑色常规 / 红色补充词）
│   └── enrich_words.py        # 有道词典 + pypinyin 补充拼音/释义/例句
├── data/
│   ├── sources/*.pdf          # 人教社词语表 PDF 源
│   ├── books/                 # 各册词库（cn-{2-1,2-2,3-1}.json）
│   ├── catalog.json           # 12 册元数据
│   ├── details.json           # 词典详情（拼音/释义/例句/逐字多音字）
│   ├── pinyin_overrides.json  # 手动覆盖的多音字（一会儿 / 转动 / 钉扣子 等）
│   └── pinyin_pending.json    # 存疑口语词，待人工确认
├── index.html                 # 构建产物（.gitignore 忽略）
└── .github/workflows/pages.yml # push main 自动构建 + 部署到 GitHub Pages
```

---

## 📝 默写纸功能

点击底部 Dock 的「生成默写纸」按钮，自动生成 A4 横向图片：

- **表格结构**：1 列拼音 + 6 列艾宾浩斯复习日期（30/15/7/4/2/1 天后，从左到右由远到近）+ 15 行
- **多页**：选中词超过 15 个自动分页（如 39 词 → 3 页）
- **标题自动识别**：
  - 整课选择 → `大青树下的小学 / 花的学校  2026/12/27  第1页`
  - 随机选择 → `2026/12/27  第1页`
- **下载**：多页分别下载，文件名同步标题格式
- **打印**：`@page { size: A4 landscape; margin: 0 }`，多页自动分页，Pad/手机格式统一

---

## 🚀 部署

GitHub Actions 工作流（`.github/workflows/pages.yml`）：

```yaml
push main → pip install -r requirements.txt → python build.py → 部署到 gh-pages
```

Pages 设置：`Build and deployment → Source: GitHub Actions`

---

## 📜 License

MIT
