#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把当日 md 里的「（待 AI 补写）」「（待 AI 拆解）」「（待 AI 一句话）」替换为中文。
仅在配置了 AI_KEY 时生效；未配置则原样保留，不影响其他模块。

环境变量：
  AI_KEY       必填，模型 API Key
  AI_BASE_URL  可选，默认 https://api.deepseek.com/v1
  AI_MODEL     可选，默认 deepseek-chat

用法：
  python3 scripts/ai_fill.py --date 2026-12-23
  python3 scripts/ai_fill.py            # 默认今天（东八区）
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUSH_DIR = os.path.join(ROOT, "pushes")

HOLDERS = ("（待 AI 补写）", "（待 AI 拆解）", "（待 AI 一句话）")

FIELD_HINT = {
    "中文标题": "中文标题：准确翻译英文标题，专业、简洁，不加评价",
    "核心结论": "一句话结论：用一句话讲清这篇研究最重要的结果与临床含义，中文，60 字内",
    "核心创新点": "核心创新点：说明方法与设计上的新意，中文，80 字内",
    "主要研究结果": "主要研究结果：给出关键数据或方向性结论，中文，100 字内，不要编造具体数字",
    "对我课题的启发": "启发：对心内科临床或科研课题的可借鉴之处，中文，80 字内",
    "研究设计": "研究设计：数据类型、样本与设计，中文，60 字内",
    "方法学亮点": "方法学亮点：可借鉴的方法细节，中文，60 字内",
    "结论逻辑链": "结论逻辑链：用「A → B → C」形式概括因果链，中文",
    "一句话": "一句话摘要：中文，40 字内，只陈述事实",
    "摘要": "一句话摘要：中文，40 字内",
}


def today_cn():
    return (dt.datetime.utcnow() + dt.timedelta(hours=8)).strftime("%Y-%m-%d")


def chat(messages, key, base, model, timeout=90):
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.3,
    }).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "Accept": "application/json",
            "User-Agent": "nancy-workbench/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            status = r.status
    except urllib.error.HTTPError as e:
        print("  HTTP %s %s: %s" % (e.code, e.reason, e.read()[:300]))
        raise
    if not raw.strip():
        print("  空响应，HTTP %s，URL %s" % (status, base.rstrip("/") + "/chat/completions"))
        raise ValueError("empty body")
    data = json.loads(raw)
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "")


def extract_json(text):
    m = re.search(r"\[[\s\S]*\]", text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def fill_block(lines, key, base, model):
    """对一个块内的占位符批量补写；返回是否有改动。"""
    idxs = [i for i, ln in enumerate(lines) if any(h in ln for h in HOLDERS)]
    if not idxs:
        return False

    title = ""
    abstract = ""
    for ln in lines:
        if not title and re.match(r"^-?\s*(英文标题|标题)", ln):
            title = ln.split("：", 1)[-1].strip()
        if not abstract and "**摘要**" in ln:
            abstract = ln.split("：", 1)[-1].strip()[:900]

    fields = []
    for i in idxs:
        label = lines[i].split("：", 1)[0].lstrip("-* ").strip()
        fields.append({"label": label, "hint": FIELD_HINT.get(label, label + "：中文，50 字内，只陈述事实")})

    sys_prompt = "你是心内科主治医师的中文助理，输出准确、克制、不夸大。只输出 JSON 数组，不要解释。"
    user_prompt = (
        "下面是一条资料，请为给定字段各写一句中文，按字段顺序输出 JSON 字符串数组。\n"
        "字段要求：" + json.dumps(fields, ensure_ascii=False) + "\n"
        "标题：" + (title or "(无)") + "\n"
        "摘要：" + (abstract or "(无，请仅根据标题谨慎表述，不要编造数据)")
    )
    try:
        out = chat([
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ], key, base, model)
        vals = extract_json(out)
    except Exception as e:
        print("  AI 调用失败:", e)
        return False

    if not isinstance(vals, list) or len(vals) < len(idxs):
        print("  返回格式不可用，跳过该块")
        return False

    for n, i in enumerate(idxs):
        val = str(vals[n]).strip().replace("\n", " ")
        ln = lines[i]
        for h in HOLDERS:
            if h in ln:
                lines[i] = ln.replace(h, val, 1)
                break
    return True


def split_blocks(lines):
    idxs = [0]
    for i, ln in enumerate(lines):
        if i and re.match(r"^#{2,3} ", ln):
            idxs.append(i)
    idxs.append(len(lines))
    return [(idxs[i], idxs[i + 1]) for i in range(len(idxs) - 1)]


def process(path, key, base, model):
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    changed = 0
    for a, b in split_blocks(lines):
        blk = lines[a:b]
        if fill_block(blk, key, base, model):
            lines[a:b] = blk
            changed += 1
    if changed:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    left = sum(1 for ln in lines for h in HOLDERS if h in ln)
    return changed, left


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=today_cn())
    ap.add_argument("--module", default="")
    args = ap.parse_args()

    key = (os.environ.get("AI_KEY") or "").strip()
    base = (os.environ.get("AI_BASE_URL") or "https://api.deepseek.com/v1").strip()
    model = (os.environ.get("AI_MODEL") or "deepseek-chat").strip()

    if not key:
        print("未配置 AI_KEY，跳过 AI 补写（占位符保留）。")
        return 0

    names = ["radar", "clinical", "research", "study", "patient", "finance", "english", "toutiao"]
    if args.module:
        names = [args.module]

    for name in names:
        path = os.path.join(PUSH_DIR, "%s_%s.md" % (args.date, name))
        if not os.path.exists(path):
            continue
        changed, left = process(path, key, base, model)
        print("%-9s 补写块 %d，剩余占位 %d" % (name, changed, left))
    return 0


if __name__ == "__main__":
    sys.exit(main())