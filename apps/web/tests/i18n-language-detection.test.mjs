import { expect, test } from 'bun:test'

import i18n, { changeLanguage } from '../lib/i18n'

test('locale detection supplies valid tags to consumers that pass i18n.language directly to Intl', async () => {
  const detector = i18n.services.languageDetector
  const originalOrder = detector.options.order
  detector.addDetector({ name: 'testLocales', lookup: () => ['bad@locale', 'en_US'] })
  detector.options.order = ['testLocales']
  try {
    await i18n.changeLanguage()
    expect(i18n.language).toBe('en-US')
    expect(() => new Intl.DateTimeFormat(i18n.language)).not.toThrow()
    await changeLanguage('fr_CA')
    expect(i18n.language).toBe('fr-CA')
  } finally {
    detector.options.order = originalOrder
    await changeLanguage('en')
  }
})
