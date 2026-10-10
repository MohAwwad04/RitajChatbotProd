import assert from 'node:assert/strict'
import test from 'node:test'
import { queryLanguage } from './language.js'

test('each query selects its own reply language, including mixed Arabic questions', () => {
  assert.equal(queryLanguage('وين الاقي طلب التوصية؟'), 'ar')
  assert.equal(queryLanguage('كيف أسجل COMP2310؟'), 'ar')
  assert.equal(queryLanguage('وين الاقي Course Schedule؟'), 'ar')
  assert.equal(queryLanguage('Where do I find my schedule?'), 'en')
  assert.equal(queryLanguage('Open Course Schedule'), 'en')
})
