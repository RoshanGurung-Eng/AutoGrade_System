"""
PDF Report Card Generator for Autograder Results
"""
import io
import logging
from datetime import datetime
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak, HRFlowable
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT

logger = logging.getLogger(__name__)

BRAND_BLUE = colors.HexColor('#1e40af')
LIGHT_GREY = colors.HexColor('#f8fafc')
BORDER_GREY = colors.HexColor('#cbd5e1')
TEXT_GREY = colors.HexColor('#475569')
GREEN = colors.HexColor('#10b981')
RED = colors.HexColor('#ef4444')
PASS_THRESHOLD = 70


def _styles():
    styles = getSampleStyleSheet()
    return {
        'title': ParagraphStyle(
            'CustomTitle', parent=styles['Heading1'], fontSize=18,
            textColor=BRAND_BLUE, alignment=TA_CENTER, fontName='Helvetica-Bold',
            spaceAfter=2,
        ),
        'subtitle': ParagraphStyle(
            'Subtitle', parent=styles['Normal'], fontSize=9,
            textColor=TEXT_GREY, alignment=TA_CENTER, spaceAfter=10,
        ),
        'heading': ParagraphStyle(
            'CustomHeading', parent=styles['Heading2'], fontSize=11,
            textColor=BRAND_BLUE, fontName='Helvetica-Bold', spaceAfter=6,
            spaceBefore=10,
        ),
        'label': ParagraphStyle(
            'Label', parent=styles['Normal'], fontSize=9,
            textColor=TEXT_GREY, fontName='Helvetica-Bold',
        ),
        'body': ParagraphStyle(
            'Body', parent=styles['Normal'], fontSize=9, leading=13,
        ),
        'mono': ParagraphStyle(
            'Mono', parent=styles['Normal'], fontSize=8.5, leading=12,
            textColor=colors.HexColor('#1e293b'),
        ),
        'footer': ParagraphStyle(
            'Footer', parent=styles['Normal'], fontSize=7,
            textColor=colors.HexColor('#94a3b8'), alignment=TA_CENTER,
        ),
    }


def _grade_color(grade):
    return GREEN if grade >= PASS_THRESHOLD else RED


def _header(elements, s, subtitle_text):
    elements.append(Paragraph("Autograder Report Card", s['title']))
    elements.append(Paragraph(subtitle_text, s['subtitle']))
    elements.append(HRFlowable(width="100%", thickness=1.2, color=BRAND_BLUE, spaceAfter=12))


def _footer_note(elements, s):
    elements.append(Spacer(1, 14))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=BORDER_GREY, spaceAfter=4))
    elements.append(Paragraph(
        f"Generated {datetime.now().strftime('%b %d, %Y at %I:%M %p')} · AutoGrade System",
        s['footer']
    ))


def _score_breakdown_table(submission_data, s):
    """Renders the grade + the keyword/semantic breakdown that was previously silently dropped."""
    grade = submission_data.get('grade', 0)
    keyword_score = submission_data.get('keyword_score', 0)
    semantic_score = submission_data.get('semantic_score', 0)
    keyword_weight = submission_data.get('keyword_weight', 0.4)
    semantic_weight = submission_data.get('semantic_weight', 0.6)
    gcolor = _grade_color(grade)

    data = [
        [Paragraph('<b>Component</b>', s['label']), Paragraph('<b>Score</b>', s['label']), Paragraph('<b>Weight</b>', s['label'])],
        ['Keyword match', f"{keyword_score:.1f}%", f"{keyword_weight:.0%}"],
        ['Semantic similarity', f"{semantic_score:.1f}%", f"{semantic_weight:.0%}"],
    ]
    breakdown = Table(data, colWidths=[2.1*inch, 1.1*inch, 1.1*inch])
    breakdown.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), LIGHT_GREY),
        ('FONT', (0, 1), (-1, -1), 'Helvetica', 9),
        ('ALIGN', (1, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.5, BORDER_GREY),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))

    grade_box = Table([[Paragraph(f"{grade:.0f}%", ParagraphStyle(
        'GradeBig', fontSize=30, fontName='Helvetica-Bold', textColor=gcolor, alignment=TA_CENTER
    ))], [Paragraph('FINAL GRADE', ParagraphStyle(
        'GradeLabel', fontSize=8, fontName='Helvetica-Bold', textColor=TEXT_GREY, alignment=TA_CENTER
    ))]], colWidths=[1.6*inch])
    grade_box.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 1.5, gcolor),
        ('BACKGROUND', (0, 0), (-1, -1), LIGHT_GREY),
        ('TOPPADDING', (0, 0), (-1, 0), 14),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
        ('TOPPADDING', (0, 1), (-1, 1), 8),
        ('BOTTOMPADDING', (0, -1), (-1, -1), 12),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
    ]))

    combined = Table([[grade_box, breakdown]], colWidths=[1.8*inch, 4.3*inch])
    combined.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (1, 0), (1, 0), 12),
    ]))
    return combined


def _keyword_block(label, keywords, color, s):
    if keywords:
        text = ', '.join(keywords[:15]) + ('…' if len(keywords) > 15 else '')
    else:
        text = 'None'
    box = Table([[Paragraph(f"<b>{label} ({len(keywords)})</b><br/>{text}", s['body'])]],
                colWidths=[5.5*inch])
    box.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 0.75, color),
        ('BACKGROUND', (0, 0), (-1, -1), LIGHT_GREY),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    return box


def generate_report_card_pdf(submission_data):
    """
    Generate a PDF report card for a single student submission.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter,
        rightMargin=54, leftMargin=54, topMargin=48, bottomMargin=36,
    )
    s = _styles()
    elements = []

    student_name = submission_data.get('student_name', 'Unknown')
    timestamp = submission_data.get('timestamp', datetime.now())

    _header(elements, s, f"{student_name} · {timestamp.strftime('%b %d, %Y')}")

    # Question
    elements.append(Paragraph("Question", s['heading']))
    question_text = submission_data.get('question_text', 'N/A')
    if len(question_text) > 300:
        question_text = question_text[:300] + "…"
    elements.append(Paragraph(f"<b>{submission_data.get('question_id', '')}</b> — {question_text}", s['body']))

    # Score
    elements.append(Paragraph("Score", s['heading']))
    elements.append(_score_breakdown_table(submission_data, s))

    # Keywords
    elements.append(Paragraph("Keyword Analysis", s['heading']))
    elements.append(_keyword_block("Matched", submission_data.get('matched_keywords', []), GREEN, s))
    elements.append(Spacer(1, 6))
    elements.append(_keyword_block("Missing", submission_data.get('missing_keywords', []), RED, s))

    # Extracted text
    elements.append(Paragraph("Extracted Answer Text", s['heading']))
    extracted_text = submission_data.get('extracted_text', 'No text extracted')
    if len(extracted_text) > 500:
        extracted_text = extracted_text[:500] + "…"
    text_box = Table([[Paragraph(extracted_text, s['mono'])]], colWidths=[6.4*inch])
    text_box.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 0.75, BORDER_GREY),
        ('BACKGROUND', (0, 0), (-1, -1), colors.white),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(text_box)

    _footer_note(elements, s)

    doc.build(elements)
    pdf_data = buffer.getvalue()
    buffer.close()
    logger.info(f"Generated PDF report card for {student_name}")
    return pdf_data


def generate_multi_submission_report(submissions_data, student_name):
    """
    Generate a PDF report card for multiple submissions.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter,
        rightMargin=54, leftMargin=54, topMargin=48, bottomMargin=36,
    )
    s = _styles()
    elements = []

    total_submissions = len(submissions_data)
    avg_grade = (sum(sub.get('grade', 0) for sub in submissions_data) / total_submissions
                 if total_submissions else 0)
    timestamp = datetime.now()

    _header(elements, s, f"{student_name} · {timestamp.strftime('%b %d, %Y')}")

    # Summary strip
    summary = Table([[
        Paragraph(f"<b>{total_submissions}</b><br/><font size=8 color='#475569'>Submissions</font>",
                  ParagraphStyle('S1', alignment=TA_CENTER, fontSize=16)),
        Paragraph(f"<b>{avg_grade:.1f}%</b><br/><font size=8 color='#475569'>Average Grade</font>",
                  ParagraphStyle('S2', alignment=TA_CENTER, fontSize=16,
                                 textColor=_grade_color(avg_grade))),
    ]], colWidths=[3.2*inch, 3.2*inch])
    summary.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 0.75, BORDER_GREY),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, BORDER_GREY),
        ('BACKGROUND', (0, 0), (-1, -1), LIGHT_GREY),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
    ]))
    elements.append(summary)
    elements.append(Spacer(1, 14))

    # Summary table (use PASS/FAIL text, not unicode symbols — avoids font glyph issues)
    elements.append(Paragraph("Submissions Summary", s['heading']))
    summary_data = [['#', 'Question ID', 'Grade', 'Keywords', 'Status']]
    for idx, submission in enumerate(submissions_data, 1):
        grade = submission.get('grade', 0)
        status = 'PASS' if grade >= PASS_THRESHOLD else 'FAIL'
        matched_count = len(submission.get('matched_keywords', []))
        total_keywords = submission.get('total_keywords', 0)
        summary_data.append([
            str(idx), submission.get('question_id', 'N/A'), f"{grade:.0f}%",
            f"{matched_count}/{total_keywords}", status
        ])

    summary_table = Table(summary_data, colWidths=[0.4*inch, 2.2*inch, 0.9*inch, 1.1*inch, 1*inch])
    row_styles = [
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 9),
        ('FONT', (0, 1), (-1, -1), 'Helvetica', 9),
        ('BACKGROUND', (0, 0), (-1, 0), BRAND_BLUE),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.5, BORDER_GREY),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT_GREY]),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]
    for row_idx, submission in enumerate(submissions_data, 1):
        grade = submission.get('grade', 0)
        row_styles.append(('TEXTCOLOR', (4, row_idx), (4, row_idx), _grade_color(grade)))
        row_styles.append(('FONT', (4, row_idx), (4, row_idx), 'Helvetica-Bold', 9))
    summary_table.setStyle(TableStyle(row_styles))
    elements.append(summary_table)
    elements.append(PageBreak())

    # Detailed per-submission pages, reusing the same score breakdown as the single report
    for idx, submission in enumerate(submissions_data, 1):
        elements.append(Paragraph(f"Question {idx}: {submission.get('question_id', 'N/A')}", s['heading']))
        question_text = submission.get('question_text', 'N/A')
        if len(question_text) > 300:
            question_text = question_text[:300] + "…"
        elements.append(Paragraph(question_text, s['body']))
        elements.append(Spacer(1, 8))
        elements.append(_score_breakdown_table(submission, s))
        elements.append(Spacer(1, 10))
        elements.append(_keyword_block("Matched", submission.get('matched_keywords', []), GREEN, s))
        elements.append(Spacer(1, 6))
        elements.append(_keyword_block("Missing", submission.get('missing_keywords', []), RED, s))

        if idx < len(submissions_data):
            elements.append(PageBreak())

    _footer_note(elements, s)

    doc.build(elements)
    pdf_data = buffer.getvalue()
    buffer.close()
    logger.info(f"Generated multi-submission PDF report for {student_name}")
    return pdf_data