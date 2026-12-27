"""Presentation mappings preserve raw diagnostics and source applicability."""
from copy import deepcopy
import json
import subprocess

import pytest
from src.exports.notes import methodology_notes, WORKSHEETS, STANDARD_TAT, WORKSHEET_NOTE, TAT_NOTE


@pytest.mark.parametrize('mode,filename,worksheet', [('synthetic','synthetic.csv',False),('uploaded','sample.csv',False),('uploaded','sample.xlsx',True)])
def test_python_browser_wording_parity(mode,filename,worksheet):
    warnings=[WORKSHEETS, STANDARD_TAT, 'Unknown diagnostic retained.']
    original=deepcopy(warnings)
    analysis={'mode':mode,'source_metadata':{'source_filename':filename},'source_warnings':warnings}
    script="import {methodologyNotes} from './src/web/static/methodology.mjs';console.log(JSON.stringify(methodologyNotes("+json.dumps(analysis)+")));"
    actual=json.loads(subprocess.check_output(['node','--input-type=module','-e',script],text=True))
    assert actual==methodology_notes(warnings,mode,filename)
    assert (WORKSHEET_NOTE in actual)==worksheet
    assert TAT_NOTE in actual and actual[-1]=='Unknown diagnostic retained.' and warnings==original


def test_all_export_formats_use_wording_without_mutating_context(app, monkeypatch):
    from io import BytesIO
    import openpyxl
    from pypdf import PdfReader
    from tests.test_excel import active
    from src.exports.context import build_export_context
    from src.exports.pdf import build_pdf_report
    from src.exports.excel import build_excel_report
    import src.exports.png as png
    _,_,_,analysis,_=active(app)
    context=build_export_context(analysis)
    context['source_warnings']=[WORKSHEETS,STANDARD_TAT]
    context['metadata']['source_mode']='uploaded'
    context['metadata']['source_filename']='synthetic.xlsx'
    before=deepcopy(context)
    pdf,_=build_pdf_report(context)
    text=' '.join(' '.join(p.extract_text().split()) for p in PdfReader(BytesIO(pdf)).pages)
    assert TAT_NOTE in text and WORKSHEET_NOTE in text and 'Source Warnings:' not in text
    excel,_=build_excel_report(context);book=openpyxl.load_workbook(BytesIO(excel))
    notes=dict(book['Report Info'].values)['Data & Methodology Notes']
    assert TAT_NOTE in notes and WORKSHEET_NOTE in notes
    plan=png.dashboard_plan(context)
    footer=' '.join(plan['footer'])
    assert TAT_NOTE in footer and WORKSHEET_NOTE in footer
    assert context==before


from tests.test_excel import app
