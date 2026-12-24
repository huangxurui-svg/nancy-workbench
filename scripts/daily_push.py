#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Nancy 工作台 · 每日推送生成器（阶段1）
抓取 PubMed 近 7 天文献，生成 YYYY-MM-DD_模块名.md，并更新 pushes/index.json。

用法：
  python3 scripts/daily_push.py                # 生成 clinical + research
  python3 scripts/daily_push.py --module clinical
  python3 scripts/daily_push.py --date 2026-12-14
"""

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUSH_DIR = os.path.join(ROOT, "pushes")
INDEX = os.path.join(PUSH_DIR, "index.json")

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

# 期刊 -> (影响因子近似值, JCR 分区)。未收录的期刊显示「—」。
JOURNAL_IF = {
    "N Engl J Med": (96.2, "Q1"),
    "Lancet": (98.4, "Q1"),
    "JAMA": (63.1, "Q1"),
    "BMJ": (93.6, "Q1"),
    "Nat Med": (58.7, "Q1"),
    "Circulation": (35.5, "Q1"),
    "Eur Heart J": (37.6, "Q1"),
    "J Am Coll Cardiol": (21.7, "Q1"),
    "JAMA Cardiol": (14.8, "Q1"),
    "Nat Rev Cardiol": (41.7, "Q1"),
    "Circ Heart Fail": (7.8, "Q1"),
    "Eur J Heart Fail": (16.9, "Q1"),
    "JACC Heart Fail": (10.4, "Q1"),
    "Eur Heart J Cardiovasc Pharmacother": (5.6, "Q1"),
    "Heart": (5.7, "Q1"),
    "Am J Cardiol": (2.3, "Q2"),
    "Int J Cardiol": (3.5, "Q2"),
    "J Card Fail": (3.9, "Q2"),
    "Clin Cardiol": (2.4, "Q2"),
    "Atherosclerosis": (4.9, "Q1"),
    "J Clin Lipidol": (3.2, "Q2"),
    "Eur J Prev Cardiol": (8.6, "Q1"),
    "Acad Med": (4.4, "Q1"),
    "Med Teach": (3.6, "Q1"),
    "BMC Med Educ": (2.7, "Q2"),
    "BMC medical education": (2.7, "Q2"),
    "Adv Health Sci Educ Theory Pract": (3.1, "Q1"),
    "Lancet Digit Health": (23.8, "Q1"),
    "NPJ Digit Med": (12.4, "Q1"),
    "J Med Internet Res": (5.8, "Q1"),
    "Eur Heart J Digit Health": (4.0, "Q1"),
    "ESC Heart Fail": (3.2, "Q2"),
    "J Clin Med": (3.0, "Q2"),
    "Front Cardiovasc Med": (2.8, "Q2"),
    "Frontiers in cardiovascular medicine": (2.8, "Q2"),
    "Acta psychologica": (1.9, "Q3"),
    "Work": (1.5, "Q3"),
    "Circulation Journal": (2.9, "Q2"),
    "Cardiovascular Research": (10.8, "Q1"),
    "Journal of Cardiac Failure": (3.9, "Q2"),
    "JACC. Heart failure": (10.4, "Q1"),
    "Circulation Reports": (2.2, "Q3"),
    "Journal of Cardiovascular Magnetic Resonance": (5.4, "Q1"),
    "Journal of Robotic Surgery": (2.2, "Q2"),
    "Health Science Reports": (1.6, "Q3"),
    "International Journal of Nanomedicine": (6.6, "Q1"),
    "Journal of the American Heart Association": (5.0, "Q1"),
    "European Heart Journal Open": (3.4, "Q2"),
    "Heart Failure Reviews": (4.0, "Q2"),
    "Cardiac Failure Review": (2.5, "Q3"),
    "Europace": (7.9, "Q1"),
    "Heart Rhythm": (5.7, "Q1"),
    "JACC Clinical Electrophysiology": (4.0, "Q1"),
    "Circulation Arrhythmia and Electrophysiology": (6.7, "Q1"),
    "Journal of Cardiovascular Electrophysiology": (2.3, "Q2"),
    "Pacing and Clinical Electrophysiology": (1.8, "Q3"),
    "Heart Rhythm O2": (2.5, "Q2"),
    "Journal of Interventional Cardiac Electrophysiology": (1.8, "Q3"),
    "Hypertension": (7.5, "Q1"),
    "Journal of Hypertension": (3.3, "Q2"),
    "American Journal of Hypertension": (2.5, "Q2"),
    "Hypertension Research": (4.3, "Q1"),
    "Journal of Human Hypertension": (3.0, "Q2"),
    "Blood Pressure Monitoring": (1.4, "Q3"),
    "Coronary Artery Disease": (1.6, "Q3"),
    "Catheterization and Cardiovascular Interventions": (2.3, "Q2"),
    "JACC Cardiovascular Interventions": (10.4, "Q1"),
    "Circulation Cardiovascular Interventions": (6.6, "Q1"),
    "EuroIntervention": (7.6, "Q1"),
    "Atherosclerosis Plus": (2.0, "Q3"),
    "American Heart Journal": (4.7, "Q1"),
    "Clinical Research in Cardiology": (5.0, "Q1"),
    "European Heart Journal Cardiovascular Imaging": (6.2, "Q1"),
    "Journal of the American Society of Echocardiography": (5.4, "Q1"),
    "Journal of Cardiothoracic and Vascular Anesthesia": (2.3, "Q2"),
    "JAMA Network Open": (10.5, "Q1"),
    "European Journal of Preventive Cardiology": (8.6, "Q1"),
    "Journal of Geriatric Cardiology": (1.9, "Q3"),
    "Chinese Medical Journal": (7.5, "Q1"),
}


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().replace("the ", ""))

CLINICAL_TOPICS = [
    ("心衰",
     '(heart failure[Title] OR HFrEF[Title] OR HFpEF[Title] OR "ejection fraction"[Title])'),
    ("冠心病",
     '(coronary[Title] OR "acute coronary syndrome"[Title] OR myocardial infarction[Title] OR PCI[Title] OR stent*[Title])'),
    ("高脂血症",
     '(lipid*[Title] OR cholesterol[Title] OR LDL[Title] OR PCSK9[Title] OR statin*[Title] OR triglyceride*[Title])'),
    ("心律失常 · 电生理与起搏",
     '(atrial fibrillation[Title] OR arrhythmia*[Title] OR ventricular tachycardia[Title] OR ablation[Title] '
     'OR pacemaker[Title] OR pacing[Title] OR "cardiac resynchronization"[Title] OR defibrillator[Title] '
     'OR "left atrial appendage"[Title] OR electrophysiology[Title])'),
    ("高血压",
     '(hypertension[Title] OR "blood pressure"[Title] OR antihypertensive*[Title] OR "renal denervation"[Title])'),
]

RESEARCH_TOPICS = [    ("ai", "① AI教学综述论文", '(artificial intelligence[Title] OR large language model*[Title] OR ChatGPT[Title] OR "generative AI"[Title]) AND (medical education[Title] OR education[Title] OR teaching[Title] OR curriculum[Title] OR resident*[Title] OR student*[Title])'),
    ("bartter", "② AMI合并Bartter Syndrome", '(Bartter[Title/Abstract] OR hypokalemia[Title/Abstract]) AND (myocardial infarction[Title/Abstract] OR coronary[Title/Abstract])'),
    ("hdl", "③ 英国合作·心衰快速滴定", '(heart failure[Title]) AND (titration[Title] OR uptitration[Title] OR "medical therapy"[Title] OR "four pillars"[Title] OR implementation[Title])'),
    ("nhance", "④ NHance心内科机器学习", '(cardiology[Title] OR echocardiography[Title] OR "cardiac magnetic resonance"[Title] OR "heart failure"[Title]) AND (machine learning[Title] OR deep learning[Title] OR "artificial intelligence"[Title])'),
]


RADAR_TOPICS = [
    ("AI 医学教学",
     '(artificial intelligence[Title] OR large language model*[Title] OR ChatGPT[Title]) '
     'AND (medical education[Title] OR teaching[Title] OR curriculum[Title] OR residency[Title] OR student*[Title])'),
    ("心血管 · 病例/心衰临床",
     '(heart failure[Title] OR myocardial infarction[Title] OR cardiomyopathy[Title] OR cardiogenic[Title]) '
     'AND (management[Title] OR outcomes[Title] OR titration[Title] OR case[Title] OR therapy[Title] OR trial[Title] OR prognosis[Title])'),
    ("心血管 · 机器学习预测",
     '(machine learning[Title] OR deep learning[Title] OR artificial intelligence[Title]) '
     'AND (heart failure[Title] OR cardiac[Title] OR cardiovascular[Title] OR electrocardiogra*[Title])'),
]


def get(url, retries=4, backoff=(3, 8, 15, 25)):
    """带重试的抓取：NCBI / RSS 偶发 SSL EOF，重试通常能恢复。"""
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "nancy-workbench/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception as e:
            last = e
            if i < retries - 1:
                time.sleep(backoff[min(i, len(backoff) - 1)])
    raise last


def esearch(term, reldate=7, retmax=30):
    q = urllib.parse.urlencode({
        "db": "pubmed", "term": term, "reldate": reldate, "datetype": "pdat",
        "retmax": retmax, "retmode": "json", "sort": "date",
    })
    data = json.loads(get(f"{EUTILS}/esearch.fcgi?{q}").decode("utf-8"))
    return data.get("esearchresult", {}).get("idlist", [])


def esummary(ids):
    if not ids:
        return {}
    q = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(ids), "retmode": "json"})
    data = json.loads(get(f"{EUTILS}/esummary.fcgi?{q}").decode("utf-8"))
    return data.get("result", {})


def efetch_abstracts(ids):
    if not ids:
        return {}
    q = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
    root = ET.fromstring(get(f"{EUTILS}/efetch.fcgi?{q}"))
    out = {}
    for art in root.findall(".//PubmedArticle"):
        pmid = art.findtext(".//PMID") or ""
        chunks = []
        for ab in art.findall(".//Abstract/AbstractText"):
            label = ab.get("Label") or ""
            text = "".join(ab.itertext()).strip()
            chunks.append(f"{label}：{text}" if label else text)
        out[pmid] = " ".join(chunks)
    return out


def _load_pushed(fname):
    path = os.path.join(PUSH_DIR, fname)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def _save_pushed(fname, ids):
    path = os.path.join(PUSH_DIR, fname)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(list(dict.fromkeys(ids))[-400:], f, ensure_ascii=False)
    except Exception:
        pass


def journal_info(name):
    raw = (name or "").split(":")[0].split("(")[0]
    key = _norm(raw)
    if not key:
        return (None, "")
    for k, v in JOURNAL_IF.items():
        if _norm(k) == key:
            return v
    return (None, "")


def md_escape(s):
    return html.unescape((s or "").replace("\n", " ")).strip()


def build_items(term, want=4, min_if=0.0, reldate=90):
    ids = esearch(term, reldate=reldate, retmax=60)
    if not ids:
        return []
    summ = esummary(ids)
    absmap = efetch_abstracts(ids)
    known, unknown = [], []
    for pmid in ids:
        rec = summ.get(pmid) or {}
        if not rec:
            continue
        jname = rec.get("fulljournalname") or rec.get("source") or ""
        iface, quart = journal_info(jname)
        doi = ""
        for aid in rec.get("articleids", []):
            if aid.get("idtype") == "doi":
                doi = aid.get("value", "")
                break
        row = {
            "pmid": pmid,
            "journal": jname,
            "if": iface,
            "quart": quart,
            "title": md_escape(rec.get("title", "")),
            "date": rec.get("pubdate", ""),
            "doi": doi,
            "abstract": md_escape(absmap.get(pmid, ""))[:1600],
        }
        if len(row["abstract"]) < 300:
            continue
        if iface is None:
            unknown.append(row)
        elif iface >= min_if:
            known.append(row)
    known.sort(key=lambda x: -x["if"])
    return (known + unknown)[:want]


OFF_TOPIC_COMMON = (
    "carcinoma", "tumor", "tumour", "cancer", "glioblastoma", "oncology", "chemotherapy",
    "paclitaxel", "archaeosome", "nanocarrier", "dental", "genicular", "ocular", "retina",
    "pregnancy", "rat ", "rats", "mice", "mouse", "in vitro", "cell line", "porcine",
)

OFF_TOPIC_BY_TOPIC = {
    "冠心病": ("aortic", "endovascular", "venous", "peripheral", "carotid", "valve"),
    "高脂血症": ("nanoparticle", "nanocarrier", "archaeosome", "paclitaxel", "drug delivery"),
    "心律失常 · 电生理与起搏": ("pain", "genicular", "nerve block", "analgesia", "spinal"),
    "高血压": ("pulmonary hypertension", "portal hypertension", "intracranial"),
}

CLINICAL_SIGNAL = (
    "randomized", "randomised", "trial", "guideline", "consensus", "registry",
    "cohort", "meta-analysis", "meta analysis", "outcomes", "safety", "efficacy",
    "long-term", "real-world", "nationwide", "prognosis", "phase",
)


def _off_topic(topic, title):
    t = (title or "").lower()
    words = OFF_TOPIC_COMMON + OFF_TOPIC_BY_TOPIC.get(topic, ())
    return any(w in t for w in words)


def _clinical_signal(title):
    t = (title or "").lower()
    return sum(1 for w in CLINICAL_SIGNAL if w in t)


def write_clinical(date_str):
    lines = [
        f"# 临床 · 心内科最新资讯 · {date_str}",
        "",
        "> 检索：PubMed 近 7 天 ｜ 方向：心衰 / 冠心病 / 高脂血症 / 心律失常（电生理与起搏）/ 高血压 ｜ 优先高分期刊、指南、大型 RCT",
        "> 说明：影响因子与分区为内置映射（2023 JCR 近似值），未收录期刊显示「—」",
        "",
    ]
    total = 0
    seen = set(_load_pushed("_seen_clinical.json"))
    for topic, term in CLINICAL_TOPICS:
        items = build_items(term, want=14, min_if=3.0)
        items = [x for x in items if x["pmid"] not in seen and not _off_topic(topic, x["title"])]
        fresh = [x for x in items if x["pmid"] not in _load_pushed("_seen_clinical.json")]
        if fresh:
            items = fresh
        known = [x for x in items if x["if"]]
        if known:
            items = known
        items.sort(key=lambda x: (_clinical_signal(x["title"]), x["if"] or 0), reverse=True)
        items = items[:2]
        for x in items:
            seen.add(x["pmid"])
        lines.append(f"## {topic}")
        lines.append("")
        if not items:
            lines.append("今日暂无匹配。")
            lines.append("")
            continue
        for it in items:
            total += 1
            iface = f"IF {it['if']}" if it["if"] else "IF —"
            quart = it["quart"] or "—"
            lines.append(f"### 【{iface} · {quart}】{it['journal']}")
            lines.append(f"- 英文标题：{it['title']}")
            lines.append("- 中文标题：（待 AI 补写）")
            lines.append("- 核心结论：（待 AI 补写）")
            lines.append(f"- 发表日期：{it['date']}")
            if it["doi"]:
                lines.append(f"- DOI：[{it['doi']}](https://doi.org/{it['doi']})")
            lines.append(f"- PubMed：[{it['pmid']}](https://pubmed.ncbi.nlm.nih.gov/{it['pmid']}/)")
            lines.append("")
            lines.append(f"<details><summary>摘要原文</summary>{it['abstract']}</details>" if False else f"**摘要**：{it['abstract']}")
            lines.append("")
    if total == 0:
        lines.append("## 今日暂无匹配")
        lines.append("")
        lines.append("三个方向近 7 天均无符合 IF≥3 的新文献。")
    _save_pushed("_seen_clinical.json", list(seen))
    return "\n".join(lines)


def write_research(date_str):
    lines = [
        f"# 科研 · 四篇课题相关文献 · {date_str}",
        "",
        "> 检索：PubMed 近 3 个月 ｜ 筛选：IF≥3、JCR Q1 优先 ｜ 课题无匹配时替换为心内科高分文献",
        "",
    ]
    fallback = build_items(
        "(heart failure[Title] OR cardiomyopathy[Title] OR coronary[Title] OR lipid[Title]) "
        "AND (randomized controlled trial[Title] OR review[Title])",
        want=4, min_if=5.0, reldate=90)
    for idx, (key, name, term) in enumerate(RESEARCH_TOPICS):
        items = build_items(term, want=1, min_if=3.0, reldate=90)
        tag = ""
        if not items and fallback:
            items = fallback[idx % len(fallback):idx % len(fallback) + 1]
            tag = "（课题暂无匹配，改为心内科高分文献）"
        lines.append(f"## {name}{tag}")
        lines.append("")
        if not items:
            lines.append("今日暂无匹配。")
            lines.append("")
            continue
        it = items[0]
        iface = f"IF {it['if']}" if it["if"] else "IF —"
        quartz = it["quart"] or "—"
        lines.append(f"### 【{iface} · {quartz}】{it['journal']}")
        lines.append(f"- 英文标题：{it['title']}")
        lines.append("- 中文标题：（待 AI 补写）")
        lines.append("- 研究设计：（待 AI 拆解）")
        lines.append("- 方法学亮点：（待 AI 拆解）")
        lines.append("- 结论逻辑链：（待 AI 拆解）")
        if it["doi"]:
            lines.append(f"- DOI：[{it['doi']}](https://doi.org/{it['doi']})")
        lines.append(f"- PubMed：[{it['pmid']}](https://pubmed.ncbi.nlm.nih.gov/{it['pmid']}/)")
        lines.append("")
        lines.append(f"**摘要**：{it['abstract']}")
        lines.append("")
    return "\n".join(lines)


def update_index(date_str, module, filename, title):
    os.makedirs(PUSH_DIR, exist_ok=True)
    data = []
    if os.path.exists(INDEX):
        try:
            with open(INDEX, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data = data.get("files", [])
        except Exception:
            data = []
    data = [d for d in data if not (d.get("date") == date_str and d.get("module") == module)]
    data.append({"date": date_str, "module": module, "file": filename, "title": title})
    data = [d for d in data if os.path.exists(os.path.join(PUSH_DIR, d.get("file", "")))]
    data.sort(key=lambda d: (d.get("date", ""), d.get("module", "")), reverse=True)
    with open(INDEX, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


CLINICAL_LINES = [
    ("What brings you in today?", "今天哪里不舒服？"),
    ("Have you noticed any swelling in your legs or ankles?", "有没有发现腿或脚踝肿？"),
    ("Do you get short of breath when you lie flat?", "平躺时会喘不上气吗？"),
    ("How many pillows do you sleep on at night?", "晚上睡觉垫几个枕头？"),
    ("Have you had any chest pain or tightness?", "有没有胸痛或胸闷？"),
    ("Does the pain spread to your arm, jaw, or back?", "疼痛会放射到手臂、下巴或后背吗？"),
    ("How long does an episode usually last?", "每次发作一般持续多久？"),
    ("I'd like to check your blood pressure and heart rate.", "我给您量一下血压和心率。"),
    ("Your ECG shows some changes we need to look into.", "心电图有些改变，需要进一步查一下。"),
    ("We'll start you on a water pill to ease the congestion.", "我们会给您加利尿剂，减轻淤血。"),
    ("This medicine may make you feel dizzy at first.", "这个药刚开始可能会让您有点头晕。"),
    ("Please weigh yourself every morning and write it down.", "请每天早上称体重并记录下来。"),
    ("If your weight goes up two kilos in three days, call us.", "如果三天内体重增加两公斤，请联系我们。"),
    ("Try to keep salt intake low and avoid pickled food.", "尽量少吃盐，避免腌制食品。"),
    ("We need to repeat your blood test in two weeks.", "两周后需要复查血。"),
    ("Let's book you in for an echocardiogram.", "我们给您安排一次心脏超声。"),
    ("Do you have any questions before you go home?", "出院前还有什么想问的吗？"),
    ("Take the tablets at the same time every day.", "每天固定时间服药。"),
]

EM_TERMS = [
    ("heart failure with reduced ejection fraction (HFrEF)", "射血分数降低型心衰", "Start four-pillar GDMT early in HFrEF."),
    ("guideline-directed medical therapy (GDMT)", "指南导向药物治疗", "GDMT should be titrated to target doses."),
    ("left ventricular ejection fraction (LVEF)", "左室射血分数", "LVEF improved from 28% to 35% after therapy."),
    ("N-terminal pro-B-type natriuretic peptide (NT-proBNP)", "N末端脑钠肽前体", "NT-proBNP helps rule out acute heart failure."),
    ("percutaneous coronary intervention (PCI)", "经皮冠状动脉介入治疗", "He underwent PCI for an occluded LAD."),
    ("acute coronary syndrome (ACS)", "急性冠脉综合征", "ACS requires urgent risk stratification."),
    ("atrial fibrillation (AF)", "心房颤动", "AF increases the risk of cardioembolic stroke."),
    ("diastolic dysfunction", "舒张功能障碍", "Diastolic dysfunction is common in HFpEF."),
    ("pulmonary capillary wedge pressure (PCWP)", "肺毛细血管楔压", "PCWP reflects left atrial pressure."),
    ("cardiac output (CO)", "心输出量", "Low cardiac output causes cool extremities."),
    ("troponin I", "肌钙蛋白I", "Troponin I rose threefold within six hours."),
    ("creatine kinase-MB (CK-MB)", "肌酸激酶同工酶", "CK-MB helps detect reinfarction."),
    ("echocardiography", "超声心动图", "Bedside echocardiography guides management."),
    ("coronary angiography", "冠状动脉造影", "Angiography confirmed a 90% stenosis."),
    ("myocardial infarction", "心肌梗死", "She presented with an acute inferior infarction."),
    ("hyperlipidemia", "血脂异常", "Hyperlipidemia is a modifiable risk factor."),
    ("low-density lipoprotein cholesterol (LDL-C)", "低密度脂蛋白胆固醇", "LDL-C target is below 1.4 mmol/L after ACS."),
    ("statin intolerance", "他汀不耐受", "Statin intolerance warrants alternative agents."),
    ("anticoagulation", "抗凝治疗", "Anticoagulation reduces stroke risk in AF."),
    ("beta-blocker", "β受体阻滞剂", "Beta-blocker therapy improves survival."),
    ("ACE inhibitor", "血管紧张素转换酶抑制剂", "ACE inhibitors reduce mortality after MI."),
    ("angiotensin receptor-neprilysin inhibitor (ARNI)", "血管紧张素受体脑啡肽酶抑制剂", "ARNI is preferred over ACE inhibitors in HFrEF."),
    ("mineralocorticoid receptor antagonist (MRA)", "盐皮质激素受体拮抗剂", "MRA lowers hospitalization in HFrEF."),
    ("SGLT2 inhibitor", "SGLT2 抑制剂", "SGLT2 inhibitors benefit both HFrEF and HFpEF."),
    ("loop diuretic", "袢利尿剂", "Loop diuretics relieve congestion but not mortality."),
    ("euvolemia", "容量正常状态", "Achieve euvolemia before discharge."),
    ("orthopnea", "端坐呼吸", "Orthopnea suggests pulmonary congestion."),
    ("jugular venous distension", "颈静脉怒张", "Jugular venous distension indicates high filling pressure."),
    ("cardiogenic shock", "心源性休克", "Cardiogenic shock requires inotropic support."),
    ("primary prevention", "一级预防", "Primary prevention targets patients without events."),
    ("secondary prevention", "二级预防", "Secondary prevention starts after an event."),
    ("randomized controlled trial (RCT)", "随机对照试验", "The RCT enrolled 4,000 patients."),
    ("hazard ratio (HR)", "风险比", "HR was 0.78 for cardiovascular death."),
    ("confidence interval (CI)", "置信区间", "The 95% CI excluded 1.0."),
    ("composite endpoint", "复合终点", "The composite endpoint included death and HF hospitalization."),
    ("propensity score matching", "倾向性评分匹配", "Propensity score matching reduced confounding."),
    ("machine learning model", "机器学习模型", "The model predicted readmission with good discrimination."),
    ("external validation", "外部验证", "External validation confirmed the findings."),
    ("sensitivity analysis", "敏感性分析", "Sensitivity analysis supported the primary result."),
    ("intention-to-treat analysis", "意向性分析", "Intention-to-treat analysis avoids bias."),
]

EM_PHRASES = [
    ("I'd like to go over the ECG findings with you.", "我想和你过一下心电图结果。"),
    ("Could you clarify what you mean by residual risk?", "你能说明一下残余风险指什么吗？"),
    ("Let's touch base tomorrow morning.", "我们明早再碰一下。"),
    ("That works for me.", "我可以。"),
    ("I'm afraid I have to reschedule.", "恐怕我得改期。"),
    ("Just to make sure we're on the same page.", "确认一下我们理解一致。"),
    ("It's on my to-do list for today.", "今天待办里有这条。"),
    ("Could you walk me through the protocol?", "你能把方案给我讲一遍吗？"),
    ("I'll follow up after the ward round.", "查房后我跟进。"),
    ("Let me check and get back to you.", "我确认一下再回复你。"),
    ("Thanks for flagging that.", "谢谢你提醒。"),
    ("Let's keep it brief.", "我们简短说。"),
    ("I'm running slightly behind schedule.", "我稍微晚了点。"),
    ("That's a good point.", "这点很好。"),
    ("Can we move this to next week?", "这个能挪到下周吗？"),
]

FIN_INDEXES = [
    ("上证指数", "sh000001"),
    ("深证成指", "sz399001"),
    ("创业板指", "sz399006"),
    ("恒生指数", "hkHSI"),
]

FIN_STOCKS = [
    ("迈瑞医疗", "sz300760"),
    ("联影医疗", "sh688271"),
    ("鱼跃医疗", "sz002223"),
]


def _get_text(url, encoding="utf-8"):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode(encoding, "ignore")


def tencent_quote(code):
    try:
        txt = _get_text(f"https://qt.gtimg.cn/q={code}", encoding="gbk")
        f = txt.split("~")
        price, prev = float(f[3]), float(f[4])
        return {"name": f[1], "price": price, "pct": (price - prev) / prev * 100}
    except Exception:
        return None


def eastmoney_news(column=350, size=8):
    url = ("https://np-listapi.eastmoney.com/comm/web/getNewsByColumns"
           f"?client=web&biz=web_news_col&column={column}&order=1&needInteractData=0"
           f"&page_index=1&page_size={size}&fields=code,showTime,title,mediaName,uniqueUrl&req_trace=1")
    try:
        j = json.loads(_get_text(url))
        return j.get("data", {}).get("list", []) or []
    except Exception:
        return []


def write_finance(date_str):
    lines = [f"# 医药投资向金融简讯 · {date_str}", "",
             "> 仅行业资讯摘要，不构成任何投资建议。", "",
             "> 来源：腾讯财经 ｜ 东方财富", "",
             "## 医疗器械个股异动", ""]
    for label, code in FIN_STOCKS:
        q = tencent_quote(code)
        if q:
            lines.append(f"- **{label}** {q['price']:.2f}（{q['pct']:+.2f}%）")
        else:
            lines.append(f"- **{label}** 数据暂缺")
    lines += ["", "## 医药与器械动态", ""]
    pharma_kw = ("医药", "医疗", "器械", "创新药", "集采", "医保", "药监", "卫健委",
                 "生物", "CXO", "疫苗", "医院", "药品", "临床")
    macro_kw = ("央行", "降准", "降息", "LPR", "社融", "货币", "财政", "监管",
                "证监会", "外资", "汇率", "PMI", "CPI", "稳市", "资本市场")
    skip_kw = ("彩票", "体育", "球星", "赛")
    seen, pharma, macro = set(), [], []
    for n in eastmoney_news(size=80):
        t = n.get("title", "")
        if not t or t in seen or any(k in t for k in skip_kw):
            continue
        seen.add(t)
        if any(k in t for k in pharma_kw):
            pharma.append(n)
        elif any(k in t for k in macro_kw):
            macro.append(n)
    if not pharma:
        lines.append("今日暂无医药行业动态。")
    for n in pharma[:3]:
        t = md_escape(n.get("title", ""))
        u = n.get("uniqueUrl", "")
        lines.append(f"- [{t}]({u}) （待 AI 一句话）" if u else f"- {t} （待 AI 一句话）")
    lines += ["", "## 影响 A 股的宏观动向", ""]
    if not macro:
        lines.append("今日暂无匹配。")
    for n in macro[:3]:
        t = md_escape(n.get("title", ""))
        u = n.get("uniqueUrl", "")
        lines.append(f"- [{t}]({u}) （待 AI 一句话）" if u else f"- {t} （待 AI 一句话）")
    lines += ["", "## 一句话摘要", "", "（待 AI 补写）", "",
              "---", "", "> 以上仅为公开信息摘要，不构成投资建议。"]
    return "\n".join(lines)


def _load_seen_radar():
    path = os.path.join(PUSH_DIR, "_seen_radar.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def _save_seen_radar(ids):
    path = os.path.join(PUSH_DIR, "_seen_radar.json")
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(ids[-400:], f, ensure_ascii=False)
    except Exception:
        pass


def write_radar(date_str):
    lines = [f"# 📡 每日文献雷达 · {date_str}", "",
             "> 每日固定 3 篇，按方向优先级取最新：AI 医学教学 → 心血管病例/心衰 → 心血管机器学习", ""]
    picked = []
    seen = set(_load_seen_radar())
    cli_path = os.path.join(PUSH_DIR, f"{date_str}_clinical.md")
    if os.path.exists(cli_path):
        try:
            with open(cli_path, encoding="utf-8") as f:
                seen |= set(re.findall(r"PubMed：\[(\d+)\]", f.read()))
        except Exception:
            pass
    for label, term in RADAR_TOPICS:
        items = build_items(term, want=8, min_if=3.0, reldate=90)
        bad = ("veterinary", "animal", "feline", "canine", "dog ", "dogs", "cat ", "cats ",
               "murine", "mouse", "mice", "rat ", "rats", "zebrafish", "drosophila",
               "trypanosoma", "cell line", "in vitro")
        items = [x for x in items if not any(w in x["title"].lower() for w in bad)]
        items = [x for x in items if x["pmid"] not in [y.get("pmid") for y in picked]]
        fresh = [x for x in items if x["pmid"] not in seen]
        if fresh:
            items = fresh
        if label.startswith("AI"):
            teach_kw = ("teach", "educat", "student", "curricul", "learn", "nurs",
                        "medical", "residen", "instruct", "school")
            strict = [x for x in items if any(w in x["title"].lower() for w in teach_kw)]
            if strict:
                items = strict
            cardio = ("cardiolog", "cardiac", "heart", "internal medicine", "clinical")
            def score(x):
                blob = (x.get("title", "") + " " + x.get("abstract", "")).lower()
                return sum(1 for w in cardio if w in blob)
            items.sort(key=score, reverse=True)
        if items:
            items[0]["label"] = label
            picked.append(items[0])
        else:
            picked.append({"_empty": True, "label": label})
    n = 0
    for row in picked:
        if row.get("_empty"):
            lines.append(f"## {row['label']}")
            lines.append("")
            lines.append("今日暂无匹配。")
            lines.append("")
            continue
        n += 1
        iface = f"IF {row['if']}" if row["if"] else "IF —"
        lines.append(f"## {n} · {row['label']}")
        lines.append("")
        lines.append(f"- 英文标题：{row['title']}")
        lines.append("- 中文标题：（待 AI 补写）")
        lines.append(f"- 期刊名称｜IF：{row['journal']}｜{iface}（{row['quart'] or '—'}）")
        lines.append("- ✅ 核心创新点：（待 AI 补写）")
        lines.append("- 📌 主要研究结果：（待 AI 补写）")
        lines.append("- 💡 对我课题的启发：（待 AI 补写）")
        if row["doi"]:
            lines.append(f"- DOI：[{row['doi']}](https://doi.org/{row['doi']})")
        lines.append(f"- PubMed：[{row['pmid']}](https://pubmed.ncbi.nlm.nih.gov/{row['pmid']}/)")
        lines.append("- 状态：已读 / 稍后读 / 加入项目 / 不感兴趣")
        lines.append("")
        lines.append(f"**摘要**：{row['abstract']}")
        lines.append("")
    _save_seen_radar(list(seen) + [r["pmid"] for r in picked if r.get("pmid")])
    return "\n".join(lines)


STUDY_BANK = [
    {
        "topic": "ASCVD 超高危患者的 LDL-C 目标值",
        "cat": "指南主题",
        "points": [
            "超高危（近期 ACS、复发事件、多血管床病变等）：LDL-C < 1.4 mmol/L 且较基线下降 ≥ 50%",
            "极高危：LDL-C < 1.8 mmol/L 且下降 ≥ 50%；高危：< 2.6 mmol/L",
            "不能达标时依次联合依折麦布、PCSK9 抑制剂，必要时加用贝特类或高纯度鱼油",
        ],
        "scene": "ACS 出院带药、PCI 术后门诊随访时核对 LDL-C 是否达标，并在病历中写明目标值与复查时间（4–6 周）。",
        "exam": "考点：LDL-C 目标值是「绝对值 + 降幅」双达标，只记 1.4 不记 50% 会失分。",
        "pitfall": "易错：把极高危的 1.8 当作所有冠心病患者的目标；基线 LDL-C 已低于 1.8 者仍需再降 50%。",
    },
    {
        "topic": "他汀不耐受的识别与替代方案",
        "cat": "临床要点",
        "points": [
            "肌痛但 CK 正常：可换用另一种他汀、减量或隔日给药后重新评估",
            "CK > 4×ULN 伴症状或 > 10×ULN：停用他汀，排查横纹肌溶解",
            "不能耐受他汀时改用依折麦布 ± PCSK9 抑制剂，仍以 LDL-C 达标为目的",
        ],
        "scene": "患者主诉「吃他汀后腿酸」，需要判断是真不耐受还是反安慰剂效应，并给出可执行的替代方案。",
        "exam": "考点：他汀不耐受不等于停降脂，必须给出替代路径；CK 阈值 4 倍 / 10 倍是常考点。",
        "pitfall": "易错：仅凭患者主诉就永久停用他汀，未复查 CK、未尝试换药，导致二级预防中断。",
    },
    {
        "topic": "ACS 住院期强化降脂策略",
        "cat": "指南主题",
        "points": [
            "入院后尽早启动高强度他汀（如阿托伐他汀 40–80 mg 或瑞舒伐他汀 20 mg）",
            "住院期复查血脂，未达 < 1.4 mmol/L 者加用依折麦布，必要时启动 PCSK9 抑制剂",
            "出院前明确降脂方案与 4–6 周复查计划，提高长期依从性",
        ],
        "scene": "ACS 患者出院谈话时把「降脂目标 + 复查时间 + 药物名称剂量」一次讲清，减少 1 年内停药。",
        "exam": "考点：ACS 属超高危，「立即启动 + 联合 + 早达标」三步是标准答案。",
        "pitfall": "易错：等出院后才开始他汀，或只开中等强度他汀而不评估是否达标。",
    },
    {
        "topic": "诊室血压、家庭血压与动态血压的诊断界值",
        "cat": "指南主题",
        "points": [
            "诊室血压 ≥ 140/90 mmHg；家庭自测 ≥ 135/85 mmHg；24 h 动态平均 ≥ 130/80 mmHg",
            "白天动态平均 ≥ 135/85 mmHg，夜间 ≥ 120/70 mmHg",
            "首次发现血压升高应结合家庭或动态血压排除白大衣性高血压与隐匿性高血压",
        ],
        "scene": "门诊偶测血压 150/95 mmHg 但无靶器官损害，需安排动态血压后再决定是否长期用药。",
        "exam": "考点：三套界值容易混，家庭 135/85、动态 130/80 是高频送分点。",
        "pitfall": "易错：只看诊室血压就诊断高血压，忽略白大衣效应；或仅凭一次测量调整降压药。",
    },
    {
        "topic": "降压治疗的起始联合时机",
        "cat": "临床要点",
        "points": [
            "血压 ≥ 160/100 mmHg，或高于目标值 20/10 mmHg 时起始两药联合",
            "优先 ACEI/ARB + CCB 或 ACEI/ARB + 利尿剂，推荐单片复方制剂提高依从性",
            "ACEI 与 ARB 不可联用；β 受体阻滞剂不作首选联合搭档（除非合并冠心病、心衰、心率快）",
        ],
        "scene": "初诊 168/102 mmHg 的中年患者，直接给小剂量双药复方，2–4 周复诊滴定。",
        "exam": "考点：起始联合的血压阈值 160/100，以及「ACEI+ARB 不联用」是必考陷阱。",
        "pitfall": "易错：单药足量反复加量拖了几个月；或 ACEI 与 ARB 合用以为更强效。",
    },
    {
        "topic": "难治性高血压的判定与处理",
        "cat": "指南主题",
        "points": [
            "定义：足量使用 3 种降压药（含利尿剂）仍未达标，或需 4 种药才能达标",
            "第一步排除假性抵抗：依从性、白大衣效应、测压方法、药物相互作用（NSAIDs、激素）",
            "第四线首选螺内酯 25–50 mg/d，同时筛查原发性醛固酮增多症与睡眠呼吸暂停",
        ],
        "scene": "三药联合血压仍 150/95 mmHg 的患者，门诊系统排查继发因素并加螺内酯随访血钾。",
        "exam": "考点：难治性高血压的第四线药物是螺内酯，不是继续加 CCB。",
        "pitfall": "易错：未确认服药依从性就诊断难治性高血压；加螺内酯后不查血钾与肾功能。",
    },
    {
        "topic": "高血压急症与亚急症的降压节奏",
        "cat": "临床要点",
        "points": [
            "高血压急症：伴急性靶器官损害，需静脉降压，首小时平均动脉压下降不超过 25%",
            "随后 2–6 h 降至约 160/100 mmHg，24–48 h 内逐步达标",
            "主动脉夹层、子痫、急性肺水肿例外，需更快更低的靶目标",
        ],
        "scene": "急诊遇到血压 210/120 mmHg，先判断有无脑、心、肾、主动脉的急性损害，再决定降压速度。",
        "exam": "考点：1 小时 25%、2–6 小时 160/100、24–48 小时达标，三个时间点常组合出题。",
        "pitfall": "易错：无靶器官损害的亚急症用静脉降压药快速降压，导致脑、冠脉灌注不足。",
    },
    {
        "topic": "ACS 双联抗血小板时程与降阶",
        "cat": "指南主题",
        "points": [
            "ACS 患者默认 DAPT 12 个月，替格瑞洛或普拉格雷优先于氯吡格雷",
            "高出血风险者可缩短至 3–6 个月后改为单药，高缺血风险者可延长超过 12 个月",
            "溶栓患者氯吡格雷负荷后维持，出血风险高者可考虑降阶为氯吡格雷",
        ],
        "scene": "PCI 术后 6 个月复诊，评估出血与缺血风险后再决定是否降阶为单抗。",
        "exam": "考点：DAPT 时程不是固定 12 个月，个体化「缩短 / 延长」是副高案例题常考。",
        "pitfall": "易错：所有患者一律 12 个月；或过早停用 DAPT 导致支架内血栓。",
    },
    {
        "topic": "STEMI 再灌注时间窗与溶栓后转运",
        "cat": "副高考点",
        "points": [
            "首选直接 PCI，要求首次医疗接触至导丝通过 < 120 min",
            "无法在 120 min 内 PCI 时，30 min 内启动溶栓，溶栓后 2–24 h 内转运至 PCI 中心",
            "溶栓成功指征：胸痛缓解、ST 段回落 > 50%、再灌注心律失常",
        ],
        "scene": "基层医院接诊 STEMI，需要判断「就地溶栓」还是「直接转运」，并把时间点写进病历。",
        "exam": "考点：120 min / 30 min / 2–24 h 三个数字几乎每年出现。",
        "pitfall": "易错：溶栓后症状缓解就不再转运；或把溶栓成功等同于无需冠脉评估。",
    },
    {
        "topic": "NSTE-ACS 危险分层与侵入策略时机",
        "cat": "指南主题",
        "points": [
            "极高危（血流动力学不稳、持续胸痛伴心电图改变、恶性心律失常）：2 h 内紧急侵入",
            "高危（肌钙蛋白升高、GRACE > 140、动态 ST 改变）：24 h 内侵入",
            "中危：72 h 内侵入；低危可先行无创评估",
        ],
        "scene": "急诊胸痛患者肌钙蛋白升高但血流动力学稳定，按 GRACE 评分安排 24 h 内造影。",
        "exam": "考点：2 h / 24 h / 72 h 对应极高危 / 高危 / 中危，是分层题的标准答案。",
        "pitfall": "易错：把肌钙蛋白升高的高危患者当作择期处理，延误 24 h 时间窗。",
    },
    {
        "topic": "HFrEF 四大基石与滴定节奏",
        "cat": "指南主题",
        "points": [
            "ARNI/ACEI/ARB、β 受体阻滞剂、MRA、SGLT2 抑制剂四类均应尽早启动",
            "建议 2–4 周内快速滴定至目标剂量或最大耐受剂量，每次调整后复查血压、心率、肾功能、血钾",
            "ARNI 替换 ACEI 需 36 h 洗脱期，避免血管性水肿",
        ],
        "scene": "新诊断 HFrEF、LVEF 30% 的患者出院前完成四药启动，并预约 1–2 周滴定门诊。",
        "exam": "考点：四大基石顺序不重要，「都启动 + 快滴定」是关键；36 h 洗脱期必考。",
        "pitfall": "易错：出院只带利尿剂和 ACEI，SGLT2i 与 MRA 一直「下次再说」。",
    },
    {
        "topic": "HFpEF 的处理要点",
        "cat": "临床要点",
        "points": [
            "SGLT2 抑制剂可降低 HFpEF 心衰住院与心血管死亡风险，应作为基础用药",
            "利尿剂缓解淤血，但需避免过度利尿导致低血压与肾前性损伤",
            "积极控制高血压、房颤、肥胖、睡眠呼吸暂停等合并症",
        ],
        "scene": "LVEF 58%、BNP 升高、活动后气促的老年女性，重点在减容与合并症管理。",
        "exam": "考点：HFpEF 不是「无药可治」，SGLT2i 是近年必考的新推荐。",
        "pitfall": "易错：把 HFpEF 当舒张性心衰只给利尿剂，忽略 SGLT2i 与合并症筛查。",
    },
    {
        "topic": "急性心衰利尿剂的使用与抵抗处理",
        "cat": "临床要点",
        "points": [
            "呋塞米静脉 20–40 mg 或按既往口服剂量 1–2.5 倍起始，目标尿量 3–5 L/d",
            "利尿抵抗时增加剂量、改为静脉泵入，或联合噻嗪类/托伐普坦",
            "每日监测体重、尿量、肾功能、电解质，避免过度利尿",
        ],
        "scene": "急性心衰端坐呼吸患者入院 6 h 尿量仅 300 ml，需及时升级利尿方案。",
        "exam": "考点：利尿抵抗的处理顺序（加量 → 泵入 → 联合）常作为案例题。",
        "pitfall": "易错：只加呋塞米剂量不评估尿量与肾功能；或利尿过快引起低血压、低钾。",
    },
    {
        "topic": "心衰出院前的容量评估与早期随访",
        "cat": "临床要点",
        "points": [
            "出院标准：无静息呼吸困难、无明显淤血体征、体重稳定、NT-proBNP 明显下降",
            "出院前完成 GDMT 启动或优化，并交代每日称重、限盐、利尿剂调整方案",
            "出院后 7 天内门诊或电话随访，30 天再入院率显著下降",
        ],
        "scene": "心衰患者症状缓解但 JVP 仍升高、体重未降到位，应继续减容而非急着出院。",
        "exam": "考点：出院标准与 7 天随访是「心衰管理质量指标」的高频考点。",
        "pitfall": "易错：以「患者想回家」为出院标准；出院后 1 个月不随访。",
    },
    {
        "topic": "房颤抗凝的适应证与评分使用",
        "cat": "指南主题",
        "points": [
            "CHA2DS2-VASc：男性 ≥ 2 分、女性 ≥ 3 分推荐抗凝；男性 1 分、女性 2 分可个体化考虑",
            "HAS-BLED ≥ 3 分提示高出血风险，用于纠正可逆因素，不作为拒绝抗凝的理由",
            "优先 DOAC（机械瓣、中重度二尖瓣狭窄除外）",
        ],
        "scene": "门诊房颤患者 72 岁、高血压、糖尿病，评分 3 分，需启动抗凝并纠正血压与饮酒。",
        "exam": "考点：HAS-BLED 高分不是抗凝禁忌，这是最经典的陷阱题。",
        "pitfall": "易错：因 HAS-BLED 3 分而停用抗凝；女性性别分被重复计入。",
    },
    {
        "topic": "DOAC 的剂量调整与肾功能监测",
        "cat": "临床要点",
        "points": [
            "按 CrCl、年龄、体重、合并用药（P-gp/CYP3A4 抑制剂）选择剂量，不可凭肌酐单值",
            "至少每年评估一次肾功能，CrCl < 60 ml/min 时缩短至每 3–6 个月",
            "漏服处理与择期手术停药时间需按药物半衰期与出血风险决定",
        ],
        "scene": "80 岁、体重 48 kg、CrCl 45 ml/min 的房颤患者，需要核对是否满足减量标准。",
        "exam": "考点：DOAC「减量三要素」（年龄、体重、肾功能）常考具体数值。",
        "pitfall": "易错：所有 DOAC「一片到底」；或仅看肌酐不看 CrCl 与体重。",
    },
    {
        "topic": "房颤导管消融的适应证与时机",
        "cat": "指南主题",
        "points": [
            "症状性阵发性房颤，抗心律失常药物无效或不耐受者推荐消融；部分患者可一线消融",
            "合并心衰的房颤患者消融可改善预后（CASTLE-AF 等研究支持）",
            "消融后仍需按卒中风险决定是否继续抗凝，不能以「节律已恢复」为由停药",
        ],
        "scene": "反复心悸、动态心电图证实阵发房颤、药物控制不佳的患者，转诊电生理评估消融。",
        "exam": "考点：消融成功不等于停抗凝，卒中风险由评分而非节律决定。",
        "pitfall": "易错：术后立刻停抗凝；或对无症状持续房颤患者一律推荐消融。",
    },
    {
        "topic": "房颤患者围手术期抗凝管理",
        "cat": "临床要点",
        "points": [
            "DOAC 多在术前 1–2 天（低出血风险）或 2–4 天（高出血风险）停药，一般无需肝素桥接",
            "华法林通常术前 5 天停药，机械瓣等高血栓风险者需桥接",
            "术后止血确切后 24–72 h 恢复抗凝，具体按手术出血风险分层",
        ],
        "scene": "房颤长期抗凝患者拟行胃肠镜息肉切除，需要给出停药与恢复时间表。",
        "exam": "考点：DOAC 时代「不桥接」是新推荐，与华法林时代不同。",
        "pitfall": "易错：沿用旧习惯给所有患者低分子肝素桥接，增加出血。",
    },
    {
        "topic": "预激综合征合并房颤的用药禁忌",
        "cat": "副高考点",
        "points": [
            "禁用洋地黄、维拉帕米、地尔硫䓬、β 受体阻滞剂（可加速旁路传导诱发室颤）",
            "血流动力学不稳定立即同步电复律；稳定者可试用胺碘酮或普罗帕酮",
            "根治靠旁路射频消融",
        ],
        "scene": "心电图宽 QRS、极快不规则心律且可见 delta 波，需立刻按预激合并房颤处理。",
        "exam": "考点：预激合并房颤的「禁用清单」几乎每年出现。",
        "pitfall": "易错：把宽 QRS 心动过速当室速直接给维拉帕米或洋地黄。",
    },
    {
        "topic": "利钠肽（BNP/NT-proBNP）的解读陷阱",
        "cat": "临床要点",
        "points": [
            "NT-proBNP < 300 pg/mL 基本可排除急性心衰；BNP < 100 pg/mL 同样有排除价值",
            "肥胖者数值偏低，房颤、肾功能不全、高龄、脓毒症者偏高",
            "动态变化比单次数值更有意义，治疗后下降提示预后改善",
        ],
        "scene": "急性呼吸困难患者 NT-proBNP 450 pg/mL，需要结合肾功能、房颤与体重判断。",
        "exam": "考点：排除阈值 300 / 100 与「肥胖偏低、肾病偏高」是经典组合考点。",
        "pitfall": "易错：用同一阈值判断所有患者；把房颤导致的轻度升高当作心衰确诊依据。",
    },
    {
        "topic": "心肌梗死心电图定位与罪犯血管",
        "cat": "副高考点",
        "points": [
            "II、III、aVF 抬高 → 下壁，多为右冠状动脉；常需加做 V3R–V5R、V7–V9",
            "V1–V4 抬高 → 前壁/前间壁，多为前降支",
            "I、aVL、V5、V6 抬高 → 侧壁，多为回旋支",
        ],
        "scene": "急诊心电图下壁抬高同时 V1–V3 出现 ST 压低，需警惕后壁扩展与右室梗死。",
        "exam": "考点：定位 + 罪犯血管 + 合并右室梗死时「慎用硝酸酯」常联合出题。",
        "pitfall": "易错：下壁心梗只做常规 12 导联，漏诊右室梗死而误用硝酸甘油导致低血压。",
    },
    {
        "topic": "洋地黄中毒的识别与处理",
        "cat": "副高考点",
        "points": [
            "诱因：低钾、低镁、肾功能不全、高龄、药物相互作用（胺碘酮、维拉帕米）",
            "心电图：鱼钩样 ST 段压低、室早二联律、房速伴传导阻滞、窦性心动过缓",
            "处理：停药、纠正电解质、纠正心律失常（利多卡因/苯妥英钠），严重者用地高辛特异性抗体",
        ],
        "scene": "长期服地高辛的心衰患者出现恶心、黄视与室早二联律，先查血钾与地高辛浓度。",
        "exam": "考点：中毒心电图表现与「低钾诱发」是高频考点。",
        "pitfall": "易错：中毒时仍按心衰加量；或用钙剂处理（加重毒性）。",
    },
]


def write_study(date_str):
    d = dt.date.fromisoformat(date_str)
    item = STUDY_BANK[d.toordinal() % len(STUDY_BANK)]
    lines = [
        f"# 🫀 心内科每日学习 · {date_str}",
        "",
        "> 每日 1 条 ｜ 兼顾副高备考与临床实用 ｜ 覆盖血脂 / 高血压 / 冠心病 / 心衰 / 房颤",
        "",
        f"## {item['topic']}",
        "",
        f"- 主题名称：{item['topic']}",
        f"- 分类：{item['cat']}",
    ]
    for i, p in enumerate(item["points"]):
        lines.append(f"- 核心要点{'①②③④⑤'[i] if i < 5 else str(i + 1)}：{p}")
    lines.append(f"- 临床适用场景：{item['scene']}")
    lines.append(f"- 考点提醒：{item['exam']}")
    lines.append(f"- 易错提醒：{item['pitfall']}")
    lines.append(f"- 条目ID：{date_str}")
    lines.append("- 状态：已学习 / 稍后复习 / 加入收藏")
    lines.append("")
    return "\n".join(lines)


PATIENT_BANK = [
    {
        "topic": "家庭自测血压怎么测才准",
        "theme": "高血压",
        "score": (5, 5, 2, 4),
        "q": ["家里的电子血压计准不准？", "测左手还是右手？", "一天测几次最合适？", "每次都要记下来吗？"],
        "myth": "在医院量的才算数，家里量的不作准",
        "fix": "家庭血压更能反映日常真实水平，指南就是用它判断药有没有效。选上臂式电子血压计，固定时间、固定姿势测量，并把记录带给医生。",
        "basis": "门诊常见提问",
        "frame": {
            "open": "很多人家里都有血压计，但测出来的数字医生不敢用，问题往往不在机器，而在测法。",
            "why": "血压每分钟都在变，刚爬楼、说话、翘腿、袖带隔着厚衣服，都会让数字偏高十几毫米汞柱。",
            "plan": "早饭后、晚饭前各测一次；先静坐 5 分钟，手臂放在桌上与心脏同高；每次连测 2 遍取平均；连续测 7 天带来门诊。",
            "pitfall": "最常见三种错：袖带绑在毛衣外、测的时候说话、只测一次就当结论。",
        },
        "advice": "在家量血压记住三句话：坐够 5 分钟、手臂平心脏、早晚各一次记下来",
    },
    {
        "topic": "降压药是不是要吃一辈子",
        "theme": "高血压",
        "score": (5, 5, 3, 3),
        "q": ["血压正常了能不能停？", "长期吃会不会伤肾？", "能不能改用保健品？", "药量能自己减吗？"],
        "myth": "血压降下来就是病好了，可以停药",
        "fix": "降压药是控制血压，不是根治高血压。停药后血压多半回到原来的水平，忽高忽低对血管和肾脏的伤害更大。要减量也必须由医生看着血压记录来定。",
        "basis": "门诊常见提问",
        "frame": {
            "open": "「医生，我血压正常了，是不是可以不吃药了？」这是门诊被问得最多的一句。",
            "why": "高血压是长期的血管问题，药物把血压压住，血管才不被高压磨损；一旦撤掉，压力就回来了。",
            "plan": "坚持按时吃药，血压稳定后由医生评估是否能减量；每 3 个月复诊一次，带上家庭血压记录。",
            "pitfall": "自己隔天吃、感觉头晕才吃、用保健品替代，都会让血压坐过山车。",
        },
        "advice": "血压正常是药在起作用，不是病好了，千万别自己停",
    },
    {
        "topic": "一见医生血压就高，是白大衣高血压吗",
        "theme": "高血压",
        "score": (4, 4, 3, 3),
        "q": ["在家正常、到医院就高，算高血压吗？", "要不要吃药？", "怎么判断是不是白大衣高血压？"],
        "myth": "诊室血压高就是高血压，赶紧加药",
        "fix": "诊室高、家里正常，可能是白大衣效应。建议做一次 24 小时动态血压或连续 7 天家庭血压，再决定要不要用药；反过来，诊室正常、家里高（隐匿性高血压）同样需要重视。",
        "basis": "门诊常见提问",
        "frame": {
            "open": "有的人一进诊室血压就窜上去，回家一量又正常，这种情况要不要治？",
            "why": "紧张会让交感神经兴奋、心跳加快、血管收缩，血压短时间升高；但它也可能提示血压调节已经不稳定。",
            "plan": "安排动态血压或家庭血压记录，看 24 小时平均值和夜间血压，再结合心、脑、肾的检查综合判断。",
            "pitfall": "只凭一次诊室血压就长期加药，或者反过来忽视家庭血压升高。",
        },
        "advice": "别只看诊室那一次数字，戴上动态血压计看一天，再决定吃不吃药",
    },
    {
        "topic": "清晨血压高，为什么最危险",
        "theme": "高血压",
        "score": (4, 5, 4, 4),
        "q": ["为什么早上血压特别高？", "醒了就吃药还是吃完早饭再吃？", "早上头晕和血压有关吗？"],
        "myth": "只要白天血压正常就行，早上高一点没关系",
        "fix": "清晨是心梗、脑卒中的高发时段，血压晨峰与事件明显相关。建议起床后 1 小时内、服药前测血压，并把晨峰情况告诉医生，调整服药时间或药物种类。",
        "basis": "指南更新",
        "frame": {
            "open": "很多中风和心梗发生在早上 6 点到 10 点，这个时间段的血压值得单独看。",
            "why": "清晨激素水平升高、交感神经活跃，血压自然上扬；如果药效覆盖不到清晨，血压就会冲高。",
            "plan": "起床后 1 小时内、排尿后、服药前测一次血压，连续记录 1 周；医生据此考虑长效药或睡前服药。",
            "pitfall": "只在下午测血压、把清晨高当作「刚睡醒正常现象」。",
        },
        "advice": "早上起床先量个血压再吃药，连续记一周给医生看",
    },
    {
        "topic": "他汀要吃多久，血脂正常了能停吗",
        "theme": "降脂管理",
        "score": (5, 5, 3, 4),
        "q": ["血脂正常了还要继续吃吗？", "吃几年可以停？", "停药会不会反弹？", "能不能隔天吃？"],
        "myth": "化验单上没有箭头就可以停他汀",
        "fix": "他汀的作用是长期稳定斑块、降低心梗脑梗风险，不只是把数字降下来。冠心病、放过支架、得过脑梗的人通常需要长期服用，停药后血脂会回升、风险也会回升。",
        "basis": "指南更新",
        "frame": {
            "open": "「我血脂都正常了，还吃他汀干嘛？」这个问题值得认真回答。",
            "why": "血管里的斑块像墙上的旧漆，他汀让它变稳定、不容易破裂；数字正常是药物在维持，撤掉就等于撤掉保护。",
            "plan": "按医嘱长期服用，4–6 周复查一次血脂和肝功能，稳定后每 6–12 个月复查。",
            "pitfall": "看到化验单正常就自行停药，或改成隔天吃、减半吃。",
        },
        "advice": "血脂正常是他汀在起作用，别看到箭头消失就停药",
    },
    {
        "topic": "LDL-C 到底要降到多少才够",
        "theme": "降脂管理",
        "score": (4, 5, 4, 4),
        "q": ["我的低密度脂蛋白要降到多少？", "为什么有人要降到 1.4 以下？", "降太低会不会有危险？"],
        "myth": "只要在正常参考范围内就够了",
        "fix": "目标值取决于风险分层：得过心梗、脑梗或放过支架的人属超高危，LDL-C 要低于 1.4 mmol/L，且比原来下降一半以上；风险越高目标越严。化验单上的参考范围是给普通人看的。",
        "basis": "指南更新",
        "frame": {
            "open": "同样是 2.6 的低密度脂蛋白，对健康人是正常，对放过支架的人却偏高。",
            "why": "胆固醇是斑块的主要原料，LDL-C 越低，斑块越不容易长、越不容易破。",
            "plan": "先问医生自己属于哪一档风险，记住自己的目标值，4–6 周复查一次，不达标就联合用药。",
            "pitfall": "只盯着化验单的参考范围，不知道自己要更低。",
        },
        "advice": "放过支架的人，低密度脂蛋白要压到 1.4 以下，不是不超标就行",
    },
    {
        "topic": "吃他汀怕伤肝伤肌肉，怎么办",
        "theme": "降脂管理",
        "score": (5, 4, 3, 4),
        "q": ["他汀会不会把肝吃坏？", "腿酸是不是他汀引起的？", "转氨酶高一点还能不能吃？", "需要定期查什么？"],
        "myth": "他汀伤肝伤肾，能不吃就不吃",
        "fix": "他汀确实可能让转氨酶轻度升高，但多数是无症状的轻度变化，严重肝损伤很少见；肌肉酸痛需要查肌酸激酶判断。真正需要停药的是明显升高或伴症状的情况，且停药后还要换方案，不能一停了之。",
        "basis": "门诊常见提问",
        "frame": {
            "open": "很多人不是不想吃他汀，是怕伤肝，今天把这件事说清楚。",
            "why": "肝脏合成胆固醇，他汀正是作用在肝细胞上，所以转氨酶可能波动；但轻度升高不等于肝损伤。",
            "plan": "服药后 4–6 周查肝功能与肌酸激酶，之后定期复查；出现明显乏力、肌肉酸痛、酱油色小便要及时就诊。",
            "pitfall": "一看转氨酶略高就自行停药，从此不再降脂，风险反而更大。",
        },
        "advice": "吃他汀定期查肝功能和肌酶，有点波动别自己停，让医生判断",
    },
    {
        "topic": "光靠饮食运动，血脂能降多少",
        "theme": "降脂管理",
        "score": (5, 4, 3, 3),
        "q": ["不吃药靠控制饮食行不行？", "吃什么能降血脂？", "血脂高是不是油吃多了？", "瘦人为什么也血脂高？"],
        "myth": "血脂高就是吃油太多，管住嘴就能好",
        "fix": "饮食运动能让 LDL-C 下降约 10%–15%，对多数需要达标的人不够；而且血脂很大一部分由肝脏自己合成，瘦人也会高。生活方式是基础，但不能替代药物。",
        "basis": "门诊常见提问",
        "frame": {
            "open": "有人血脂高就很自责，觉得是自己吃出来的，其实不全是。",
            "why": "胆固醇七成左右由肝脏合成，饮食影响相对有限；遗传、甲状腺功能、体重都会参与。",
            "plan": "少吃动物油、肥肉、油炸食品和甜饮料，多蔬菜全谷物和深海鱼；每周 150 分钟中等强度运动；该用药时用药。",
            "pitfall": "只靠吃素、吃保健品降脂，把该用的药停了。",
        },
        "advice": "管住嘴能降一成多，但该吃的药还得吃，两件事一起做",
    },
    {
        "topic": "放了支架是不是就一劳永逸了",
        "theme": "冠心病",
        "score": (5, 5, 3, 3),
        "q": ["支架能管多少年？", "放了支架还会不会再堵？", "支架术后多久能上班？", "能不能做核磁？"],
        "myth": "放了支架血管就通了，以后可以随便吃",
        "fix": "支架解决的是最窄的那一处，其他血管仍可能进展，支架内也可能再狭窄。术后坚持双联抗血小板、他汀、控制血压血糖血脂，才是长期获益的关键。",
        "basis": "门诊常见提问",
        "frame": {
            "open": "支架不是换个新血管，而是把最危险的那段撑开。",
            "why": "动脉粥样硬化是全身性的，支架只处理了局部；不长斑块要靠药物和生活方式。",
            "plan": "按医嘱服药、定期复查、戒烟、控制三高；术后 1、3、6、12 个月复诊。",
            "pitfall": "术后感觉良好就自行停抗血小板药，这是支架内血栓的高危行为。",
        },
        "advice": "支架是把最窄的地方撑开，药不能停、烟必须戒，才能不再堵",
    },
    {
        "topic": "支架术后为什么必须吃两种抗血小板药",
        "theme": "抗栓",
        "score": (4, 5, 4, 4),
        "q": ["两种抗血小板药要吃多久？", "漏吃一次要不要补？", "牙龈出血要不要停药？", "能不能换成阿司匹林一种？"],
        "myth": "吃一种抗血小板药就够了，两种容易出血",
        "fix": "支架是金属异物，血小板容易在上面聚集形成血栓，双联抗血小板是防止支架内血栓的关键，通常需要 6–12 个月，具体由医生按出血风险决定。自行停药是致命的常见错误。",
        "basis": "指南更新",
        "frame": {
            "open": "支架术后最关键的一件事，不是复查造影，而是别自己停抗血小板药。",
            "why": "金属支架表面会激活血小板，双联用药从两条通路同时抑制，才能把血栓风险压到最低。",
            "plan": "固定时间服药，设手机提醒；出现黑便、呕血、明显皮下出血及时就诊；任何停药由心内科医生决定。",
            "pitfall": "因为拔牙、胃不舒服或「感觉好了」自行停掉其中一种。",
        },
        "advice": "支架术后的两种抗血小板药，停不停要问心内科，千万别自己决定",
    },
    {
        "topic": "房颤为什么一定要吃抗凝药",
        "theme": "房颤",
        "score": (5, 5, 4, 4),
        "q": ["房颤不是心慌吗，为什么要吃抗凝？", "抗凝药会不会脑出血？", "心跳正常了还要吃吗？", "吃抗凝药能喝酒吗？"],
        "myth": "心慌控制住了，就不用吃抗凝药了",
        "fix": "房颤最大的危险不是心慌，而是心房里的血栓脱落导致脑卒中。抗凝药防的是中风，与心跳是否整齐无关；是否需要抗凝由卒中风险评分决定，而不是症状。",
        "basis": "指南更新",
        "frame": {
            "open": "房颤病人最该防的不是心慌，是中风。",
            "why": "心房不规律收缩，血液在心耳里打转容易形成血栓，一旦脱落随血流到脑就是脑梗。",
            "plan": "按评分决定是否抗凝；规律服药、定期查肾功能和血常规；避免自行加用止痛药和活血中药。",
            "pitfall": "做了消融、心跳恢复就停抗凝；或者怕出血干脆不吃。",
        },
        "advice": "房颤吃抗凝药是防中风，不是治心慌，心跳整齐了也别自己停",
    },
    {
        "topic": "心衰在家怎么吃盐、怎么称体重",
        "theme": "心衰",
        "score": (5, 5, 3, 4),
        "q": ["心衰一天能吃多少盐？", "为什么要每天称体重？", "体重涨多少要就诊？", "水要不要少喝？"],
        "myth": "心衰就是心脏弱，多补营养多喝汤水才好",
        "fix": "心衰最怕容量负荷过重。建议每天盐不超过 5 克，避免腌制品和汤汤水水；每天晨起排尿后、早饭前称体重并记录，3 天内增加 2 公斤要及时联系医生。",
        "basis": "门诊常见提问",
        "frame": {
            "open": "心衰病人家里最该备的不是补品，是一台体重秤。",
            "why": "心脏泵血能力下降，盐和水多了就会淤在肺和腿上；体重是最早、最便宜的预警信号。",
            "plan": "低盐饮食、每天固定时间称重记录、按医嘱用利尿剂、出现气短加重或下肢水肿及时就诊。",
            "pitfall": "喝老火汤补身体、体重涨了以为是长胖、自行加利尿剂。",
        },
        "advice": "心衰在家两件事：盐要少、体重每天称，三天涨两公斤就来医院",
    },
    {
        "topic": "低盐饮食到底怎么减才做得到",
        "theme": "生活方式",
        "score": (5, 4, 2, 3),
        "q": ["不放盐是不是就行？", "酱油、蚝油算盐吗？", "外面吃饭怎么控制？", "低钠盐能不能用？"],
        "myth": "做菜少放盐就是低盐饮食",
        "fix": "盐的大头常藏在酱油、蚝油、腌菜、加工肉和外卖里。用限盐勺、出锅前放盐、用醋和香料提味，少吃腌制品和加工食品，才能把每日盐降到 5 克左右。",
        "basis": "公众热点",
        "frame": {
            "open": "很多人说自己吃得很淡，一算盐还是超标一倍。",
            "why": "钠不只来自食盐，酱油、味精、腌制品、面包、火腿里都有，看不见的盐最难防。",
            "plan": "家里放 2 克限盐勺，一天不超过 3 勺；少喝汤、少吃咸菜腊肉；买包装食品看营养成分表的钠含量。",
            "pitfall": "只减炒菜的盐，却天天吃咸菜、喝汤、蘸酱。",
        },
        "advice": "减盐不是不放盐，是把酱油腌菜汤这些隐形盐一起减掉",
    },
    {
        "topic": "心梗之后还能不能运动",
        "theme": "生活方式",
        "score": (4, 5, 3, 3),
        "q": ["放了支架多久能运动？", "能不能跑步、爬山？", "运动时胸闷怎么办？", "性生活受不受影响？"],
        "myth": "心脏有病就得静养，动多了会出事",
        "fix": "稳定期的心脏康复运动能降低再发风险。一般出院后 1–2 周开始低强度步行，逐步增加到每周 150 分钟中等强度；出现胸痛、明显气短、头晕要立即停止并就医。",
        "basis": "指南更新",
        "frame": {
            "open": "心梗后不是越静越好，关键是怎么动。",
            "why": "规律运动能改善血管内皮功能、控制体重和血压，但强度过猛会增加心脏负担。",
            "plan": "从每天 10 分钟慢走开始，每周增加 5 分钟；以「能说话但不能唱歌」的强度为宜；有条件参加心脏康复门诊。",
            "pitfall": "刚出院就去爬山、举重、憋气用力，或者干脆一直躺着不动。",
        },
        "advice": "心梗后慢慢走起来，走到能说话不能唱歌的强度就对了",
    },
    {
        "topic": "漏服抗血小板药或抗凝药怎么办",
        "theme": "抗栓",
        "score": (4, 4, 4, 5),
        "q": ["早上忘吃药，中午想起来要不要补？", "漏吃一次会不会堵？", "两次一起吃行不行？", "怎么避免忘记？"],
        "myth": "漏了就下次吃双份补回来",
        "fix": "漏服后是否补服要看距下次服药的时间：通常接近下次服药时间就跳过，绝不要双倍补服。抗凝药双倍剂量会明显增加出血风险，抗血小板药也一样。",
        "basis": "门诊常见提问",
        "frame": {
            "open": "漏吃药是每个人都会遇到的事，处理方式比漏服本身更重要。",
            "why": "药物在体内有固定浓度，双倍补服会让浓度突然冲高，出血风险上升。",
            "plan": "用分药盒加手机闹钟；漏服时看说明书或联系医生，一般接近下次时间就跳过；把漏服情况记录下来复诊时说明。",
            "pitfall": "想起来就把两次药一起吃掉，这是最危险的做法。",
        },
        "advice": "漏了一顿别补双份，接近下次吃药时间就跳过，记下来告诉医生",
    },
    {
        "topic": "心衰病人水该怎么喝",
        "theme": "心衰",
        "score": (4, 4, 3, 4),
        "q": ["一天能喝多少水？", "口渴怎么办？", "喝粥喝汤算不算水？", "尿少是不是要加利尿药？"],
        "myth": "多喝水排毒，心衰也要多喝",
        "fix": "心衰病人往往需要适度限水，急性期或反复水肿者每日液体常在 1500–2000 毫升以内，具体由医生按体重、尿量和肾功能决定；粥、汤、水果都算液体，不能只算白开水。",
        "basis": "指南更新",
        "frame": {
            "open": "心衰病人问得最多的两个问题：盐吃多少、水喝多少。",
            "why": "心脏泵不动时，多余的水会淤在肺里、腿上，出现气短和水肿。",
            "plan": "记录每天饮水量和尿量，按医生给的限量执行；口渴时含冰块、漱口、嚼无糖口香糖缓解。",
            "pitfall": "只算白开水，忽略汤、粥、水果和输液；或者尿少就自己加利尿药。",
        },
        "advice": "心衰喝水要按医生给的量，汤粥水果都算在内，尿少先联系医生",
    },
]


def write_patient(date_str):
    d = dt.date.fromisoformat(date_str)
    base = d.toordinal()
    picks = [PATIENT_BANK[base % len(PATIENT_BANK)]]
    for k in range(1, len(PATIENT_BANK)):
        cand = PATIENT_BANK[(base + k) % len(PATIENT_BANK)]
        if cand["theme"] != picks[0]["theme"]:
            picks.append(cand)
            break
    lines = [
        f"# 🩺 患者科普 · 每日选题库 · {date_str}",
        "",
        "> 每日 2 个选题 ｜ 高血压、降脂优先，覆盖冠心病 / 房颤 / 心衰 / 抗栓 / 生活方式 ｜ 可直接对患者口述",
        "",
    ]
    for i, it in enumerate(picks):
        total = sum(it["score"])
        lines.append(f"## 选题 {i + 1} · {it['theme']} ｜ {it['topic']}")
        lines.append("")
        lines.append(f"- 选题标题：{it['topic']}")
        lines.append(f"- 主题分类：{it['theme']}")
        lines.append(f"- 价值评分：大众关注度 {it['score'][0]} · 临床价值 {it['score'][1]} · "
                     f"讲解难度 {it['score'][2]} · 新颖度 {it['score'][3]}（合计 {total}/20）")
        lines.append("- 患者高频疑问：")
        for q in it["q"]:
            lines.append(f"  - {q}")
        lines.append(f"- 典型错误认知：{it['myth']}")
        lines.append(f"- 纠正：{it['fix']}")
        lines.append(f"- 热度依据：{it['basis']}")
        lines.append("- 3分钟讲解框架：")
        lines.append(f"  - 开场引入：{it['frame']['open']}")
        lines.append(f"  - 通俗原理：{it['frame']['why']}")
        lines.append(f"  - 管理方案：{it['frame']['plan']}")
        lines.append(f"  - 误区提醒：{it['frame']['pitfall']}")
        lines.append(f"- 通俗建议标题：{it['advice']}")
        lines.append(f"- 科普ID：{date_str}-{i + 1}")
        lines.append("- 状态：已用 / 备选 / 加入收藏")
        lines.append("")
    return "\n".join(lines)


def write_english(date_str):
    d = dt.date.fromisoformat(date_str)
    base = d.toordinal()
    terms = [EM_TERMS[(base + i) % len(EM_TERMS)] for i in range(5)]
    phrases = [EM_PHRASES[(base + i) % len(EM_PHRASES)] for i in range(3)]
    lines = [f"# 英语学习 · {date_str}", "", "## 心内科口语 3 句", ""]
    for en, zh in [CLINICAL_LINES[(base + i) % len(CLINICAL_LINES)] for i in range(3)]:
        lines.append(f"- **{en}**")
        lines.append(f"  - {zh}")
    lines.append("")

    lines += ["## 心内术语 5 个", ""]
    for en, zh, ex in terms:
        lines.append(f"- **{en}**：{zh}")
        lines.append(f"  - 例句：{ex}")
    lines.append("")

    lines += ["## 今日演讲（TED）", ""]
    ted = rss_items("https://feeds.feedburner.com/TEDTalks_audio", size=6)
    if ted:
        one = ted[base % len(ted)]
        lines.append(f"**{one['title']}**")
        lines.append("")
        if one["dur"]:
            lines.append(f"- 时长：{one['dur']}")
        if one["desc"]:
            lines.append(one["desc"][:320])
            lines.append("")
        if one["link"]:
            lines.append(f"[听原声]({one['link']})")
    else:
        lines.append("今日暂无匹配。")

    lines += ["", "## 今日晨读（BBC 6 Minute English）", ""]
    six = rss_items("https://podcasts.files.bbci.co.uk/p02pc9tn.rss", size=1)
    if six:
        one = six[0]
        lines.append(f"**{one['title']}**")
        lines.append("")
        if one["desc"]:
            lines.append(one["desc"][:300])
            lines.append("")
        if one["link"]:
            lines.append(f"[听原声]({one['link']})")
    else:
        lines.append("今日暂无匹配。")

    lines += ["", "## 今日外刊（The Guardian）", ""]
    gd = rss_items("https://www.theguardian.com/world/rss", size=6)
    if gd:
        one = gd[base % len(gd)]
        lines.append(f"**{one['title']}**")
        lines.append("")
        if one["desc"]:
            lines.append(one["desc"][:300])
            lines.append("")
        if one["link"]:
            lines.append(f"[读原文]({one['link']})")
    else:
        lines.append("今日暂无匹配。")

    lines += ["", "## 日常短语 3 个", ""]
    for en, zh in phrases:
        lines.append(f"- **{en}**")
        lines.append(f"  - {zh}")
    lines += ["", "> 勾选「英语打卡」表示今天已过一遍。"]
    return "\n".join(lines)


def rss_items(url, size=12):
    try:
        txt = _get_text(url)
        items = re.findall(r"<item>(.*?)</item>", txt, re.S)
        out = []
        for it in items:
            t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it, re.S)
            l = re.search(r"<link>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</link>", it, re.S)
            d = re.search(r"<description>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</description>", it, re.S)
            if not t:
                continue
            desc = re.sub(r"<[^>]+>", " ", html.unescape(d.group(1))) if d else ""
            desc = re.sub(r"\s+", " ", desc).strip()
            dur = re.search(r"<itunes:duration>(.*?)</itunes:duration>", it, re.S)
            out.append({
                "title": md_escape(t.group(1)),
                "link": l.group(1).strip() if l else "",
                "desc": md_escape(desc),
                "dur": dur.group(1).strip() if dur else "",
            })
            if len(out) >= size:
                break
        return out
    except Exception:
        return []


def write_toutiao(date_str):
    lines = [f"# 国内外资讯 · {date_str}", "",
             "> 来源：中国新闻网 国内即时 ｜ 东方财富 国际新闻", ""]
    dom = rss_items("https://www.chinanews.com.cn/rss/scroll-news.xml", size=6)
    wld = [{"title": md_escape(n.get("title", "")), "link": n.get("uniqueUrl", "")}
           for n in eastmoney_news(column=351, size=6) if n.get("title")]
    if not dom and not wld:
        lines.append("今日暂无匹配。")
        return "\n".join(lines)
    n = 0
    for tag, group in (("国内", dom[:4]), ("国际", wld[:4])):
        if not group:
            continue
        lines.append(f"## {tag}")
        lines.append("")
        for it in group:
            n += 1
            line = f"- [{it['title']}]({it['link']})" if it["link"] else f"- {it['title']}"
            lines.append(line + " （待 AI 一句话）")
        lines.append("")
    if n == 0:
        lines.append("今日暂无匹配。")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="all",
                    choices=["all", "clinical", "research", "radar", "study", "patient", "finance", "english", "toutiao"])
    ap.add_argument("--date", default=dt.date.today().isoformat())
    args = ap.parse_args()

    os.makedirs(PUSH_DIR, exist_ok=True)
    date_str = args.date

    jobs = {
        "clinical": (write_clinical, "心内科最新资讯", "临床"),
        "research": (write_research, "四篇课题相关文献", "科研"),
        "radar": (write_radar, "每日文献雷达", "雷达"),
        "study": (write_study, "心内科每日学习", "学习"),
        "patient": (write_patient, "患者科普选题库", "科普"),
        "finance": (write_finance, "医药投资向金融简讯", "金融"),
        "english": (write_english, "英语学习打卡", "英语"),
        "toutiao": (write_toutiao, "国内外资讯", "资讯"),
    }
    keys = list(jobs) if args.module == "all" else [args.module]

    ok, fail = [], []
    for key in keys:
        fn_builder, title, _ = jobs[key]
        fn = f"{date_str}_{key}.md"
        path = os.path.join(PUSH_DIR, fn)
        try:
            text = fn_builder(date_str)
            if not text or not text.strip():
                raise RuntimeError("生成内容为空")
            ok.append(key)
        except Exception as e:  # 单模块失败不影响其他模块
            msg = f"{type(e).__name__}: {e}"
            fail.append({"module": key, "error": msg})
            text = (f"# {title} · {date_str}\n\n"
                    f"> 今日获取失败：{msg}\n>\n"
                    f"> 可在工作台文献卡片点「🔄 刷新最新文献」重新拉取，或稍后重跑脚本。\n")
            print("FAILED", key, msg)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        update_index(date_str, key, fn, title)
        print("written", fn)

    log = {
        "date": date_str,
        "at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ok": ok,
        "failed": fail,
    }
    with open(os.path.join(PUSH_DIR, "_fetch_log.json"), "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)

    hist_path = os.path.join(PUSH_DIR, "_fetch_history.json")
    hist = []
    if os.path.exists(hist_path):
        try:
            with open(hist_path, encoding="utf-8") as f:
                hist = json.load(f)
        except Exception:
            hist = []
    hist = [h for h in hist if h.get("date") != date_str]
    hist.append(log)
    hist.sort(key=lambda h: h.get("date", ""), reverse=True)
    with open(hist_path, "w", encoding="utf-8") as f:
        json.dump(hist[:30], f, ensure_ascii=False, indent=2)

    print(f"done ok={len(ok)} failed={len(fail)}")
    if fail:
        print("failed modules:", ", ".join(x["module"] for x in fail))


if __name__ == "__main__":
    main()
