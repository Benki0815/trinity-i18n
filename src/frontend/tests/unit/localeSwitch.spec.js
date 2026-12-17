/**
 * Pure unit tests for locale detection/resolution helpers and
 * multi-locale (en, de, es, fr, it) catalog parity.
 */
import { afterEach, describe, expect, it } from 'vitest'
import {
  DEFAULT_LOCALE,
  LOCALE_OPTIONS,
  LOCALE_STORAGE_KEY,
  SUPPORTED_LOCALES,
  detectBrowserLocale,
  localeOptionFor,
  normalizeLocale,
  resolveInitialLocale,
} from '../../src/utils/localeSwitch'
import { getI18nLocale, setI18nLocale, t } from '../../src/i18n'
import en from '../../src/i18n/locales/en.json'
import de from '../../src/i18n/locales/de.json'
import es from '../../src/i18n/locales/es.json'
import fr from '../../src/i18n/locales/fr.json'
import itCatalog from '../../src/i18n/locales/it.json'

function flattenEntries(obj, prefix = '') {
  const entries = []
  for (const [key, value] of Object.entries(obj)) {
    const path = prefix ? `${prefix}.${key}` : key
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      entries.push(...flattenEntries(value, path))
    } else {
      entries.push([path, value])
    }
  }
  return entries
}

function extractPlaceholders(message) {
  // Ignore literal-escaped tokens such as {'@'}.
  const matches = message.match(/\{([a-zA-Z0-9_]+)\}/g) || []
  return [...new Set(matches)].sort()
}

function pluralBranchCount(message) {
  return message.split(' | ').length
}

describe('localeSwitch helpers', () => {
  it('exposes English as default and all supported locale options in order', () => {
    expect(DEFAULT_LOCALE).toBe('en')
    expect(LOCALE_STORAGE_KEY).toBe('trinity-locale')
    expect(SUPPORTED_LOCALES).toEqual(['en', 'de', 'es', 'fr', 'it'])
    expect(LOCALE_OPTIONS.map((o) => o.id)).toEqual(['en', 'de', 'es', 'fr', 'it'])
    expect(localeOptionFor('de').shortLabel).toBe('DE')
    expect(localeOptionFor('es').shortLabel).toBe('ES')
    expect(localeOptionFor('fr').shortLabel).toBe('FR')
    expect(localeOptionFor('it').shortLabel).toBe('IT')
    expect(localeOptionFor('unknown').id).toBe('en')
  })

  it('normalizes BCP-47 tags and rejects unsupported values', () => {
    expect(normalizeLocale('en')).toBe('en')
    expect(normalizeLocale('en-US')).toBe('en')
    expect(normalizeLocale('de')).toBe('de')
    expect(normalizeLocale('de-DE')).toBe('de')
    expect(normalizeLocale('de_AT')).toBe('de')
    expect(normalizeLocale('DE-CH')).toBe('de')
    expect(normalizeLocale('es')).toBe('es')
    expect(normalizeLocale('es-ES')).toBe('es')
    expect(normalizeLocale('es_MX')).toBe('es')
    expect(normalizeLocale('fr')).toBe('fr')
    expect(normalizeLocale('fr-FR')).toBe('fr')
    expect(normalizeLocale('fr-CA')).toBe('fr')
    expect(normalizeLocale('it')).toBe('it')
    expect(normalizeLocale('it-IT')).toBe('it')
    expect(normalizeLocale('IT_CH')).toBe('it')
    expect(normalizeLocale('ja-JP')).toBeNull()
    expect(normalizeLocale('pt-BR')).toBeNull()
    expect(normalizeLocale('')).toBeNull()
    expect(normalizeLocale(null)).toBeNull()
    expect(normalizeLocale(undefined)).toBeNull()
  })

  it('detects the first supported browser locale from languages list and falls back to en', () => {
    expect(detectBrowserLocale(['ja-JP', 'de-DE', 'en-US'])).toBe('de')
    expect(detectBrowserLocale(['pt-BR', 'es-MX', 'en-US'])).toBe('es')
    expect(detectBrowserLocale(['fr-FR', 'de-DE', 'en-US'])).toBe('fr')
    expect(detectBrowserLocale(['ko-KR', 'it-IT'])).toBe('it')
    expect(detectBrowserLocale(['en-GB', 'de-DE'])).toBe('en')
    expect(detectBrowserLocale(['ja-JP', 'zh-CN'])).toBe('en')
    expect(detectBrowserLocale('de-AT')).toBe('de')
    expect(detectBrowserLocale('es-ES')).toBe('es')
    expect(detectBrowserLocale('fr-CA')).toBe('fr')
    expect(detectBrowserLocale('it-CH')).toBe('it')
    expect(detectBrowserLocale(null)).toBe('en')
  })

  it('resolves stored preference and always defaults/falls back to English', () => {
    expect(resolveInitialLocale('en')).toBe('en')
    expect(resolveInitialLocale('de')).toBe('de')
    expect(resolveInitialLocale('de-CH')).toBe('de')
    expect(resolveInitialLocale('es')).toBe('es')
    expect(resolveInitialLocale('es-ES')).toBe('es')
    expect(resolveInitialLocale('fr')).toBe('fr')
    expect(resolveInitialLocale('fr-FR')).toBe('fr')
    expect(resolveInitialLocale('it')).toBe('it')
    expect(resolveInitialLocale('it-IT')).toBe('it')
    expect(resolveInitialLocale('invalid')).toBe('en')
    expect(resolveInitialLocale(null)).toBe('en')
    expect(resolveInitialLocale('')).toBe('en')
  })
})

describe('locale catalog parity (en.json <-> de/es/fr/it)', () => {
  const enEntries = flattenEntries(en)
  const enMap = new Map(enEntries)
  const enKeys = [...enMap.keys()].sort()
  const nonEnglishCatalogs = [
    ['de', de],
    ['es', es],
    ['fr', fr],
    ['it', itCatalog],
  ]

  it('has identical recursive key sets across en, de, es, fr, and it', () => {
    expect(enKeys.length).toBeGreaterThan(100)
    for (const [localeName, catalog] of nonEnglishCatalogs) {
      const localeKeys = [...new Map(flattenEntries(catalog)).keys()].sort()
      expect(localeKeys, `key mismatch for ${localeName}.json`).toEqual(enKeys)
    }
  })

  it('contains only non-empty strings without unescaped vue-i18n @ syntax', () => {
    const unescapedAt = /(^|[^{'])\@/
    const allCatalogs = [['en', en], ...nonEnglishCatalogs]
    for (const [localeName, catalog] of allCatalogs) {
      for (const [key, value] of flattenEntries(catalog)) {
        expect(typeof value, `${localeName}:${key}`).toBe('string')
        expect(value.trim().length, `${localeName}:${key}`).toBeGreaterThan(0)
        // Strip valid escaped literal {'@'} before checking for raw '@'.
        const withoutEscaped = value.replace(/\{'@'\}/g, '')
        expect(unescapedAt.test(withoutEscaped), `unescaped @ in ${localeName}:${key}`).toBe(false)
      }
    }
  })

  it('keeps placeholder sets and plural form counts aligned between en and all localized catalogs', () => {
    for (const [localeName, catalog] of nonEnglishCatalogs) {
      const localeMap = new Map(flattenEntries(catalog))
      for (const [key, enVal] of enEntries) {
        const localeVal = localeMap.get(key)
        expect(extractPlaceholders(localeVal), `placeholders mismatch at ${localeName}:${key}`).toEqual(
          extractPlaceholders(enVal)
        )
        expect(pluralBranchCount(localeVal), `plural branches mismatch at ${localeName}:${key}`).toEqual(
          pluralBranchCount(enVal)
        )
      }
    }
  })
})

describe('i18n singleton runtime', () => {
  afterEach(() => {
    setI18nLocale('en')
  })

  it('defaults to English and translates reactively across de, es, fr, and it', () => {
    expect(getI18nLocale()).toBe('en')
    expect(t('nav.dashboard')).toBe('Dashboard')
    expect(t('nav.settings')).toBe('Settings')

    setI18nLocale('de')
    expect(getI18nLocale()).toBe('de')
    expect(t('nav.settings')).toBe('Einstellungen')
    expect(t('common.signOut')).toBe('Abmelden')
    expect(t('portal.emailPlaceholder')).toBe('du@example.com')

    setI18nLocale('es')
    expect(getI18nLocale()).toBe('es')
    expect(t('nav.settings')).toBe('Configuración')
    expect(t('common.signOut')).toBe('Cerrar sesión')
    expect(t('portal.emailPlaceholder')).toBe('tu@example.com')

    setI18nLocale('fr')
    expect(getI18nLocale()).toBe('fr')
    expect(t('nav.settings')).toBe('Paramètres')
    expect(t('common.signOut')).toBe('Se déconnecter')
    expect(t('portal.emailPlaceholder')).toBe('vous@example.com')

    setI18nLocale('it')
    expect(getI18nLocale()).toBe('it')
    expect(t('nav.settings')).toBe('Impostazioni')
    expect(t('common.signOut')).toBe('Esci')
    expect(t('portal.emailPlaceholder')).toBe('tu@example.com')
  })
})
