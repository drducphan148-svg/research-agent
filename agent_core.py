#!/usr/bin/env python3
"""
Agent core — prompt engine, LLM integration, PubMed search.
Hỗ trợ OpenAI, Anthropic, và fallback template (không cần API key).
"""
import os, json, re, logging
from datetime import datetime, timezone

import requests

log = logging.getLogger(__name__)

# ── AI Provider Config ─────────────────────────────
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY', '')
ANTHROPIC_API_KEY = os.environ.get('ANTHROPIC_API_KEY', '')
AI_PROVIDER = os.environ.get('AI_PROVIDER', 'openai')  # openai | anthropic | fallback
AI_MODEL = os.environ.get('AI_MODEL', 'gpt-4o-mini')


# ══════════════════════════════════════════════════════
#  PUBMED / EUROPE PMC SEARCH
# ══════════════════════════════════════════════════════
def search_pubmed(query, max_results=10):
    """
    Search Europe PMC (free, no API key needed).
    Returns list of dicts: pmid, title, authors, journal, year, doi, abstract.
    """
    url = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'
    params = {
        'query': query,
        'resultType': 'core',
        'pageSize': max_results,
        'format': 'json',
    }
    try:
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        results = data.get('resultList', {}).get('result', [])
        articles = []
        for r in results:
            articles.append({
                'pmid': r.get('pmid', ''),
                'pmcid': r.get('pmcid', ''),
                'title': r.get('title', ''),
                'authors': ', '.join(
                    a.get('fullName', '') for a in (r.get('authorList', {}) or {}).get('author', [])[:5]
                ),
                'journal': r.get('journalTitle', '') or r.get('bookOrReportDetails', {}).get('publisher', ''),
                'year': (r.get('firstPublicationDate', '') or '')[:4],
                'doi': r.get('doi', ''),
                'abstract': r.get('abstractText', ''),
            })
        return articles
    except Exception as e:
        log.warning(f"PubMed search error: {e}")
        return []


def search_publisher_rss(keyword, max_results=5):
    """Simple RSS-based search for recent Vietnam-friendly articles."""
    # Reuse Europe PMC instead for simplicity
    return search_pubmed(keyword, max_results)


# ══════════════════════════════════════════════════════
#  LLM CALL
# ══════════════════════════════════════════════════════
def call_llm(system_prompt, user_prompt, temperature=0.3, max_tokens=4096):
    """Call configured LLM provider. Returns text or error message."""
    if AI_PROVIDER == 'openai' and OPENAI_API_KEY:
        return _call_openai(system_prompt, user_prompt, temperature, max_tokens)
    elif AI_PROVIDER == 'anthropic' and ANTHROPIC_API_KEY:
        return _call_anthropic(system_prompt, user_prompt, temperature, max_tokens)
    else:
        return None  # fallback to template


def _call_openai(system_prompt, user_prompt, temperature, max_tokens):
    try:
        resp = requests.post(
            'https://api.openai.com/v1/chat/completions',
            headers={
                'Authorization': f'Bearer {OPENAI_API_KEY}',
                'Content-Type': 'application/json',
            },
            json={
                'model': AI_MODEL,
                'messages': [
                    {'role': 'system', 'content': system_prompt},
                    {'role': 'user', 'content': user_prompt},
                ],
                'temperature': temperature,
                'max_tokens': max_tokens,
            },
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()['choices'][0]['message']['content']
    except Exception as e:
        log.warning(f"OpenAI error: {e}")
        return None


def _call_anthropic(system_prompt, user_prompt, temperature, max_tokens):
    try:
        resp = requests.post(
            'https://api.anthropic.com/v1/messages',
            headers={
                'x-api-key': ANTHROPIC_API_KEY,
                'anthropic-version': '2023-06-01',
                'Content-Type': 'application/json',
            },
            json={
                'model': 'claude-sonnet-4-20250514',
                'max_tokens': max_tokens,
                'temperature': temperature,
                'system': system_prompt,
                'messages': [{'role': 'user', 'content': user_prompt}],
            },
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()['content'][0]['text']
    except Exception as e:
        log.warning(f"Anthropic error: {e}")
        return None


# ══════════════════════════════════════════════════════
#  PROMPT TEMPLATES
# ══════════════════════════════════════════════════════

RESEARCH_TYPES_VI = {
    'cross_sectional': 'Mô tả cắt ngang',
    'case_control': 'Bệnh chứng',
    'cohort': 'Đoàn hệ',
    'intervention': 'Can thiệp lâm sàng',
}

RESEARCH_TYPES_EN = {
    'cross_sectional': 'Cross-sectional',
    'case_control': 'Case-control',
    'cohort': 'Cohort',
    'intervention': 'Clinical trial',
}


def generate_proposal(title, research_type, objectives_text, methods_notes=''):
    """
    Generate proposal sections using LLM or template fallback.
    Returns dict with: background, objectives, methods, expected_results, references.
    """
    type_vi = RESEARCH_TYPES_VI.get(research_type, research_type)
    type_en = RESEARCH_TYPES_EN.get(research_type, research_type)

    # ── Try LLM ──
    system_prompt = """Bạn là một chuyên gia nghiên cứu y học, giúp bác sĩ nội trú viết đề cương nghiên cứu.
Viết bằng tiếng Việt, phong cách khoa học, chính xác, dẫn chứng y văn rõ ràng.
Chia kết quả thành các phần: BACKGROUND, OBJECTIVES, METHODS, EXPECTED_RESULTS, REFERENCES.
Mỗi phần cách nhau bằng dòng '---'.
REFERENCES liệt kê 5-7 tài liệu tham khảo theo phong cách Vancouver, ưu tiên tài liệu từ PubMed/Europe PMC."""

    user_prompt = f"""Tôi muốn viết đề cương nghiên cứu y học với các thông tin sau:

Tên đề tài: {title}
Loại nghiên cứu: {type_vi} ({type_en})
Mục tiêu / nội dung chính: {objectives_text}
Ghi chú thêm: {methods_notes if methods_notes else 'Không có'}

Hãy viết thành đề cương hoàn chỉnh bằng tiếng Việt."""

    ai_result = call_llm(system_prompt, user_prompt)

    if ai_result:
        return _parse_proposal_from_llm(ai_result)

    # ── Fallback template ──
    return _template_proposal(title, type_vi, objectives_text, methods_notes)


def _parse_proposal_from_llm(text):
    sections = {
        'background': '',
        'objectives': '',
        'methods': '',
        'expected_results': '',
        'references': '',
    }
    current_key = None
    lines = text.split('\n')
    for line in lines:
        line_strip = line.strip()
        upper = line_strip.upper()
        if upper.startswith('BACKGROUND') or upper.startswith('ĐẶT VẤN ĐỀ'):
            current_key = 'background'
            continue
        elif upper.startswith('OBJECTIVES') or upper.startswith('MỤC TIÊU'):
            current_key = 'objectives'
            continue
        elif upper.startswith('METHODS') or upper.startswith('PHƯƠNG PHÁP') or upper.startswith('ĐỐI TƯỢNG') or line_strip.startswith('---'):
            current_key = 'methods'
            continue
        elif upper.startswith('EXPECTED') or upper.startswith('DỰ KIẾN'):
            current_key = 'expected_results'
            continue
        elif upper.startswith('REFERENCES') or upper.startswith('TÀI LIỆU') or upper.startswith('TÀI LIỆU THAM KHẢO'):
            current_key = 'references'
            continue

        if current_key and line_strip and not line_strip.startswith('---'):
            sections[current_key] += line + '\n'

    for k in sections:
        sections[k] = sections[k].strip()

    # If nothing was parsed, dump everything into background
    if not any(sections.values()):
        sections['background'] = text.strip()

    return sections


def _template_proposal(title, type_vi, objectives_text, methods_notes):
    """Fallback template when no AI available."""
    template_bg = f"""Đặt vấn đề:
{[title]} là một vấn đề thường gặp trong thực hành Tai Mũi Họng.
Hiện nay trên thế giới có nhiều nghiên cứu về vấn đề này, tuy nhiên tại Việt Nam
còn ít dữ liệu. Vì vậy, chúng tôi tiến hành nghiên cứu này nhằm góp phần
làm rõ đặc điểm lâm sàng, cận lâm sàng và đánh giá kết quả điều trị."""

    template_obj = f"""Mục tiêu nghiên cứu:
1. Mô tả đặc điểm lâm sàng, cận lâm sàng của {title.lower()}.
2. Đánh giá kết quả điều trị {title.lower()}.
3. (Mục tiêu bổ sung theo thiết kế nghiên cứu)."""

    template_methods = f"""Đối tượng và phương pháp nghiên cứu:
• Thiết kế nghiên cứu: {type_vi}.
• Đối tượng: Bệnh nhân được chẩn đoán {title.lower()} tại Bệnh viện...
• Thời gian: Từ ... đến ...
• Cỡ mẫu: Thuận tiện / Tính theo công thức...
• Phương pháp xử lý số liệu: SPSS 26.0.
{methods_notes}"""

    template_exp = """Dự kiến kết quả:
• Trình bày dưới dạng bảng và biểu đồ.
• Các biến số: tuổi, giới, triệu chứng, phân độ, kết quả điều trị...
• So sánh với các nghiên cứu trong và ngoài nước."""

    return {
        'background': template_bg,
        'objectives': template_obj,
        'methods': template_methods,
        'expected_results': template_exp,
        'references': '1. Tài liệu tham khảo sẽ được cập nhật sau khi tra PubMed.',
    }


# ══════════════════════════════════════════════════════
#  DISCUSSION GENERATION
# ══════════════════════════════════════════════════════

def generate_discussion(research_title, research_type, data_summary, references):
    """
    Generate discussion from research data & references.
    references: list of dicts with title, authors, journal, year, abstract.
    Returns dict with sections: main_findings, comparison, limitations, conclusion.
    """
    ref_text = '\n\n'.join(
        f"{i+1}. {r['title']} — {r['authors']} ({r['year']}). {r['journal']}. PMID: {r.get('pmid','')}"
        for i, r in enumerate(references[:8])
    )

    system_prompt = """Bạn là một chuyên gia phân tích nghiên cứu y học.
Viết phần bàn luận bằng tiếng Việt, phong cách khoa học.
Chia làm các phần: BÀN LUẬN (main findings + so sánh), HẠN CHẾ, KẾT LUẬN.
Dùng kiểu trích dẫn Vancouver [1], [2]..."""

    user_prompt = f"""Tôi cần viết phần bàn luận cho nghiên cứu:
Tên đề tài: {research_title}
Loại nghiên cứu: {research_type}

Tóm tắt kết quả chính:
{data_summary}

Tài liệu tham khảo để so sánh:
{ref_text}"""

    ai_result = call_llm(system_prompt, user_prompt)

    if ai_result:
        return ai_result

    # Fallback
    return _template_discussion(research_title, data_summary)


def _template_discussion(title, data_summary):
    return f"""BÀN LUẬN

Kết quả nghiên cứu của chúng tôi cho thấy {data_summary[:200]}...
Kết quả này tương đồng với nghiên cứu của tác giả A (2023) và khác biệt so với tác giả B (2024).
Sự khác biệt có thể do khác biệt về đối tượng nghiên cứu, cỡ mẫu và thời gian nghiên cứu.

HẠN CHẾ
Nghiên cứu còn một số hạn chế: cỡ mẫu chưa lớn, thời gian theo dõi ngắn, đây là nghiên cứu đơn trung tâm.

KẾT LUẬN
{title} là vấn đề lâm sàng quan trọng. Cần thêm nghiên cứu với cỡ mẫu lớn hơn và thiết kế chặt chẽ hơn."""


# ══════════════════════════════════════════════════════
#  DATA SUMMARY (for discussion)
# ══════════════════════════════════════════════════════

def summarize_data(patients, fields):
    """Create a text summary of research data."""
    if not patients:
        return "Chưa có dữ liệu bệnh nhân."

    n = len(patients)
    summary_parts = [f"Tổng số bệnh nhân: {n}."]

    for f in fields:
        fname = f['field_name']
        ftype = f['field_type']
        vals = []
        for p in patients:
            v = p['data_obj'].get(fname, '')
            if v != '' and v is not None:
                vals.append(v)

        if not vals:
            continue

        if ftype in ('number', 'slider'):
            nums = [float(v) for v in vals if str(v).replace('.', '', 1).replace('-', '', 1).isdigit()]
            if nums:
                avg = sum(nums) / len(nums)
                min_v = min(nums)
                max_v = max(nums)
                summary_parts.append(f"{fname}: trung bình {avg:.1f} (min={min_v}, max={max_v}, n={len(nums)}).")
        elif ftype in ('select', 'radio', 'checkbox'):
            from collections import Counter
            cnt = Counter(vals)
            parts = [f"{k}: {v} ({v*100//n}%)" for k, v in cnt.most_common(5)]
            summary_parts.append(f"{fname}: {', '.join(parts)}.")
        else:
            # text – count non-empty
            summary_parts.append(f"{fname}: {len(vals)}/{n} có dữ liệu.")

    return '\n'.join(summary_parts)
