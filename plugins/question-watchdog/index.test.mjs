import { test } from 'node:test'
import assert from 'node:assert/strict'
import { detectLanguage, extractQuestionsJson, formatQuestion, payloadKey, shortHash } from './index.ts'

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

test('formatQuestion never emits raw tool JSON', () => {
  const text = formatQuestion({
    questions: [{ question: 'Escolha', options: [{ label: 'A', description: 'B' }] }],
  })
  assert.doesNotMatch(text, /[{}[\]"]/)
})

test('formatQuestion honours an explicit prefix', () => {
  assert.equal(formatQuestion({ questions: [] }, 'Pergunta (widget não exibido)'), 'Pergunta (widget não exibido)')
  assert.equal(formatQuestion({}).split('\n')[0], 'Pergunta (widget não exibido)')
})

test('extractQuestionsJson recovers a leaked question payload', () => {
  const leaked = 'parameter name="questions">[{"header": "Gravar", "question": "Posso gravar?", "options": [{"label": "Sim", "description": "Cria o ficheiro."}, {"label": "Não", "description": "Cancela."}]}]'
  const parsed = extractQuestionsJson(leaked)
  assert.equal(parsed?.length, 1)
  assert.equal(parsed?.[0].header, 'Gravar')
  assert.match(formatQuestion({ questions: parsed }), /1\) Sim — Cria o ficheiro\./)
})

test('extractQuestionsJson ignores text without a payload', () => {
  assert.equal(extractQuestionsJson('nothing here'), null)
  assert.equal(extractQuestionsJson('parameter name="questions">[not json]'), null)
  assert.equal(extractQuestionsJson('parameter name="questions">[{"unclosed": 1'), null)
})

test('payloadKey deduplicates the same question across wording differences', () => {
  const a = payloadKey('ses_1', [{ header: 'Gravar', question: 'Posso?', options: [{ label: 'Sim' }] }])
  const b = payloadKey('ses_1', [{ header: 'Gravar', question: ' Posso? ', options: [{ label: 'Sim' }] }])
  assert.equal(a, b)
  assert.notEqual(a, payloadKey('ses_2', [{ header: 'Gravar', question: 'Posso?' }]))
  assert.notEqual(a, payloadKey('ses_1', [{ header: 'Outra', question: 'Posso?' }]))
})

test('shortHash is stable and differs for different questions', () => {
  assert.equal(shortHash('Aprova?'), shortHash('Aprova?'))
  assert.notEqual(shortHash('Aprova?'), shortHash('Aprova a seção?'))
  assert.match(shortHash('x'), /^[0-9a-f]+$/)
})
