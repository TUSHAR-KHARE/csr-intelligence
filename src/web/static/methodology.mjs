// Presentation only: retain the original warning DTO for diagnostics/recovery.
export const wording = {"TAT/reference worksheets are retained only in the unchanged source; no merge performed.": "Analysis uses the primary CSR worksheet. Reference worksheets are excluded.", "Stored CSR Standard TAT is used provisionally; official distance-based policy is not validated.": "Delivery performance is based on the Standard TAT provided in the CSR report. Official TAT policy has not been independently verified."};
export function methodologyNotes(analysis){
 return analysis.source_warnings.filter(w=>w!==Object.keys(wording)[0]||
  (analysis.mode==='uploaded'&&analysis.source_metadata.source_filename.toLowerCase().endsWith('.xlsx')))
  .map(w=>wording[w]??w);
}
