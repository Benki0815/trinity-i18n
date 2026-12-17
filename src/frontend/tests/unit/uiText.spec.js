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
    expect(uiText('Voice (ElevenLabs)')).toBe('Sprache (ElevenLabs)')
    expect(uiText('Allow this agent to answer with a spoken voice note here (it chooses per message).')).toBe('Erlaube diesem Agenten, hier mit einer gesprochenen Sprachnotiz zu antworten (er entscheidet pro Nachricht).')
    expect(uiText('Runs that finished without erroring — completion, not answer quality')).toBe('Läufe, die ohne Fehler durchkamen — Abschluss, nicht die Qualität der Antwort')
    expect(uiText("When this agent's task dispatch keeps failing with auth/billing errors, the breaker trips and fast-fails new tasks (instead of burning retries) until it recovers. Opt-in per agent")).toBe('Wenn die Aufgabenverteilung dieses Agenten weiter an Anmelde- oder Abrechnungsfehlern scheitert, löst der Schutzschalter aus und lässt neue Aufgaben sofort fehlschlagen (statt Wiederholungen zu verbrennen), bis er sich erholt. Pro Agent zuschaltbar')
    expect(uiText('A person typed this')).toBe('A person typed this')
  })
})
