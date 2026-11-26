# 功能四：文案生成与合规自查

## 一句话简介

- 中文严格 ≤17 字符，英文 ≤80 字符。
- **17 字符上限必须真的拦住超限输出**，不能只写在提示里靠模型自觉。
- 闭环流程：生成候选 → `check_copy.py` 校验 → 超限则脚本返回当前字符数与需删减量 → 重写 → 再校验，直到通过。
- 避免堆砌易触发同质化判定的通用词（如"一站式""全能""神器"）。脚本会给出告警（不判失败），提示替换为具体卖点。

## 应用介绍

- **100–8000 字符**（低于 100 字会被驳回，脚本会拦）。
- 首段自然植入核心关键词。
- **每一句话都必须对应应用内真实存在的功能，不能凭空写**。无法确认的功能，向用户核实后再写。
- 风格由用户在范围确认阶段选择：
  - **功能罗列型**：分点列出核心功能。
  - **场景叙事型**：以用户使用场景串联功能。

## 版本特性与测试说明

- 中国大陆站点 ≤500 字符；非中国大陆 ≤1000 字符。
- 根据用户是**更新版本**还是**测试版本**，分别生成对应文案。
- 未指定站点时默认按中国大陆（≤500）校验，并给出告警。

## 应用名称与关键词

- 应用名称 ≤64 字符，禁止 `< > \ / : * ? " |` 等特殊字符。
- 关键词 3–5 个，每个 ≤10 字符，逗号分隔。
- 校验：`check_copy.py --kind app_name --text "..."`、`--kind keywords --text "低碳,环保,碳足迹"`。

## 审核自查备注（防驳回的实质动作）

- 每条文案旁附一行备注，写明"这句话对应应用里的哪个真实功能"。
- **默认开启**，用户可选择关闭。
- 作用：审核员测不到的功能会触发"功能异常"与"信息不符"两条驳回，自查备注强迫逐句对齐真实功能。

## 调用

```bash
# 单条
python3 scripts/check_copy.py --kind short_description --locale zh --text "鸿蒙高效记账"
# 批量
python3 scripts/check_copy.py --batch copy.json
```

`copy.json` 每条：

```json
{"kind": "short_description|app_description|release_notes",
 "text": "...", "locale": "zh|en", "site": "chinese_mainland|non_chinese_mainland"}
```

## 输出

```bash
# 纯 Markdown（默认）
# Markdown + Word
python3 scripts/export_docx.py --input copy.json --output 文案.docx --title "记账应用上架文案"
```

按用户选定格式输出文案文档；若选 Word，用 `export_docx.py` 生成 `.docx`。