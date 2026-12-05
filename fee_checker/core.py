# -*- coding: utf-8 -*-
"""群收款截图识别与核对 —— 核心逻辑（不依赖界面，可单独测试）。

流程：截图 -> OCR 文本框 -> 按 y 坐标聚行 -> 行内配对「姓名 + 金额」
     -> 多张截图去重合并 -> 与班级名单模糊匹配 -> 状态核验 -> 导出。
"""
import csv
import os
import re
import statistics
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 数据结构

@dataclass
class PaymentRecord:
    """从截图中识别出的一条交费记录（可在界面中人工修正）。"""
    name: str = ""
    amount: float = 0.0
    source: str = ""          # 来源图片文件名
    uncertain: bool = False   # 识别存疑，建议人工确认


@dataclass
class RosterEntry:
    """名单中的一名学生/家长。expected 为 None 时使用统一默认金额。"""
    name: str = ""
    expected: float | None = None


@dataclass
class CompareRow:
    name: str = ""
    expected: float | None = None
    paid: float = 0.0
    status: str = ""          # 已足额 / 未足额 / 未交 / 名单外 / 未识别姓名 / 未设应交
    detail: str = ""          # 付款明细或匹配说明
    uncertain: bool = False

    @property
    def diff(self) -> float | None:
        if self.expected is None:
            return None
        return round(self.expected - self.paid, 2)


# ---------------------------------------------------------------- 文本工具

# 干扰文字：标题、按钮、状态栏等（作为子串命中即视为非姓名）
KEYWORDS = (
    "收款", "转账", "支付", "退款", "退回", "微信", "零钱", "钱包",
    "全部", "时间", "待收", "已收", "已存入", "发起", "群主", "群聊",
    "群成员", "备注", "查看", "更多", "统计", "保存", "图片", "说明",
    "预计", "金额小计", "合计", "截至", "截止", "通知", "首页", "我的",
)

# 金额：要求 ¥ 前缀 / 小数 / 元 结尾 三者之一，避免把日期、编号当成金额
_MONEY = re.compile(
    r"[¥￥]\s*([0-9][0-9,，]*(?:\.[0-9]{1,2})?)"
    r"|([0-9][0-9,，]*\.[0-9]{1,2})\s*元?"
    r"|([0-9][0-9,，]*)\s*元"
)
# 完整金额片段（含货币符号），用于从文本中剔除金额后提取姓名
_MONEY_FULL = re.compile(
    r"[¥￥]?\s*[0-9][0-9,，]*(?:\.[0-9]{1,2})?\s*元?"
)
_DATE = re.compile(r"^\s*[0-9]{4}\s*[-/.年]\s*[0-9]{1,2}")
_TIME = re.compile(r"^\s*[0-9]{1,2}:[0-9]{2}")
_CJK_RUN = re.compile(r"[\u4e00-\u9fa5]{2,5}")


def _to_float(num: str) -> float:
    return float(num.replace(",", "").replace("，", ""))


def extract_amount(text: str) -> float | None:
    """从一段文本中提取金额；识别不出返回 None。

    有效金额形态：¥200.00 / 200.00 元 / 1,280.50 / 200元
    （裸整数如 200、2026 视为编号或日期，不当作金额）
    """
    t = text.strip()
    if _DATE.match(t) or _TIME.match(t):
        return None
    m = _MONEY.search(t)
    if not m:
        return None
    num = m.group(1) or m.group(2) or m.group(3)
    try:
        return round(_to_float(num), 2)
    except ValueError:
        return None


def extract_name(text: str) -> str | None:
    """从文本中提取 2~5 字中文姓名；命中干扰词返回 None。"""
    t = _MONEY_FULL.sub(" ", text)          # 先剔除金额片段
    t = re.sub(r"[0-9:：.\-/年月日时秒分（）()#№ ]+", " ", t)
    for m in _CJK_RUN.finditer(t):
        name = m.group(0)
        if not any(k in name for k in KEYWORDS):
            return name
    return None


def is_noise_row(text: str) -> bool:
    """整行都是界面装饰文字（标题/按钮/日期）时返回 True。"""
    t = text.strip()
    if extract_amount(t) is not None:
        return False                        # 带金额的行不算噪声
    if _DATE.match(t) or _TIME.match(t):
        return True
    return any(k in t for k in KEYWORDS)


# ---------------------------------------------------------------- OCR

def get_ocr_engine():
    """加载 RapidOCR（纯 CPU、离线）。首次调用会初始化模型。"""
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def ocr_image(engine, image_path: str):
    """跑 OCR，返回文本框列表 [(cx, cy, h, text, score), ...]。"""
    result, _ = engine(image_path)
    items = []
    if not result:
        return items
    for box, text, score in result:
        if score is not None and score < 0.45:
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append((
            sum(xs) / 4.0,
            sum(ys) / 4.0,
            max(ys) - min(ys),
            text.strip(),
            score,
        ))
    return items


# ---------------------------------------------------------------- 行解析

def _group_rows(items):
    """按 y 坐标把文本框聚成行（同一行的 y 接近）。"""
    if not items:
        return []
    med_h = statistics.median([it[2] for it in items]) or 16.0
    items = sorted(items, key=lambda it: it[1])
    rows, cur, last_cy = [], [], None
    for it in items:
        if last_cy is None or abs(it[1] - last_cy) <= med_h * 0.8:
            cur.append(it)
            last_cy = it[1]
        else:
            rows.append(cur)
            cur, last_cy = [it], it[1]
    if cur:
        rows.append(cur)
    return [sorted(r, key=lambda it: it[0]) for r in rows]


def parse_screenshot(items, source: str = "") -> list[PaymentRecord]:
    """把一张图的 OCR 结果解析为交费记录列表。"""
    records = []
    for row in _group_rows(items):
        texts = [it[3] for it in row]
        if all(is_noise_row(t) for t in texts):
            continue

        # 取最靠右的金额作为本行金额
        amount, amount_cx = None, None
        for it in row:
            a = extract_amount(it[3])
            if a is not None:
                amount, amount_cx = a, it[0]

        # 姓名候选：无金额文本里最靠左的中文短词
        name = None
        for it in row:
            if extract_amount(it[3]) is not None and amount_cx == it[0]:
                continue
            n = extract_name(it[3])
            if n:
                name = n
                break

        # 金额和姓名挤在同一文本框的情况，如 "张三¥200.00"
        if name is None:
            for t in texts:
                n = extract_name(t)
                if n:
                    name = n
                    break

        if amount is None:
            continue                        # 没金额的行（纯姓名等）跳过
        records.append(PaymentRecord(
            name=name or "",
            amount=amount,
            source=os.path.basename(source),
            uncertain=name is None,
        ))
    return records


def recognize_file(engine, path: str) -> list[PaymentRecord]:
    return parse_screenshot(ocr_image(engine, path), source=path)


# ---------------------------------------------------------------- 去重合并

@dataclass
class MergedPayment:
    name: str
    paid: float
    detail: str = ""
    uncertain: bool = False


def merge_records(records: list[PaymentRecord]) -> list[MergedPayment]:
    """同一人多条记录合并。

    规则：金额全部相同 -> 只计一次（大概率是重复截图，但标存疑让人确认）；
    金额不同 -> 求和（分几次交），同样标存疑。识别不出姓名的记录各自单列。
    """
    groups: dict[str, list[PaymentRecord]] = {}
    order: list[str] = []
    for r in records:
        key = r.name if r.name else "(未识别姓名)"
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)

    merged = []
    for key in order:
        rs = groups[key]
        amounts = [round(r.amount, 2) for r in rs]
        if key == "(未识别姓名)":
            # 每条单独列出，等人工补姓名
            for r in rs:
                merged.append(MergedPayment(
                    name="", paid=r.amount,
                    detail=f"来自 {r.source}，姓名需人工填写",
                    uncertain=True,
                ))
            continue
        if len(set(amounts)) == 1:
            if len(rs) == 1:
                merged.append(MergedPayment(name=key, paid=amounts[0],
                                            detail="1 笔"))
            else:
                merged.append(MergedPayment(
                    name=key, paid=amounts[0],
                    detail=f"{len(rs)} 条记录金额相同，已按 1 笔计（请确认是否重复截图）",
                    uncertain=True,
                ))
        else:
            merged.append(MergedPayment(
                name=key, paid=round(sum(amounts), 2),
                detail="分多笔: " + " + ".join(f"{a:g}" for a in amounts),
                uncertain=True,
            ))
    return merged


# ---------------------------------------------------------------- 名单

def _looks_cjk(s: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fa5]", s))


def _num(s: str) -> float | None:
    s = s.strip().replace("¥", "").replace("￥", "").replace("元", "")
    s = s.replace(",", "").replace("，", "")
    try:
        return float(s)
    except ValueError:
        return None


def parse_roster_lines(lines: list[str]) -> list[RosterEntry]:
    """解析粘贴的名单文本。每行支持：姓名 / 姓名 金额 / 序号 姓名 金额。"""
    entries = []
    for raw in lines:
        line = raw.strip().strip("\t ,、，")
        if not line or line.startswith("#"):
            continue
        tokens = [t for t in re.split(r"[\s\t,，、;；]+", line) if t]
        name, amount = None, None
        for tok in tokens:
            n = extract_name(tok) if _looks_cjk(tok) else None
            if n and not name:
                name = n
        for i, tok in enumerate(reversed(tokens)):
            idx = len(tokens) - 1 - i
            if idx == 0 and re.fullmatch(r"[0-9]{1,3}", tok):
                continue                        # 行首序号不当金额
            v = _num(tok)
            if v is not None and not _DATE.match(tok) and not _TIME.match(tok):
                amount = v
                break
        if name:
            entries.append(RosterEntry(name=name, expected=amount))
    return entries


def load_roster_file(path: str) -> tuple[list[RosterEntry], str]:
    """从 xlsx / csv / txt 读取名单，自动定位姓名列和金额列。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        rows = _read_xlsx(path)
    elif ext == ".csv":
        rows = _read_csv(path)
    else:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            rows = [line.rstrip("\n") for line in f]
        return parse_roster_lines(rows), "文本"

    if not rows:
        return [], "表格为空"
    header = rows[0] if any(isinstance(c, str) for c in rows[0]) else None
    body = rows[1:] if header else rows

    # 自动识别列：金额列优先按表头关键词，否则找数值列；姓名列找中文最多的列
    amount_col, name_col = None, None
    if header:
        for i, c in enumerate(header):
            c = str(c) if c is not None else ""
            if amount_col is None and any(k in c for k in ("金额", "应交", "费用", "钱")):
                amount_col = i
            if name_col is None and any(k in c for k in ("姓名", "名字", "家长", "学生")):
                name_col = i
    if name_col is None:
        best, best_cnt = None, -1
        for i in range(len(rows[0])):
            cnt = sum(1 for r in body if i < len(r) and r[i] and _looks_cjk(str(r[i])))
            if cnt > best_cnt:
                best, best_cnt = i, cnt
        name_col = best
    if amount_col is None:
        for i in range(len(rows[0])):
            if i == name_col:
                continue
            vals = [r[i] for r in body if i < len(r) and r[i] not in (None, "")]
            if vals and sum(1 for v in vals if _num(str(v)) is not None) >= len(vals) * 0.8:
                amount_col = i
                break

    entries = []
    for r in body:
        if name_col is None or name_col >= len(r):
            continue
        raw_name = r[name_col]
        if raw_name in (None, ""):
            continue
        name = extract_name(str(raw_name)) or str(raw_name).strip()
        if not name or any(k in name for k in KEYWORDS):
            continue
        expected = None
        if amount_col is not None and amount_col < len(r) and r[amount_col] not in (None, ""):
            expected = _num(str(r[amount_col]))
        entries.append(RosterEntry(name=name, expected=expected))
    kind = "Excel" if ext != ".csv" else "CSV"
    return entries, kind


def _read_xlsx(path: str):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = []
    for row in ws.iter_rows(values_only=True):
        rows.append(list(row))
        if len(rows) > 5000:
            break
    wb.close()
    return rows


def _read_csv(path: str):
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                return [row for row in csv.reader(f)]
        except UnicodeDecodeError:
            continue
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return [row for row in csv.reader(f)]


# ---------------------------------------------------------------- 对比核验

def compare(merged: list[MergedPayment], roster: list[RosterEntry],
            default_amount: float | None = None,
            fuzz_threshold: int = 63) -> tuple[list[CompareRow], str]:
    """名单 × 实收 对照。返回 (逐人结果, 汇总一句话)。"""
    from rapidfuzz import process, fuzz

    pay_by_name: dict[str, MergedPayment] = {}
    used = set()
    matched_idx: set[int] = set()
    roster_names = [r.name for r in roster]

    for idx, m in enumerate(merged):
        if not m.name:
            continue                            # 未识别姓名的在末尾单独列出
        match = m.name if m.name in roster_names else None
        note = ""
        if match is None and roster_names:
            hits = process.extract(m.name, roster_names, scorer=fuzz.ratio, limit=2)
            top = hits[0]
            tie = len(hits) > 1 and hits[1][1] >= top[1] - 0.5
            if top[1] >= fuzz_threshold and not tie:
                match, note = top[0], f"识别名「{m.name}」≈「{top[0]}」({top[1]:.0f}分)"
            elif top[1] >= fuzz_threshold and tie:
                note = (f"识别名「{m.name}」同时接近「{hits[0][0]}」和「{hits[1][0]}」，"
                        "暂不自动匹配，请人工确认")
        if match:
            matched_idx.add(idx)
            used.add(match)
        key = match or m.name
        if key in pay_by_name:
            prev = pay_by_name[key]
            prev.paid = round(prev.paid + m.paid, 2)
            prev.uncertain = True
            prev.detail = (prev.detail + " | " if prev.detail else "") + \
                f"{m.detail}（注意：可能与同名者混淆，请人工确认）"
        else:
            pay_by_name[key] = MergedPayment(
                name=key, paid=m.paid, detail=note or m.detail,
                uncertain=m.uncertain,
            )

    rows: list[CompareRow] = []
    for entry in roster:
        expected = entry.expected if entry.expected is not None else default_amount
        paid_m = pay_by_name.get(entry.name)
        paid = paid_m.paid if paid_m else 0.0
        detail = paid_m.detail if paid_m else "未见交费记录"
        uncertain = paid_m.uncertain if paid_m else False
        if expected is None:
            status = "未设应交" if paid > 0 else "未交"
        elif paid + 0.005 >= expected:
            status = "已足额"
        elif paid > 0:
            status = "未足额"
        else:
            status = "未交"
        rows.append(CompareRow(name=entry.name, expected=expected, paid=round(paid, 2),
                               status=status, detail=detail, uncertain=uncertain))

    for i, m in enumerate(merged):
        if i in matched_idx:
            continue                            # 已并入名单中某人
        if not m.name:
            rows.append(CompareRow(name="", expected=None, paid=m.paid,
                                   status="未识别姓名", detail=m.detail, uncertain=True))
            continue
        if not any(r.name == m.name for r in rows):
            rows.append(CompareRow(name=m.name, expected=None, paid=m.paid,
                                   status="名单外",
                                   detail=m.detail, uncertain=True))

    n_ok = sum(1 for r in rows if r.status == "已足额")
    n_part = sum(1 for r in rows if r.status == "未足额")
    n_none = sum(1 for r in rows if r.status == "未交")
    n_extra = sum(1 for r in rows if r.status in ("名单外", "未识别姓名"))
    lack = round(sum(r.diff for r in rows if r.diff and r.diff > 0), 2)
    total_expected = round(sum(r.expected for r in rows if r.expected is not None), 2)
    total_paid = round(sum(r.paid for r in rows), 2)
    summary = (f"应交 {total_expected:g} 元 / 实收 {total_paid:g} 元 ｜ "
               f"已足额 {n_ok} · 未足额 {n_part} · 未交 {n_none} · 名单外 {n_extra}"
               + (f" ｜ 尚缺 {lack:g} 元" if lack > 0 else ""))
    return rows, summary


# ---------------------------------------------------------------- 导出

_STATUS_FILL = {
    "已足额": "C6EFCE", "未足额": "FFEB9C", "未交": "FFC7CE",
    "名单外": "D9D2E9", "未识别姓名": "D9D2E9", "未设应交": "DDDDDD",
}


def export_xlsx(rows: list[CompareRow], summary: str, path: str) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = "对账结果"
    head = ["姓名", "应交(元)", "实交(元)", "差额(元)", "状态", "说明"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append([r.name, r.expected, r.paid, r.diff, r.status, r.detail])
        cell = ws.cell(row=ws.max_row, column=5)
        fill = _STATUS_FILL.get(r.status)
        if fill:
            cell.fill = PatternFill("solid", start_color=fill)
        if r.uncertain:
            ws.cell(row=ws.max_row, column=6).font = Font(color="9C6500")
    ws.append([])
    ws.append([summary])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True, color="4B3FE3")
    for col, w in zip("ABCDEF", (14, 10, 10, 10, 10, 46)):
        ws.column_dimensions[col].width = w
    wb.save(path)


def export_csv(rows: list[CompareRow], summary: str, path: str) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["姓名", "应交(元)", "实交(元)", "差额(元)", "状态", "说明"])
        for r in rows:
            w.writerow([r.name, r.expected, r.paid, r.diff, r.status, r.detail])
        w.writerow([])
        w.writerow([summary])
