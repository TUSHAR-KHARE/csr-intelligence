"""Presentation-only methodology wording; original engine diagnostics stay intact."""
WORKSHEETS = 'TAT/reference worksheets are retained only in the unchanged source; no merge performed.'
STANDARD_TAT = 'Stored CSR Standard TAT is used provisionally; official distance-based policy is not validated.'
WORKSHEET_NOTE = 'Analysis uses the primary CSR worksheet. Reference worksheets are excluded.'
TAT_NOTE = 'Delivery performance is based on the Standard TAT provided in the CSR report. Official TAT policy has not been independently verified.'


def methodology_notes(warnings, mode, filename):
    result = []
    for warning in warnings:
        if warning == WORKSHEETS:
            if mode == 'uploaded' and str(filename).lower().endswith('.xlsx'):
                result.append(WORKSHEET_NOTE)
        else:
            result.append(TAT_NOTE if warning == STANDARD_TAT else warning)
    return result
