// Answer language follows each question. The interface toggle only changes UI copy.
// Match the server's query_language() rule: Arabic questions may contain Latin
// course codes or English Ritaj menu names.
export function queryLanguage(message) {
  return /[\u0600-\u06ff]/u.test(message || '') ? 'ar' : 'en'
}
