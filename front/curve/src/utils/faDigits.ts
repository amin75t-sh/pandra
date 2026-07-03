const FA = '۰۱۲۳۴۵۶۷۸۹'

/** ASCII digits → Persian digits (for display). */
export const toFa = (v: string | number): string =>
  String(v).replace(/[0-9]/g, (d) => FA[Number(d)])

/** Persian/Arabic-Indic digits → ASCII (for sending to the API). */
export const toEn = (v: string): string =>
  v.replace(/[۰-۹٠-٩]/g, (d) => {
    const fa = FA.indexOf(d)
    if (fa >= 0) return String(fa)
    return String('٠١٢٣٤٥٦٧٨٩'.indexOf(d))
  })
