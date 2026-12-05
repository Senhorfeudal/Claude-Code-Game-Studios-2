import { test } from 'node:test'
import assert from 'node:assert/strict'
import { detectLanguage, formatQuestion } from './index.ts'

test('detectLanguage recognises the four supported languages', () => {
  assert.equal(detectLanguage('Qual opção você quer?'), 'pt')
  assert.equal(detectLanguage('Which option do you want?'), 'en')
  assert.equal(detectLanguage('¿Cuál opción quiere?'), 'es')
  assert.equal(detectLanguage('Quelle option voulez-vous ?'), 'fr')
})

test('detectLanguage defaults to Portuguese without a signal', () => {
  assert.equal(detectLanguage(''), 'pt')
  assert.equal(detectLanguage('xyz'), 'pt')
})

test('formatQuestion numbers the options and keeps descriptions', () => {
  const text = formatQuestion({
    questions: [{
      question: 'Qual engine?',
      header: 'Engine',
      options: [
        { label: 'Godot', description: 'GDScript' },
        { label: 'Unity' },
      ],
    }],
  })
  assert.match(text, /1\. Qual engine\?/)
  assert.match(text, /1\) Godot — GDScript/)
  assert.match(text, /2\) Unity/)
  assert.match(text, /Responda com o número da opção/)
})

test('formatQuestion honours an explicit prefix', () => {
  assert.equal(formatQuestion({ questions: [] }, 'Pergunta (card não exibido)'), 'Pergunta (card não exibido)')
  assert.equal(formatQuestion({}).split('\n')[0], 'Pergunta (card não exibido)')
})
