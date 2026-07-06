#!/usr/bin/env python3
"""
Research Agent — Flask app
Trợ lý viết đề tài nghiên cứu cho bác sĩ nội trú.
"""
import os, sys, json, io, logging, re
from datetime import datetime

from flask import (
    Flask, render_template, request, redirect, url_for,
    jsonify, send_file, flash
)

import models
import agent_core

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
log = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'research-agent-secret-2024')

# Init DB on first load
models.init_db()


# ══════════════════════════════════════════════════════
#  CONTEXT PROCESSOR
# ══════════════════════════════════════════════════════
@app.context_processor
def inject_globals():
    return {
        'now': datetime.now(),
        'research_types': agent_core.RESEARCH_TYPES_VI,
        'has_ai': bool(agent_core.OPENAI_API_KEY or agent_core.ANTHROPIC_API_KEY),
    }


# ══════════════════════════════════════════════════════
#  DASHBOARD
# ══════════════════════════════════════════════════════
@app.route('/')
def dashboard():
    research_list = models.get_all_research()
    for r in research_list:
        r['patient_count'] = len(models.get_patients(r['id']))
    return render_template('dashboard.html', research_list=research_list)


# ══════════════════════════════════════════════════════
#  RESEARCH — CRUD
# ══════════════════════════════════════════════════════
@app.route('/research/new', methods=['GET', 'POST'])
def research_new():
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        rtype = request.form.get('research_type', 'cross_sectional')
        if not title:
            flash('Vui lòng nhập tên đề tài.', 'danger')
            return render_template('research_form.html', research=None)
        rid = models.create_research(title, rtype)

        # Auto-generate proposal if AI available
        objectives = request.form.get('objectives', '')
        methods_notes = request.form.get('methods_notes', '')
        if objectives:
            log.info(f"Generating proposal for research {rid}...")
            try:
                proposal = agent_core.generate_proposal(title, rtype, objectives, methods_notes)
                models.update_research(rid,
                    background=proposal['background'],
                    objectives=proposal['objectives'],
                    methods=proposal['methods'],
                    expected_results=proposal['expected_results'],
                )
                flash('Đã sinh đề cương tự động!', 'success')
            except Exception as e:
                log.warning(f"Proposal generation failed: {e}")
                flash('Đã tạo đề tài. Có thể chỉnh sửa thủ công các phần.', 'info')

        return redirect(url_for('research_view', rid=rid))

    return render_template('research_form.html', research=None)


@app.route('/research/<int:rid>')
def research_view(rid):
    r = models.get_research(rid)
    if not r:
        flash('Không tìm thấy đề tài.', 'danger')
        return redirect(url_for('dashboard'))
    fields = models.get_fields(rid)
    patients = models.get_patients(rid)
    discussion = models.get_discussion(rid)
    return render_template('research_view.html',
                         research=r, fields=fields,
                         patients=patients, discussion=discussion)


@app.route('/research/<int:rid>/edit', methods=['GET', 'POST'])
def research_edit(rid):
    r = models.get_research(rid)
    if not r:
        flash('Không tìm thấy đề tài.', 'danger')
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        models.update_research(rid,
            title=request.form.get('title', '').strip(),
            research_type=request.form.get('research_type', r['research_type']),
            background=request.form.get('background', ''),
            objectives=request.form.get('objectives', ''),
            methods=request.form.get('methods', ''),
            expected_results=request.form.get('expected_results', ''),
            status=request.form.get('status', r['status']),
        )
        flash('Đã lưu đề cương!', 'success')
        return redirect(url_for('research_view', rid=rid))

    return render_template('research_form.html', research=r)


@app.route('/research/<int:rid>/delete', methods=['POST'])
def research_delete(rid):
    models.delete_research(rid)
    flash('Đã xoá đề tài.', 'success')
    return redirect(url_for('dashboard'))


# ══════════════════════════════════════════════════════
#  AI GENERATE PROPOSAL
# ══════════════════════════════════════════════════════
@app.route('/research/<int:rid>/generate', methods=['POST'])
def research_generate(rid):
    """Re-generate proposal with AI."""
    r = models.get_research(rid)
    if not r:
        return jsonify({'error': 'Not found'}), 404

    objectives = request.form.get('objectives', r.get('objectives', ''))
    methods_notes = request.form.get('methods_notes', '')

    try:
        proposal = agent_core.generate_proposal(
            r['title'], r['research_type'], objectives, methods_notes
        )
        models.update_research(rid,
            background=proposal['background'],
            objectives=proposal['objectives'],
            methods=proposal['methods'],
            expected_results=proposal['expected_results'],
        )
        return jsonify({'success': True, 'proposal': proposal})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ══════════════════════════════════════════════════════
#  FIELD DEFINITIONS
# ══════════════════════════════════════════════════════
@app.route('/research/<int:rid>/fields', methods=['GET', 'POST'])
def fields_edit(rid):
    r = models.get_research(rid)
    if not r:
        flash('Không tìm thấy đề tài.', 'danger')
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        # Parse field definitions from JSON
        fields_json = request.form.get('fields_json', '[]')
        try:
            fields = json.loads(fields_json)
            models.save_fields(rid, fields)
            flash('Đã lưu định nghĩa trường dữ liệu!', 'success')
        except json.JSONDecodeError:
            flash('Lỗi định dạng JSON.', 'danger')
        return redirect(url_for('research_view', rid=rid))

    existing = models.get_fields(rid)
    return render_template('fields.html', research=r, fields=existing)


# ══════════════════════════════════════════════════════
#  DATA ENTRY
# ══════════════════════════════════════════════════════
@app.route('/research/<int:rid>/data', methods=['GET', 'POST'])
def data_entry(rid):
    r = models.get_research(rid)
    if not r:
        flash('Không tìm thấy đề tài.', 'danger')
        return redirect(url_for('dashboard'))

    fields = models.get_fields(rid)

    if request.method == 'POST':
        patient_code = request.form.get('patient_code', '')
        data_dict = {}
        for f in fields:
            val = request.form.get(f'field_{f["id"]}', '')
            if f['field_type'] == 'number' and val:
                try:
                    val = float(val)
                except ValueError:
                    pass
            if f['field_type'] == 'checkbox':
                val = request.form.get(f'field_{f["id"]}', '0')
            if f['field_type'] == 'date' and val:
                pass
            if isinstance(val, str):
                val = val.strip()
            data_dict[f['field_name']] = val

        models.add_patient(rid, patient_code, data_dict)
        flash('Đã thêm bệnh nhân!', 'success')
        return redirect(url_for('data_view', rid=rid))

    return render_template('data_entry.html', research=r, fields=fields)


@app.route('/research/<int:rid>/data/view')
def data_view(rid):
    r = models.get_research(rid)
    if not r:
        flash('Không tìm thấy đề tài.', 'danger')
        return redirect(url_for('dashboard'))
    fields = models.get_fields(rid)
    patients = models.get_patients(rid)
    return render_template('data_view.html',
                         research=r, fields=fields, patients=patients)


@app.route('/research/<int:rid>/data/delete/<int:pid>', methods=['POST'])
def data_delete(rid, pid):
    models.delete_patient(pid)
    flash('Đã xoá bệnh nhân.', 'success')
    return redirect(url_for('data_view', rid=rid))


# ══════════════════════════════════════════════════════
#  DISCUSSION
# ══════════════════════════════════════════════════════
@app.route('/research/<int:rid>/discussion', methods=['GET', 'POST'])
def discussion(rid):
    r = models.get_research(rid)
    if not r:
        flash('Không tìm thấy đề tài.', 'danger')
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        sections_raw = request.form.get('sections_json', '[]')
        try:
            sections = json.loads(sections_raw)
            models.save_discussion(rid, sections)
            flash('Đã lưu bàn luận!', 'success')
        except json.JSONDecodeError:
            flash('Lỗi JSON.', 'danger')
        return redirect(url_for('research_view', rid=rid))

    existing = models.get_discussion(rid)
    fields = models.get_fields(rid)
    patients = models.get_patients(rid)
    summary = agent_core.summarize_data(patients, fields)
    return render_template('discussion.html',
                         research=r, discussion=existing,
                         summary=summary, has_ai=agent_core.OPENAI_API_KEY or agent_core.ANTHROPIC_API_KEY)


@app.route('/research/<int:rid>/discussion/generate', methods=['POST'])
def discussion_generate(rid):
    """Generate discussion with AI."""
    r = models.get_research(rid)
    if not r:
        return jsonify({'error': 'Not found'}), 404

    fields = models.get_fields(rid)
    patients = models.get_patients(rid)
    summary = agent_core.summarize_data(patients, fields)

    keyword = request.form.get('keyword', r['title'])
    refs = agent_core.search_pubmed(keyword, max_results=8)

    try:
        text = agent_core.generate_discussion(
            r['title'], r['research_type'], summary, refs
        )
        sections = [{'section': 'Bàn luận', 'content': text}]
        models.save_discussion(rid, sections)
        return jsonify({'success': True, 'sections': sections})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ══════════════════════════════════════════════════════
#  EXPORT
# ══════════════════════════════════════════════════════
@app.route('/research/<int:rid>/export/proposal')
def export_proposal(rid):
    """Export đề cương dạng .docx"""
    r = models.get_research(rid)
    if not r:
        flash('Not found', 'danger')
        return redirect(url_for('dashboard'))

    try:
        from docx import Document
        from docx.shared import Pt, Inches, Cm
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        doc = Document()

        # Styles
        style = doc.styles['Normal']
        style.font.name = 'Times New Roman'
        style.font.size = Pt(13)
        style.paragraph_format.line_spacing = 1.3
        style.paragraph_format.space_after = Pt(6)

        # Title
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(f'ĐỀ CƯƠNG NGHIÊN CỨU\n{r["title"]}')
        run.bold = True
        run.font.size = Pt(16)

        doc.add_paragraph()

        def add_section(heading, content):
            p = doc.add_paragraph()
            run = p.add_run(heading)
            run.bold = True
            run.font.size = Pt(13)
            # Add content
            for line in content.strip().split('\n'):
                if line.strip():
                    doc.add_paragraph(line.strip())

        add_section('1. ĐẶT VẤN ĐỀ', r['background'] or 'Chưa cập nhật.')
        add_section('2. MỤC TIÊU NGHIÊN CỨU', r['objectives'] or 'Chưa cập nhật.')
        add_section('3. ĐỐI TƯỢNG VÀ PHƯƠNG PHÁP', r['methods'] or 'Chưa cập nhật.')
        add_section('4. DỰ KIẾN KẾT QUẢ', r['expected_results'] or 'Chưa cập nhật.')

        buf = io.BytesIO()
        doc.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True,
                         download_name=f'De_cuong_{rid}.docx',
                         mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    except ImportError:
        flash('python-docx chưa được cài đặt.', 'danger')
        return redirect(url_for('research_view', rid=rid))


@app.route('/research/<int:rid>/export/data')
def export_data(rid):
    """Export patient data as .xlsx"""
    r = models.get_research(rid)
    if not r:
        flash('Not found', 'danger')
        return redirect(url_for('dashboard'))

    fields = models.get_fields(rid)
    patients = models.get_patients(rid)

    try:
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = 'Data'

        # Header
        headers = ['Mã BN'] + [f['field_name'] for f in fields]
        ws.append(headers)

        for p in patients:
            row = [p['patient_code']]
            for f in fields:
                row.append(p['data_obj'].get(f['field_name'], ''))
            ws.append(row)

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True,
                         download_name=f'Data_{rid}.xlsx',
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    except ImportError:
        flash('openpyxl chưa được cài đặt.', 'danger')
        return redirect(url_for('research_view', rid=rid))


# ══════════════════════════════════════════════════════
#  PUBMED SEARCH API
# ══════════════════════════════════════════════════════
@app.route('/api/pubmed')
def api_pubmed():
    query = request.args.get('q', '')
    max_results = int(request.args.get('max', '10'))
    if not query:
        return jsonify({'articles': []})
    articles = agent_core.search_pubmed(query, max_results)
    return jsonify({'articles': articles})


# ══════════════════════════════════════════════════════
#  STATUS API
# ══════════════════════════════════════════════════════
@app.route('/api/status')
def api_status():
    return jsonify({
        'research_count': len(models.get_all_research()),
        'ai_provider': agent_core.AI_PROVIDER,
        'has_openai': bool(agent_core.OPENAI_API_KEY),
        'has_anthropic': bool(agent_core.ANTHROPIC_API_KEY),
    })


# ══════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════
if __name__ == '__main__':
    log.info("=" * 60)
    log.info("🧠 Research Agent — Trợ lý nghiên cứu cho BSNT")
    log.info(f"AI: {'OpenAI' if agent_core.OPENAI_API_KEY else 'Không có API'} / {'Anthropic' if agent_core.ANTHROPIC_API_KEY else ''}")
    log.info("=" * 60)
    app.run(host='0.0.0.0', port=5000, debug=True)
