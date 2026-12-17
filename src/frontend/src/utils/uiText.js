import { getI18nLocale } from '../i18n'
import de from '../i18n/sweep.de.json'

/** Exact English UI phrase -> German, for chrome that is still a literal in the template.
 *  Unknown text (names, live tool lines, statuses sent by the server) stays as written.
 *  English locale returns the phrase unchanged, so existing mounts keep their assertions. */
export function uiText(phrase) {
  if (typeof phrase !== 'string' || phrase === '') return phrase
  // Read the locale ref so a template re-renders when the language changes.
  if (getI18nLocale() !== 'de') return phrase
  return Object.prototype.hasOwnProperty.call(de, phrase) ? de[phrase] : phrase
}
