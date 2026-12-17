import { afterEach, describe, expect, it } from 'vitest'
import { setI18nLocale } from '../../src/i18n'
import { uiText } from '../../src/utils/uiText'

afterEach(() => setI18nLocale('en'))

describe('uiText', () => {
  it('keeps the English phrase on the default locale', () => {
    setI18nLocale('en')
    expect(uiText('Cancel')).toBe('Cancel')
    expect(uiText('No schedules yet')).toBe('No schedules yet')
    expect(uiText('A person typed this')).toBe('A person typed this')
  })

  it('translates known chrome when German is selected', () => {
    setI18nLocale('de')
    expect(uiText('Cancel')).toBe('Abbrechen')
    expect(uiText('No schedules yet')).toBe('Noch keine Zeitpläne')
    expect(uiText('Your chats')).toBe('Deine Chats')
    expect(uiText("Couldn't load the dashboard")).toBe('Das Dashboard konnte nicht geladen werden')
    expect(uiText('A person typed this')).toBe('A person typed this')
  })
})
