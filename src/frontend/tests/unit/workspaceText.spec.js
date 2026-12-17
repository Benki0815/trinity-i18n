import { afterEach, describe, expect, it } from 'vitest'
import { setI18nLocale } from '@/i18n'
import { workspaceText } from '@/utils/workspaceText'

afterEach(() => setI18nLocale('en'))

describe('workspaceText', () => {
  it('keeps the English phrases the mounted tests read', () => {
    expect(workspaceText('Working')).toBe('Working')
    expect(workspaceText('You asked')).toBe('You asked')
    expect(workspaceText('Show more')).toBe('Show more')
    expect(workspaceText('Stop')).toBe('Stop')
    expect(workspaceText('Thinking')).toBe('Thinking')
    expect(workspaceText('first try')).toBe('first try')
    expect(workspaceText('New room')).toBe('New room')
    expect(workspaceText('Main')).toBe('Main')
  })

  it('leaves a live tool line and a person\'s title alone', () => {
    expect(workspaceText('Reading .../routers/agents.py')).toBe('Reading .../routers/agents.py')
    expect(workspaceText('Client requests number sequence')).toBe('Client requests number sequence')
    expect(workspaceText('')).toBe('')
    expect(workspaceText(null)).toBe(null)
  })

  it('renders workspace phrases in German, Spanish, French, and Italian', () => {
    setI18nLocale('de')
    expect(workspaceText('New room')).toBe('Neuer Raum')
    expect(workspaceText('Working')).toBe('Arbeitet')
    expect(workspaceText('You asked')).toBe('Du hast gefragt')
    expect(workspaceText('Show more')).toBe('Mehr anzeigen')
    expect(workspaceText('Thinking')).toBe('Denkt nach')
    expect(workspaceText('Stop')).toBe('Stopp')
    expect(workspaceText('first try')).toBe('erster Versuch')
    expect(workspaceText('completed')).toBe('abgeschlossen')
    expect(workspaceText('Main')).toBe('Haupt')

    setI18nLocale('es')
    expect(workspaceText('New room')).toBe('Nueva sala')
    expect(workspaceText('Working')).toBe('Trabajando')
    expect(workspaceText('You asked')).toBe('Preguntaste')
    expect(workspaceText('Show more')).toBe('Mostrar más')
    expect(workspaceText('Thinking')).toBe('Pensando')
    expect(workspaceText('Stop')).toBe('Detener')
    expect(workspaceText('first try')).toBe('a la primera')
    expect(workspaceText('completed')).toBe('completadas')
    expect(workspaceText('Main')).toBe('Principal')

    setI18nLocale('fr')
    expect(workspaceText('New room')).toBe('Nouveau salon')
    expect(workspaceText('Working')).toBe('En cours')
    expect(workspaceText('You asked')).toBe('Vous avez demandé')
    expect(workspaceText('Show more')).toBe('Afficher plus')
    expect(workspaceText('Thinking')).toBe('Réflexion')
    expect(workspaceText('Stop')).toBe('Arrêter')
    expect(workspaceText('first try')).toBe('du premier coup')
    expect(workspaceText('completed')).toBe('terminées')
    expect(workspaceText('Main')).toBe('Principal')

    setI18nLocale('it')
    expect(workspaceText('New room')).toBe('Nuova stanza')
    expect(workspaceText('Working')).toBe('In elaborazione')
    expect(workspaceText('You asked')).toBe('Hai chiesto')
    expect(workspaceText('Show more')).toBe('Mostra di più')
    expect(workspaceText('Thinking')).toBe('Sto pensando')
    expect(workspaceText('Stop')).toBe('Ferma')
    expect(workspaceText('first try')).toBe('al primo tentativo')
    expect(workspaceText('completed')).toBe('completate')
    expect(workspaceText('Main')).toBe('Principale')
  })
})
